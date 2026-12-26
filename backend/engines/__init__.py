"""V3.0：可插拔 TTS 引擎注册表与统一出口。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from .base import BaseTTSEngine, EngineCapabilities, EngineError
from .edge_engine import EdgeTTSEngine
from .local_http_engine import LocalHTTPTTSServiceEngine
from .openai_compat_engine import OpenAICompatTTSEngine
from .settings import (
    load_engine_settings,
    public_engine_config,
    set_active_engine,
    update_engine_config,
)


class EngineRegistry:
    def __init__(self) -> None:
        self._engines: Dict[str, BaseTTSEngine] = {}
        self.register(EdgeTTSEngine())
        self.register(OpenAICompatTTSEngine())
        self.register(LocalHTTPTTSServiceEngine())

    def register(self, engine: BaseTTSEngine) -> None:
        self._engines[engine.engine_id] = engine

    def get(self, engine_id: str) -> Optional[BaseTTSEngine]:
        return self._engines.get(str(engine_id or "").strip())

    def active_id(self) -> str:
        settings = load_engine_settings()
        eid = settings["active_engine"]
        return eid if eid in self._engines else "edge"

    def active(self) -> BaseTTSEngine:
        return self._engines[self.active_id()]

    def list_public(self) -> Dict[str, Any]:
        settings = load_engine_settings()
        active_id = settings["active_engine"] if settings["active_engine"] in self._engines else "edge"
        items: List[Dict[str, Any]] = []
        for eid, engine in self._engines.items():
            cfg = settings["engines"].get(eid, {})
            meta = engine.metadata(cfg)
            meta["active"] = eid == active_id
            meta["config"] = public_engine_config(eid, cfg)
            items.append(meta)
        return {
            "active_engine": active_id,
            "engines": items,
        }


engine_registry = EngineRegistry()


def is_valid_voice(voice_id: str) -> bool:
    """V3.1：校验音色是否合法（内置 Edge 音色 / 当前引擎默认音色 / 本地克隆音色）。"""
    from .. import config

    vid = str(voice_id or "").strip()
    if not vid:
        return False
    if vid in config.VOICE_MAP or vid in config.EXTRA_VOICE_MAP:
        return True
    settings = load_engine_settings()
    active_id = settings["active_engine"]
    active_cfg = settings["engines"].get(active_id, {})
    if active_id == "openai_compat" and vid == str(active_cfg.get("default_voice") or "").strip():
        return True
    try:
        from ..voice_cloning import voice_cloning_manager

        if voice_cloning_manager.get(vid) is not None:
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


__all__ = [
    "BaseTTSEngine",
    "EngineCapabilities",
    "EngineError",
    "EngineRegistry",
    "engine_registry",
    "is_valid_voice",
    "load_engine_settings",
    "public_engine_config",
    "set_active_engine",
    "update_engine_config",
]
