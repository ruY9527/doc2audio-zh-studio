"""edge-tts 异步并发合成、重试、时间戳采集、试听缓存。

V2.0 新增：
- ``synthesize_to_file`` 在合成过程中同步收集 WordBoundary / SentenceBoundary
  边界事件，供字幕模块做毫秒级对齐；无边界事件时由调用方降级兜底。
- ``synthesize_segments`` 每个条目自带 voice_id / rate / volume / pitch，
  一条时间轴即可完成多角色混读。
"""
from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence

import edge_tts

from . import config
from .config import (
    MAX_RETRY,
    RETRY_BASE_DELAY,
    clamp_rate,
    clamp_volume,
    pitch_to_str,
    rate_to_percent,
    volume_to_str,
)


class TTSError(Exception):
    """合成失败，message 面向用户。"""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class SynthesisCancelled(Exception):
    """任务被用户取消。"""


# ---------------------------------------------------------------------------
# 边界事件
# ---------------------------------------------------------------------------
@dataclass
class BoundaryEvent:
    """一条边界事件：块内相对时间（合成音频原始时间轴）。"""

    offset_ms: int
    duration_ms: int
    text: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "offset_ms": self.offset_ms,
            "duration_ms": self.duration_ms,
            "text": self.text,
        }


@dataclass
class SynthesisResult:
    """合成结果：文件路径 + 边界事件 + 原始音频总时长。"""

    path: Path
    events: List[BoundaryEvent] = field(default_factory=list)
    raw_duration_ms: int = 0
    text: str = ""

    # --- 让旧代码可以直接当 Path 用 -------------------------------------------
    def __fspath__(self) -> str:
        return str(self.path)

    def __str__(self) -> str:
        return str(self.path)

    def __repr__(self) -> str:
        return f"SynthesisResult({self.path!r}, events={len(self.events)})"

    def exists(self) -> bool:
        return self.path.exists()

    def stat(self):
        return self.path.stat()

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def stem(self) -> str:
        return self.path.stem

    @property
    def suffix(self) -> str:
        return self.path.suffix

    def to_dict(self) -> Dict[str, Any]:
        return {
            "path": str(self.path),
            "raw_duration_ms": self.raw_duration_ms,
            "text": self.text,
            "events": [e.to_dict() for e in self.events],
        }


_PUNCT_SENT_RE = re.compile(r"[^。！？!?…；;]+[。！？!?…；;]*|[^。！？!?…；;]+")


def _derive_events_from_text(text: str, total_ms: int) -> List[BoundaryEvent]:
    """无边界事件时的降级兜底：按标点切句 + 字符比例分配时间。"""
    body = (text or "").strip()
    if not body or total_ms <= 0:
        return []
    pieces = [p.strip() for p in _PUNCT_SENT_RE.findall(body) if p.strip()]
    if not pieces:
        return []
    total_chars = sum(len(p) for p in pieces) or len(pieces)
    events: List[BoundaryEvent] = []
    cursor = 0
    for i, piece in enumerate(pieces):
        if i == len(pieces) - 1:
            piece_end = total_ms
        else:
            share = total_ms * len(piece) / total_chars
            piece_end = cursor + max(1, int(round(share)))
        if piece_end <= cursor:
            piece_end = cursor + 1
        events.append(
            BoundaryEvent(
                offset_ms=cursor,
                duration_ms=piece_end - cursor,
                text=piece,
            )
        )
        cursor = piece_end
    return events


