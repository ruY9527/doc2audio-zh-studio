"""中文文本智能清洗、指令标签解析、语义切分与停顿编排（V2.0）。

核心设计目标：
1. 该连贯的地方一气呵成——自然段 ≤600 字整段交给 edge-tts，绝不按逗号切分；
2. 该停顿的地方节奏清晰——标题 / 自然段 / 列表按配置插入不同时长静音，
   并支持 ``[停顿 X秒]`` / ``[pause]`` / ``[break]`` 等停顿标记；
3. 超长段只在中文句末标点（。！？）处安全切分，块间仅留极短过渡；
4. 指令标记零泄露——``[声音:云健]`` / ``[语速 0.85x]`` / ``[语气:沉稳]`` /
   ``[强调]…[/强调]`` 全部由统一词法扫描器吃掉，永不进入朗读文本，也不计入字数。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .config import (
    DEFAULT_PAUSE_PROFILE,
    DEFAULT_TAG_PAUSE_MS,
    EMPHASIS_EFFECT,
    MAX_SEGMENT_CHARS,
    PAUSE_PRESETS,
    RATE_ALIASES,
    RATE_MAX,
    RATE_MIN,
    SEGMENT_JOIN_GAP_MS,
    SEGMENT_TARGET_MAX,
    SEGMENT_TARGET_MIN,
    SOFT_EFFECT,
    TONE_PRESETS,
    VOICE_ALIASES,
    VOICE_SWITCH_GAP_MS,
    VOLUME_ALIASES,
    resolve_voice_token,
    voice_display_name,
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

# --- 指令标签（多角色 / 语速 / 音量 / 音高 / 语气 / 包裹）---------------------
# 仅允许半角方括号、全角方头括号与实心方头括号；刻意排除圆括号，
# 因为中文正文里「（强调）」「（轻声）」是常见的普通注释写法。
_DIRECTIVE_RE = r"""
    [\[［【] \s*
    (?:
        # 一键重置（音色 + 语速 + 音量 + 音高 + 语气）
        (?P<d_reset> 恢复默认 | 重置全部 | 全部重置 | reset | clear )
      | # 单项恢复
        (?P<d_resetone>
            默认 \s* (?: 声音 | 音色 )
          | 恢复 \s* 默认? \s* (?: 声音 | 音色 )
          | 恢复 \s* (?: 语速 | 速度 | 节奏 | 音量 | 音高 | 音调 | 语气 | 语调 )
        )
      | # 指定播音员（持续生效）
        (?P<d_voicekw> 声音 | 音色 | 角色 | 播音员 | 主播 | voice | speaker )
        \s* [：:=]? \s*
        (?P<d_voiceval> [^\[\]［］【】]{1,40}? )
      | # 语气预设
        (?P<d_tonekw> 语气 | 语调 | 情绪 | 情感 | tone | emotion )
        \s* [：:=]? \s*
        (?P<d_toneval> [^\[\]［］【】]{1,12}? )
      | # 语速
        (?P<d_ratekw> 语速 | 速度 | 倍速 | rate | speed )
        \s* [：:=]? \s*
        (?P<d_rateval> [^\[\]［］【】]{1,14}? )
      | # 音量
        (?P<d_volkw> 音量 | 响度 | volume | vol )
        \s* [：:=]? \s*
        (?P<d_volval> [^\[\]［］【】]{1,14}? )
      | # 音高
        (?P<d_pitchkw> 音高 | 音调 | 声调 | pitch )
        \s* [：:=]? \s*
        (?P<d_pitchval> [^\[\]［］【】]{1,14}? )
      | # 快捷性别
        (?P<d_gender> 女声 | 男声 | female | male )
      | # 单词别名（语速 / 音量 / 语气）
        (?P<d_alias>
            慢速 | 快速 | 中速 | 很慢 | 很快
          | 小声 | 响亮 | 大声
          | 热情 | 欢快 | 沉稳 | 严肃 | 温柔 | 舒缓
        )
      | # 包裹开始
        (?P<d_wrapopen> 强调 )
      | # 轻声：既可能是持续音量切换，也可能是 [轻声]…[/轻声] 包裹
        (?P<d_soft> 轻声 )
      | # 包裹结束：/强调 /轻声，以及任何 [/语气] 这类冗余闭合都静默吃掉
        (?P<d_wrapclose> / \s* (?: 强调 | 轻声 | 语气 | 语调 | 情绪 | 情感
                              | 声音 | 音色 | 角色 | 语速 | 速度 | 音量 | 音高 | 音调
                              | tone | emotion | voice | rate | speed | volume | pitch | emphasis | soft ) )
    )
    \s* [\]］】]
