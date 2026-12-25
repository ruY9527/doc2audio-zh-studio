"""V3.0：默认引擎 —— 微软 Edge Neural TTS（保持 V1~V2 100% 兼容）。"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .. import config
from .base import BaseTTSEngine, EngineCapabilities


class EdgeTTSEngine(BaseTTSEngine):
    engine_id = "edge"
    display_name = "Edge 神经语音"
    description = "微软在线神经语音，零配置开箱即用，原生返回词级时间戳。"
    capabilities = EngineCapabilities(
        offline=False,
        supports_voice_cloning=False,
        supports_word_boundary=True,
        supports_rate=True,
        supports_pitch=True,
        supports_volume=True,
        max_concurrency=config.CONCURRENCY,
    )

    async def health_check(self, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        from ..tts_engine import check_service

        started = time.monotonic()
        res = await check_service(timeout=8.0)
        res["latency_ms"] = int((time.monotonic() - started) * 1000)
        res["engine_id"] = self.engine_id
        return res

    async def list_voices(self, cfg: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        return [dict(v) for v in config.VOICES]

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
        from ..tts_engine import synthesize_to_file

        return await synthesize_to_file(
            text,
            voice_id,
            dest,
            rate=config.rate_to_percent(rate),
            volume=volume,
            pitch=pitch,
            collect_timing=collect_timing,
        )
