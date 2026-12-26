"""音频拼接：静音生成、首尾静音修剪、微淡入淡出、MP3 导出、全局时间轴累加。

通过 ``imageio-ffmpeg`` 自动绑定内置 ffmpeg 二进制，用户无需配置 PATH。

V2.0：``build_track`` 在拼接的同时维护全局游标 ``cursor_ms``，把每个语音块内
的边界事件（来自 edge-tts 的 WordBoundary / SentenceBoundary）搬到最终 MP3 的
时间轴上，供字幕模块毫秒级对齐使用。默认行为（不开启 ``collect_timing``）与
V1.0 完全一致，仍返回 ``(audio, stats)``。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import uuid
import wave
import warnings
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import config
from .text_processor import Segment

_FFMPEG_READY = False
_FFMPEG_PATH: Optional[str] = None
_FFMPEG_SOURCE = "imageio-ffmpeg"

#: 句子级事件合并时使用的句末标点
_SENTENCE_END = "。！？!?…；;"

#: Windows 无黑框运行时的子进程标志。``--windowed`` 打包后每一处
#: subprocess 调用若不带上它，都会闪一下黑色 cmd 窗口。
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def no_window_kwargs() -> Dict[str, Any]:
    """返回抑制黑框的 subprocess 关键字参数（非 Windows 平台为空）。"""
    if os.name == "nt":
        return {"creationflags": CREATE_NO_WINDOW}
    return {}


def run_hidden(cmd: Sequence[str], **kwargs: Any) -> "subprocess.CompletedProcess":
    """执行外部命令且不弹黑框；``kwargs`` 里显式给出的同名参数优先。"""
    merged = no_window_kwargs()
    merged.update(kwargs)
    return subprocess.run(list(cmd), **merged)


def ensure_ffmpeg() -> str:
    """定位 ffmpeg 可执行文件并绑定给 pydub，返回其路径。

    优先使用随应用分发的 ``RESOURCE_DIR/bin/ffmpeg.exe``（打包脚本会把
    imageio-ffmpeg 的二进制精确拷进去），缺失时回退到 imageio-ffmpeg 自带副本。
    """
    global _FFMPEG_READY, _FFMPEG_PATH, _FFMPEG_SOURCE
    with warnings.catch_warnings():
        # pydub 在 import 时会警告找不到系统 ffmpeg，这里显式绑定无需理会
        warnings.simplefilter("ignore", RuntimeWarning)
        from pydub import AudioSegment

    bundled = config.BUNDLED_FFMPEG
    if bundled.exists():
        exe = str(bundled)
        source = "bundled"
    else:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        source = "imageio-ffmpeg"

    AudioSegment.converter = exe
    AudioSegment.ffmpeg = exe
    # imageio-ffmpeg 只提供 ffmpeg，没有 ffprobe；所有读取都显式传 format，
    # 因此把 ffprobe 也指向 ffmpeg 以避免 pydub 走 mediainfo 探测分支。
    AudioSegment.ffprobe = exe
    _FFMPEG_READY = True
    _FFMPEG_PATH = exe
    _FFMPEG_SOURCE = source
    return exe


def ffmpeg_source() -> str:
    """返回当前 ffmpeg 来源标识：``bundled`` / ``imageio-ffmpeg``。"""
    ensure_ffmpeg()
    return _FFMPEG_SOURCE


def _audio_segment_cls():
    ensure_ffmpeg()
    from pydub import AudioSegment

    return AudioSegment


def _decode_pcm(path: Path, frame_rate: int = 24000) -> bytes:
    """用 imageio-ffmpeg 自带的 ffmpeg 解码为 16bit 单声道 PCM。

    绕开 pydub 的 mediainfo/ffprobe 探测分支——imageio-ffmpeg 只随包提供
    ffmpeg 本体，没有 ffprobe，走 pydub 默认读路径会在 Windows 上
    抛 ``WinError 2 系统找不到指定的文件``。
    """
    exe = ensure_ffmpeg()
    cmd = [
        exe,
        "-nostdin",
        "-hide_banner",
        "-loglevel", "error",
        "-i", str(path),
        "-f", "s16le",
        "-acodec", "pcm_s16le",
        "-ac", "1",
        "-ar", str(frame_rate),
        "pipe:1",
    ]
    proc = run_hidden(cmd, capture_output=True, check=False)
    if proc.returncode != 0 or not proc.stdout:
        detail = proc.stderr.decode("utf-8", errors="replace").strip()
        raise AudioDecodeError(f"音频解码失败：{detail or '未知错误'}")
    return proc.stdout


class AudioDecodeError(Exception):
    """音频解码失败。"""


def load_audio(path: Path, fmt: str = "mp3"):
    """读取音频文件，返回统一的 AudioSegment（24000Hz / 单声道 / 16bit）。"""
    AudioSegment = _audio_segment_cls()
    pcm = _decode_pcm(Path(path))
    return AudioSegment(
        data=pcm,
        sample_width=2,
        frame_rate=24000,
        channels=1,
    )


def _normalize(seg):
    """统一采样参数，保证拼接无格式冲突。"""
    return seg.set_frame_rate(24000).set_channels(1).set_sample_width(2)


def trim_segment(
    seg,
    *,
    keep_head_ms: int = config.TRIM_KEEP_HEAD_MS,
    keep_tail_ms: int = config.TRIM_KEEP_TAIL_MS,
    threshold_db: float = config.TRIM_THRESHOLD_DB,
) -> Tuple[Any, int, int]:
    """裁掉首尾过长静音，返回 ``(裁剪后音频, 头部裁掉的毫秒数, 裁剪后时长)``。

    头部裁掉的毫秒数是字幕对齐的关键：块内边界事件的相对偏移必须减去它，
    才能映射回裁剪后的音频时间轴。
    """
    from pydub.silence import detect_leading_silence

    if len(seg) == 0:
        return seg, 0, 0

    head_silence = detect_leading_silence(seg, silence_threshold=threshold_db, chunk_size=10)
    head_cut = max(0, int(head_silence) - keep_head_ms)
    if head_cut > 0:
        seg = seg[head_cut:]

    if len(seg) == 0:
        return seg, head_cut, 0

    reversed_seg = seg.reverse()
    tail_silence = detect_leading_silence(reversed_seg, silence_threshold=threshold_db, chunk_size=10)
    tail_cut = max(0, int(tail_silence) - keep_tail_ms)
    if tail_cut > 0:
        seg = seg[: len(seg) - tail_cut]

    return seg, head_cut, int(len(seg))


def trim_silence(
    seg,
    *,
    keep_head_ms: int = config.TRIM_KEEP_HEAD_MS,
    keep_tail_ms: int = config.TRIM_KEEP_TAIL_MS,
    threshold_db: float = config.TRIM_THRESHOLD_DB,
):
    """裁掉 TTS 输出首尾过长静音，保留自然余韵，让插入停顿时长精准。"""
    trimmed, _, _ = trim_segment(
        seg,
        keep_head_ms=keep_head_ms,
        keep_tail_ms=keep_tail_ms,
        threshold_db=threshold_db,
    )
    return trimmed


def make_silence(duration_ms: int):
    AudioSegment = _audio_segment_cls()
    duration_ms = max(0, int(duration_ms))
    if duration_ms <= 0:
        return AudioSegment.silent(duration=0, frame_rate=24000)
    return AudioSegment.silent(duration=duration_ms, frame_rate=24000).set_channels(1).set_sample_width(2)


# ---------------------------------------------------------------------------
# 时间轴：把块内边界事件搬进最终 MP3 的时间轴
# ---------------------------------------------------------------------------
def _collect_events(source: Any) -> List[Tuple[int, int, str]]:
    """从 ``SynthesisResult`` / Path 中取出边界事件 ``(offset, duration, text)``。"""
    events = getattr(source, "events", None)
    if not events:
        return []
    out: List[Tuple[int, int, str]] = []
    for ev in events:
        if isinstance(ev, dict):
            offset = int(ev.get("offset_ms") or 0)
            duration = int(ev.get("duration_ms") or 0)
            text = str(ev.get("text") or "")
        else:
            offset = int(getattr(ev, "offset_ms", 0) or 0)
            duration = int(getattr(ev, "duration_ms", 0) or 0)
            text = str(getattr(ev, "text", "") or "")
        if offset < 0:
            offset = 0
        if duration <= 0:
            duration = 1
        if text:
            out.append((offset, duration, text))
    return out


def merge_word_events(events: Sequence[Tuple[int, int, str]]) -> List[Tuple[int, int, str]]:
    """把逐词事件合并成句子级事件。

    edge-tts 的 WordBoundary 给出的是单个词，直接拿去断字幕会把词拆开；
    这里按句末标点（以及 40 字长度上限）合并，得到自然的句子级时间片。
    """
    merged: List[Tuple[int, int, str]] = []
    buf_text: List[str] = []
    buf_start: Optional[int] = None
    buf_end = 0

    def flush() -> None:
        nonlocal buf_text, buf_start, buf_end
        if buf_start is not None and buf_text:
            text = "".join(buf_text).strip()
            if text:
                merged.append((buf_start, max(1, buf_end - buf_start), text))
        buf_text = []
        buf_start = None
        buf_end = 0

    for offset, duration, text in events:
        if buf_start is None:
            buf_start = offset
        buf_text.append(text)
        buf_end = max(buf_end, offset + duration)
        joined = "".join(buf_text)
        if joined and joined[-1] in _SENTENCE_END and len(joined) >= 4:
            flush()
        elif len(joined) >= 40:
            flush()
    flush()
    return merged


def _sentence_events(source: Any) -> List[Tuple[int, int, str]]:
    raw = _collect_events(source)
    if not raw:
        return []
    return merge_word_events(raw)


def _remap_segment_events(
    seg_text: str, segment_events: Sequence[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """音字分离时把真实边界事件重新映射回原文子句，避免整段塌缩成一条。"""
    import re as _re

    if not segment_events:
        return []
    ordered = sorted(segment_events, key=lambda e: (e["start_ms"], e["end_ms"]))
    start = min(e["start_ms"] for e in ordered)
    end = max(e["end_ms"] for e in ordered)
    end = max(start + 1, end)

    body = (seg_text or "").strip()
    if not body:
        return []
    if len(ordered) == 1:
        return [{"start_ms": start, "end_ms": end, "text": body}]

    # 优先按原文句末标点切分子句，并按真实事件数/字符权重分配时间边界
    clauses = [
        c.strip()
        for c in _re.findall(r"[^。！？!?…；;]+[。！？!?…；;]*|[^。！？!?…；;]+", body)
        if c.strip()
    ]
    if len(clauses) <= 1:
        return [{"start_ms": start, "end_ms": end, "text": body}]

    if len(clauses) == len(ordered):
        return [
            {
                "start_ms": ev["start_ms"],
                "end_ms": max(ev["start_ms"] + 1, ev["end_ms"]),
                "text": clause,
            }
            for clause, ev in zip(clauses, ordered)
        ]

    # 数量不完全相等时，按字符比例映射到真实事件总时间跨度 [start, end]
    total_chars = sum(len(c) for c in clauses) or len(clauses)
    span = end - start
    cursor = start
    remapped: List[Dict[str, Any]] = []
    for i, clause in enumerate(clauses):
        if i == len(clauses) - 1:
            piece_end = end
        else:
            share = span * len(clause) / total_chars
            piece_end = cursor + max(1, int(round(share)))
        piece_end = min(end, max(cursor + 1, piece_end))
        remapped.append({"start_ms": cursor, "end_ms": piece_end, "text": clause})
        cursor = piece_end
    return remapped


def build_track(
    segments: Sequence[Segment],
    audio_paths: Dict[int, Any],
    *,
    collect_timing: bool = False,
    collect_chapters: bool = False,
) -> Tuple[Any, dict]:
    """按编排序列拼接语音与静音。

    ``collect_timing=True`` 时，``stats["events"]`` 会带上最终时间轴上的
    句子级事件（``start_ms`` / ``end_ms`` / ``text``），供字幕模块使用；
    ``collect_chapters=True`` 时额外统计 ``stats["chapters"]``（一级标题的
    起止毫秒），供 M4B 章节书签使用。默认与 V1.0 行为完全一致。

    V2.4：若上一 speech 块标记 ``tight_join=True`` 且下一块紧邻 speech，
    接缝处改用 8ms 静音保留 + 8ms 交叉淡化，并从全局 ``cursor_ms`` 中精确
    扣除重叠时长，保证后续字幕依然毫秒级对齐。
    """
    AudioSegment = _audio_segment_cls()
    combined = None

    speech_count = 0
    pause_count = 0
    cursor_ms = 0
    timeline: List[Dict[str, Any]] = []
    seg_cursor: Dict[int, Tuple[int, int]] = {}
    chapters: List[Dict[str, Any]] = []
    chapter_cursor: Optional[Dict[str, Any]] = None
    prev_piece_ms = 0  # 上一段语音裁剪后的长度，用于约束 crossfade 不超过较短块一半

    def open_chapter(mark: Segment, start_ms: int) -> None:
        nonlocal chapter_cursor
        chapter_cursor = {
            "chapter_index": int(getattr(mark, "chapter_index", 0) or 0),
            "title": str(getattr(mark, "chapter_title", "") or ""),
            "start_ms": start_ms,
            "end_ms": start_ms,
        }

    def close_chapter(end_ms: int) -> None:
        nonlocal chapter_cursor
        if chapter_cursor is None:
            return
        chapter_cursor["end_ms"] = max(chapter_cursor["start_ms"], end_ms)
        chapters.append(chapter_cursor)
        chapter_cursor = None

    for idx, seg in enumerate(segments):
        seg_start_cursor = cursor_ms
        crossfade_ms = 0
        if seg.type == "pause":
            piece = make_silence(seg.duration_ms)
            pause_count += 1
            actual_ms = int(len(piece))
            prev_piece_ms = 0
        elif seg.type == "sfx":
            from . import sfx as sfx_mod

            sfx_path = sfx_mod.resolve_sfx_path(seg.text)
            if not sfx_path or not sfx_path.exists():
                continue
            piece = _normalize(load_audio(sfx_path))
            if len(piece) == 0:
                continue
            fade = min(15, max(1, len(piece) // 6))
            piece = piece.fade_in(fade).fade_out(fade)
            actual_ms = int(len(piece))
            prev_piece_ms = 0
        else:
            source = audio_paths.get(idx)
            if source is None:
                continue
            path = Path(source) if not hasattr(source, "path") else Path(source.path)
            if not path.exists():
                continue

            # V2.4 Tight Join：上一块标了 tight_join 且下一块紧邻 speech 时，
            # 首尾只保留极短余韵，并用短交叉淡化消除接缝停顿与爆音。
            tight_from_prev = bool(
                idx > 0
                and segments[idx - 1].type == "speech"
                and getattr(segments[idx - 1], "tight_join", False)
            )
            tight_to_next = bool(
                getattr(seg, "tight_join", False)
                and idx + 1 < len(segments)
                and segments[idx + 1].type == "speech"
            )
            keep_head = (
                config.TIGHT_JOIN_KEEP_MS if tight_from_prev else config.TRIM_KEEP_HEAD_MS
            )
            keep_tail = (
                config.TIGHT_JOIN_KEEP_MS if tight_to_next else config.TRIM_KEEP_TAIL_MS
            )
            piece = _normalize(load_audio(path))
            piece, head_cut, trimmed_ms = trim_segment(
                piece, keep_head_ms=keep_head, keep_tail_ms=keep_tail
            )
            if len(piece) == 0:
                continue
            fade = min(config.FADE_MS, max(1, len(piece) // 4))
            # 紧接侧取消普通的 12ms 淡入/淡出，避免与 crossfade 叠加出凹陷
            if tight_from_prev and tight_to_next:
                pass  # 连续紧接块：首尾都交给 crossfade，不再做常规淡变
            elif tight_from_prev:
                piece = piece.fade_out(fade)
            elif tight_to_next:
                piece = piece.fade_in(fade)
            else:
                piece = piece.fade_in(fade).fade_out(fade)
            if tight_from_prev and combined is not None and prev_piece_ms > 0:
                crossfade_ms = min(
                    config.TIGHT_JOIN_CROSSFADE_MS,
                    len(piece) // 2,
                    prev_piece_ms // 2,
                )
            speech_count += 1
            actual_ms = trimmed_ms or int(len(piece))

            if collect_timing:
                # crossfade 让本块音频提前 crossfade_ms 开始，字幕游标同步前移
                event_cursor = cursor_ms - crossfade_ms
                for offset, duration, text in _sentence_events(source):
                    start = max(0, offset - head_cut)
                    end = start + duration
                    if start >= actual_ms:
                        continue
                    end = min(end, actual_ms)
                    if end <= start:
                        end = min(actual_ms, start + 1)
                    timeline.append(
                        {
                            "start_ms": event_cursor + start,
                            "end_ms": event_cursor + end,
                            "text": text,
                        }
                    )

        if crossfade_ms > 0:
            combined = combined.append(piece, crossfade=crossfade_ms)
            cursor_ms += actual_ms - crossfade_ms
            seg_start_cursor -= crossfade_ms
        else:
            combined = piece if combined is None else combined + piece
            cursor_ms += actual_ms
        if seg.type == "speech":
            prev_piece_ms = int(len(piece))
            seg_cursor[idx] = (seg_start_cursor, cursor_ms)
            if collect_chapters and actual_ms > 0:
                key = (int(getattr(seg, "chapter_index", 0) or 0), str(getattr(seg, "chapter_title", "") or ""))
                if chapter_cursor is None:
                    open_chapter(seg, seg_start_cursor)
                elif key != (chapter_cursor["chapter_index"], chapter_cursor["title"]):
                    close_chapter(seg_start_cursor)
                    open_chapter(seg, seg_start_cursor)

    if collect_chapters:
        close_chapter(cursor_ms)

    if combined is None:
        combined = AudioSegment.silent(duration=0, frame_rate=24000)

    stats: Dict[str, Any] = {
        "speech_count": speech_count,
        "pause_count": pause_count,
        "total_ms": cursor_ms,
    }
    if collect_timing:
        # 音字分离：若本段被读音词典或连读改写过，边界事件里的文字是「读音文本」，
        # 必须用原文 seg.text 覆盖；V2.5 起保留子句级时间片，不再粗暴塌缩成一条。
        for idx, seg in enumerate(segments):
            if seg.type != "speech" or not seg.tts_text or seg.tts_text == seg.text:
                continue
            seg_start, seg_end = seg_cursor.get(idx, (0, 0))
            segment_events = [
                e for e in timeline
                if seg_start <= e["start_ms"] < seg_end and e["text"]
            ]
            if not segment_events:
                continue
            remapped = _remap_segment_events(seg.text, segment_events)
            drop_ids = {id(e) for e in segment_events}
            first_pos = next(
                (i for i, e in enumerate(timeline) if id(e) in drop_ids),
                len(timeline),
            )
            cleaned = [e for e in timeline if id(e) not in drop_ids]
            for offset_i, item in enumerate(remapped):
                cleaned.insert(first_pos + offset_i, item)
            timeline[:] = cleaned

    if collect_timing:
        stats["events"] = timeline
    if collect_chapters:
        stats["chapters"] = chapters
    return combined, stats


def export_mp3(audio, dest: Path, bitrate: str = config.MP3_BITRATE) -> Path:
    """把 PCM 音频编码为 MP3。

    刻意不调用 ``AudioSegment.export()``：pydub 内部用裸 ``subprocess.Popen``
    起 ffmpeg，在 ``--windowed`` 桌面程序里每导出一次就闪一个黑框。这里自己
    走 ``run_hidden``，统一带上 ``CREATE_NO_WINDOW``。
    """
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    exe = ensure_ffmpeg()

    pcm = audio.set_frame_rate(24000).set_channels(1).set_sample_width(2).raw_data
    # libmp3lame 在 24kHz 下单声道最高约 160kbps；192k/320k 必须升采样到
    # 48kHz 才能真正达到标称码率（否则 192k 与 320k 产出完全相同）。
    out_rate = 48000 if str(bitrate) in ("192k", "320k") else 24000
    cmd = [
        exe,
        "-nostdin",
        "-hide_banner",
        "-loglevel", "error",
        "-y",
        "-f", "s16le",
        "-acodec", "pcm_s16le",
        "-ac", "1",
        "-ar", "24000",
        "-i", "pipe:0",
        "-codec:a", "libmp3lame",
        "-b:a", bitrate,
        "-ar", str(out_rate),
        "-f", "mp3",
        str(dest),
    ]
    proc = run_hidden(cmd, input=pcm, capture_output=True, check=False)
    if proc.returncode != 0 or not dest.exists() or dest.stat().st_size == 0:
        detail = proc.stderr.decode("utf-8", errors="replace").strip()
        # 兜底：若内置 ffmpeg 缺 libmp3lame，退回 pydub（功能优先于黑框）
        try:
            audio.export(str(dest), format="mp3", bitrate=bitrate)
            if dest.exists() and dest.stat().st_size > 0:
                return dest
        except Exception:
            pass
        raise AudioDecodeError(f"MP3 导出失败：{detail or '未知错误'}")
    return dest


def duration_ms(audio) -> int:
    return int(len(audio))


# ---------------------------------------------------------------------------
# V2.1：多格式导出 + BGM 混音 / 闪避 / 响度标准化
# ---------------------------------------------------------------------------
_last_bgm_commands: List[List[str]] = []
_last_bgm_error: str = ""


def last_bgm_commands() -> List[List[str]]:
    """返回最近一次 BGM 混音使用的 ffmpeg 命令（自检 / 测试用）。"""
    return [list(cmd) for cmd in _last_bgm_commands]


def _run_bgm(cmd: Sequence[str]) -> "subprocess.CompletedProcess":
    """BGM 管线的所有 ffmpeg 调用都走这里，统一携带无窗口标志。"""
    command = [str(x) for x in cmd]
    _last_bgm_commands.append(command)
    return run_hidden(command, capture_output=True, check=False)


def _pcm_raw(audio) -> bytes:
    return audio.set_frame_rate(24000).set_channels(1).set_sample_width(2).raw_data


def export_wav(audio, dest: Path) -> Path:
    """导出 24kHz / 16bit / 单声道 WAV（pcm_s16le，无损）。"""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    exe = ensure_ffmpeg()
    cmd = [
        exe, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "s16le", "-acodec", "pcm_s16le", "-ac", "1", "-ar", "24000",
        "-i", "pipe:0",
        "-c:a", "pcm_s16le", "-f", "wav", str(dest),
    ]
    proc = run_hidden(cmd, input=_pcm_raw(audio), capture_output=True, check=False)
    if proc.returncode != 0 or not dest.exists() or dest.stat().st_size == 0:
        detail = proc.stderr.decode("utf-8", errors="replace").strip()
        raise AudioDecodeError(f"WAV 导出失败：{detail or '未知错误'}")
    return dest


def export_m4a(audio, dest: Path, bitrate: str = "192k") -> Path:
    """导出 M4A（AAC），苹果生态与微信分享友好。"""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    exe = ensure_ffmpeg()
    cmd = [
        exe, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "s16le", "-acodec", "pcm_s16le", "-ac", "1", "-ar", "24000",
        "-i", "pipe:0",
        "-c:a", "aac", "-b:a", bitrate, "-f", "mp4", str(dest),
    ]
    proc = run_hidden(cmd, input=_pcm_raw(audio), capture_output=True, check=False)
    if proc.returncode != 0 or not dest.exists() or dest.stat().st_size == 0:
        detail = proc.stderr.decode("utf-8", errors="replace").strip()
        raise AudioDecodeError(f"M4A 导出失败：{detail or '未知错误'}")
    return dest


def export_audio(
    audio,
    dest: Path,
    export_format: str = config.DEFAULT_EXPORT_FORMAT,
    bitrate: str = "128k",
    **export_kwargs: Any,
) -> Path:
    """统一出口：MP3(128/192/320k)、WAV 无损、M4A(AAC 192k)、M4B 有声书。"""
    fmt = config.normalize_export_format(export_format)
    info = config.EXPORT_FORMATS[fmt]
    dest = Path(dest)
    wanted = dest.with_suffix(info["ext"])
    if fmt.startswith("mp3"):
        return export_mp3(audio, wanted, bitrate=info["bitrate"])
    if fmt == "wav":
        return export_wav(audio, wanted)
    if fmt == "m4b":
        return export_m4b(
            audio,
            wanted,
            chapters=export_kwargs.get("chapters"),
            cover_path=export_kwargs.get("cover_path"),
            title=export_kwargs.get("title", ""),
            artist=export_kwargs.get("artist", "中文语音工坊"),
            intro_ms=export_kwargs.get("intro_ms", 0),
            bitrate=info["bitrate"],
        )
    return export_m4a(audio, wanted, bitrate=info["bitrate"])


# ---------------------------------------------------------------------------
# V2.3：标准有声书 M4B（FFMETADATA1 章节书签 + 封面流）
# ---------------------------------------------------------------------------
def escape_ffmetadata(value: Any) -> str:
    """按 FFmpeg ffmetadata 规范转义特殊字符。"""
    return (
        str(value or "")
        .replace("\r", "")
        .replace("\\", "\\\\")
        .replace("=", "\\=")
        .replace(";", "\\;")
        .replace("#", "\\#")
        .replace("\n", "\\n")
    )


def write_ffmetadata(
    path: Path,
    *,
    title: str,
    artist: str = "中文语音工坊",
    chapters: Optional[Sequence[Dict[str, Any]]] = None,
    intro_ms: int = 0,
    total_ms: int = 0,
) -> Path:
    """生成规范转义的 ``FFMETADATA1`` 文件。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [";FFMETADATA1", f"title={escape_ffmetadata(title)}", f"artist={escape_ffmetadata(artist)}", ""]
    raw = [dict(c) for c in (chapters or [])]
    if not raw:
        raw = [{"start_ms": 0, "end_ms": max(1, int(total_ms)), "title": title or "全文"}]
    offset = max(0, int(intro_ms))
    previous_end = 0
    for index, chapter in enumerate(raw):
        start = max(0, int(chapter.get("start_ms") or 0))
        end = max(start + 1, int(chapter.get("end_ms") or 0))
        if offset:
            # 前奏并入第一章，其余章节整体后移，章节点仍落在标题朗读处
            if index == 0:
                start = 0
                end += offset
            else:
                start += offset
                end += offset
        start = max(start, previous_end)
        end = max(end, start + 1)
        previous_end = end
        lines.extend(
            [
                "[CHAPTER]",
                "TIMEBASE=1/1000",
                f"START={start}",
                f"END={end}",
                f"title={escape_ffmetadata(chapter.get('title') or f'第 {index + 1} 章')}",
                "",
            ]
        )
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def export_m4b(
    audio,
    dest: Path,
    *,
    chapters: Optional[Sequence[Dict[str, Any]]] = None,
    cover_path: Optional[Path] = None,
    title: str = "",
    artist: str = "中文语音工坊",
    intro_ms: int = 0,
    bitrate: str = "192k",
) -> Path:
    """把整条音轨封装为带章节书签与封面流的标准 ``.m4b``。"""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    work_dir = config.TMP_DIR / f"m4b_{uuid.uuid4().hex[:10]}"
    work_dir.mkdir(parents=True, exist_ok=True)
    try:
        wav_path = work_dir / "narration.wav"
        meta_path = work_dir / "ffmeta.txt"
        export_wav(audio, wav_path)
        write_ffmetadata(
            meta_path,
            title=title or dest.stem,
            artist=artist,
            chapters=chapters,
            intro_ms=intro_ms,
            total_ms=duration_ms(audio),
        )
        cover = Path(cover_path) if cover_path else (config.ASSETS_DIR / "app.png")
        has_cover = cover.exists() and cover.stat().st_size > 0
        cmd = [
            ensure_ffmpeg(),
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            "narration.wav",
            "-i",
            "ffmeta.txt",
        ]
        if has_cover:
            cmd.extend(["-i", "cover.bin"])
            shutil.copyfile(cover, work_dir / "cover.bin")
        cmd.extend(
            [
                "-map",
                "0:a:0",
                "-map_metadata",
                "1",
                "-map_chapters",
                "1",
                "-c:a",
                "aac",
                "-b:a",
                str(bitrate),
            ]
        )
        if has_cover:
            cmd.extend(
                [
                    "-map",
                    "2:v:0",
                    "-c:v",
                    "png",
                    "-disposition:v:0",
                    "attached_pic",
                ]
            )
        cmd.extend(["-f", "mp4", str(dest.resolve())])
        proc = run_hidden(cmd, cwd=work_dir, capture_output=True, check=False)
        if proc.returncode != 0 or not dest.exists() or dest.stat().st_size == 0:
            detail = proc.stderr.decode("utf-8", errors="replace").strip()
            raise AudioDecodeError(f"M4B 封装失败：{detail[-600:] or '未知错误'}")
        return dest
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def normalize_loudness(audio, *, work_dir: Optional[Path] = None) -> Any:
    """无 BGM 场景下的独立响度标准化（-16 LUFS，无黑框）。"""
    voice_ms = max(0, int(duration_ms(audio)))
    if voice_ms <= 0:
        return audio
    work_dir = Path(work_dir or config.TMP_DIR)
    work_dir.mkdir(parents=True, exist_ok=True)
    voice_wav = work_dir / "loudnorm_in.wav"
    out_wav = work_dir / "loudnorm_out.wav"
    export_wav(audio, voice_wav)
    cmd = [
        ensure_ffmpeg(),
        "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(voice_wav),
        "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
        "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le",
        "-f", "wav", str(out_wav),
    ]
    proc = _run_bgm(cmd)
    if proc.returncode != 0 or not out_wav.exists() or out_wav.stat().st_size == 0:
        return audio
    normalized = load_audio(out_wav)
    if duration_ms(normalized) > voice_ms:
        normalized = normalized[:voice_ms]
    elif duration_ms(normalized) < voice_ms:
        normalized = normalized + make_silence(voice_ms - duration_ms(normalized))
    return normalized


