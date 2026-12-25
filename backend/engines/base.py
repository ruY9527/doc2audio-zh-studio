"""V3.0：可插拔 TTS 引擎统一契约。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class EngineCapabilities:
    offline: bool = False
    supports_voice_cloning: bool = False
    supports_word_boundary: bool = False
    supports_rate: bool = True
    supports_pitch: bool = False
    supports_volume: bool = False
    max_concurrency: int = 4

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class EngineError(Exception):
    """引擎配置或调用异常，message 面向用户展示。"""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class BaseTTSEngine(ABC):
    """所有语音合成引擎插件必须实现的抽象基类。"""

    engine_id: str = ""
    display_name: str = ""
    description: str = ""
    capabilities: EngineCapabilities = EngineCapabilities()

    @abstractmethod
    async def health_check(self, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """探测引擎连通性与延迟，返回含 ``ok`` 与 ``latency_ms`` 的字典。"""

    @abstractmethod
    async def list_voices(self, cfg: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """返回当前引擎可用音色列表。"""

    @abstractmethod
    async def synthesize_segment(
        self,
        text: str,
        voice_id: str,
        dest: Path,
        *,
        rate: float = 1.0,
        volume: str = "+0%",
        pitch: str = "+0Hz",
        reference_audio: Optional[Path] = None,
        reference_text: Optional[str] = None,
        collect_timing: bool = False,
        cfg: Optional[Dict[str, Any]] = None,
    ) -> Any:
        """把单段文本合成到 ``dest``，返回 ``tts_engine.SynthesisResult``。"""

    def metadata(self, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return {
            "id": self.engine_id,
            "name": self.display_name,
            "description": self.description,
            "capabilities": self.capabilities.to_dict(),
        }
