"""字幕生成：智能断行 + SRT / LRC / VTT 导出。

时间轴完全来自 ``audio_merger.build_track`` 累加出的全局游标，
因此字幕与最终 MP3 毫秒级对齐，与中间插入了多少停顿无关。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .config import (
    SUBTITLE_DIR,
    SUBTITLE_HARD_MAX,
    SUBTITLE_MAX_CHARS,
    SUBTITLE_MIN_CHARS,
    SUBTITLE_MIN_DURATION_MS,
)

# 断行优先级：句末 > 分号/冒号 > 逗号/顿号
PUNCT_BREAK = "，。！？；：、,.!?;:…"
_SENTENCE_SPLIT_RE = re.compile(r"[^。！？!?…]+[。！？!?…]+|[^。！？!?…]+")
_TAIL_PUNCT_ONLY_RE = re.compile(r"^[\s，。！？；：、,.!?;:…]+$")


@dataclass
class SubtitleLine:
    """一条字幕：全局起止毫秒 + 文本。"""

    start_ms: int
    end_ms: int
    text: str

    @property
    def duration_ms(self) -> int:
        return max(0, self.end_ms - self.start_ms)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "start_ms": self.start_ms,
            "end_ms": self.end_ms,
            "text": self.text,
            "start": format_clock(self.start_ms),
            "end": format_clock(self.end_ms),
        }


# ---------------------------------------------------------------------------
# 智能断行
# ---------------------------------------------------------------------------
def _last_punct_between(text: str, lo: int, hi: int) -> int:
    """返回 (lo, hi] 区间内最后一个标点之后的位置，找不到返回 -1。"""
    limit = min(hi, len(text))
    for i in range(limit - 1, max(lo, 1) - 1, -1):
        if text[i] in PUNCT_BREAK:
            return i + 1
    return -1


def _split_sentence(
    sentence: str,
    *,
    min_chars: int,
    max_chars: int,
    hard_max: int,
) -> List[str]:
    """把一句超长文本切成若干 ≤ hard_max 的字幕行。"""
    out: List[str] = []
    rest = sentence.strip()
    while len(rest) > max_chars:
        cut = _last_punct_between(rest, min_chars, max_chars)
        if cut <= 0:
            cut = _last_punct_between(rest, min_chars, hard_max)
        if cut <= 0:
            cut = min(max_chars, len(rest))
        # 避免切出来的最后一行短到只剩标点
        if len(rest) - cut < min_chars and len(rest) > hard_max:
            cut = len(rest) - min_chars
        piece = rest[:cut].strip()
        if piece:
            out.append(piece)
        rest = rest[cut:].strip()
    if rest:
        out.append(rest)
    return out


def split_subtitle_text(
    text: str,
    *,
    min_chars: int = SUBTITLE_MIN_CHARS,
    max_chars: int = SUBTITLE_MAX_CHARS,
    hard_max: int = SUBTITLE_HARD_MAX,
) -> List[str]:
    """把一段语音文本切成适合单行显示的字幕行。

    规则（见 V2.0 设计 3.2）：每条优先 16~22 字、硬上限 26 字；
    优先在中文标点处断行，不把完整词拆成两半；合并过短的碎片。
    """
    body = (text or "").strip()
    if not body:
        return []

    pieces: List[str] = []
    for sentence in _SENTENCE_SPLIT_RE.findall(body):
        sentence = sentence.strip()
        if not sentence:
            continue
        pieces.extend(
            _split_sentence(
                sentence, min_chars=min_chars, max_chars=max_chars, hard_max=hard_max
            )
        )

    # 合并过短的行，减少字幕跳变
    lines: List[str] = []
    for piece in pieces:
        piece = piece.strip()
        if not piece:
            continue
        if lines and len(lines[-1]) < min_chars and len(lines[-1]) + len(piece) <= max_chars:
            lines[-1] = lines[-1] + piece
        else:
            lines.append(piece)

    # 清理纯标点行（并入上一行）
    cleaned: List[str] = []
    for line in lines:
        if _TAIL_PUNCT_ONLY_RE.match(line) and cleaned:
            cleaned[-1] = cleaned[-1] + line
        elif _TAIL_PUNCT_ONLY_RE.match(line):
            continue
        else:
            cleaned.append(line.rstrip())
    return [c for c in cleaned if c]


# ---------------------------------------------------------------------------
# 时间轴
# ---------------------------------------------------------------------------
def normalize_lines(
    lines: Sequence[SubtitleLine],
    *,
    min_duration_ms: int = SUBTITLE_MIN_DURATION_MS,
) -> List[SubtitleLine]:
    """排序、夹取负数、保证单调递增且相邻不重叠。"""
    ordered = sorted(lines, key=lambda l: (l.start_ms, l.end_ms))
    out: List[SubtitleLine] = []
    for line in ordered:
        start = max(0, int(line.start_ms))
        end = max(start + 1, int(line.end_ms))
        if out:
            prev = out[-1]
            # 绝不重叠：后一条起点不早于前一条终点
            start = max(start, prev.end_ms)
            if len(out) == 1 and prev.end_ms - prev.start_ms < min_duration_ms:
                out[0] = SubtitleLine(prev.start_ms, min(start, prev.start_ms + min_duration_ms), prev.text)
                start = max(start, out[-1].end_ms)
        end = max(end, start + 1)
        out.append(SubtitleLine(start, end, line.text))
    return out


def build_lines(
    events: Sequence[Dict[str, Any]],
    *,
    min_duration_ms: int = SUBTITLE_MIN_DURATION_MS,
) -> List[SubtitleLine]:
    """把「一段语音的时间戳事件」切成多条字幕并分配时间。

    ``events`` 每项形如 ``{"start_ms": 0, "end_ms": 3200, "text": "..."}``。
    文本按字符数比例切分时间，保证最后一条正好收在事件终点。
    """
    collected: List[SubtitleLine] = []
    for event in events:
        text = str(event.get("text") or "").strip()
        if not text:
            continue
        start = int(event.get("start_ms") or 0)
        end = int(event.get("end_ms") or 0)
        if end <= start:
            end = start + max(min_duration_ms, len(text) * 180)
        parts = split_subtitle_text(text)
        if not parts:
            continue
        total_chars = sum(len(p) for p in parts) or len(parts)
        cursor = start
        for i, part in enumerate(parts):
            if i == len(parts) - 1:
                piece_end = end
            else:
                share = (end - start) * len(part) / total_chars
                piece_end = cursor + max(1, int(round(share)))
            if piece_end <= cursor:
                piece_end = cursor + 1
            collected.append(SubtitleLine(cursor, piece_end, part))
            cursor = piece_end
    return normalize_lines(collected, min_duration_ms=min_duration_ms)


def fallback_events(
    text: str, start_ms: int, end_ms: int
) -> List[Dict[str, Any]]:
    """边界事件缺失时的降级兜底：整段按字符比例分配。"""
    body = (text or "").strip()
    if not body:
        return []
    if end_ms <= start_ms:
        end_ms = start_ms + max(400, len(body) * 200)

    # 按句子切分，再按字符数比例分配时间，避免整段只产出一条超长字幕
    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.findall(body)]
    sentences = [s for s in sentences if s]
    if not sentences:
        sentences = [body]

    total_chars = sum(len(s) for s in sentences) or len(sentences)
    span = end_ms - start_ms
    cursor = start_ms
    events: List[Dict[str, Any]] = []
    for i, sentence in enumerate(sentences):
        if i == len(sentences) - 1:
            piece_end = end_ms
        else:
            share = span * len(sentence) / total_chars
            piece_end = cursor + max(1, int(round(share)))
        if piece_end <= cursor:
            piece_end = cursor + 1
        events.append({"start_ms": cursor, "end_ms": piece_end, "text": sentence})
        cursor = piece_end
    return events


def spread_lines(lines: Sequence[SubtitleLine], total_ms: int) -> List[SubtitleLine]:
    """把字幕整体拉伸/压缩到最后一条与 MP3 总时长对齐。"""
    if not lines or total_ms <= 0:
        return list(lines)
    last_end = lines[-1].end_ms
    if last_end <= 0:
        return list(lines)
    # 只延长尾巴，绝不制造重叠
    if last_end < total_ms:
        out = list(lines)
        out[-1] = SubtitleLine(out[-1].start_ms, total_ms, out[-1].text)
        return out
    if last_end > total_ms:
        clipped: List[SubtitleLine] = []
        for line in lines:
            if line.start_ms >= total_ms:
                break
            clipped.append(
                SubtitleLine(line.start_ms, min(line.end_ms, total_ms), line.text)
            )
        return normalize_lines(clipped)
    return list(lines)


# ---------------------------------------------------------------------------
# 格式化
# ---------------------------------------------------------------------------
def _split_ms(ms: int) -> Tuple[int, int, int, int]:
    ms = max(0, int(ms))
    hours, rem = divmod(ms, 3600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1000)
    return hours, minutes, seconds, millis


def format_clock(ms: int) -> str:
    """00:01:02.345 形式。"""
    h, m, s, milli = _split_ms(ms)
    return f"{h:02d}:{m:02d}:{s:02d}.{milli:03d}"


def _fmt_srt(ms: int) -> str:
    h, m, s, milli = _split_ms(ms)
    return f"{h:02d}:{m:02d}:{s:02d},{milli:03d}"


def _fmt_vtt(ms: int) -> str:
    h, m, s, milli = _split_ms(ms)
    return f"{h:02d}:{m:02d}:{s:02d}.{milli:03d}"


def _fmt_lrc(ms: int) -> str:
    _h, m, s, milli = _split_ms(ms)
    total_minutes = m + _h * 60
    return f"[{total_minutes:02d}:{s:02d}.{milli // 10:02d}]"


def to_srt(lines: Sequence[SubtitleLine]) -> str:
    blocks: List[str] = []
    for i, line in enumerate(lines, start=1):
        blocks.append(
            f"{i}\n{_fmt_srt(line.start_ms)} --> {_fmt_srt(line.end_ms)}\n{line.text}\n"
        )
    return "\n".join(blocks)


def to_vtt(lines: Sequence[SubtitleLine]) -> str:
    blocks = ["WEBVTT", ""]
    for line in lines:
        blocks.append(f"{_fmt_vtt(line.start_ms)} --> {_fmt_vtt(line.end_ms)}")
        blocks.append(line.text)
        blocks.append("")
    return "\n".join(blocks)


def to_lrc(lines: Sequence[SubtitleLine], *, title: str = "") -> str:
    out: List[str] = []
    if title:
        out.append(f"[ti:{title}]")
    out.append("[by:中文语音工坊 · Doc2Audio]")
    for line in lines:
        out.append(f"{_fmt_lrc(line.start_ms)}{line.text}")
    return "\n".join(out) + "\n"


FORMATTERS = {"srt": to_srt, "lrc": to_lrc, "vtt": to_vtt}


def write_subtitles(
    lines: Sequence[SubtitleLine],
    *,
    stem: str,
    out_dir: Path | str = SUBTITLE_DIR,
    title: str = "",
) -> Dict[str, str]:
    """把字幕写成三种格式，返回 ``{"srt": "xxx.srt", ...}``。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_stem = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", stem).strip() or "subtitle"
    written: Dict[str, str] = {}
    for fmt, formatter in FORMATTERS.items():
        path = out_dir / f"{safe_stem}.{fmt}"
        content = formatter(lines, title=title) if fmt == "lrc" else formatter(lines)
        path.write_text(content, encoding="utf-8")
        written[fmt] = path.name
    return written


