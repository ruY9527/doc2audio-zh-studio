"""V3.3.0 轻量音效库（SFX）与片头片尾（Intro/Outro Jingles）管理。

- 内置 8 个纯程序合成的免版权清脆音效（24kHz 单声道 16-bit WAV），零外部素材依赖；
- 支持用户上传自定义音效（≤5MB）与片头/片尾音频（≤20MB），全部存储在 ``DATA_DIR`` 下。
"""
from __future__ import annotations

import json
import math
import random
import struct
import time
import uuid
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import config

SFX_DIR: Path = config.DATA_DIR / "sfx"
BUILTIN_SFX_DIR: Path = SFX_DIR / "_builtin"
CUSTOM_SFX_DIR: Path = SFX_DIR / "custom"
CUSTOM_SFX_INDEX: Path = SFX_DIR / "custom_index.json"

JINGLES_DIR: Path = config.DATA_DIR / "jingles"
JINGLES_INDEX: Path = JINGLES_DIR / "index.json"

ALLOWED_AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".ogg", ".flac"}
MAX_SFX_BYTES = 5 * 1024 * 1024
MAX_JINGLE_BYTES = 20 * 1024 * 1024

BUILTIN_SFX_SPECS: List[Dict[str, Any]] = [
    {"id": "chime", "name": "叮咚", "aliases": ["叮咚", "提示音", "chime", "ding"], "desc": "清脆双音提示"},
    {"id": "page", "name": "翻页", "aliases": ["翻页", "纸张", "page", "flip"], "desc": "柔和书页翻动声"},
    {"id": "whoosh", "name": "转场", "aliases": ["转场", "切换", "whoosh", "swoosh"], "desc": "平滑频率扫频转场"},
    {"id": "success", "name": "成功", "aliases": ["成功", "完成", "success", "ok"], "desc": "三音上行轻快和弦"},
    {"id": "pop", "name": "气泡", "aliases": ["气泡", "弹出", "pop", "bubble"], "desc": "轻巧短促气泡音"},
    {"id": "bell", "name": "钟声", "aliases": ["钟声", "章节", "bell", "gong"], "desc": "舒缓章节分隔钟声"},
    {"id": "drop", "name": "水滴", "aliases": ["水滴", "滴答", "drop", "water"], "desc": "清亮水滴回响"},
    {"id": "alert", "name": "提醒", "aliases": ["提醒", "警示", "alert", "beep"], "desc": "双短促重点提醒"},
]


