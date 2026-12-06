"""中文文本智能清洗、语义切分与停顿编排。

核心设计目标（见设计方案第五节）：
1. 该连贯的地方一气呵成——自然段 ≤600 字整段交给 edge-tts，绝不按逗号切分；
2. 该停顿的地方节奏清晰——标题 / 自然段 / 列表按配置插入不同时长静音，
   并支持用户手写 ``[停顿 X秒]`` 标记；
3. 超长段只在中文句末标点（。！？）处安全切分，块间仅留极短过渡。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .config import (
    DEFAULT_PAUSE_PROFILE,
    DEFAULT_TAG_PAUSE_MS,
    MAX_SEGMENT_CHARS,
    PAUSE_PRESETS,
    SEGMENT_JOIN_GAP_MS,
    SEGMENT_TARGET_MAX,
    SEGMENT_TARGET_MIN,
)

# ---------------------------------------------------------------------------
# 常量与正则
# ---------------------------------------------------------------------------
_ROLE_HEADING = "heading"
_ROLE_LIST = "list_item"
_ROLE_PARAGRAPH = "paragraph"

# --- 手动停顿标记（多格式统一语法）-------------------------------------------
# 支持 4 大类写法，大小写不敏感：
#   1) 中文带参：      [停顿 1秒] / 【停顿：2s】 / （停顿 0.5 秒） / [停顿 500毫秒]
#   2) 英文带参：      [pause] / [break 1s] / [pause: 2s] / [pause=500ms] / [pause 1.5]
#   3) 语义修饰：      [short pause] / [long pause] / [短停顿] / [长停顿] / [silence]
#   4) SSML 尖括号：   <break/> / <break time="1s"/> / <pause time="2s"/>
# 防误伤：括号内必须【完全】由停顿关键词 + 可选时长构成，
# 因此 （暂停营业）/ [参考附件] / （休息片刻）/ [第一章] 一律保留为普通朗读文本。
_PAUSE_UNIT = r"毫秒|ms|秒钟|seconds|second|secs|sec|s|秒"

_BRACKET_PAUSE_RE = r"""
    [\[［【（(] \s*
    (?: (?P<modifier>short|long|短|长) [_\-\s]* )?
    (?P<tag>停顿|pause|break|silence)
    \s*
    (?:
        (?: time \s* [=:] \s* )?
        (?: [:：=] \s* )?
        ["']?
        (?P<value>\d+(?:\.\d+)?)
        \s*
        (?P<unit>""" + _PAUSE_UNIT + r""")?
        ["']?
    )?
    \s* [\]］】）)]
"""

_SSML_PAUSE_RE = r"""
    < \s*
    (?P<tag2>break|pause) \b
    (?P<attr2>[^<>]*?)
    \s* /? \s* >
"""

MANUAL_PAUSE_RE = re.compile(
    "(?:" + _BRACKET_PAUSE_RE + ")|(?:" + _SSML_PAUSE_RE + ")",
    re.IGNORECASE | re.VERBOSE,
)

# SSML 属性里的时长：time="1s" / time='500ms'
_SSML_TIME_RE = re.compile(
    r"time\s*[=:]\s*[\"']?\s*(\d+(?:\.\d+)?)\s*(" + _PAUSE_UNIT + r")?",
    re.IGNORECASE,
)

# 纯文本粘贴时偶尔不带括号的写法：停顿 X秒（独立成词）
BARE_PAUSE_RE = re.compile(r"(?<![\[［【（(])停顿\s*(\d+(?:\.\d+)?)\s*(?:秒钟|秒)", re.UNICODE)

MANUAL_PAUSE_MIN_MS = 100
MANUAL_PAUSE_MAX_MS = 10000


def parse_pause_match_ms(match: "re.Match[str]") -> int:
    """把一次停顿标记匹配解析为毫秒静音时长。

    规则（见停顿标记优化设计方案 2.3）：
    - 显式 ``ms`` / ``毫秒`` → 直接取毫秒；
    - 显式秒单位（``s`` / ``秒`` / ``seconds`` …）→ ×1000；
    - 省略单位：数值 ``<= 20`` 视为秒，``> 20`` 视为毫秒；
    - 无参数：``short``/``短`` → 400ms，``long``/``长`` → 1500ms，
      ``break``/``silence`` → 1000ms，``pause``/``停顿`` → 800ms；
    - 结果统一裁剪到 [MANUAL_PAUSE_MIN_MS, MANUAL_PAUSE_MAX_MS]。
    """
    groups = match.groupdict()
    value = groups.get("value")
    unit = groups.get("unit") or ""
    tag2 = groups.get("tag2")
    modifier = (groups.get("modifier") or "").lower()

    if tag2:  # SSML 写法
        tag = tag2.lower()
        attr = groups.get("attr2") or ""
        hit = _SSML_TIME_RE.search(attr)
        if hit:
            value = hit.group(1)
            unit = hit.group(2) or ""
    else:
        tag = (groups.get("tag") or "").lower()

    if value:
        try:
            num = float(value)
        except (TypeError, ValueError):
            num = 0.0
        low_unit = unit.lower()
        if low_unit in ("ms", "毫秒"):
            ms = num
        elif low_unit:
            ms = num * 1000.0
        else:
            ms = num * 1000.0 if num <= 20 else num
    elif modifier in ("short", "短"):
        ms = float(DEFAULT_TAG_PAUSE_MS["short"])
    elif modifier in ("long", "长"):
        ms = float(DEFAULT_TAG_PAUSE_MS["long"])
    elif tag in ("break", "silence"):
        ms = float(DEFAULT_TAG_PAUSE_MS.get(tag, 1000))
    elif tag == "停顿":
        ms = float(DEFAULT_TAG_PAUSE_MS["zh"])
    else:
        ms = float(DEFAULT_TAG_PAUSE_MS.get("pause", 800))

    return max(MANUAL_PAUSE_MIN_MS, min(MANUAL_PAUSE_MAX_MS, int(round(ms))))

# 句末终止标点（判断是否可安全断句 / 是否已结束一句）
SENTENCE_END_CHARS = "。！？!?"
CLOSING_CHARS = "”’" '）)】》」』…'
TRAILING_GAP_CHARS = SENTENCE_END_CHARS + ":：;；…" + CLOSING_CHARS

# 标题识别
HEADING_PATTERNS = [
    re.compile(r"^第\s*[一二三四五六七八九十百千零两0-9]+\s*[章节篇部讲节回卷]"),
    re.compile(r"^[一二三四五六七八九十]+\s*[、.．]"),
    re.compile(r"^[（(]\s*[一二三四五六七八九十]+\s*[）)]"),
    re.compile(r"^\d+(?:\.\d+){0,3}\s+\S+"),
    re.compile(r"^[A-Za-z]?\s*[（(]?\d+[）)]?\s*[、.．]\s*\S+"),
]

# 列表项识别（数字后紧跟数字的多级编号如 2.3.1 属于标题，不归列表）
LIST_PATTERNS = [
    re.compile(r"^\s*\d{1,2}\s*[.、)）]\s*(?![\d.．])\S+"),
    re.compile(r"^\s*[•●▪◦◆◇■□‣·]\s*\S+"),
    re.compile(r"^\s*[-—–]{1,2}\s+\S+"),
    re.compile(r"^\s*\*\s+\S+"),
    re.compile(r"^\s*[（(]\s*\d+\s*[）)]\s*\S+"),
    re.compile(r"^\s*[a-zA-Z]\s*[.)）]\s+\S+"),
]

DECORATION_LINE_RE = re.compile(r"^\s*[-=_*—~·.・◆◇■□★☆#]{3,}\s*$")
PAGE_NUMBER_RES = [
    re.compile(r"^\s*[-—–_]{0,3}\s*\d{1,4}\s*[-—–_]{0,3}\s*$"),
    re.compile(r"^\s*第\s*\d{1,4}\s*页\s*(?:[/／]\s*共?\s*\d{1,4}\s*页)?\s*$"),
    re.compile(r"^\s*[Pp]age\s*\d{1,4}(?:\s*(?:of|/)\s*\d{1,4})?\s*$"),
    re.compile(r"^\s*\d{1,4}\s*[/／]\s*\d{1,4}\s*$"),
]

# 清洗时需要剔除的控制字符（保留 \n \t）
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff\u00ad]")
_MULTI_SPACE_RE = re.compile(r"[ \t\u00a0\u3000]{2,}")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")


@dataclass
class Segment:
    """合成事件：语音块或静音块。"""

    type: str                     # "speech" | "pause"
    text: str = ""
    role: str = _ROLE_PARAGRAPH
    duration_ms: int = 0
    # 同一自然段被超长保护切开时，用 group 标识归属，便于块间只留极短过渡
    group: int = 0
    manual: bool = False

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {"type": self.type, "role": self.role, "group": self.group}
        if self.type == "speech":
            data["text"] = self.text
            data["chars"] = len(self.text)
        else:
            data["duration_ms"] = self.duration_ms
            data["manual"] = self.manual
        return data


# ---------------------------------------------------------------------------
# 清洗
# ---------------------------------------------------------------------------
def _strip_invisible(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _ZERO_WIDTH_RE.sub("", text)
    text = _CONTROL_RE.sub("", text)
    # 全角空格统一为半角，便于后续折叠
    text = text.replace("\u3000", " ")
    return text


def is_decoration_line(line: str) -> bool:
    return bool(DECORATION_LINE_RE.match(line))


def is_page_number_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped or len(stripped) > 24:
        return False
    return any(p.match(stripped) for p in PAGE_NUMBER_RES)


def _normalize_spaces(line: str) -> str:
    line = _MULTI_SPACE_RE.sub(" ", line)
    return line.strip()


def detect_role(
    text: str,
    style_name: Optional[str] = None,
    *,
    is_first_block: bool = False,
) -> str:
    """判定一个文本块的语义角色：heading / list_item / paragraph。"""
    style = (style_name or "").strip()
    low = style.lower()
    if style:
        if "heading" in low or "标题" in style or low.startswith("title") or "subtitle" in low:
            return _ROLE_HEADING
        if "list" in low or "列表" in style:
            return _ROLE_LIST

    body = text.strip()
    if not body:
        return _ROLE_PARAGRAPH
    body_no_pause = MANUAL_PAUSE_RE.sub("", body).strip()
    # 整行只有手动停顿标记时，它属于节奏控制而不是标题/列表
    if not body_no_pause:
        return _ROLE_PARAGRAPH

    if any(p.match(body_no_pause) for p in LIST_PATTERNS):
        return _ROLE_LIST

    # 首个短行且无句末标点 —— 视作文档标题
    compact_len = len(re.sub(r"\s", "", body_no_pause))
    if is_first_block and compact_len <= 35 and not _ends_with_sentence(body_no_pause):
        return _ROLE_HEADING

    if compact_len <= 35 and not any(ch in body_no_pause for ch in "。！？!?"):
        if any(p.match(body_no_pause) for p in HEADING_PATTERNS):
            return _ROLE_HEADING
        # 很短且没有标点的独立行，通常是 Word 里手打的标题
        if compact_len <= 20 and "\n" not in body_no_pause:
            return _ROLE_HEADING

    return _ROLE_PARAGRAPH


def _ends_with_sentence(text: str) -> bool:
    stripped = MANUAL_PAUSE_RE.sub("", text).rstrip()
    stripped = stripped.rstrip(" \t")
    if not stripped:
        return True
    return stripped[-1] in TRAILING_GAP_CHARS


def _strict_structure_match(text: str) -> bool:
    """严格结构匹配：命中标题或列表的固定编号模式。"""
    body = MANUAL_PAUSE_RE.sub("", text).strip()
    if not body:
        return False
    return any(p.match(body) for p in HEADING_PATTERNS) or any(
        p.match(body) for p in LIST_PATTERNS
    )


def clean_text(
    raw: str,
    *,
    keep_blank_lines: bool = True,
    normalize_pauses: bool = True,
) -> str:
    """中文文本智能清洗主入口。

    ``normalize_pauses=True`` 时把 ``[pause]`` / ``[break 2s]`` /
    ``<break time="1s"/>`` 等异构停顿标签统一改写成 ``[停顿 X秒]``，
    用户点「智能清洗」后所见即所得。
    """
    if not raw:
        return ""
    text = _strip_invisible(raw)
    if normalize_pauses:
        # 先规范化再分行，避免长短不一的标签影响换行合并判定
        text = normalize_pause_tokens(text)

    out: List[str] = []
    first_content_seen = False
    prev_blank = True  # 开头视为上一行是空行，不做合并

    for raw_line in text.split("\n"):
        line = _normalize_spaces(raw_line)
        if not line:
            prev_blank = True
            if out and out[-1] != "":
                out.append("")
            continue
        if is_decoration_line(line) or is_page_number_line(line):
            continue

        # 段内异常换行合并：上一行不是标题/列表、未以句末标点结束，且中间没有空行
        if out and out[-1] and not prev_blank:
            prev = out[-1]
            if (
                not _ends_with_sentence(prev)
                and not _strict_structure_match(prev)
                and not _strict_structure_match(line)
            ):
                joiner = "" if _is_cjk_or_punct(prev[-1]) and _is_cjk_or_punct(line[0]) else " "
                out[-1] = (prev + joiner + line).strip()
                first_content_seen = True
                prev_blank = False
                continue

        out.append(line)
        first_content_seen = True
        prev_blank = False

    cleaned = "\n".join(out)
    if not keep_blank_lines:
        cleaned = "\n".join(l for l in cleaned.split("\n") if l.strip())
    cleaned = _MULTI_NEWLINE_RE.sub("\n\n", cleaned).strip()
    return cleaned


def _is_cjk_or_punct(ch: str) -> bool:
    if not ch:
        return False
    code = ord(ch)
    if 0x4E00 <= code <= 0x9FFF:
        return True
    if 0x3000 <= code <= 0x303F:
        return True
    if 0xFF00 <= code <= 0xFFEF:
        return True
    return ch in "，。！？；：、（）【】《》“”‘’-—…"


def count_pause_tokens(text: str) -> int:
    return len(MANUAL_PAUSE_RE.findall(text or ""))


def split_by_manual_pause(text: str) -> List[Tuple[str, Optional[int]]]:
    """把一段文本拆成 [(文字, 其后的手动停顿时长ms 或 None), ...]。

    支持全部停顿标签写法（``[pause]`` / ``[break]`` / ``[pause 1.5s]`` /
    ``<break time="1s"/>`` …），无参标签使用 ``DEFAULT_TAG_PAUSE_MS`` 默认时长。
    """
    parts: List[Tuple[str, Optional[int]]] = []
    pos = 0
    for match in MANUAL_PAUSE_RE.finditer(text):
        chunk = text[pos:match.start()]
        parts.append((chunk, parse_pause_match_ms(match)))
        pos = match.end()
    tail = text[pos:]
    if tail or not parts:
        parts.append((tail, None))
    return parts


def normalize_pause_tokens(text: str, *, keep_spacing: bool = True) -> str:
    """把各种异构停顿标签统一改写成 ``[停顿 X秒]``，便于用户所见即所得微调。"""
    if not text:
        return ""

    def _repl(match: "re.Match[str]") -> str:
        return format_pause_token(parse_pause_match_ms(match))

    return MANUAL_PAUSE_RE.sub(_repl, text)



# ---------------------------------------------------------------------------
# 超长段安全切分
# ---------------------------------------------------------------------------
def split_long_text(text: str, max_chars: int = MAX_SEGMENT_CHARS) -> List[str]:
    """仅在中文句末标点处做安全切分，保持块间连贯。"""
    text = text.strip()
    if len(text) <= max_chars:
        return [text] if text else []

    chunks: List[str] = []
    remaining = text
    while len(remaining) > max_chars:
        window_lo = min(SEGMENT_TARGET_MIN, max_chars - 100)
        window_hi = min(len(remaining), max_chars + 60)
        # 优先窗口内句末标点；找不到时向后探一段（最多再 +200 字），
        # 绝不为了凑长度在逗号处把一句话切碎
        cut = _find_sentence_cut(remaining, window_lo, window_hi)
        if cut is None:
            cut = _find_sentence_cut(remaining, window_lo, min(len(remaining), max_chars + 260))
        if cut is None:
            cut = _find_soft_cut(remaining, window_lo, max_chars + 60)
        if cut is None:
            # 病态文本（通篇无句末标点）才退到逗号/顿号落刀，优于在词中间硬切
            cut = _find_comma_cut(remaining, window_lo, max_chars + 60)
        if cut is None or cut < 40:
            cut = max_chars
        chunk = remaining[:cut].strip()
        if chunk:
            chunks.append(chunk)
        remaining = remaining[cut:].strip()

    if remaining:
        chunks.append(remaining)
    return chunks


def _find_sentence_cut(text: str, lo: int, hi: int) -> Optional[int]:
    """在 [lo, hi) 窗口内寻找最靠后的句末标点切点（含其后的收尾引号）。"""
    best: Optional[int] = None
    limit = min(hi, len(text))
    for i in range(min(lo, limit), limit):
        if text[i] in SENTENCE_END_CHARS:
            j = i + 1
            while j < len(text) and text[j] in CLOSING_CHARS:
                j += 1
            best = j
    return best


def _find_soft_cut(text: str, lo: int, hi: int) -> Optional[int]:
    """退一步：在分号 / 冒号处切，仍避免逗号碎切。"""
    limit = min(hi, len(text))
    for ch in ("；;", "：:"):
        for i in range(limit - 1, min(lo, limit) - 1, -1):
            if text[i] in ch:
                return i + 1
    return None


def _find_comma_cut(text: str, lo: int, hi: int) -> Optional[int]:
    """最后的兜底：整段完全没有句末标点时，退到逗号/顿号处落刀，
    好过硬切在词中间。这种情况只发生在病态文本上。"""
    limit = min(hi, len(text))
    for i in range(limit - 1, min(lo, limit) - 1, -1):
        if text[i] in "，、,;；":
            return i + 1
    return None


# ---------------------------------------------------------------------------
# 停顿编排
# ---------------------------------------------------------------------------
def _pause_for_role(role: str, profile: Dict[str, int]) -> int:
    if role == _ROLE_HEADING:
        return int(profile.get("heading", 1000))
    if role == _ROLE_LIST:
        return int(profile.get("list", 350))
    return int(profile.get("paragraph", 500))


def iter_blocks(text: str) -> List[Tuple[str, str]]:
    """把清洗后的文本拆成 [(块文本, 角色)]。"""
    blocks: List[Tuple[str, str]] = []
    lines = [l for l in (text or "").split("\n")]
    first_seen = False
    for line in lines:
        body = line.strip()
        if not body:
            continue
        role = detect_role(body, None, is_first_block=not first_seen)
        blocks.append((body, role))
        first_seen = True
    return blocks


def build_segments(
    text: str,
    *,
    auto_pause: bool = True,
    pause_profile: Optional[Dict[str, int]] = None,
    blocks: Optional[Sequence[Tuple[str, str]]] = None,
) -> List[Segment]:
    """把文本编排为有序事件列表。"""
    profile = dict(DEFAULT_PAUSE_PROFILE)
    if pause_profile:
        for k in ("heading", "paragraph", "list"):
            if pause_profile.get(k) is not None:
                profile[k] = int(pause_profile[k])

    if blocks is None:
        blocks = iter_blocks(text)

    segments: List[Segment] = []
    group_id = 0
    last_was_pause = True  # 开头不补停顿

    def push_speech(chunk: str, role: str, group: int, manual: bool = False) -> None:
        nonlocal last_was_pause
        chunk = chunk.strip()
        if not chunk:
            return
        segments.append(Segment(type="speech", text=chunk, role=role, group=group, manual=manual))
        last_was_pause = False

    def push_pause(ms: int, *, manual: bool = False, force: bool = False) -> None:
        nonlocal last_was_pause
        if ms <= 0:
            return
        if manual and segments and segments[-1].type == "pause" and not segments[-1].manual:
            # 手动停顿覆盖同一边界上的自动停顿，而不是叠加
            segments.pop()
        if last_was_pause and not force:
            return
        segments.append(Segment(type="pause", duration_ms=int(ms), manual=manual))
        last_was_pause = True

    for block_text, role in blocks:
        body = block_text.strip()
        if not body:
            continue

        parts = split_by_manual_pause(body)
        had_manual_tail = False
        for chunk, pause_ms in parts:
            chunk_clean = chunk.strip()
            if chunk_clean:
                pieces = split_long_text(chunk_clean)
                for i, piece in enumerate(pieces):
                    group_id += 1
                    push_speech(piece, role, group_id)
                    if i < len(pieces) - 1:
                        # 超长段内部：仅极短过渡，保持无缝连贯
                        push_pause(SEGMENT_JOIN_GAP_MS, force=False)
            if pause_ms is not None:
                push_pause(pause_ms, manual=True, force=True)
                had_manual_tail = True
            else:
                had_manual_tail = False

        if auto_pause and not had_manual_tail:
            push_pause(_pause_for_role(role, profile), manual=False)

    # 去掉末尾停顿
    while segments and segments[-1].type == "pause":
        segments.pop()

    return segments


def merge_segments_for_synthesis(
    segments: Sequence[Segment],
    *,
    max_pause_ms: int = MANUAL_PAUSE_MAX_MS,
) -> List[Segment]:
    """合并相邻静音，减少拼接次数；连续标签的静音总量做上限保护防过长。"""
    merged: List[Segment] = []
    for seg in segments:
        if seg.type == "pause" and merged and merged[-1].type == "pause":
            merged[-1] = Segment(
                type="pause",
                duration_ms=min(max_pause_ms, merged[-1].duration_ms + seg.duration_ms),
                manual=merged[-1].manual or seg.manual,
                role=seg.role,
            )
        else:
            merged.append(seg)
    return merged


# ---------------------------------------------------------------------------
# 停顿标注预览 / 统计
# ---------------------------------------------------------------------------
def format_pause_token(duration_ms: int) -> str:
    seconds = duration_ms / 1000.0
    if abs(seconds - round(seconds)) < 1e-6:
        label = f"{int(round(seconds))}"
    else:
        label = f"{seconds:.1f}".rstrip("0").rstrip(".")
    return f"[停顿 {label}秒]"


def mark_pauses(
    text: str,
    *,
    auto_pause: bool = True,
    pause_profile: Optional[Dict[str, int]] = None,
    blocks: Optional[Sequence[Tuple[str, str]]] = None,
) -> str:
    """把自动识别的停顿显式写成 [停顿 X秒]，便于用户在编辑框里微调。"""
    profile = dict(DEFAULT_PAUSE_PROFILE)
    if pause_profile:
        for k in ("heading", "paragraph", "list"):
            if pause_profile.get(k) is not None:
                profile[k] = int(pause_profile[k])

    if blocks is None:
        blocks = iter_blocks(text)

    if not auto_pause:
        return clean_text(text)

    lines_out: List[str] = []
    for block_text, role in blocks:
        # 先规范化异构标签，用户看到的始终是统一的 [停顿 X秒]
        body = normalize_pause_tokens(block_text.strip())
        if not body:
            continue
        # 已有手动停顿标记收尾时，不再补默认停顿，避免重复累加
        stripped = body.rstrip()
        tail_has_manual = False
        matches = list(MANUAL_PAUSE_RE.finditer(body))
        if matches and stripped.endswith(matches[-1].group(0)):
            tail_has_manual = True
        if tail_has_manual:
            lines_out.append(body)
            continue
        lines_out.append(f"{body} {format_pause_token(_pause_for_role(role, profile))}")

    return "\n\n".join(lines_out)


def text_stats(
    text: str,
    *,
    rate: float = 1.0,
    auto_pause: bool = True,
    pause_profile: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    """字数、段数、手动停顿数与预计时长。"""
    clean = text or ""
    manual_pauses = [parse_pause_match_ms(m) for m in MANUAL_PAUSE_RE.finditer(clean)]

    without_tokens = MANUAL_PAUSE_RE.sub("", clean)
    effective = re.sub(r"\s", "", without_tokens)
    char_count = len(effective)

    segments = build_segments(
        clean, auto_pause=auto_pause, pause_profile=pause_profile
    )
    blocks = iter_blocks(clean)
    pause_total = sum(s.duration_ms for s in segments if s.type == "pause")
    speech_chars = sum(len(s.text) for s in segments if s.type == "speech")

    try:
        speed = max(0.5, min(2.0, float(rate)))
    except (TypeError, ValueError):
        speed = 1.0

    # edge-tts 中文实测约 4.6 字/秒（1.0x），语速线性缩放
    speech_seconds = (speech_chars / 4.6) / speed if speech_chars else 0.0
    total_seconds = speech_seconds + pause_total / 1000.0

    return {
        "char_count": char_count,
        "speech_chars": speech_chars,
        "paragraph_count": sum(1 for _, role in blocks if role == _ROLE_PARAGRAPH),
        "block_count": len(blocks),
        "heading_count": sum(1 for _, role in blocks if role == _ROLE_HEADING),
        "list_count": sum(1 for _, role in blocks if role == _ROLE_LIST),
        "manual_pause_count": len(manual_pauses),
        "manual_pause_ms": sum(manual_pauses),
        "auto_pause_ms": pause_total,
        "pause_count": sum(1 for s in segments if s.type == "pause"),
        "speech_segment_count": sum(1 for s in segments if s.type == "speech"),
        "estimated_seconds": round(total_seconds, 1),
        "estimated_label": format_duration(total_seconds),
    }


def format_duration(seconds: float) -> str:
    total = int(round(max(0.0, seconds)))
    minutes, sec = divmod(total, 60)
    if minutes >= 60:
        hours, minutes = divmod(minutes, 60)
        return f"约 {hours} 小时 {minutes} 分 {sec} 秒"
    if minutes:
        return f"约 {minutes} 分 {sec} 秒"
    return f"约 {sec} 秒"


def structure_summary(blocks: Sequence[Tuple[str, str]]) -> Dict[str, Any]:
    counts = {_ROLE_HEADING: 0, _ROLE_LIST: 0, _ROLE_PARAGRAPH: 0}
    for _, role in blocks:
        counts[role] = counts.get(role, 0) + 1
    return {
        "heading_count": counts[_ROLE_HEADING],
        "list_count": counts[_ROLE_LIST],
        "paragraph_count": counts[_ROLE_PARAGRAPH],
        "block_count": len(blocks),
        "first_heading": next((t for t, r in blocks if r == _ROLE_HEADING), None),
    }
