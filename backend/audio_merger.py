"""音频拼接：静音生成、首尾静音修剪、微淡入淡出、MP3 导出。

通过 ``imageio-ffmpeg`` 自动绑定内置 ffmpeg 二进制，用户无需配置 PATH。
"""
from __future__ import annotations

import io
import subprocess
import wave
import warnings
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

from . import config
from .text_processor import Segment

_FFMPEG_READY = False


def ensure_ffmpeg() -> str:
    """把 pydub 指向 imageio-ffmpeg 自带的 ffmpeg，返回可执行文件路径。"""
    global _FFMPEG_READY
    with warnings.catch_warnings():
        # pydub 在 import 时会警告找不到系统 ffmpeg，这里显式绑定无需理会
        warnings.simplefilter("ignore", RuntimeWarning)
        from pydub import AudioSegment

    import imageio_ffmpeg

    exe = imageio_ffmpeg.get_ffmpeg_exe()
    AudioSegment.converter = exe
    AudioSegment.ffmpeg = exe
    # imageio-ffmpeg 只提供 ffmpeg，没有 ffprobe；所有读取都显式传 format，
    # 因此把 ffprobe 也指向 ffmpeg 以避免 pydub 走 mediainfo 探测分支。
    AudioSegment.ffprobe = exe
    _FFMPEG_READY = True
    return exe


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
    proc = subprocess.run(cmd, capture_output=True, check=False)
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


def trim_silence(
    seg,
    *,
    keep_head_ms: int = config.TRIM_KEEP_HEAD_MS,
    keep_tail_ms: int = config.TRIM_KEEP_TAIL_MS,
    threshold_db: float = config.TRIM_THRESHOLD_DB,
):
    """裁掉 TTS 输出首尾过长静音，保留自然余韵，让插入停顿时长精准。"""
    from pydub.silence import detect_leading_silence

    if len(seg) == 0:
        return seg

    head_silence = detect_leading_silence(seg, silence_threshold=threshold_db, chunk_size=10)
    head_cut = max(0, int(head_silence) - keep_head_ms)
    if head_cut > 0:
        seg = seg[head_cut:]

    if len(seg) == 0:
        return seg

    reversed_seg = seg.reverse()
    tail_silence = detect_leading_silence(reversed_seg, silence_threshold=threshold_db, chunk_size=10)
    tail_cut = max(0, int(tail_silence) - keep_tail_ms)
    if tail_cut > 0:
        seg = seg[: len(seg) - tail_cut]

    return seg


def make_silence(duration_ms: int):
    AudioSegment = _audio_segment_cls()
    duration_ms = max(0, int(duration_ms))
    if duration_ms <= 0:
        return AudioSegment.silent(duration=0, frame_rate=24000)
    return AudioSegment.silent(duration=duration_ms, frame_rate=24000).set_channels(1).set_sample_width(2)


def build_track(
    segments: Sequence[Segment],
    audio_paths: dict[int, Path],
) -> Tuple[object, dict]:
    """按编排序列拼接语音与静音。"""
    AudioSegment = _audio_segment_cls()
    combined = None

    speech_count = 0
    pause_count = 0
    for idx, seg in enumerate(segments):
        if seg.type == "pause":
            piece = make_silence(seg.duration_ms)
            pause_count += 1
        else:
            path = audio_paths.get(idx)
            if path is None or not Path(path).exists():
                continue
            piece = _normalize(load_audio(Path(path)))
            piece = trim_silence(piece)
            if len(piece) == 0:
                continue
            fade = min(config.FADE_MS, max(1, len(piece) // 4))
            piece = piece.fade_in(fade).fade_out(fade)
            speech_count += 1

        combined = piece if combined is None else combined + piece

    if combined is None:
        combined = AudioSegment.silent(duration=0, frame_rate=24000)

    stats = {"speech_count": speech_count, "pause_count": pause_count}
    return combined, stats


def export_mp3(audio, dest: Path, bitrate: str = config.MP3_BITRATE) -> Path:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    audio.export(str(dest), format="mp3", bitrate=bitrate)
    return dest


def duration_ms(audio) -> int:
    return int(len(audio))


def write_silent_wav(path: Path, duration_ms: int = 200) -> Path:
    """极简 WAV 写入器（不依赖 ffmpeg），用于自检。"""
    frames = int(24000 * duration_ms / 1000)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(b"\x00\x00" * frames)
    return path