"""

DIRECTIVE_RE = re.compile(_DIRECTIVE_RE, re.IGNORECASE | re.VERBOSE)

# 一次扫描同时吃掉「停顿标签」与「指令标签」，保证文本切分绝对不重复也不遗漏
COMBINED_TAG_RE = re.compile(
    "(?:" + _BRACKET_PAUSE_RE + ")|(?:" + _SSML_PAUSE_RE + ")|(?:" + _DIRECTIVE_RE + ")",
    re.IGNORECASE | re.VERBOSE,
)

# 对话前缀：晓晓： / 云健: / 女： / 男：
_DIALOGUE_PREFIX_RE = re.compile(r"^\s*([\u4e00-\u9fffA-Za-z]{1,6})\s*[：:]\s*")

# 句末终止标点（判断是否可安全断句 / 是否已结束一句）
SENTENCE_END_CHARS = "。！？!?"
CLOSING_CHARS = "”’\"'）)】》」』…"
TRAILING_GAP_CHARS = SENTENCE_END_CHARS + "：:；;…" + CLOSING_CHARS

# 标题识别
HEADING_PATTERNS = [
    re.compile(r"^第\s*[一二三四五六七八九十百千零两0-9]+\s*[章节篇部讲节回卷]"),
    re.compile(r"^[一二三四五六七八九十]+\s*[、.．]"),
    re.compile(r"^[（(]\s*[一二三四五六七八九十]+\s*[）)]"),
    re.compile(r"^\d+(?:\.\d+){0,3}\s+\S+"),
    re.compile(r"^[A-Za-z]?\s*[（(]?\d+[）)]?\s*[、.．]\s*\S+"),
]

# 一级章节标题（分章拆分用）：章 / 篇 / 部，或「一、」式
CHAPTER_HEADING_PATTERNS = [
    re.compile(r"^第\s*[一二三四五六七八九十百千零两0-9]+\s*[章篇部]"),
    re.compile(r"^[一二三四五六七八九十]+\s*、"),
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


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------
@dataclass
class Segment:
    """合成事件：语音块或静音块。

    V2.0 起每个语音块自带完整的发声参数，可按块切换播音员、语速、音量、音高，
    因此「多角色混读」不需要拆成多个任务，一条时间轴就够。
    """

    type: str                     # "speech" | "pause"
    text: str = ""
    role: str = _ROLE_PARAGRAPH
    duration_ms: int = 0
    # 同一自然段被超长保护切开时，用 group 标识归属，便于块间只留极短过渡
    group: int = 0
    manual: bool = False
    # --- V2.0 ---
    voice_id: Optional[str] = None   # None 表示沿用面板选定的默认音色
    rate: Optional[float] = None     # 语速倍率，叠加在面板倍率之上
    volume: str = "+0%"
    pitch: str = "+0Hz"
    # 分章拆分时的归属信息
    chapter_index: int = 0
    chapter_title: str = ""
    # --- V2.1 音字分离：实际喂给 edge-tts 的读音文本 -------------------------
    # 空字符串表示与 text 相同。字幕、字数统计、界面展示永远只用 text。
    tts_text: str = ""

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "type": self.type,
            "role": self.role,
            "group": self.group,
            "chapter_index": self.chapter_index,
            "chapter_title": self.chapter_title,
        }
        if self.type == "speech":
            data["text"] = self.text
            data["tts_text"] = self.tts_text or self.text
            data["chars"] = len(self.text)
            data["voice_id"] = self.voice_id
            data["rate"] = self.rate if self.rate is not None else 1.0
            data["volume"] = self.volume
            data["pitch"] = self.pitch
        else:
            data["duration_ms"] = self.duration_ms
            data["manual"] = self.manual
        return data


@dataclass
class SpeechContext:
    """当前生效的发声上下文（持续切换型标签累积在这里）。"""

    voice_id: Optional[str] = None
    rate: float = 1.0
    volume: int = 0
    pitch: int = 0
    tone: str = ""

    def clone(self) -> "SpeechContext":
        return SpeechContext(
            voice_id=self.voice_id,
            rate=self.rate,
            volume=self.volume,
            pitch=self.pitch,
            tone=self.tone,
        )

    def reset(self) -> None:
        self.voice_id = None
        self.rate = 1.0
        self.volume = 0
        self.pitch = 0
        self.tone = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "voice_id": self.voice_id,
            "rate": round(self.rate, 3),
            "volume": self.volume,
            "pitch": self.pitch,
            "tone": self.tone,
        }


def extract_context_at_offset(
    full_text: str,
    offset: int,
    default_voice_id: str,
    default_rate: float,
) -> SpeechContext:
    """扫描 ``full_text[:offset]``，还原光标处正在生效的发声上下文。

    局部试听必须继承前文的 ``[声音:xxx]`` / ``[语速]`` / ``[音量]`` /
    ``[音高]`` / ``[语气]``，否则选中第 5 段试听时会丢失第 2 段设定的角色。
    未闭合的 ``[强调]`` / ``[轻声]`` 视为在光标处仍生效，因此不做栈回退。

    返回的 ``rate`` 已经把面板倍率折算进去；与整篇合成时的规则一致：正文里
    显式写过语速标签时用标签值，否则沿用面板倍率。
    """
    prefix = (full_text or "")[: max(0, int(offset or 0))]
    ctx = SpeechContext()
    stack: List[SpeechContext] = []
    soft_wrap_mode = _has_closing_soft(prefix)
    for match in COMBINED_TAG_RE.finditer(prefix):
        groups = match.groupdict()
        if groups.get("tag") or groups.get("tag2"):
            continue  # 停顿标签不改变发声参数
        _apply_directive(match, ctx, stack, soft_wrap_mode=soft_wrap_mode)

    try:
        panel_rate = float(default_rate)
    except (TypeError, ValueError):
        panel_rate = 1.0
    panel_rate = _clamp(panel_rate, RATE_MIN, RATE_MAX)
    effective_rate = ctx.rate if ctx.rate != 1.0 else panel_rate

    return SpeechContext(
        voice_id=ctx.voice_id or (default_voice_id or None),
        rate=round(effective_rate, 3),
        volume=int(_clamp(ctx.volume, -50, 50)),
        pitch=int(_clamp(ctx.pitch, -15, 15)),
        tone=ctx.tone,
    )


@dataclass
class ChapterBlock:
    """分章拆分结果。index=0 表示首个章节标题之前的「前言」。"""

    index: int
    title: str
    text: str

    def to_dict(self) -> Dict[str, Any]:
        return {"index": self.index, "title": self.title, "text": self.text}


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


def strip_control_tags(text: str) -> str:
    """移除全部控制标签（停顿 + 指令），只留真正会被朗读的文字。"""
    if not text:
        return ""
    return COMBINED_TAG_RE.sub("", text)


def effective_char_count(text: str) -> int:
    """有效字数：剔除全部控制标签与空白后的字符数。"""
    return len(re.sub(r"\s", "", strip_control_tags(text or "")))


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
    body_no_pause = strip_control_tags(body).strip()
    # 整行只有控制标签时，它属于节奏/角色控制而不是标题/列表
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
    stripped = strip_control_tags(text).rstrip()
    stripped = stripped.rstrip(" \t")
    if not stripped:
        return True
    return stripped[-1] in TRAILING_GAP_CHARS


def _strict_structure_match(text: str) -> bool:
    """严格结构匹配：命中标题或列表的固定编号模式。"""
    body = strip_control_tags(text).strip()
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
    用户点「智能清洗」后所见即所得。指令标签原样保留（它们是用户意图）。
    """
    if not raw:
        return ""
    text = _strip_invisible(raw)
    if normalize_pauses:
        # 先规范化再分行，避免长短不一的标签影响换行合并判定
        text = normalize_pause_tokens(text)

    out: List[str] = []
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
                prev_blank = False
                continue

        out.append(line)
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