def mix_with_bgm(
    audio,
    bgm_path: Path,
    *,
    volume: float = config.BGM_DEFAULT_VOLUME,
    intro_ms: int = config.BGM_DEFAULT_INTRO_MS,
    outro_ms: int = config.BGM_DEFAULT_OUTRO_MS,
    ducking: bool = True,
    loudnorm: bool = False,
    work_dir: Optional[Path] = None,
) -> Any:
    """把人声与 BGM 混成一条音轨。

    管线顺序：BGM 循环截取 → 音量 → 首尾淡入淡出 → sidechain 闪避 →
    人声按 ``intro_ms`` 延迟 → amix → 可选 loudnorm(-16 LUFS)。

    返回的新音轨总时长 = ``intro_ms + 人声时长 + outro_ms``；调用方必须把
    ``intro_ms`` 同步加到字幕游标上，才能保证字幕与成品毫秒级对齐。
    """
    global _last_bgm_error
    _last_bgm_commands.clear()
    _last_bgm_error = ""

    bgm_path = Path(bgm_path)
    if not bgm_path.exists():
        raise AudioDecodeError("所选背景音乐文件不存在，请重新上传。")

    voice_ms = max(0, int(duration_ms(audio)))
    intro_ms = max(0, int(intro_ms))
    outro_ms = max(0, int(outro_ms))
    total_ms = intro_ms + voice_ms + outro_ms
    if total_ms <= 0:
        raise AudioDecodeError("合成音频为空，无法添加背景音乐。")

    work_dir = Path(work_dir or config.TMP_DIR)
    work_dir.mkdir(parents=True, exist_ok=True)
    voice_wav = work_dir / "voice_track.wav"
    mixed_wav = work_dir / "bgm_mixed.wav"
    export_wav(audio, voice_wav)

    total_s = total_ms / 1000.0
    vol = max(0.0, min(1.0, float(volume)))
    fmt = "aformat=sample_fmts=fltp:sample_rates=24000:channel_layouts=mono"
    bgm_chain = [f"atrim=0:{total_s:.3f}", "asetpts=PTS-STARTPTS", fmt, f"volume={vol:.4f}"]
    fade_in = min(float(config.BGM_FADE_IN_SECONDS), total_s / 2.0)
    if fade_in > 0:
        bgm_chain.append(f"afade=t=in:st=0:d={fade_in:.3f}")
    if outro_ms > 0:
        fade_start = max(0.0, (total_ms - outro_ms) / 1000.0)
        bgm_chain.append(f"afade=t=out:st={fade_start:.3f}:d={outro_ms / 1000.0:.3f}")
    bgm_filter = ",".join(bgm_chain)

    parts: List[str] = []
    if ducking:
        parts.append(f"[0:a]{bgm_filter}[bgm0]")
        parts.append(
            f"[1:a]{fmt},asetpts=PTS-STARTPTS,asplit=2[vout][vkey0];"
            f"[vkey0]adelay={intro_ms}|{intro_ms}[vkey]"
        )
        parts.append(
            "[bgm0][vkey]sidechaincompress="
            "threshold=0.02:ratio=6:attack=80:release=450[bgmduck]"
        )
        parts.append(f"[vout]adelay={intro_ms}|{intro_ms}[vdel]")
        parts.append("[bgmduck][vdel]amix=inputs=2:duration=first:normalize=0[out0]")
    else:
        parts.append(f"[0:a]{bgm_filter}[bgm0]")
        parts.append(f"[1:a]{fmt},asetpts=PTS-STARTPTS,adelay={intro_ms}|{intro_ms}[vdel]")
        parts.append("[bgm0][vdel]amix=inputs=2:duration=first:normalize=0[out0]")

    if loudnorm:
        parts.append("[out0]loudnorm=I=-16:TP=-1.5:LRA=11[out]")
    else:
        parts.append("[out0]anull[out]")

    cmd = [
        ensure_ffmpeg(),
        "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-stream_loop", "-1", "-i", str(bgm_path),
        "-i", str(voice_wav),
        "-filter_complex", ";".join(parts),
        "-map", "[out]",
        "-t", f"{total_s:.3f}",
        "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le",
        "-f", "wav", str(mixed_wav),
    ]
    proc = _run_bgm(cmd)
    if proc.returncode != 0 or not mixed_wav.exists() or mixed_wav.stat().st_size == 0:
        _last_bgm_error = proc.stderr.decode("utf-8", errors="replace").strip()
        # 兜底：滤镜链不兼容时用 pydub 直接叠加，保证成品仍可导出（无黑框）
        return _fallback_mix(audio, bgm_path, volume, intro_ms, outro_ms)

    mixed = load_audio(mixed_wav)
    # 精确对齐到目标总时长（编码器帧长度可能多出几毫秒）
    if duration_ms(mixed) > total_ms:
        mixed = mixed[:total_ms]
    elif duration_ms(mixed) < total_ms:
        mixed = mixed + make_silence(total_ms - duration_ms(mixed))
    return mixed


