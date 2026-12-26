"""V3.0：本地开源 HTTP 引擎适配器（IndexTTS / CosyVoice / 自定义模板）。"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..bgm import probe_duration_ms
from .base import BaseTTSEngine, EngineCapabilities, EngineError


def _build_local_payload(
    preset: str,
    text: str,
    voice_id: str,
    rate: float,
    reference_audio: Optional[Path],
    reference_text: Optional[str],
    body_template: str = "",
) -> Dict[str, Any]:
    import json

    preset_low = (preset or "indextts").lower()
    if preset_low == "custom" and (body_template or "").strip():
        try:
            tpl = json.loads(body_template)
            if isinstance(tpl, dict):
                mapping = {
                    "{text}": text,
                    "{voice}": voice_id,
                    "{speed}": round(float(rate or 1.0), 3),
                    "{reference_audio}": str(reference_audio) if reference_audio else "",
                    "{reference_text}": reference_text or "",
                }

                def _subst(val: Any) -> Any:
                    if isinstance(val, str):
                        if val in mapping:
                            return mapping[val]
                        out = val
                        for k, v in mapping.items():
                            if k in out:
                                out = out.replace(k, str(v))
                        return out
                    if isinstance(val, dict):
                        return {k: _subst(v) for k, v in val.items()}
                    if isinstance(val, list):
                        return [_subst(x) for x in val]
                    return val

                return _subst(tpl)
        except ValueError:
            pass
    if preset_low == "cosyvoice":
        payload: Dict[str, Any] = {
            "tts_text": text,
            "speaker": voice_id,
            "speed": round(float(rate or 1.0), 3),
        }
        if reference_audio:
            payload["prompt_wav"] = str(reference_audio)
        if reference_text:
            payload["prompt_text"] = reference_text
        return payload
    # 默认 IndexTTS / 通用 JSON 协议
    payload = {
        "text": text,
        "voice": voice_id,
        "speed": round(float(rate or 1.0), 3),
    }
    if reference_audio:
        payload["reference_audio"] = str(reference_audio)
    if reference_text:
        payload["reference_text"] = reference_text
    return payload


class LocalHTTPTTSServiceEngine(BaseTTSEngine):
    engine_id = "local_http"
    display_name = "本地开源 HTTP 引擎"
    description = "接入本机或内网 GPU 启动的 IndexTTS / CosyVoice / 自定义 API，支持参考干声克隆。"
    capabilities = EngineCapabilities(
        offline=True,
        supports_voice_cloning=True,
        supports_word_boundary=False,
        supports_rate=True,
        supports_pitch=False,
        supports_volume=False,
        max_concurrency=1,
    )

    async def health_check(self, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        import httpx

        c = dict(cfg or {})
        base_url = str(c.get("base_url") or "").strip().rstrip("/")
        if not base_url:
            return {"ok": False, "error": "尚未填写本地服务地址。", "latency_ms": 0, "engine_id": self.engine_id}
        started = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=6.0) as client:
                resp = await client.get(f"{base_url}/health")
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
                "error": f"本地服务未启动或不可达：{exc}",
                "latency_ms": int((time.monotonic() - started) * 1000),
                "engine_id": self.engine_id,
            }

    async def list_voices(self, cfg: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        from ..voice_cloning import voice_cloning_manager

        return voice_cloning_manager.list_dicts()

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
            raise EngineError("尚未配置本地开源引擎服务地址。", 400)
        endpoint = "/" + str(c.get("endpoint") or "/tts").lstrip("/")
        preset = str(c.get("preset") or "indextts")
        timeout = float(c.get("timeout_seconds") or 120.0)
        headers = {"Content-Type": "application/json"}
        api_key = str(c.get("api_key") or "").strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        payload = _build_local_payload(
            preset,
            text,
            voice_id,
            rate,
            reference_audio,
            reference_text,
            body_template=str(c.get("body_template") or ""),
        )
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
                resp = await client.post(f"{base_url}{endpoint}", json=payload)
                if resp.status_code >= 400:
                    raise EngineError(f"本地引擎返回 {resp.status_code}：{resp.text[:180]}")
                if len(resp.content) < 128:
                    raise EngineError("本地引擎返回的音频数据过短。")
                dest.write_bytes(resp.content)
        except EngineError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngineError(f"调用本地开源引擎失败：{exc}") from exc

        raw_ms = probe_duration_ms(dest)
        events = _derive_events_from_text(text, raw_ms) if collect_timing and raw_ms > 0 else []
        return SynthesisResult(path=dest, events=events, raw_duration_ms=raw_ms, text=text)