async def synthesize_to_file(
    text: str,
    voice_id: str,
    dest: Path,
    *,
    rate: str = "+0%",
    volume: str = "+0%",
    pitch: str = "+0Hz",
    max_retry: int = MAX_RETRY,
    collect_timing: bool = False,
) -> SynthesisResult:
    """把一段文本合成到指定 mp3 文件，带指数退避重试。

    ``collect_timing=True`` 时同步收集边界事件（字幕用），返回
    ``SynthesisResult``；否则只关心文件本身，事件列表为空。
    """
    text = (text or "").strip()
    if not text:
        raise TTSError("存在空的语音片段，无法合成。")

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)

    last_error: Optional[Exception] = None
    for attempt in range(1, max_retry + 1):
        try:
            buffer = bytearray()
            events: List[BoundaryEvent] = []
            last_end_ms = 0
            communicate = edge_tts.Communicate(
                text,
                voice_id,
                rate=rate,
                volume=volume,
                pitch=pitch,
            )
            async for chunk in communicate.stream():
                ctype = chunk.get("type")
                if ctype == "audio" and chunk.get("data"):
                    buffer.extend(chunk["data"])
                elif collect_timing and ctype in ("WordBoundary", "SentenceBoundary"):
                    offset = int(chunk.get("offset") or 0) // 10000
                    duration = int(chunk.get("duration") or 0) // 10000
                    word = str(chunk.get("text") or "")
                    if not word:
                        continue
                    if events and ctype == "WordBoundary" and events[-1].text:
                        # 逐字事件合并成句子级：同一句内的连续词累加
                        pass
                    events.append(
                        BoundaryEvent(
                            offset_ms=offset,
                            duration_ms=duration,
                            text=word,
                        )
                    )
                    last_end_ms = max(last_end_ms, offset + duration)
            if len(buffer) < 1024:
                raise TTSError("语音服务返回的音频数据过短，可能是网络中断。")
            dest.write_bytes(bytes(buffer))
            raw_ms = last_end_ms
            if collect_timing and not events:
                events = []
            return SynthesisResult(
                path=dest,
                events=events,
                raw_duration_ms=raw_ms,
                text=text,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - 网络类异常统一重试
            last_error = exc
            if attempt >= max_retry:
                break
            await asyncio.sleep(RETRY_BASE_DELAY * (2 ** (attempt - 1)))

    raise TTSError(
        f"语音合成失败（已重试 {max_retry} 次）：{last_error}. "
        "请检查网络连接是否可访问微软语音服务后重试。"
    )


# ---------------------------------------------------------------------------
# 批量并发合成
# ---------------------------------------------------------------------------
ProgressCb = Callable[[int, int], Awaitable[None]]


@dataclass
class SegmentJob:
    """一次待合成的语音块，自带完整发声参数。"""

    idx: int
    text: str
    voice_id: Optional[str] = None
    rate: float = 1.0
    volume: str = "+0%"
    pitch: str = "+0Hz"


def _normalize_job(
    item: Any, default_voice: str, default_rate: float
) -> SegmentJob:
    """兼容 V1.0 的 ``(idx, text)`` 元组与 V2.0 的 ``SegmentJob``。"""
    if isinstance(item, SegmentJob):
        job = item
    elif isinstance(item, dict):
        job = SegmentJob(
            idx=int(item.get("idx", 0)),
            text=str(item.get("text") or ""),
            voice_id=item.get("voice_id"),
            rate=float(item.get("rate") or default_rate),
            volume=str(item.get("volume") or "+0%"),
            pitch=str(item.get("pitch") or "+0Hz"),
        )
    else:
        seq = list(item)
        idx = int(seq[0])
        text = str(seq[1])
        voice = seq[2] if len(seq) > 2 else None
        rate = float(seq[3]) if len(seq) > 3 and seq[3] is not None else default_rate
        volume = str(seq[4]) if len(seq) > 4 and seq[4] else "+0%"
        pitch = str(seq[5]) if len(seq) > 5 and seq[5] else "+0Hz"
        job = SegmentJob(idx=idx, text=text, voice_id=voice, rate=rate, volume=volume, pitch=pitch)

    if not job.voice_id:
        job.voice_id = default_voice
    job.rate = clamp_rate(job.rate if job.rate else default_rate, default_rate)
    job.volume = volume_to_str(job.volume)
    job.pitch = pitch_to_str(job.pitch)
    return job


async def synthesize_segments(
    items: Sequence[Any],
    voice_id: str,
    out_dir: Path,
    *,
    rate: float = 1.0,
    concurrency: int = config.CONCURRENCY,
    on_progress: Optional[ProgressCb] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    collect_timing: bool = False,
    use_cache: bool = True,
    cache_stats_out: Optional[Dict[str, int]] = None,
) -> Dict[int, SynthesisResult]:
    """受控并发合成多段文本，返回 ``{segment_idx: SynthesisResult}``。

    V3.3.0：默认开启段落级内容寻址缓存（``use_cache=True``），命中缓存的段落
    直接复用音频与 WordBoundary 边界事件，仅对改动段落调用语音引擎。
    """
    from .engines import engine_registry, load_engine_settings
    from .segment_cache import compute_segment_key, segment_cache
    from .voice_cloning import voice_cloning_manager

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    engine_settings = load_engine_settings()
    active_id = engine_registry.active_id()
    active_engine = engine_registry.active()
    engine_cfg = engine_settings["engines"].get(active_id, {})
    cfg_conc = int(engine_cfg.get("concurrency") or concurrency or 1)
    effective_concurrency = max(1, min(int(concurrency), cfg_conc)) if active_id != "edge" else max(1, int(concurrency))
    model_fp = str(engine_cfg.get("model") or engine_cfg.get("preset") or "")

    semaphore = asyncio.Semaphore(effective_concurrency)
    results: Dict[int, SynthesisResult] = {}
    total = len(items)
    done = 0
    cache_hits = 0
    done_lock = asyncio.Lock()

    async def worker(job: SegmentJob) -> None:
        nonlocal done, cache_hits
        if cancel_check and cancel_check():
            raise SynthesisCancelled()
        dest = out_dir / f"seg_{job.idx:05d}.mp3"
        effective_rate = job.rate if job.rate else rate
        target_voice = job.voice_id or voice_id

        ref_audio: Optional[Path] = None
        ref_text: Optional[str] = None
        if active_id != "edge":
            cloned = voice_cloning_manager.resolve_by_name_or_id(target_voice)
            if cloned:
                ref_audio = voice_cloning_manager.sample_path(str(cloned.get("id") or ""))
                ref_text = str(cloned.get("prompt_text") or "") or None

        cache_key = ""
        if use_cache:
            cache_key = compute_segment_key(
                engine_id=active_id,
                voice_id=target_voice,
                rate=effective_rate,
                volume=job.volume,
                pitch=job.pitch,
                text=job.text,
                ref_audio_path=ref_audio,
                ref_text=ref_text or "",
                extra=model_fp,
            )
            cached_meta = segment_cache.get(cache_key, dest)
            if cached_meta is not None:
                cached_events = [
                    BoundaryEvent(
                        offset_ms=int(e.get("offset_ms") or 0),
                        duration_ms=int(e.get("duration_ms") or 0),
                        text=str(e.get("text") or ""),
                    )
                    for e in (cached_meta.get("events") or [])
                ]
                results[job.idx] = SynthesisResult(
                    path=dest,
                    events=cached_events if collect_timing else [],
                    raw_duration_ms=int(cached_meta.get("raw_duration_ms") or 0),
                    text=job.text,
                )
                async with done_lock:
                    done += 1
                    cache_hits += 1
                    current = done
                if on_progress is not None:
                    await on_progress(current, total)
                return

        async with semaphore:
            if cancel_check and cancel_check():
                raise SynthesisCancelled()
            if active_id == "edge":
                result = await synthesize_to_file(
                    job.text,
                    target_voice,
                    dest,
                    rate=rate_to_percent(effective_rate),
                    volume=job.volume,
                    pitch=job.pitch,
                    collect_timing=collect_timing,
                )
            else:
                result = await active_engine.synthesize_segment(
                    job.text,
                    target_voice,
                    dest,
                    rate=effective_rate,
                    volume=job.volume,
                    pitch=job.pitch,
                    reference_audio=ref_audio,
                    reference_text=ref_text,
                    collect_timing=collect_timing,
                    cfg=engine_cfg,
                )
            if use_cache and cache_key:
                segment_cache.put(
                    cache_key,
                    result.path,
                    [e.to_dict() for e in result.events],
                    result.raw_duration_ms,
                    text=job.text,
                )
            results[job.idx] = result
            async with done_lock:
                done += 1
                current = done
            if on_progress is not None:
                await on_progress(current, total)

    jobs = [_normalize_job(item, voice_id, rate) for item in items]

    tasks = [asyncio.create_task(worker(job)) for job in jobs]
    try:
        await asyncio.gather(*tasks)
    except (SynthesisCancelled, asyncio.CancelledError):
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise SynthesisCancelled()
    except Exception:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise

    if cache_stats_out is not None:
        cache_stats_out["total"] = total
        cache_stats_out["hits"] = cache_hits
        cache_stats_out["misses"] = max(0, total - cache_hits)

    return results


# ---------------------------------------------------------------------------
# 试听缓存
# ---------------------------------------------------------------------------
def _preview_path(voice_id: str) -> Path:
    digest = hashlib.sha1(f"{voice_id}|{config.PREVIEW_TEXT}".encode("utf-8")).hexdigest()[:12]
    safe = voice_id.replace("/", "_")
    return config.PREVIEW_DIR / f"{safe}_{digest}.mp3"


def preview_cache_path(voice_id: str) -> Path:
    return _preview_path(voice_id)


async def get_preview(voice_id: str, *, force: bool = False) -> Path:
    """获取播音员试听音频，首次生成后本地缓存复用。"""
    path = _preview_path(voice_id)
    if path.exists() and path.stat().st_size > 1024 and not force:
        return path

    await synthesize_to_file(config.PREVIEW_TEXT, voice_id, path, rate="+0%")
    return path


async def warm_previews(voice_ids: Sequence[str]) -> None:
    for voice_id in voice_ids:
        try:
            await get_preview(voice_id)
        except Exception:
            continue


async def _probe_audio() -> int:
    """拉取一小段音频字节，用于判断语音服务是否可达。"""
    buffer = bytearray()
    communicate = edge_tts.Communicate("语音服务检测。", config.DEFAULT_VOICE_ID)
    async for chunk in communicate.stream():
        if chunk.get("type") == "audio" and chunk.get("data"):
            buffer.extend(chunk["data"])
            if len(buffer) > 2048:
                break
    return len(buffer)


async def check_service(timeout: float = 8.0) -> Dict[str, Any]:
    """快速校验 edge-tts 可用性（不落盘）。

    使用 ``asyncio.wait_for`` 而不是 3.11+ 才有的 ``asyncio.timeout``，
    以便项目在 Python 3.10 上也能正常运行。
    """
    try:
        size = await asyncio.wait_for(_probe_audio(), timeout=timeout)
        return {"ok": size > 0, "bytes": size}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
