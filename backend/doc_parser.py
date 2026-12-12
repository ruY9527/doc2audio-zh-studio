"""文档解析：.docx / .doc / .txt / .md。

保留标题与列表结构，让后续停顿编排可以按角色差异化处理。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import config
from .config import TMP_DIR
from .text_processor import (
    _ROLE_HEADING,
    _ROLE_LIST,
    _ROLE_PARAGRAPH,
    clean_text,
    detect_role,
    format_pause_token,
    is_page_number_line,
    structure_summary,
)

#: 兼容旧引用（真实定义在 config 里）
FILE_TYPE_LABELS = config.FILE_TYPE_LABELS


class DocParseError(Exception):
    """文档解析失败，message 直接面向用户展示。"""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class ParsedDocument:
    text: str
    blocks: List[Tuple[str, str]] = field(default_factory=list)
    source_name: str = ""
    file_type: str = "text"

    def summary(self) -> Dict[str, Any]:
        return structure_summary(self.blocks)


SUPPORTED_EXTENSIONS = {
    ".doc",
    ".docx",
    ".txt",
    ".md",
    ".markdown",
    ".pptx",
    ".pdf",
}

# ---------------------------------------------------------------------------
# 统一入口
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 编码探测
# ---------------------------------------------------------------------------
def decode_bytes(data: bytes) -> str:
    if not data:
        return ""
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="replace")
    for enc in ("utf-8", "gb18030", "gbk", "big5", "utf-16"):
        try:
            text = data.decode(enc)
            if text and text.count("\ufffd") <= max(1, len(text) // 200):
                return text
        except (UnicodeDecodeError, UnicodeError):
            continue
    return data.decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# .docx
# ---------------------------------------------------------------------------
def _iter_docx_blocks(document) -> List[Tuple[str, str]]:
    """按正文顺序遍历段落与表格，返回 [(文本, 角色)]。"""
    from docx.document import Document as _Document
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    blocks: List[Tuple[str, str]] = []
    body = document.element.body
    first_seen = False

    for child in body.iterchildren():
        if child.tag == qn("w:p"):
            para = Paragraph(child, document)
            text = (para.text or "").strip()
            if not text:
                continue
            style_name = ""
            try:
                style_name = para.style.name or ""
            except Exception:
                style_name = ""
            role = detect_role(text, style_name, is_first_block=not first_seen)
            blocks.append((text, role))
            first_seen = True
        elif child.tag == qn("w:tbl"):
            table = Table(child, document)
            for row in table.rows:
                cells: List[str] = []
                for cell in row.cells:
                    cell_text = " ".join(
                        (p.text or "").strip() for p in cell.paragraphs
                    ).strip()
                    cell_text = re.sub(r"\s+", " ", cell_text).strip()
                    if cell_text and cell_text not in cells:
                        cells.append(cell_text)
                if not cells:
                    continue
                sentence = "，".join(cells) + "。"
                blocks.append((sentence, _ROLE_PARAGRAPH))
                first_seen = True
    return blocks


def parse_docx(path: Path) -> ParsedDocument:
    try:
        import docx
    except ImportError as exc:  # pragma: no cover
        raise DocParseError("当前环境缺少 python-docx，无法解析 .docx 文档。", 500) from exc

    try:
        document = docx.Document(str(path))
    except Exception as exc:
        raise DocParseError(
            "无法读取该 .docx 文件，可能文件已损坏或并非标准 Word 文档，请重新导出后再试。"
        ) from exc

    blocks = _iter_docx_blocks(document)
    if not blocks:
        raise DocParseError("该 .docx 文档中没有可朗读的文字内容。")

    lines = [text for text, _ in blocks]
    cleaned = clean_text("\n".join(lines))
    # 清洗可能合并行，重新以清洗结果校正块角色
    if len(cleaned.split("\n")) != len(lines):
        blocks = [(t, detect_role(t, None, is_first_block=(i == 0)))
                  for i, t in enumerate(cleaned.split("\n")) if t.strip()]
        cleaned = "\n".join(t for t, _ in blocks)

    return ParsedDocument(
        text=cleaned,
        blocks=blocks,
        source_name=path.stem,
        file_type="docx",
    )


# ---------------------------------------------------------------------------
# .doc
# ---------------------------------------------------------------------------
def _find_soffice() -> Optional[str]:
    for name in ("soffice", "soffice.exe", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    candidates = [
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        "/Applications/LibreOffice.app/Contents/MacOS/soffice",
        "/usr/bin/soffice",
        "/usr/local/bin/soffice",
    ]
    for item in candidates:
        if os.path.exists(item):
            return item
    return None


_LEGACY_HINT = (
    "当前系统未检测到 Word、LibreOffice 或 macOS textutil，无法直接解析旧版 .doc，"
    "请在 WPS/Word 中另存为 .docx 后上传。"
)

#: macOS 自带的文档转换工具，能把 .doc 零依赖转成 .docx
MACOS_TEXTUTIL = "/usr/bin/textutil"


def _find_textutil() -> Optional[str]:
    """仅 macOS 上返回可用的 ``textutil`` 路径（其它平台恒为 None）。"""
    if sys.platform != "darwin":
        return None
    for candidate in (MACOS_TEXTUTIL, shutil.which("textutil")):
        if candidate and os.path.exists(candidate):
            return candidate
    return None


def detect_doc_backend() -> Dict[str, Any]:
    """检测 .doc 转换能力，供健康检查与错误提示使用。

    优先级：Microsoft Word → macOS textutil（零依赖）→ LibreOffice。
    """
    info: Dict[str, Any] = {"word": False, "libreoffice": False, "available": False, "engine": None}
    # Word 自动化只在 Windows 上成立；macOS / Linux 上即使装了 pywin32 也用不了
    if sys.platform.startswith("win") or sys.platform == "cygwin":
        try:
            import win32com.client  # noqa: F401

            info["word"] = True
        except Exception:
            info["word"] = False

    soffice = _find_soffice()
    if soffice:
        info["libreoffice"] = True
        info["soffice_path"] = soffice

    textutil = _find_textutil()
    info["textutil"] = bool(textutil)
    if textutil:
        info["textutil_path"] = textutil

    if info["word"]:
        info["available"] = True
        info["engine"] = "microsoft-word"
    elif textutil:
        info["available"] = True
        info["engine"] = "macos-textutil"
    elif info["libreoffice"]:
        info["available"] = True
        info["engine"] = "libreoffice"
    return info



def _convert_doc_with_word(src: Path, out_dir: Path) -> Optional[Path]:
    try:
        import pythoncom
        import win32com.client
    except Exception:
        return None

    word = None
    doc = None
    pythoncom.CoInitialize()
    try:
        word = win32com.client.DispatchEx("Word.Application")
        word.Visible = False
        word.DisplayAlerts = 0
        doc = word.Documents.Open(str(src), ReadOnly=True, AddToRecentFiles=False)
        target = out_dir / f"{src.stem}_converted.docx"
        doc.SaveAs2(str(target), FileFormat=16)  # wdFormatXMLDocument
        doc.Close(False)
        doc = None
        return target if target.exists() else None
    except Exception:
        return None
    finally:
        try:
            if doc is not None:
                doc.Close(False)
        except Exception:
            pass
        try:
            if word is not None:
                word.Quit()
        except Exception:
            pass
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass


def _convert_doc_with_soffice(src: Path, out_dir: Path) -> Optional[Path]:
    soffice = _find_soffice()
    if not soffice:
        return None
    try:
        from .audio_merger import no_window_kwargs

        extra = no_window_kwargs()
    except Exception:  # pragma: no cover - 极端环境下的降级
        extra = {}

    try:
        proc = subprocess.run(
            [
                soffice,
                "--headless",
                "--norestore",
                "--convert-to",
                "docx",
                "--outdir",
                str(out_dir),
                str(src),
            ],
            capture_output=True,
            timeout=120,
            check=False,
            **extra,
        )
        candidate = out_dir / f"{src.stem}.docx"
        if candidate.exists():
            return candidate
        produced = sorted(out_dir.glob("*.docx"))
        if produced:
            return produced[0]
        if proc.returncode != 0:
            return None
        return None
    except Exception:
        return None


def _convert_doc_with_textutil(src: Path, out_dir: Path) -> Optional[Path]:
    """macOS 原生零依赖转换：``textutil -convert docx``。

    系统自带，不需要用户安装 Word / LibreOffice；转换产物固定命名为
    ``<原名>_textutil.docx``，避免与 soffice 产物重名。
    """
    textutil = _find_textutil()
    if not textutil:
        return None
    target = out_dir / f"{src.stem}_textutil.docx"
    try:
        proc = subprocess.run(
            [
                textutil,
                "-convert",
                "docx",
                str(src),
                "-output",
                str(target),
            ],
            capture_output=True,
            timeout=120,
            check=False,
        )
    except Exception:
        return None
    if target.exists() and target.stat().st_size > 0:
        return target
    if proc.returncode == 0:
        produced = sorted(out_dir.glob("*_textutil.docx"))
        if produced:
            return produced[0]
    return None


def parse_doc(path: Path) -> ParsedDocument:
    backend = detect_doc_backend()
    if not backend["available"]:
        raise DocParseError(_LEGACY_HINT, 400)

    work_dir = Path(tempfile.mkdtemp(prefix="doc2audio_doc_", dir=str(TMP_DIR)))
    try:
        converted: Optional[Path] = None
        if backend["word"]:
            converted = _convert_doc_with_word(path, work_dir)
        if converted is None and backend.get("textutil"):
            converted = _convert_doc_with_textutil(path, work_dir)
        if converted is None and backend["libreoffice"]:
            converted = _convert_doc_with_soffice(path, work_dir)
        if converted is None:
            raise DocParseError(_LEGACY_HINT, 400)

        parsed = parse_docx(converted)
        parsed.file_type = "doc"
        parsed.source_name = path.stem
        return parsed
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# .txt / .md
# ---------------------------------------------------------------------------
def parse_plain(path: Path) -> ParsedDocument:
    data = path.read_bytes()
    text = decode_bytes(data)
    if not text.strip():
        raise DocParseError("文件内容为空，没有可朗读的文字。")

    cleaned = clean_text(text)
    blocks: List[Tuple[str, str]] = []
    for i, line in enumerate(l for l in cleaned.split("\n") if l.strip()):
        body = line.strip()
        role = detect_role(body, None, is_first_block=(i == 0))
        if path.suffix.lower() in (".md", ".markdown"):
            if re.match(r"^#{1,6}\s+", body):
                body = re.sub(r"^#{1,6}\s+", "", body).strip()
                role = _ROLE_HEADING
            elif re.match(r"^\s*([-*+]|\d+\.)\s+", body):
                role = _ROLE_LIST
            elif re.match(r"^\s*>\s?", body):
                body = re.sub(r"^\s*>\s?", "", body).strip()
                role = _ROLE_PARAGRAPH
        if not body:
            continue
        blocks.append((body, role))

    if not blocks:
        raise DocParseError("文件内容为空，没有可朗读的文字。")

    return ParsedDocument(
        text="\n".join(t for t, _ in blocks),
        blocks=blocks,
        source_name=path.stem,
        file_type="md" if path.suffix.lower() in (".md", ".markdown") else "txt",
    )


# ---------------------------------------------------------------------------
# .pptx
# ---------------------------------------------------------------------------
_PPTX_PAGE_NO_RE = re.compile(r"^\s*(?:第\s*)?\d{1,3}\s*(?:页|/|of)?\s*$", re.IGNORECASE)
_PPTX_BULLET_RE = re.compile(r"^\s*(?:[•●▪◦·●■□◆◇\-—*]|\d{1,2}[.、)）])\s*")


def _pptx_clean_line(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\u000b", " ")).strip()


def _pptx_slide_lines(slide) -> List[str]:
    """抽取一页的文字行，跳过纯页码/空占位符。"""
    lines: List[str] = []
    seen: set = set()

    def add(raw: str) -> None:
        body = _pptx_clean_line(raw)
        if not body or _PPTX_PAGE_NO_RE.match(body):
            return
        if body in seen:
            return
        seen.add(body)
        lines.append(body)

    try:
        shapes = list(slide.shapes)
    except Exception:
        shapes = []

    for shape in shapes:
        # 标题占位符优先，保证每页开头是标题
        try:
            if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    add("".join(run.text for run in para.runs) or para.text)
        except Exception:
            continue

    return lines


def _pptx_slide_title(slide) -> str:
    try:
        if slide.shapes.title is not None and slide.shapes.title.has_text_frame:
            return _pptx_clean_line(slide.shapes.title.text_frame.text)
    except Exception:
        pass
    lines = _pptx_slide_lines(slide)
    return lines[0] if lines else ""


def _pptx_slide_notes(slide) -> List[str]:
    try:
        if not slide.has_notes_slide:
            return []
        frame = slide.notes_slide.notes_text_frame
        if frame is None:
            return []
        raw = frame.text or ""
    except Exception:
        return []
    return [line for line in (_pptx_clean_line(x) for x in raw.split("\n")) if line]


def parse_pptx(
    path: Path,
    *,
    mode: str = "smart",
    slide_pause_ms: int = config.DEFAULT_SLIDE_PAUSE_MS,
) -> ParsedDocument:
    """解析 .pptx 为朗读文本。

    ``mode``：
    - ``smart``（默认）：该页有非空备注就读备注，否则读标题 + 正文；
    - ``notes_only``：只读备注，无备注页跳过；
    - ``slides_and_notes``：正文与备注都读。
    """
    try:
        from pptx import Presentation
    except ImportError as exc:  # pragma: no cover
        raise DocParseError("当前环境缺少 python-pptx，无法解析 .pptx 文件。", 500) from exc

    if mode not in config.PPTX_MODES:
        mode = "smart"
    pause_ms = config.clamp_slide_pause(slide_pause_ms)

    try:
        presentation = Presentation(str(path))
    except Exception as exc:
        raise DocParseError(
            "无法读取该 .pptx 文件，可能文件已损坏或并非标准 PowerPoint 文档，请重新导出后再试。"
        ) from exc

    blocks: List[Tuple[str, str]] = []
    slide_count = 0
    empty_slides = 0

    for slide_index, slide in enumerate(presentation.slides, start=1):
        title = _pptx_slide_title(slide)
        body_lines = _pptx_slide_lines(slide)
        if title and body_lines and body_lines[0] == title:
            body_lines = body_lines[1:]
        notes = _pptx_slide_notes(slide)

        slide_blocks: List[Tuple[str, str]] = []
        if mode == "notes_only":
            for line in notes:
                slide_blocks.append((line, _ROLE_PARAGRAPH))
        elif mode == "slides_and_notes":
            if title:
                slide_blocks.append((title, _ROLE_HEADING))
            for line in body_lines:
                slide_blocks.append((line, self_list_role(line)))
            for line in notes:
                slide_blocks.append((line, _ROLE_PARAGRAPH))
        else:  # smart
            if notes:
                for line in notes:
                    slide_blocks.append((line, _ROLE_PARAGRAPH))
            else:
                if title:
                    slide_blocks.append((title, _ROLE_HEADING))
                for line in body_lines:
                    slide_blocks.append((line, self_list_role(line)))

        if not slide_blocks:
            empty_slides += 1
            continue

        slide_count += 1
        blocks.extend(slide_blocks)
        # 翻页停顿，避免两页内容粘连
        if pause_ms > 0:
            blocks.append((format_pause_token(pause_ms), _ROLE_PARAGRAPH))

    if not blocks:
        raise DocParseError("该 .pptx 演示文稿中没有可朗读的文字或备注内容。")

    # 去掉结尾多余的翻页停顿
    while blocks and blocks[-1][0].startswith("[停顿"):
        blocks.pop()

    text = "\n".join(t for t, _ in blocks)
    return ParsedDocument(
        text=text,
        blocks=blocks,
        source_name=path.stem,
        file_type="pptx",
    )


def self_list_role(line: str) -> str:
    """PPT 正文行角色：项目符号行算列表，其余按常规判定。"""
    if _PPTX_BULLET_RE.match(line or ""):
        return _ROLE_LIST
    return detect_role(_PPTX_BULLET_RE.sub("", line or "").strip() or line)


@dataclass
class SlideScript:
    """V2.3：一页幻灯片的结构化内容及其讲稿。"""

    index: int
    title: str = ""
    body: str = ""
    notes: str = ""
    script: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "index": self.index,
            "title": self.title,
            "body": self.body,
            "notes": self.notes,
            "script": self.script,
        }


def parse_pptx_slides(path: Path, mode: str = "smart") -> List[SlideScript]:
    """V2.3：逐页提取标题 / 正文 / 备注，并按模式生成该页讲稿。

    与 :func:`parse_pptx` 完全独立——原有解析行为保持不变。空页也会返回，
    便于视频合成时按默认时长停留。
    """
    try:
        from pptx import Presentation
    except ImportError as exc:  # pragma: no cover
        raise DocParseError("当前环境缺少 python-pptx，无法解析 .pptx 文件。", 500) from exc

    if mode not in config.PPTX_MODES:
        mode = "smart"
    try:
        presentation = Presentation(str(path))
    except Exception as exc:
        raise DocParseError(
            "无法读取该 .pptx 文件，可能文件已损坏或并非标准 PowerPoint 文档，请重新导出后再试。"
        ) from exc

    slides: List[SlideScript] = []
    for index, slide in enumerate(presentation.slides, start=1):
        title = _pptx_slide_title(slide)
        body_lines = _pptx_slide_lines(slide)
        if title and body_lines and body_lines[0] == title:
            body_lines = body_lines[1:]
        body = "\n".join(body_lines)
        notes = "\n".join(_pptx_slide_notes(slide))

        if mode == "notes_only":
            script = notes
        elif mode == "slides_and_notes":
            script = "\n".join(part for part in (title, body, notes) if part)
        else:  # smart：备注优先
            script = notes if notes.strip() else "\n".join(part for part in (title, body) if part)
        slides.append(
            SlideScript(
                index=index,
                title=title,
                body=body,
                notes=notes,
                script=script.strip(),
            )
        )
    return slides


# ---------------------------------------------------------------------------
# .pdf
# ---------------------------------------------------------------------------
def _pdf_normalize_line(text: str) -> str:
    return re.sub(r"[ \t\u3000]+", " ", (text or "").replace("\u00a0", " ")).strip()


def _pdf_extract_pages(path: Path) -> List[List[str]]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover
        raise DocParseError("当前环境缺少 pypdf，无法解析 .pdf 文件。", 500) from exc

    try:
        reader = PdfReader(str(path))
    except Exception as exc:
        raise DocParseError(
            "无法读取该 .pdf 文件，可能文件已加密或已损坏，请先用阅读器另存后再试。"
        ) from exc

    if getattr(reader, "is_encrypted", False):
        try:
            reader.decrypt("")
        except Exception as exc:
            raise DocParseError(
                "该 PDF 已加密，无法提取文字，请先解除密码保护后再上传。"
            ) from exc

    pages: List[List[str]] = []
    for page in reader.pages:
        try:
            raw = page.extract_text() or ""
        except Exception:
            raw = ""
        lines = [_pdf_normalize_line(x) for x in raw.split("\n")]
        lines = [x for x in lines if x]
        pages.append(lines)
    return pages


def _pdf_header_footer_lines(pages: List[List[str]]) -> set:
    """统计在多数页面重复出现的短行，判为页眉/页脚。"""
    if len(pages) < config.PDF_HEADER_SCAN_MIN_PAGES:
        return set()

    from collections import Counter

    counter: Counter = Counter()
    for lines in pages:
        if not lines:
            continue
        # 只看每页首行与末行：正文中间的硬换行行不参与页眉页脚判定，
        # 否则「每页第二个段落行」也会被误判成页眉。
        for line in {lines[0], lines[-1]}:
            body = line.strip()
            if 0 < len(body) <= config.PDF_HEADER_MAX_LEN:
                counter[body] += 1

    threshold = max(2, int(len(pages) * config.PDF_HEADER_REPEAT_RATIO + 0.999))
    return {line for line, count in counter.items() if count >= threshold}


def parse_pdf(path: Path) -> ParsedDocument:
    pages = _pdf_extract_pages(path)
    repeated = _pdf_header_footer_lines(pages)

    body_lines: List[str] = []
    for lines in pages:
        for line in lines:
            if line in repeated:
                continue
            if is_page_number_line(line):
                continue
            body_lines.append(line)

    text = clean_text("\n".join(body_lines))
    effective = len(re.sub(r"\s+", "", text))
    if effective < 5:
        raise DocParseError(
            "未在 PDF 中提取到可复制文字，该文件可能是纯图片扫描版 PDF。"
            "请先用 OCR 工具识别成文字，或改用 .docx / .txt 上传。"
        )

    blocks: List[Tuple[str, str]] = []
    for i, line in enumerate(x for x in text.split("\n") if x.strip()):
        body = line.strip()
        blocks.append((body, detect_role(body, None, is_first_block=(i == 0))))

    return ParsedDocument(
        text=text,
        blocks=blocks,
        source_name=path.stem,
        file_type="pdf",
    )


# ---------------------------------------------------------------------------
# 统一入口
# ---------------------------------------------------------------------------
def parse_file(
    path: Path,
    original_name: str = "",
    *,
    pptx_mode: str = "smart",
    slide_pause_ms: int = config.DEFAULT_SLIDE_PAUSE_MS,
) -> ParsedDocument:
    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise DocParseError(
            f"暂不支持 {ext or '该'} 格式，请上传 .docx / .doc / .txt / .md / .pptx / .pdf 文件。"
        )

    if ext == ".docx":
        parsed = parse_docx(path)
    elif ext == ".doc":
        parsed = parse_doc(path)
    elif ext == ".pptx":
        parsed = parse_pptx(path, mode=pptx_mode, slide_pause_ms=slide_pause_ms)
    elif ext == ".pdf":
        parsed = parse_pdf(path)
    else:
        parsed = parse_plain(path)

    display_name = original_name or path.name
    if display_name:
        parsed.source_name = Path(display_name).stem
    return parsed


def parse_text_input(raw: str) -> ParsedDocument:
    cleaned = clean_text(raw or "")
    blocks: List[Tuple[str, str]] = []
    for i, line in enumerate(l for l in cleaned.split("\n") if l.strip()):
        body = line.strip()
        blocks.append((body, detect_role(body, None, is_first_block=(i == 0))))
    return ParsedDocument(
        text="\n".join(t for t, _ in blocks),
        blocks=blocks,
        source_name="",
        file_type="text",
    )