def _fallback_mix(audio, bgm_path: Path, volume: float, intro_ms: int, outro_ms: int):
    """极简兜底混音：循环 BGM + 前奏/尾奏留白（不闪黑框、不依赖滤镜链）。"""
    voice_ms = int(duration_ms(audio))
    total_ms = intro_ms + voice_ms + outro_ms
    bgm = load_audio(bgm_path)
    if len(bgm) <= 0:
        raise AudioDecodeError("背景音乐无法解码，请更换文件。")
    loops = max(1, int(total_ms / len(bgm)) + 1)
    bed = (bgm * loops)[:total_ms]
    bed = bed - int((1.0 - max(0.0, min(1.0, volume))) * 16)
    speech = make_silence(intro_ms) + audio + make_silence(outro_ms)
    if len(speech) < total_ms:
        speech = speech + make_silence(total_ms - len(speech))
    return bed.overlay(speech)


def write_silent_wav(path: Path, duration_ms: int = 200) -> Path:
    """极简 WAV 写入器（不依赖 ffmpeg），用于自检。"""
    frames = int(24000 * duration_ms / 1000)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(b"\x00\x00" * frames)
    return path


# ---------------------------------------------------------------------------
# V3.3.0：人声母带 EQ 预设 & 片头/片尾自动拼接
# ---------------------------------------------------------------------------
VOICE_MASTERING_PRESETS: Dict[str, Dict[str, str]] = {
    "raw": {
        "label": "原声直出",
        "desc": "保持语音引擎原始音色，不做额外均衡处理",
        "filter": "",
    },
    "podcast_warm": {
        "label": "🎙 播客暖声",
        "desc": "低频浑厚温暖 + 轻度动态压缩，适合长音频与播客",
        "filter": "highpass=f=75,equalizer=f=180:width_type=o:width=1.2:g=2.5,equalizer=f=3200:width_type=o:width=1.4:g=1.5,acompressor=threshold=-20dB:ratio=2.5:attack=15:release=180",
    },
    "course_clear": {
        "label": "📢 课程清晰",
        "desc": "人声清晰度与存在感提亮，适合培训讲解与汇报",
        "filter": "highpass=f=90,equalizer=f=2800:width_type=o:width=1.5:g=3.0,equalizer=f=7000:width_type=o:width=1.2:g=-1.5,acompressor=threshold=-18dB:ratio=2.2:attack=10:release=150",
    },
    "radio_vintage": {
        "label": "📻 复古电台",
        "desc": "经典广播带通音色，适合故事旁白与特色开场",
        "filter": "highpass=f=300,lowpass=f=3600,acompressor=threshold=-16dB:ratio=3.5:attack=8:release=120",
    },
}


