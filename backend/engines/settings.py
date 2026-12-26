"""V3.0：语音引擎配置持久化（原子写入 + API Key 严格脱敏）。"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict

from .. import config

_lock = threading.RLock()

DEFAULT_ENGINE_CONFIGS: Dict[str, Dict[str, Any]] = {
    "edge": {
        "concurrency": config.CONCURRENCY,
    },
    "openai_compat": {
        "base_url": "http://127.0.0.1:8880/v1",
        "model": "kokoro",
        "default_voice": "zf_xiaoxiao",
        "api_key": "",
        "concurrency": 2,
        "timeout_seconds": 90.0,
    },
    "local_http": {
        "preset": "indextts",
        "base_url": "http://127.0.0.1:9880",
        "endpoint": "/tts",
        "api_key": "",
        "concurrency": 1,
        "timeout_seconds": 120.0,
        "response_format": "wav",
        "body_template": "",
    },
}


def mask_api_key(key: Any) -> str:
    raw = str(key or "")
    if not raw:
        return ""
    if "****" in raw:
        return raw
    if len(raw) <= 6:
        return "****"
    return f"{raw[:3]}****{raw[-4:]}"


def is_masked_key(value: Any) -> bool:
    raw = str(value or "")
    return (not raw) or ("*" in raw)


def _settings_path() -> Path:
    return Path(config.ENGINE_SETTINGS_FILE)


def load_engine_settings() -> Dict[str, Any]:
    with _lock:
        path = _settings_path()
        raw: Dict[str, Any] = {}
        if path.exists():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    raw = loaded
            except (OSError, ValueError):
                raw = {}
        active = str(raw.get("active_engine") or config.DEFAULT_TTS_ENGINE).strip() or config.DEFAULT_TTS_ENGINE
        stored_engines = raw.get("engines") if isinstance(raw.get("engines"), dict) else {}
        engines: Dict[str, Dict[str, Any]] = {}
        for eid, defaults in DEFAULT_ENGINE_CONFIGS.items():
            merged = dict(defaults)
            incoming = stored_engines.get(eid)
            if isinstance(incoming, dict):
                merged.update(incoming)
            engines[eid] = merged
        return {"active_engine": active, "engines": engines}


def save_engine_settings(data: Dict[str, Any]) -> Dict[str, Any]:
    with _lock:
        path = _settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix="engine_settings_", suffix=".json", dir=str(path.parent))
        try:
            os.close(fd)
            Path(tmp_name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            Path(tmp_name).replace(path)
        finally:
            try:
                Path(tmp_name).unlink()
            except OSError:
                pass
    return data


def public_engine_config(engine_id: str, cfg: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(cfg or {})
    key = out.pop("api_key", "")
    if "api_key" in (cfg or {}):
        out["has_api_key"] = bool(key)
        out["api_key_masked"] = mask_api_key(key)
    return out


def update_engine_config(engine_id: str, incoming: Dict[str, Any]) -> Dict[str, Any]:
    settings = load_engine_settings()
    if engine_id not in settings["engines"]:
        raise ValueError(f"未知的语音引擎：{engine_id}")
    current = dict(settings["engines"][engine_id])
    for k, v in (incoming or {}).items():
        if k == "api_key":
            if v is not None and not is_masked_key(v):
                current["api_key"] = str(v).strip()
            continue
        if k == "concurrency":
            try:
                current["concurrency"] = max(1, min(16, int(v)))
            except (TypeError, ValueError):
                pass
            continue
        if k == "timeout_seconds":
            try:
                current["timeout_seconds"] = max(5.0, min(600.0, float(v)))
            except (TypeError, ValueError):
                pass
            continue
        if k in ("base_url", "model", "default_voice", "preset", "endpoint", "response_format", "body_template"):
            current[k] = str(v or "").strip()
    settings["engines"][engine_id] = current
    save_engine_settings(settings)
    return public_engine_config(engine_id, current)


def set_active_engine(engine_id: str) -> Dict[str, Any]:
    settings = load_engine_settings()
    if engine_id not in settings["engines"]:
        raise ValueError(f"未知的语音引擎：{engine_id}")
    settings["active_engine"] = engine_id
    save_engine_settings(settings)
    return settings