# ---------------------------------------------------------------------------
# 停顿标签解析
# ---------------------------------------------------------------------------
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
# 指令标签词法扫描
# ---------------------------------------------------------------------------
def _parse_number(raw: str) -> Optional[float]:
    """从 ``0.85x`` / ``85%`` / ``+3Hz`` / ``1.2倍`` 里取出数值。"""
    if raw is None:
        return None
    text = str(raw).strip().replace(" ", "")
    if not text:
        return None
    text = text.replace("倍速", "").replace("倍", "")
    for suffix in ("hz", "Hz", "HZ", "x", "X", "％", "%"):
        if text.endswith(suffix):
            text = text[: -len(suffix)]
            break
    try:
        return float(text)
    except ValueError:
        # 「加 3」「减 2」这类宽松写法
        m = re.search(r"[-+]?\d+(?:\.\d+)?", text)
        if m:
            try:
                val = float(m.group(0))
            except ValueError:
                return None
            if "减" in raw or "降" in raw:
                return -abs(val)
            return val
        return None


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _resolve_scale(raw: str) -> Optional[float]:
    """语速值解析：支持 0.85x / 1.2 / 120% / 慢速 / 快速。"""
    text = (raw or "").strip()
    if not text:
        return None
    alias = RATE_ALIASES.get(text)
    if alias is not None:
        return alias
    num = _parse_number(text)
    if num is None:
        return None
    # 「x」「倍」是明确的倍数写法，直接当语速用；只有纯数字/百分比才按 120% 折算
    explicit_scale = bool(re.search(r"[xX倍]\s*$", text))
    if not explicit_scale and num > 3.0:
        num = num / 100.0
    return round(_clamp(num, RATE_MIN, RATE_MAX), 3)