def apply_voice_mastering(audio, preset: str = "raw"):
    """使用内置 ffmpeg 管道对人声施加专业 EQ / 压缩预设，失败自动回退原音频。"""
    key = (preset or "raw").strip().lower()
    spec = VOICE_MASTERING_PRESETS.get(key)
    if not spec or not spec.get("filter") or len(audio) == 0:
        return audio

    AudioSegment = _audio_segment_cls()
    exe = ensure_ffmpeg()
    norm = _normalize(audio)
    raw_pcm = norm.raw_data
    cmd = [
        exe,
        "-nostdin",
        "-hide_banner",
        "-loglevel", "error",
        "-f", "s16le",
        "-ar", str(norm.frame_rate),
        "-ac", str(norm.channels),
        "-i", "pipe:0",
        "-af", spec["filter"],
        "-f", "s16le",
        "-acodec", "pcm_s16le",
        "-ar", str(norm.frame_rate),
        "-ac", str(norm.channels),
        "pipe:1",
    ]
    try:
        proc = run_hidden(cmd, input=raw_pcm, capture_output=True, check=False)
        if proc.returncode == 0 and proc.stdout:
            return AudioSegment(
                data=proc.stdout,
                sample_width=2,
                frame_rate=norm.frame_rate,
                channels=norm.channels,
            )
    except Exception:
        pass
    return audio