def _write_wav(path: Path, samples: List[float], sample_rate: int = 24000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        packed = bytearray()
        for s in samples:
            val = max(-0.95, min(0.95, float(s)))
            packed.extend(struct.pack("<h", int(val * 32767)))
        wf.writeframes(bytes(packed))


def _synth_builtin_samples(sfx_id: str, sr: int = 24000) -> List[float]:
    if sfx_id == "chime":
        n = int(sr * 0.55)
        out = [0.0] * n
        for i in range(n):
            t = i / sr
            v = 0.0
            if t < 0.30:
                env = math.exp(-t * 10.0) * min(1.0, t / 0.008)
                v += 0.45 * env * math.sin(2 * math.pi * 880 * t)
            if t >= 0.14:
                t2 = t - 0.14
                env2 = math.exp(-t2 * 7.5) * min(1.0, t2 / 0.008)
                v += 0.45 * env2 * math.sin(2 * math.pi * 1174.66 * t2)
            out[i] = v
        return out

    if sfx_id == "page":
        n = int(sr * 0.32)
        rng = random.Random(42)
        prev = 0.0
        out = []
        for i in range(n):
            t = i / sr
            env = math.sin(math.pi * (t / 0.32)) ** 1.4
            noise = rng.uniform(-1.0, 1.0)
            hp = noise - 0.72 * prev
            prev = noise
            out.append(0.28 * env * hp)
        return out

    if sfx_id == "whoosh":
        n = int(sr * 0.42)
        rng = random.Random(99)
        phase = 0.0
        out = []
        for i in range(n):
            t = i / sr
            frac = t / 0.42
            env = math.sin(math.pi * frac) ** 1.3
            freq = 180 + 720 * math.sin(math.pi * frac)
            phase += 2 * math.pi * freq / sr
            tone = 0.22 * math.sin(phase) + 0.14 * rng.uniform(-1.0, 1.0)
            out.append(env * tone)
        return out

    if sfx_id == "success":
        notes = [(0.0, 523.25), (0.11, 659.25), (0.22, 783.99)]
        n = int(sr * 0.62)
        out = [0.0] * n
        for i in range(n):
            t = i / sr
            v = 0.0
            for start, freq in notes:
                if t >= start:
                    dt = t - start
                    env = math.exp(-dt * 7.5) * min(1.0, dt / 0.008)
                    v += 0.30 * env * math.sin(2 * math.pi * freq * dt)
            out[i] = v
        return out

    if sfx_id == "pop":
        n = int(sr * 0.14)
        phase = 0.0
        out = []
        for i in range(n):
            t = i / sr
            env = math.exp(-t * 28.0) * min(1.0, t / 0.004)
            freq = 320 + 520 * (t / 0.14)
            phase += 2 * math.pi * freq / sr
            out.append(0.55 * env * math.sin(phase))
        return out

    if sfx_id == "bell":
        n = int(sr * 0.95)
        out = []
        for i in range(n):
            t = i / sr
            env = math.exp(-t * 3.6) * min(1.0, t / 0.01)
            v = (
                0.36 * math.sin(2 * math.pi * 528 * t)
                + 0.16 * math.sin(2 * math.pi * 1056 * t)
                + 0.08 * math.sin(2 * math.pi * 1584 * t)
            )
            out.append(env * v)
        return out

    if sfx_id == "drop":
        n = int(sr * 0.22)
        phase = 0.0
        out = []
        for i in range(n):
            t = i / sr
            env = math.exp(-t * 16.0) * min(1.0, t / 0.005)
            freq = 600 + 850 * ((t / 0.22) ** 1.6)
            phase += 2 * math.pi * freq / sr
            out.append(0.45 * env * math.sin(phase))
        return out

    # alert
    n = int(sr * 0.42)
    out = [0.0] * n
    for i in range(n):
        t = i / sr
        v = 0.0
        for st in (0.0, 0.18):
            if st <= t < st + 0.12:
                dt = t - st
                env = min(1.0, dt / 0.006) * min(1.0, (0.12 - dt) / 0.01)
                v += 0.36 * env * math.sin(2 * math.pi * 920 * dt)
        out[i] = v
    return out


def ensure_builtin_sfx(sfx_id: str) -> Optional[Path]:
    valid_ids = {s["id"] for s in BUILTIN_SFX_SPECS}
    if sfx_id not in valid_ids:
        return None
    target = BUILTIN_SFX_DIR / f"{sfx_id}.wav"
    if not target.exists() or target.stat().st_size < 200:
        _write_wav(target, _synth_builtin_samples(sfx_id))
    return target


def _load_json_list(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_json_list(path: Path, items: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


def list_sfx() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for spec in BUILTIN_SFX_SPECS:
        out.append(
            {
                "id": spec["id"],
                "name": spec["name"],
                "desc": spec["desc"],
                "builtin": True,
                "tag": f"[音效:{spec['name']}]",
            }
        )
    for item in _load_json_list(CUSTOM_SFX_INDEX):
        p = CUSTOM_SFX_DIR / str(item.get("filename") or "")
        if p.exists():
            out.append(
                {
                    "id": item["id"],
                    "name": item["name"],
                    "desc": "自定义音效",
                    "builtin": False,
                    "tag": f"[音效:{item['name']}]",
                }
            )
    return out


def resolve_sfx_path(token: str) -> Optional[Path]:
    """根据名称、别名或 ID 解析音效文件路径。"""
    key = (token or "").strip().lower()
    if not key:
        return None
    for spec in BUILTIN_SFX_SPECS:
        if key == spec["id"].lower() or key == spec["name"].lower() or key in [a.lower() for a in spec["aliases"]]:
            return ensure_builtin_sfx(spec["id"])
    for item in _load_json_list(CUSTOM_SFX_INDEX):
        if key in (str(item.get("id", "")).lower(), str(item.get("name", "")).lower()):
            p = CUSTOM_SFX_DIR / str(item.get("filename") or "")
            if p.exists():
                return p
    return None


def save_custom_sfx(name: str, filename: str, data: bytes) -> Dict[str, Any]:
    if len(data) > MAX_SFX_BYTES:
        raise ValueError("自定义音效文件请控制在 5MB 以内。")
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_AUDIO_EXTS:
        raise ValueError("音效仅支持 MP3 / WAV / M4A / OGG / FLAC 格式。")
    clean_name = (name or Path(filename).stem or "自定义音效").strip()[:24]
    sfx_id = "sfx_" + uuid.uuid4().hex[:8]
    saved_name = f"{sfx_id}{ext}"
    CUSTOM_SFX_DIR.mkdir(parents=True, exist_ok=True)
    (CUSTOM_SFX_DIR / saved_name).write_bytes(data)
    items = _load_json_list(CUSTOM_SFX_INDEX)
    record = {"id": sfx_id, "name": clean_name, "filename": saved_name, "created_at": time.time()}
    items.append(record)
    _save_json_list(CUSTOM_SFX_INDEX, items)
    return {"id": sfx_id, "name": clean_name, "desc": "自定义音效", "builtin": False, "tag": f"[音效:{clean_name}]"}


def delete_custom_sfx(sfx_id: str) -> bool:
    items = _load_json_list(CUSTOM_SFX_INDEX)
    kept = []
    deleted = False
    for it in items:
        if it.get("id") == sfx_id:
            p = CUSTOM_SFX_DIR / str(it.get("filename") or "")
            p.unlink(missing_ok=True)
            deleted = True
        else:
            kept.append(it)
    if deleted:
        _save_json_list(CUSTOM_SFX_INDEX, kept)
    return deleted


# ---------------------------------------------------------------------------
# 片头 / 片尾（Intro / Outro Jingles）
# ---------------------------------------------------------------------------
def list_jingles() -> List[Dict[str, Any]]:
    out = []
    for item in _load_json_list(JINGLES_INDEX):
        p = JINGLES_DIR / str(item.get("filename") or "")
        if p.exists():
            out.append(
                {
                    "id": item["id"],
                    "name": item["name"],
                    "filename": item["filename"],
                    "size_kb": round(p.stat().st_size / 1024, 1),
                }
            )
    return out


def resolve_jingle_path(jingle_id: Optional[str]) -> Optional[Path]:
    if not jingle_id:
        return None
    for item in _load_json_list(JINGLES_INDEX):
        if item.get("id") == jingle_id:
            p = JINGLES_DIR / str(item.get("filename") or "")
            if p.exists():
                return p
    return None


def save_jingle(name: str, filename: str, data: bytes) -> Dict[str, Any]:
    if len(data) > MAX_JINGLE_BYTES:
        raise ValueError("片头/片尾音频请控制在 20MB 以内。")
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_AUDIO_EXTS:
        raise ValueError("仅支持 MP3 / WAV / M4A / OGG / FLAC 格式。")
    clean_name = (name or Path(filename).stem or "片头片尾").strip()[:32]
    jid = "jng_" + uuid.uuid4().hex[:8]
    saved_name = f"{jid}{ext}"
    JINGLES_DIR.mkdir(parents=True, exist_ok=True)
    (JINGLES_DIR / saved_name).write_bytes(data)
    items = _load_json_list(JINGLES_INDEX)
    items.append({"id": jid, "name": clean_name, "filename": saved_name, "created_at": time.time()})
    _save_json_list(JINGLES_INDEX, items)
    return {"id": jid, "name": clean_name, "filename": saved_name, "size_kb": round(len(data) / 1024, 1)}


def delete_jingle(jingle_id: str) -> bool:
    items = _load_json_list(JINGLES_INDEX)
    kept = []
    deleted = False
    for it in items:
        if it.get("id") == jingle_id:
            (JINGLES_DIR / str(it.get("filename") or "")).unlink(missing_ok=True)
            deleted = True
        else:
            kept.append(it)
    if deleted:
        _save_json_list(JINGLES_INDEX, kept)
    return deleted
