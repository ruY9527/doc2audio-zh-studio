"""V3.0：OpenAI TTS / 兼容 `/v1/audio/speech` 引擎适配器。

可对接 OpenAI 官方 TTS、本地 Kokoro-FastAPI、Qwen3-TTS Server、硅基流动等。
不引入 openai SDK，直接复用项目既有 httpx 与内置 ffmpeg。
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..bgm import probe_duration_ms
from .base import BaseTTSEngine, EngineCapabilities, EngineError


class OpenAICompatTTSEngine(BaseTTSEngine):
    engine_id = "openai_compat"
    display_name = "OpenAI 兼容 TTS"
    description = "对接任意兼容 /v1/audio/speech 的云端或本地服务（Kokoro / Qwen3-TTS 等）。"
    capabilities = EngineCapabilities(
        offline=True,
        supports_voice_cloning=False,
        supports_word_boundary=False,
        supports_rate=True,
        supports_pitch=False,
        supports_volume=False,
        max_concurrency=2,
    )

    async def health_check(self, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        import httpx

        c = dict(cfg or {})
        base_url = str(c.get("base_url") or "").strip().rstrip("/")
        if not base_url:
            return {"ok": False, "error": "尚未填写服务地址。", "latency_ms": 0, "engine_id": self.engine_id}
        headers = {}
        api_key = str(c.get("api_key") or "").strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        started = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=8.0, headers=headers) as client:
                resp = await client.get(f"{base_url}/models")
                ok = resp.status_code < 500
                return {
                    "ok": ok,
                    "status_code": resp.status_code,
                    "latency_ms": int((time.monotonic() - started) * 1000),
                    "engine_id": self.engine_id,
                    "error": "" if ok else f"服务返回 {resp.status_code}",
                }
        except Exception as exc:  # noqa: BLE001
            return {
                "ok": False,
                "error": f"连接失败：{exc}",
                "latency_ms": int((time.monotonic() - started) * 1000),
                "engine_id": self.engine_id,
            }

    async def list_voices(self, cfg: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        c = dict(cfg or {})
        default_voice = str(c.get("default_voice") or "zf_xiaoxiao")
        return [
            {
                "id": default_voice,
                "name": default_voice,
                "gender": "neutral",
                "gender_label": "自定义",
                "description": "当前 OpenAI 兼容引擎默认音色",
            }
        ]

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
        import httpx

        from ..tts_engine import SynthesisResult, _derive_events_from_text

        c = dict(cfg or {})
        base_url = str(c.get("base_url") or "").strip().rstrip("/")
        if not base_url:
            raise EngineError("尚未配置 OpenAI 兼容 TTS 服务地址。", 400)
        model = str(c.get("model") or "kokoro").strip()
        voice = str(voice_id or c.get("default_voice") or "zf_xiaoxiao").strip()
        timeout = float(c.get("timeout_seconds") or 90.0)
        headers = {"Content-Type": "application/json"}
        api_key = str(c.get("api_key") or "").strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        payload = {
            "model": model,
            "input": text,
            "voice": voice,
            "speed": max(0.25, min(4.0, float(rate or 1.0))),
            "response_format": "mp3",
        }
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
                resp = await client.post(f"{base_url}/audio/speech", json=payload)
                if resp.status_code >= 400:
                    raise EngineError(f"OpenAI 兼容 TTS 返回 {resp.status_code}：{resp.text[:180]}")
                if len(resp.content) < 128:
                    raise EngineError("语音服务返回的音频数据过短。")
                dest.write_bytes(resp.content)
        except EngineError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngineError(f"调用 OpenAI 兼容 TTS 失败：{exc}") from exc

        raw_ms = probe_duration_ms(dest)
        events = _derive_events_from_text(text, raw_ms) if collect_timing and raw_ms > 0 else []
        return SynthesisResult(path=dest, events=events, raw_duration_ms=raw_ms, text=text)