def _resolve_volume(raw: str) -> Optional[int]:
    text = (raw or "").strip()
    if not text:
        return None
    alias = VOLUME_ALIASES.get(text)
    if alias is not None:
        return alias
    num = _parse_number(text)
    if num is None:
        return None
    return int(round(_clamp(num, -50, 50)))


def _resolve_pitch(raw: str) -> Optional[int]:
    text = (raw or "").strip()
    if not text:
        return None
    num = _parse_number(text)
    if num is None:
        return None
    return int(round(_clamp(num, -15, 15)))


def _has_closing_soft(text: str) -> bool:
    return bool(re.search(r"[\[［【]\s*/\s*轻声\s*[\]］】]", text))


# ---------------------------------------------------------------------------
# 分章拆分
# ---------------------------------------------------------------------------
def is_chapter_heading(text: str, role: Optional[str] = None) -> bool:
    """是否为一级章节标题（用于「按一级标题拆分」）。"""
    body = strip_control_tags(text).strip()
    if not body:
        return False
    if role is not None and role != _ROLE_HEADING:
        return False
    if any(p.match(body) for p in CHAPTER_HEADING_PATTERNS):
        return True
    # 无编号但被判为标题、且很短的行，不作为章节切点（避免过度拆分）
    return False


def split_by_chapter(
    text: str,
    *,
    blocks: Optional[Sequence[Tuple[str, str]]] = None,
) -> List[ChapterBlock]:
    """按一级标题拆分正文。

    返回空列表表示「不足以分章」（没有命中任何章节标题，或只命中 1 个
    且前面没有实质内容），调用方应回退为单文件输出。
    """
    if blocks is None:
        blocks = iter_blocks(text or "")

    chapters: List[ChapterBlock] = []
    current_title: Optional[str] = None
    current_index = 0
    buffer: List[str] = []
    preface: List[str] = []

    def _flush() -> None:
        nonlocal buffer, current_title, current_index
        if current_title is None:
            preface.extend(buffer)
        else:
            chapters.append(
                ChapterBlock(
                    index=current_index,
                    title=current_title,
                    text="\n".join(buffer).strip(),
                )
            )
        buffer = []

    for block_text, role in blocks:
        body = block_text.strip()
        if not body:
            continue
        if is_chapter_heading(body, role):
            _flush()
            current_index += 1
            current_title = strip_control_tags(body).strip()
            buffer = [body]
            continue
        buffer.append(body)

    _flush()

    if not chapters:
        return []

    real = [c for c in chapters if c.text.strip()]
    if len(real) < 2:
        return []

    result: List[ChapterBlock] = []
    preface_text = "\n".join(preface).strip()
    if preface_text:
        result.append(ChapterBlock(index=0, title="前言", text=preface_text))
    result.extend(real)
    return result


