"""V3.3.0 段落级内容寻址缓存（Segment Hash Cache）。

把单个语音块按 ``(engine_id, voice_id, rate, volume, pitch, text, ref_hash, extra)``
计算 SHA-256 哈希后落盘至 ``DATA_DIR/segment_cache/``，同时保存 WordBoundary
时间轴事件与原始时长，确保：
- 修改长文中的一两句话后，未改动段落毫秒级命中缓存复用，2~3 秒出新成品；
- 复用缓存时字幕时间轴与最终 MP3 依然严丝合缝；
- 带 LRU 自动淘汰上限（默认 500MB，可通过 ``DOC2AUDIO_CACHE_MAX_MB`` 调整）。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import config

CACHE_DIR: Path = config.DATA_DIR / "segment_cache"
DEFAULT_MAX_MB: int = int(os.environ.get("DOC2AUDIO_CACHE_MAX_MB", "500") or "500")


def _file_sha256(path: Optional[Path]) -> str:
    if not path:
        return ""
    try:
        p = Path(path)
        if not p.exists() or not p.is_file():
            return ""
        h = hashlib.sha256()
        with p.open("rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()[:16]
    except Exception:
        return ""


def compute_segment_key(
    *,
    engine_id: str,
    voice_id: str,
    rate: float,
    volume: str,
    pitch: str,
    text: str,
    ref_audio_path: Optional[Path] = None,
    ref_text: str = "",
    extra: str = "",
) -> str:
    """计算单个语音块的确定性内容哈希键。"""
    ref_hash = _file_sha256(ref_audio_path)
    payload = "|".join(
        [
            "v1",
            str(engine_id or "edge"),
            str(voice_id or ""),
            f"{float(rate):.3f}",
            str(volume or "+0%"),
            str(pitch or "+0Hz"),
            str(text or "").strip(),
            ref_hash,
            str(ref_text or "").strip(),
            str(extra or ""),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class SegmentCache:
    """线程安全的本地段落音频 + 边界事件缓存。"""

    def __init__(self, cache_dir: Optional[Path] = None, max_mb: int = DEFAULT_MAX_MB) -> None:
        self._custom_dir: Optional[Path] = Path(cache_dir) if cache_dir is not None else None
        self.max_bytes = max(10, int(max_mb)) * 1024 * 1024
        self._lock = threading.Lock()

    @property
    def cache_dir(self) -> Path:
        return self._custom_dir if self._custom_dir is not None else (config.DATA_DIR / "segment_cache")

    def _entry_paths(self, key: str) -> Tuple[Path, Path]:
        sub = self.cache_dir / key[:2]
        return sub / f"{key}.mp3", sub / f"{key}.meta.json"

    def get(self, key: str, dest: Path) -> Optional[Dict[str, Any]]:
        """命中缓存时复制音频到 ``dest`` 并返回元数据 dict，未命中返回 None。"""
        audio_path, meta_path = self._entry_paths(key)
        with self._lock:
            if not audio_path.exists() or not meta_path.exists():
                return None
            try:
                if audio_path.stat().st_size < 512:
                    return None
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                dest = Path(dest)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(audio_path, dest)
                now = time.time()
                try:
                    os.utime(audio_path, (now, now))
                    os.utime(meta_path, (now, now))
                except OSError:
                    pass
                return meta
            except Exception:
                return None

    def put(
        self,
        key: str,
        src_audio: Path,
        events: List[Dict[str, Any]],
        raw_duration_ms: int,
        text: str = "",
    ) -> bool:
        """写入缓存并按需触发 LRU 清理。"""
        src_audio = Path(src_audio)
        if not src_audio.exists() or src_audio.stat().st_size < 512:
            return False
        audio_path, meta_path = self._entry_paths(key)
        with self._lock:
            try:
                audio_path.parent.mkdir(parents=True, exist_ok=True)
                tmp_audio = audio_path.with_suffix(".mp3.tmp")
                shutil.copy2(src_audio, tmp_audio)
                tmp_audio.replace(audio_path)
                meta = {
                    "key": key,
                    "raw_duration_ms": int(raw_duration_ms or 0),
                    "text": text,
                    "events": events or [],
                    "updated_at": time.time(),
                }
                tmp_meta = meta_path.with_suffix(".json.tmp")
                tmp_meta.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
                tmp_meta.replace(meta_path)
                self._prune_locked()
                return True
            except Exception:
                return False

    def _prune_locked(self) -> None:
        if not self.cache_dir.exists():
            return
        entries: List[Tuple[float, int, Path, Path]] = []
        total_size = 0
        for audio_file in self.cache_dir.rglob("*.mp3"):
            try:
                st = audio_file.stat()
            except OSError:
                continue
            meta_file = audio_file.with_suffix(".meta.json")
            size = st.st_size + (meta_file.stat().st_size if meta_file.exists() else 0)
            total_size += size
            entries.append((st.st_atime, size, audio_file, meta_file))
        if total_size <= self.max_bytes:
            return
        entries.sort(key=lambda x: x[0])  # 最久未访问优先淘汰
        target = int(self.max_bytes * 0.85)
        for _, size, audio_file, meta_file in entries:
            if total_size <= target:
                break
            try:
                audio_file.unlink(missing_ok=True)
                meta_file.unlink(missing_ok=True)
                total_size -= size
            except OSError:
                pass

    def stats(self) -> Dict[str, Any]:
        """返回缓存条目数、占用字节与上限。"""
        with self._lock:
            count = 0
            total_bytes = 0
            if self.cache_dir.exists():
                for audio_file in self.cache_dir.rglob("*.mp3"):
                    try:
                        total_bytes += audio_file.stat().st_size
                        meta = audio_file.with_suffix(".meta.json")
                        if meta.exists():
                            total_bytes += meta.stat().st_size
                        count += 1
                    except OSError:
                        pass
            return {
                "count": count,
                "size_bytes": total_bytes,
                "size_mb": round(total_bytes / (1024 * 1024), 2),
                "max_mb": round(self.max_bytes / (1024 * 1024), 1),
                "cache_dir": str(self.cache_dir),
            }

    def clear(self) -> Dict[str, Any]:
        """清空全部缓存文件，返回清理数量。"""
        with self._lock:
            removed = 0
            if self.cache_dir.exists():
                for p in list(self.cache_dir.rglob("*")):
                    if p.is_file():
                        try:
                            p.unlink()
                            removed += 1
                        except OSError:
                            pass
            return {"removed_files": removed, "stats": {"count": 0, "size_bytes": 0, "size_mb": 0.0}}


segment_cache = SegmentCache()