def subtitle_path(filename: str, fmt: str) -> Optional[Path]:
    """安全解析 data/subtitles 下的文件路径。"""
    if fmt not in FORMATTERS:
        return None
    name = Path(filename).name
    if not name.lower().endswith(f".{fmt}"):
        name = f"{name}.{fmt}"
    path = (SUBTITLE_DIR / name).resolve()
    try:
        path.relative_to(SUBTITLE_DIR.resolve())
    except ValueError:
        return None
    return path


# ---------------------------------------------------------------------------
# 解析（V2.4 字幕在线微调）
# ---------------------------------------------------------------------------
_TIMECODE_LINE_RE = re.compile(
    r"^\s*(?:(\d{1,2}):)?(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*"
    r"(?:(\d{1,2}):)?(\d{2}):(\d{2})[,.](\d{1,3})(?:\s.*)?$"
)


def _timecode_to_ms(hours: Optional[str], minutes: str, seconds: str, millis: str) -> int:
    h = int(hours) if hours else 0
    m = int(minutes)
    s = int(seconds)
    ms = int(millis.ljust(3, "0")[:3])
    return ((h * 60 + m) * 60 + s) * 1000 + ms


def parse_subtitle_text(content: str) -> List[SubtitleLine]:
    """解析 SRT / VTT 文本为 ``SubtitleLine`` 列表。

    兼容 ``HH:MM:SS,mmm``、``HH:MM:SS.mmm`` 与省略小时的 ``MM:SS.mmm``，
    忽略 ``WEBVTT`` 文件头、序号行与 cue 样式后缀。
    """
    text = (content or "").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n{2,}", text.strip())
    parsed: List[SubtitleLine] = []
    for block in blocks:
        raw_lines = [ln for ln in block.split("\n")]
        if not raw_lines:
            continue
        tc_idx = -1
        match = None
        for idx, ln in enumerate(raw_lines):
            m = _TIMECODE_LINE_RE.match(ln)
            if m:
                tc_idx = idx
                match = m
                break
        if match is None or tc_idx < 0:
            continue
        start_ms = _timecode_to_ms(match.group(1), match.group(2), match.group(3), match.group(4))
        end_ms = _timecode_to_ms(match.group(5), match.group(6), match.group(7), match.group(8))
        cue_text = "\n".join(raw_lines[tc_idx + 1 :]).strip()
        if not cue_text:
            continue
        if end_ms <= start_ms:
            end_ms = start_ms + SUBTITLE_MIN_DURATION_MS
        parsed.append(SubtitleLine(start_ms=start_ms, end_ms=end_ms, text=cue_text))
    return parsed


def atomic_write_text(path: Path, content: str, *, encoding: str = "utf-8") -> None:
    """原子写入文本文件（临时文件 + os.replace），避免并发读到半截文件。"""
    import os

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(content, encoding=encoding)
    os.replace(tmp, path)

