"""文档解析：.docx / .doc / .txt / .md。

保留标题与列表结构，让后续停顿编排可以按角色差异化处理。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import TMP_DIR
from .text_processor import (
    _ROLE_HEADING,
    _ROLE_LIST,
    _ROLE_PARAGRAPH,
    clean_text,
    detect_role,
    structure_summary,
)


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


SUPPORTED_EXTENSIONS = {".doc", ".docx", ".txt", ".md", ".markdown"}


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


def detect_doc_backend() -> Dict[str, Any]:
    """检测 .doc 转换能力，供健康检查与错误提示使用。"""
    info: Dict[str, Any] = {"word": False, "libreoffice": False, "available": False, "engine": None}
    try:
        import win32com.client  # noqa: F401

        info["word"] = True
    except Exception:
        info["word"] = False

    soffice = _find_soffice()
    if soffice:
        info["libreoffice"] = True
        info["soffice_path"] = soffice

    if info["word"]:
        info["available"] = True
        info["engine"] = "microsoft-word"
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


_LEGACY_HINT = (
    "当前系统未检测到 Word 或 LibreOffice，无法直接解析旧版 .doc，"
    "请在 WPS/Word 中另存为 .docx 后上传。"
)


def parse_doc(path: Path) -> ParsedDocument:
    backend = detect_doc_backend()
    if not backend["available"]:
        raise DocParseError(_LEGACY_HINT, 400)

    work_dir = Path(tempfile.mkdtemp(prefix="doc2audio_doc_", dir=str(TMP_DIR)))
    try:
        converted: Optional[Path] = None
        if backend["word"]:
            converted = _convert_doc_with_word(path, work_dir)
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
# 统一入口
# ---------------------------------------------------------------------------
def parse_file(path: Path, original_name: str = "") -> ParsedDocument:
    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise DocParseError(
            f"暂不支持 {ext or '该'} 格式，请上传 .docx / .doc / .txt / .md 文件。"
        )

    if ext == ".docx":
        parsed = parse_docx(path)
    elif ext == ".doc":
        parsed = parse_doc(path)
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
