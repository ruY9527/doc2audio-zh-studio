"""edge-tts 异步并发合成、重试、试听缓存。"""
from __future__ import annotations

import asyncio
import hashlib
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence

import edge_tts

from . import config
from .config import MAX_RETRY, RETRY_BASE_DELAY, rate_to_percent


class TTSError(Exception):
    """合成失败，message 面向用户。"""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class SynthesisCancelled(Exception):
    """任务被用户取消。"""


async def synthesize_to_file(
    text: str,
    voice_id: str,
    dest: Path,
    *,
    rate: str = "+0%",
    volume: str = "+0%",
    pitch: str = "+0Hz",
    max_retry: int = MAX_RETRY,
) -> Path:
    """把一段文本合成到指定 mp3 文件，带指数退避重试。"""
    text = (text or "").strip()
    if not text:
        raise TTSError("存在空的语音片段，无法合成。")

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)

    last_error: Optional[Exception] = None
    for attempt in range(1, max_retry + 1):
        try:
            buffer = bytearray()
            communicate = edge_tts.Communicate(
                text,
                voice_id,
                rate=rate,
                volume=volume,
                pitch=pitch,
            )
            async for chunk in communicate.stream():
                if chunk.get("type") == "audio" and chunk.get("data"):
                    buffer.extend(chunk["data"])
            if len(buffer) < 1024:
                raise TTSError("语音服务返回的音频数据过短，可能是网络中断。")
            dest.write_bytes(bytes(buffer))
            return dest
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


ProgressCb = Callable[[int, int], Awaitable[None]]


async def synthesize_segments(
    items: Sequence[tuple[int, str]],
    voice_id: str,
    out_dir: Path,
    *,
    rate: float = 1.0,
    concurrency: int = config.CONCURRENCY,
    on_progress: Optional[ProgressCb] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Dict[int, Path]:
    """受控并发合成多段文本，返回 {segment_idx: 文件路径}。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    semaphore = asyncio.Semaphore(max(1, int(concurrency)))
    results: Dict[int, Path] = {}
    total = len(items)
    done = 0
    done_lock = asyncio.Lock()
    rate_str = rate_to_percent(rate)

    async def worker(idx: int, text: str) -> None:
        nonlocal done
        if cancel_check and cancel_check():
            raise SynthesisCancelled()
        async with semaphore:
            if cancel_check and cancel_check():
                raise SynthesisCancelled()
            dest = out_dir / f"seg_{idx:05d}.mp3"
            await synthesize_to_file(text, voice_id, dest, rate=rate_str)
            results[idx] = dest
            async with done_lock:
                done += 1
                current = done
            if on_progress is not None:
                await on_progress(current, total)

    tasks = [asyncio.create_task(worker(idx, text)) for idx, text in items]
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


async def check_service(timeout: float = 8.0) -> Dict[str, Any]:
    """快速校验 edge-tts 可用性（不落盘）。"""
    try:
        buffer = bytearray()
        communicate = edge_tts.Communicate("语音服务检测。", config.DEFAULT_VOICE_ID)
        async with asyncio.timeout(timeout):  # type: ignore[attr-defined]
            async for chunk in communicate.stream():
                if chunk.get("type") == "audio" and chunk.get("data"):
                    buffer.extend(chunk["data"])
                    if len(buffer) > 2048:
                        break
        return {"ok": len(buffer) > 0, "bytes": len(buffer)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