def chapter_filename_stem(chapter: ChapterBlock, *, total: int) -> str:
    """生成 ``01_第一章_项目背景`` 这样的文件名主干。"""
    width = max(2, len(str(max(total, 1))))
    seq = "00" if chapter.index == 0 else str(chapter.index).zfill(width)
    title = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", chapter.title).strip("_") or "未命名"
    title = re.sub(r"\s+", "_", title)
    if len(title) > 40:
        title = title[:40]
    return f"{seq}_{title}"


# ---------------------------------------------------------------------------
# 停顿编排 + 指令解析（统一流水线）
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


def _iter_tokens(text: str) -> Iterable[Tuple[str, Any]]:
    """把一段文本切成 ('text', str) / ('pause', ms) / ('directive', match) 序列。"""
    pos = 0
    for match in COMBINED_TAG_RE.finditer(text):
        if match.start() > pos:
            chunk = text[pos:match.start()]
            if chunk:
                yield ("text", chunk)
        groups = match.groupdict()
        if groups.get("tag") or groups.get("tag2"):
            yield ("pause", parse_pause_match_ms(match))
        else:
            yield ("directive", match)
        pos = match.end()
    tail = text[pos:]
    if tail:
        yield ("text", tail)


def _apply_directive(
    match: "re.Match[str]",
    ctx: SpeechContext,
    stack: List[SpeechContext],
    *,
    soft_wrap_mode: bool,
) -> None:
    """把一条指令标签应用到发声上下文。"""
    g = match.groupdict()

    def _val(key: str) -> str:
        return (g.get(key) or "").strip()

    if g.get("d_reset"):
        ctx.reset()
        return

    if g.get("d_resetone"):
        raw = _val("d_resetone")
        if "声音" in raw or "音色" in raw:
            ctx.voice_id = None
        elif any(k in raw for k in ("语速", "速度", "节奏")):
            ctx.rate = 1.0
        elif "音量" in raw:
            ctx.volume = 0
        elif any(k in raw for k in ("音高", "音调")):
            ctx.pitch = 0
        elif any(k in raw for k in ("语气", "语调")):
            ctx.rate, ctx.volume, ctx.pitch, ctx.tone = 1.0, 0, 0, ""
        return

    if g.get("d_voicekw"):
        resolved = resolve_voice_token(_val("d_voiceval"))
        if resolved is None:
            return  # 无法识别的名字：忽略，绝不把标签读出来
        ctx.voice_id = resolved or None
        return

    if g.get("d_tonekw"):
        name = _val("d_toneval")
        preset = TONE_PRESETS.get(name) or TONE_PRESETS.get(name.lower())
        if preset is None:
            return
        ctx.rate = float(preset["rate"])
        ctx.volume = int(preset["volume"])
        ctx.pitch = int(preset["pitch"])
        ctx.tone = name
        return

    if g.get("d_ratekw"):
        scale = _resolve_scale(_val("d_rateval"))
        if scale is not None:
            ctx.rate = scale
        return

    if g.get("d_volkw"):
        vol = _resolve_volume(_val("d_volval"))
        if vol is not None:
            ctx.volume = vol
        return

    if g.get("d_pitchkw"):
        hz = _resolve_pitch(_val("d_pitchval"))
        if hz is not None:
            ctx.pitch = hz
        return

    if g.get("d_gender"):
        raw = _val("d_gender").lower()
        resolved = resolve_voice_token(raw)
        if resolved is not None:
            ctx.voice_id = resolved or None
        return

    if g.get("d_alias"):
        name = _val("d_alias")
        if name in RATE_ALIASES:
            ctx.rate = RATE_ALIASES[name]
        elif name in VOLUME_ALIASES:
            ctx.volume = VOLUME_ALIASES[name]
        else:
            preset = TONE_PRESETS.get(name)
            if preset:
                ctx.rate = float(preset["rate"])
                ctx.volume = int(preset["volume"])
                ctx.pitch = int(preset["pitch"])
                ctx.tone = name
        return

    if g.get("d_wrapopen"):
        stack.append(ctx.clone())
        ctx.rate = round(_clamp(ctx.rate * EMPHASIS_EFFECT["rate"], RATE_MIN, RATE_MAX), 3)
        ctx.volume = int(_clamp(ctx.volume + EMPHASIS_EFFECT["volume"], -50, 50))
        ctx.pitch = int(_clamp(ctx.pitch + EMPHASIS_EFFECT["pitch"], -15, 15))
        return

    if g.get("d_soft"):
        if soft_wrap_mode:
            stack.append(ctx.clone())
            ctx.rate = round(_clamp(ctx.rate * SOFT_EFFECT["rate"], RATE_MIN, RATE_MAX), 3)
            ctx.volume = int(_clamp(ctx.volume + SOFT_EFFECT["volume"], -50, 50))
            ctx.pitch = int(_clamp(ctx.pitch + SOFT_EFFECT["pitch"], -15, 15))
        else:
            ctx.volume = int(SOFT_EFFECT["volume"])
        return

    if g.get("d_wrapclose"):
        if stack:
            restored = stack.pop()
            ctx.voice_id = restored.voice_id
            ctx.rate = restored.rate
            ctx.volume = restored.volume
            ctx.pitch = restored.pitch
            ctx.tone = restored.tone
        return


