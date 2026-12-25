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

__all__ = [
    "BaseTTSEngine",
    "EngineCapabilities",
    "EngineError",
    "EngineRegistry",
    "engine_registry",
    "load_engine_settings",
    "public_engine_config",
    "set_active_engine",
    "update_engine_config",
]