def concat_intro_outro(
    audio,
    *,
    intro_path: Optional[Path] = None,
    outro_path: Optional[Path] = None,
    crossfade_ms: int = 400,
) -> Tuple[Any, int]:
    """拼接片头与片尾音频，返回 ``(合并后 AudioSegment, 片头导致的正文时间偏移 ms)``。"""
    merged = _normalize(audio)
    intro_offset_ms = 0
    cf = max(0, min(2000, int(crossfade_ms or 0)))

    if intro_path and Path(intro_path).exists():
        intro = _normalize(load_audio(Path(intro_path)))
        if len(intro) > 0:
            actual_cf = min(cf, len(intro) // 3, len(merged) // 3) if len(merged) > 0 else 0
            if actual_cf > 20:
                merged = intro.append(merged, crossfade=actual_cf)
                intro_offset_ms = max(0, int(len(intro)) - actual_cf)
            else:
                merged = intro + merged
                intro_offset_ms = int(len(intro))

    if outro_path and Path(outro_path).exists():
        outro = _normalize(load_audio(Path(outro_path)))
        if len(outro) > 0:
            actual_cf = min(cf, len(outro) // 3, len(merged) // 3) if len(merged) > 0 else 0
            if actual_cf > 20:
                merged = merged.append(outro, crossfade=actual_cf)
            else:
                merged = merged + outro

    return merged, intro_offset_ms