def _apply_dialogue_prefix(
    body: str, ctx: SpeechContext
) -> Tuple[str, bool]:
    """识别行首 ``晓晓：`` / ``女：`` 式的角色前缀，返回 (剥离后的文本, 是否命中)。"""
    hit = _DIALOGUE_PREFIX_RE.match(body)
    if not hit:
        return body, False
    name = hit.group(1)
    resolved = resolve_voice_token(name)
    if resolved is None:
        return body, False
    ctx.voice_id = resolved or None
    return body[hit.end():], True


def build_segments(
    text: str,
    *,
    auto_pause: bool = True,
    pause_profile: Optional[Dict[str, int]] = None,
    blocks: Optional[Sequence[Tuple[str, str]]] = None,
    parse_dialogue_prefix: bool = False,
    chapter_index: int = 0,
    chapter_title: str = "",
    initial_context: Optional[SpeechContext] = None,
) -> List[Segment]:
    """把文本编排为有序事件列表（V2.0：含多角色与局部语速/语气）。

    ``initial_context`` 是 V2.1 局部试听用的起始发声状态（由
    :func:`extract_context_at_offset` 从前文推导）；不传时行为与 V2.0 相同。
    """
    profile = dict(DEFAULT_PAUSE_PROFILE)
    if pause_profile:
        for k in ("heading", "paragraph", "list"):
            if pause_profile.get(k) is not None:
                profile[k] = int(pause_profile[k])

    if blocks is None:
        blocks = iter_blocks(text)

    segments: List[Segment] = []
    ctx = initial_context.clone() if initial_context is not None else SpeechContext()
    stack: List[SpeechContext] = []
    group_id = 0
    last_was_pause = True  # 开头不补停顿

    soft_wrap_mode = _has_closing_soft(text or "")

    def _speech_from_ctx(chunk: str, role: str, group: int) -> Segment:
        return Segment(
            type="speech",
            text=chunk,
            role=role,
            group=group,
            voice_id=ctx.voice_id,
            rate=round(ctx.rate, 3),
            volume=f"{int(ctx.volume):+d}%",
            pitch=f"{int(ctx.pitch):+d}Hz",
            chapter_index=chapter_index,
            chapter_title=chapter_title,
        )

    def push_speech(chunk: str, role: str) -> None:
        nonlocal last_was_pause, group_id
        chunk = chunk.strip()
        if not chunk:
            return
        # 角色切换处自动补一段柔和的换人停顿（中间没有显式停顿时才补）
        if (
            segments
            and segments[-1].type == "speech"
            and segments[-1].voice_id != ctx.voice_id
        ):
            segments.append(
                Segment(
                    type="pause",
                    duration_ms=VOICE_SWITCH_GAP_MS,
                    role=role,
                    chapter_index=chapter_index,
                    chapter_title=chapter_title,
                )
            )
        pieces = split_long_text(chunk)
        for i, piece in enumerate(pieces):
            group_id += 1
            segments.append(_speech_from_ctx(piece, role, group_id))
            if i < len(pieces) - 1:
                segments.append(
                    Segment(
                        type="pause",
                        duration_ms=SEGMENT_JOIN_GAP_MS,
                        role=role,
                        chapter_index=chapter_index,
                        chapter_title=chapter_title,
                    )
                )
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
        segments.append(
            Segment(
                type="pause",
                duration_ms=int(ms),
                manual=manual,
                chapter_index=chapter_index,
                chapter_title=chapter_title,
            )
        )
        last_was_pause = True

    for block_text, role in blocks:
        body = block_text.strip()
        if not body:
            continue

        if parse_dialogue_prefix:
            body, _ = _apply_dialogue_prefix(body, ctx)

        buffer: List[str] = []
        had_manual_tail = False

        def flush(block_role: str = role) -> None:
            joined = "".join(buffer).strip()
            buffer.clear()
            if joined:
                push_speech(joined, block_role)

        for kind, payload in _iter_tokens(body):
            if kind == "text":
                buffer.append(payload)
            elif kind == "pause":
                flush()
                push_pause(int(payload), manual=True, force=True)
                had_manual_tail = True
            else:  # directive
                flush()
                _apply_directive(
                    payload, ctx, stack, soft_wrap_mode=soft_wrap_mode
                )
                had_manual_tail = False

        flush()

        # 起止上下文在块结束时不能残留包裹状态，避免影响下一段
        while stack:
            restored = stack.pop()
            ctx.voice_id = restored.voice_id
            ctx.rate = restored.rate
            ctx.volume = restored.volume
            ctx.pitch = restored.pitch
            ctx.tone = restored.tone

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
                chapter_index=seg.chapter_index,
                chapter_title=seg.chapter_title,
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

    normalized = normalize_pause_tokens(text or "")
    if blocks is None:
        blocks = iter_blocks(normalized)

    if not auto_pause:
        return clean_text(normalized)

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
    parse_dialogue_prefix: bool = False,
) -> Dict[str, Any]:
    """字数、段数、手动停顿数与预计时长（全部忽略控制标签）。"""
    clean = text or ""
    manual_pauses = [parse_pause_match_ms(m) for m in MANUAL_PAUSE_RE.finditer(clean)]

    char_count = effective_char_count(clean)

    segments = build_segments(
        clean,
        auto_pause=auto_pause,
        pause_profile=pause_profile,
        parse_dialogue_prefix=parse_dialogue_prefix,
    )
    blocks = iter_blocks(clean)
    pause_total = sum(s.duration_ms for s in segments if s.type == "pause")
    speech_chars = sum(len(s.text) for s in segments if s.type == "speech")

    voice_ids: List[str] = []
    for seg in segments:
        if seg.type == "speech" and seg.voice_id and seg.voice_id not in voice_ids:
            voice_ids.append(seg.voice_id)
    has_default_voice = any(
        seg.type == "speech" and not seg.voice_id for seg in segments
    )
    voice_count = len(voice_ids) + (1 if has_default_voice else 0)
    voice_names = [voice_display_name(vid) for vid in voice_ids]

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
        "voice_count": voice_count,
        "voice_ids": voice_ids,
        "voice_names": voice_names,
        "has_default_voice": has_default_voice,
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
