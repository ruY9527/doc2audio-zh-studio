"""V3.0：真人参考干声克隆库（上传预处理 / 索引持久化 / 试听 / 删除）。"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import config
from .audio_merger import ensure_ffmpeg, run_hidden
from .bgm import probe_duration_ms


class VoiceCloneError(Exception):
    """参考干声校验/预处理失败，message 面向用户。"""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def preprocess_reference_audio(src: Path, dest: Path) -> Path:
    """用内置 ffmpeg 归一化参考干声：24kHz / 单声道 / 16bit WAV + 裁静音 + -16 LUFS。"""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    exe = ensure_ffmpeg()
    cmd = [
        exe,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(src),
        "-af",
        "silenceremove=start_periods=1:start_duration=0.1:start_threshold=-40dB,"
        "areverse,silenceremove=start_periods=1:start_duration=0.1:start_threshold=-40dB,areverse,"
        "loudnorm=I=-16:TP=-1.5:LRA=11",
        "-ar",
        "24000",
        "-ac",
        "1",
        "-c:a",
        "pcm_s16le",
        str(dest),
    ]
    proc = run_hidden(cmd, capture_output=True, check=False)
    if proc.returncode != 0 or not dest.exists() or dest.stat().st_size == 0:
        # 兜底：若滤镜不可用，至少保证转为标准 24kHz 单声道 WAV
        fallback_cmd = [
            exe, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(src), "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", str(dest),
        ]
        fb = run_hidden(fallback_cmd, capture_output=True, check=False)
        if fb.returncode != 0 or not dest.exists() or dest.stat().st_size == 0:
            detail = fb.stderr.decode("utf-8", errors="replace").strip()
            raise VoiceCloneError(f"参考干声预处理失败：{detail or '请确认文件为有效音频'}")
    return dest


class VoiceCloningManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()

    @property
    def directory(self) -> Path:
        return Path(config.CLONED_VOICES_DIR)

    @property
    def index_path(self) -> Path:
        return Path(config.CLONED_VOICES_INDEX_FILE)

    def _read(self) -> List[Dict[str, Any]]:
        if not self.index_path.exists():
            return []
        try:
            data = json.loads(self.index_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        items = data.get("voices") if isinstance(data, dict) else data
        return [i for i in items if isinstance(i, dict) and i.get("id")] if isinstance(items, list) else []

    def _write(self, items: List[Dict[str, Any]]) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        payload = {"schema_version": "3.0", "voices": items}
        fd, tmp_name = tempfile.mkstemp(prefix="cloned_idx_", suffix=".json", dir=str(self.directory))
        try:
            os.close(fd)
            Path(tmp_name).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            Path(tmp_name).replace(self.index_path)
        finally:
            try:
                Path(tmp_name).unlink()
            except OSError:
                pass

    def list_dicts(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._read()]

    def get(self, voice_id: str) -> Optional[Dict[str, Any]]:
        target = str(voice_id or "").strip()
        for item in self.list_dicts():
            if item.get("id") == target:
                return item
        return None

    def resolve_by_name_or_id(self, token: str) -> Optional[Dict[str, Any]]:
        needle = str(token or "").strip()
        if not needle:
            return None
        for item in self.list_dicts():
            if item.get("id") == needle or item.get("name") == needle:
                return item
        return None

    def sample_path(self, voice_id: str) -> Optional[Path]:
        item = self.get(voice_id)
        if not item:
            return None
        sample = Path(str(item.get("sample_file") or "")).name
        if not sample:
            return None
        path = (self.directory / sample).resolve()
        try:
            path.relative_to(self.directory.resolve())
        except ValueError:
            return None
        return path if path.exists() else None

    def create(
        self,
        *,
        name: str,
        filename: str,
        data: bytes,
        gender: str = "neutral",
        prompt_text: str = "",
    ) -> Dict[str, Any]:
        clean_name = str(name or "").strip()
        if not clean_name:
            raise VoiceCloneError("声音名称不能为空。")
        ext = Path(filename or "").suffix.lower()
        if ext not in config.CLONED_VOICE_ALLOWED_EXTENSIONS:
            raise VoiceCloneError("仅支持上传 .wav / .mp3 / .m4a 参考干声。")
        if not data:
            raise VoiceCloneError("上传的参考干声为空。")
        if len(data) > config.CLONED_VOICE_MAX_BYTES:
            raise VoiceCloneError("参考干声超过 15MB 限制。")

        self.directory.mkdir(parents=True, exist_ok=True)
        voice_id = "clone_" + uuid.uuid4().hex[:10]
        raw_path = self.directory / f"{voice_id}_raw{ext}"
        wav_name = f"{voice_id}.wav"
        wav_path = self.directory / wav_name
        raw_path.write_bytes(data)
        try:
            preprocess_reference_audio(raw_path, wav_path)
        finally:
            try:
                raw_path.unlink()
            except OSError:
                pass

        duration_ms = probe_duration_ms(wav_path)
        gender_norm = gender if gender in ("male", "female", "neutral") else "neutral"
        gender_label = {"male": "男声", "female": "女声", "neutral": "克隆"}.get(gender_norm, "克隆")
        record = {
            "id": voice_id,
            "name": clean_name,
            "gender": gender_norm,
            "gender_label": gender_label,
            "prompt_text": str(prompt_text or "").strip(),
            "sample_file": wav_name,
            "sample_url": f"/api/cloned-voices/{voice_id}/sample",
            "duration_ms": duration_ms,
            "cloned": True,
        }
        with self._lock:
            items = self._read()
            items.append(record)
            self._write(items)
        return dict(record)

    def delete(self, voice_id: str) -> bool:
        with self._lock:
            items = self._read()
            target = next((i for i in items if i.get("id") == voice_id), None)
            if target is None:
                return False
            self._write([i for i in items if i.get("id") != voice_id])
        sample = Path(str(target.get("sample_file") or "")).name
        if sample:
            path = self.directory / sample
            try:
                if path.exists():
                    path.unlink()
            except OSError:
                pass
        return True


voice_cloning_manager = VoiceCloningManager()
