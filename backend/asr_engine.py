"""V3.5.0 可插拔 ASR 录音转稿与「声音重制」引擎。

- 支持 OpenAI 兼容 Whisper API（OpenAI / 硅基流动 SenseVoice / Groq 等）与本地 HTTP ASR 服务；
- 任何上传的 .mp3 / .wav / .m4a / .mp4 / .mov 音视频均通过内置 ffmpeg 抽取 16kHz 单声道 WAV；
- 转写完成后自动执行轻量口癖清洗与智能段落切分，直接回流编辑区进行 AI 润色或换声重配。
"""
from __future__ import annotations

import json
import re
import tempfile
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from . import audio_merger, config, text_processor

ALLOWED_MEDIA_EXTS = {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".mp4", ".mov", ".mkv", ".webm"}
MAX_ASR_BYTES = 100 * 1024 * 1024

DEFAULT_ASR_CONFIG: Dict[str, Any] = {
    "provider": "openai_compat",
    "base_url": "https://api.siliconflow.cn/v1/audio/transcriptions",
    "model": "FunAudioLLM/SenseVoiceSmall",
    "api_key": "",
    "language": "zh",
    "remove_fillers": True,
}


def _settings_path() -> Path:
    return config.DATA_DIR / "asr_settings.json"


def load_asr_config(*, mask_key: bool = False) -> Dict[str, Any]:
    cfg = dict(DEFAULT_ASR_CONFIG)
    p = _settings_path()
    if p.exists():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cfg.update(raw)
        except Exception:
            pass
    if mask_key:
        key = str(cfg.get("api_key") or "")
        cfg["has_api_key"] = bool(key)
        cfg["api_key"] = (key[:4] + "****" + key[-4:]) if len(key) > 8 else ("****" if key else "")
    return cfg


def save_asr_config(patch: Dict[str, Any]) -> Dict[str, Any]:
    cfg = load_asr_config(mask_key=False)
    for k in ("provider", "base_url", "model", "language", "remove_fillers"):
        if k in patch and patch[k] is not None:
            cfg[k] = patch[k]
    if "api_key" in patch and patch["api_key"] is not None:
        raw_key = str(patch["api_key"]).strip()
        if raw_key and "****" not in raw_key:
            cfg["api_key"] = raw_key
        elif raw_key == "":
            cfg["api_key"] = ""
    p = _settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return load_asr_config(mask_key=True)


def extract_16k_mono_wav(src_path: Path, dest_wav: Path) -> Path:
    """用内置 ffmpeg 从任意音视频提取 16kHz 单声道 16-bit WAV（Windows 无黑框）。"""
    exe = audio_merger.ensure_ffmpeg()
    dest_wav.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        exe,
        "-nostdin",
        "-hide_banner",
        "-loglevel", "error",
        "-y",
        "-i", str(src_path),
        "-vn",
        "-ac", "1",
        "-ar", "16000",
        "-acodec", "pcm_s16le",
        str(dest_wav),
    ]
    proc = audio_merger.run_hidden(cmd, capture_output=True, check=False)
    if proc.returncode != 0 or not dest_wav.exists() or dest_wav.stat().st_size < 100:
        detail = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"音视频抽音失败：{detail or '请确认文件包含有效音轨'}")
    return dest_wav


_FILLER_RE = re.compile(r"(?:^|[，,。！？\s])(?:嗯+|呃+|啊+|那个+|就是说)[，,\s]*")


def clean_transcript(raw_text: str, *, remove_fillers: bool = True) -> str:
    """对转写稿做口癖清洗、多余空白压缩与自然段规范化。"""
    s = (raw_text or "").strip()
    if not s:
        return ""
    if remove_fillers:
        s = _FILLER_RE.sub(lambda m: m.group(0)[0] if m.group(0)[0] in "，。！？" else "", s)
    return text_processor.clean_text(s)


def _build_multipart(fields: Dict[str, str], file_field: str, filename: str, data: bytes) -> tuple[bytes, str]:
    boundary = "----Doc2AudioASR" + uuid.uuid4().hex[:12]
    chunks = bytearray()
    for k, v in fields.items():
        chunks.extend(f"--{boundary}\r\n".encode("utf-8"))
        chunks.extend(f'Content-Disposition: form-data; name="{k}"\r\n\r\n'.encode("utf-8"))
        chunks.extend(str(v).encode("utf-8"))
        chunks.extend(b"\r\n")
    chunks.extend(f"--{boundary}\r\n".encode("utf-8"))
    chunks.extend(f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'.encode("utf-8"))
    chunks.extend(b"Content-Type: audio/wav\r\n\r\n")
    chunks.extend(data)
    chunks.extend(b"\r\n")
    chunks.extend(f"--{boundary}--\r\n".encode("utf-8"))
    return bytes(chunks), f"multipart/form-data; boundary={boundary}"


def transcribe_bytes(data: bytes, filename: str) -> Dict[str, Any]:
    """抽取音轨并调用已配置的 ASR 服务转写，返回清洗后文稿与统计。"""
    if len(data) > MAX_ASR_BYTES:
        raise ValueError("音视频文件请控制在 100MB 以内。")
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_MEDIA_EXTS:
        raise ValueError("仅支持 MP3 / WAV / M4A / OGG / FLAC / MP4 / MOV / WebM 格式。")

    cfg = load_asr_config(mask_key=False)
    url = str(cfg.get("base_url") or "").strip()
    if not url:
        raise ValueError("请先在「🎙 录音转稿设置」中填写 ASR 接口地址。")

    with tempfile.TemporaryDirectory(prefix="d2a_asr_") as tmp:
        tmp_dir = Path(tmp)
        raw_path = tmp_dir / f"input{ext}"
        wav_path = tmp_dir / "audio_16k.wav"
        raw_path.write_bytes(data)
        extract_16k_mono_wav(raw_path, wav_path)
        wav_bytes = wav_path.read_bytes()

    fields = {"model": str(cfg.get("model") or "whisper-1")}
    if cfg.get("language"):
        fields["language"] = str(cfg["language"])
    body, content_type = _build_multipart(fields, "file", "audio.wav", wav_bytes)
    headers = {"Content-Type": content_type}
    if cfg.get("api_key"):
        headers["Authorization"] = f"Bearer {cfg['api_key']}"

    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            resp_text = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:200]
        raise RuntimeError(f"ASR 接口返回 HTTP {exc.code}：{detail}") from exc
    except Exception as exc:
        raise RuntimeError(f"ASR 请求失败：{exc}") from exc

    raw_transcript = ""
    try:
        parsed = json.loads(resp_text)
        raw_transcript = str(parsed.get("text") or parsed.get("transcript") or "")
    except Exception:
        raw_transcript = resp_text.strip()

    cleaned = clean_transcript(raw_transcript, remove_fillers=bool(cfg.get("remove_fillers", True)))
    stats = text_processor.text_stats(cleaned)
    return {
        "raw_text": raw_transcript,
        "text": cleaned,
        "char_count": stats.get("char_count", len(cleaned)),
        "suggested_name": Path(filename).stem[:24] or "录音重制稿",
    }
