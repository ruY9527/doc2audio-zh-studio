"""本地 BGM 曲库（V2.1）：上传 / 试听 / 删除与元数据索引。"""
from __future__ import annotations

import json
import re
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import config
from .audio_merger import ensure_ffmpeg, run_hidden

_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


class BGMError(Exception):
    """BGM 上传/读取失败，message 面向用户。"""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def probe_duration_ms(path: Path) -> int:
    """用内置 ffmpeg 读取音频时长；失败时返回 0（不阻断上传）。"""
    try:
        exe = ensure_ffmpeg()
        proc = run_hidden(
            [exe, "-nostdin", "-hide_banner", "-i", str(path), "-f", "null", "-"],
            capture_output=True,
            check=False,
        )
        text = proc.stderr.decode("utf-8", errors="replace")
        match = _DURATION_RE.search(text)
        if not match:
            return 0
        h, m, s = match.groups()
        return int(round((int(h) * 3600 + int(m) * 60 + float(s)) * 1000))
    except Exception:  # noqa: BLE001
        return 0


class BGMManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()

    @property
    def directory(self) -> Path:
        return Path(config.BGM_DIR)

    @property
    def index_path(self) -> Path:
        return Path(config.BGM_INDEX_FILE)

    def _ensure(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)

    def _read(self) -> List[Dict[str, Any]]:
        if not self.index_path.exists():
            return []
        try:
            data = json.loads(self.index_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        items = data.get("tracks") if isinstance(data, dict) else data
        return [i for i in items if isinstance(i, dict) and i.get("id")] if isinstance(items, list) else []

    def _write(self, items: List[Dict[str, Any]]) -> None:
        self._ensure()
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        self.index_path.write_text(
            json.dumps({"schema_version": "2.1", "tracks": items}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def list(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._read()]

    def get(self, bgm_id: str) -> Optional[Dict[str, Any]]:
        target = str(bgm_id or "").strip()
        for item in self.list():
            if item.get("id") == target:
                return item
        return None

    def audio_path(self, bgm_id: str) -> Optional[Path]:
        item = self.get(bgm_id)
        if not item:
            return None
        path = (self.directory / Path(str(item.get("filename") or "")).name).resolve()
        try:
            path.relative_to(self.directory.resolve())
        except ValueError:
            return None
        return path if path.exists() else None

    def upload(self, filename: str, data: bytes) -> Dict[str, Any]:
        name = Path(filename or "").name
        ext = Path(name).suffix.lower()
        if ext not in config.BGM_ALLOWED_EXTENSIONS:
            raise BGMError("BGM 仅支持 .mp3 / .wav / .m4a 格式。")
        if not data:
            raise BGMError("上传的 BGM 文件为空。")
        if len(data) > config.BGM_MAX_BYTES:
            raise BGMError("BGM 文件超过 30MB 限制。")

        self._ensure()
        bgm_id = "bgm_" + uuid.uuid4().hex[:10]
        stored_name = f"{bgm_id}{ext}"
        path = self.directory / stored_name
        path.write_bytes(data)
        duration_ms = probe_duration_ms(path)
        item = {
            "id": bgm_id,
            "name": name,
            "filename": stored_name,
            "extension": ext.lstrip("."),
            "size": len(data),
            "duration_ms": duration_ms,
        }
        with self._lock:
            items = self._read()
            items.append(item)
            self._write(items)
        return dict(item)

    def delete(self, bgm_id: str) -> bool:
        with self._lock:
            items = self._read()
            target = next((i for i in items if i.get("id") == bgm_id), None)
            if target is None:
                return False
            self._write([i for i in items if i.get("id") != bgm_id])
        path = self.directory / Path(str(target.get("filename") or "")).name
        try:
            if path.exists():
                path.unlink()
        except OSError:
            pass
        return True


bgm_manager = BGMManager()
