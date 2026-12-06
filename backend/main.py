"""FastAPI 路由、静态资源挂载与 API 定义。"""
from __future__ import annotations

import asyncio
import mimetypes
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config
from .audio_merger import ensure_ffmpeg
from .doc_parser import DocParseError, detect_doc_backend, parse_file, parse_text_input
from .task_manager import (
    STAGE_CANCELLED,
    STAGE_DONE,
    STAGE_FAILED,
    add_history,
    default_filename,
    delete_history,
    load_history,
    sanitize_filename,
    task_manager,
)
from .text_processor import (
    MANUAL_PAUSE_RE,
    build_segments,
    clean_text,
    count_pause_tokens,
    iter_blocks,
    mark_pauses,
    structure_summary,
    text_stats,
)
from .tts_engine import get_preview, preview_cache_path

app = FastAPI(
    title="中文语音工坊 · Doc2Audio",
    description="把中文 Word/文本转成连贯自然、带智能停顿的 MP3 音频。",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# 请求模型
# ---------------------------------------------------------------------------
class CleanTextRequest(BaseModel):
    text: str = ""


class MarkPausesRequest(BaseModel):
    text: str = ""
    auto_pause: bool = True
    pause_profile: Optional[Dict[str, Any]] = None
    preset: Optional[str] = None


class StatsRequest(BaseModel):
    text: str = ""
    rate: float = 1.0
    auto_pause: bool = True
    pause_profile: Optional[Dict[str, Any]] = None


class SynthesizeRequest(BaseModel):
    text: str = ""
    voice_id: str = config.DEFAULT_VOICE_ID
    rate: float = 1.0
    auto_pause: bool = True
    pause_profile: Optional[Dict[str, Any]] = None
    preset: Optional[str] = None
    filename: str = ""
    source_name: str = ""


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------
def _resolve_pause_profile(payload: Any) -> Dict[str, int]:
    preset = getattr(payload, "preset", None)
    overrides = getattr(payload, "pause_profile", None) or {}
    from .config import resolve_pause_profile

    return resolve_pause_profile(preset, overrides)


def _parse_range_header(range_header: str, file_size: int):
    """解析 Range 头，返回 (start, end) 或 None。"""
    if not range_header or not range_header.strip().lower().startswith("bytes="):
        return None
    spec = range_header.strip()[6:].split(",")[0].strip()
    if "-" not in spec:
        return None
    start_s, _, end_s = spec.partition("-")
    try:
        if start_s.strip() == "":
            length = int(end_s)
            if length <= 0:
                return None
            start = max(0, file_size - length)
            end = file_size - 1
        else:
            start = int(start_s)
            end = int(end_s) if end_s.strip() else file_size - 1
    except (ValueError, TypeError):
        return None
    if start < 0:
        start = 0
    end = min(end, file_size - 1)
    if start > end:
        return None
    return start, end


def _content_type(path: Path) -> str:
    if path.suffix.lower() == ".mp3":
        return "audio/mpeg"
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


# ---------------------------------------------------------------------------
# 页面
# ---------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    page = config.FRONTEND_DIR / "index.html"
    if not page.exists():
        return HTMLResponse("<h1>前端页面缺失</h1>", status_code=500)
    return HTMLResponse(page.read_text(encoding="utf-8"))


@app.get("/styles.css")
async def styles() -> FileResponse:
    return FileResponse(config.FRONTEND_DIR / "styles.css", media_type="text/css")


@app.get("/app.js")
async def app_js() -> FileResponse:
    return FileResponse(
        config.FRONTEND_DIR / "app.js", media_type="application/javascript; charset=utf-8"
    )


@app.get("/favicon.ico")
async def favicon() -> Response:
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# 健康检查 / 播音员
# ---------------------------------------------------------------------------
@app.get("/api/health")
async def health() -> Dict[str, Any]:
    ffmpeg_path = None
    ffmpeg_ok = False
    try:
        ffmpeg_path = ensure_ffmpeg()
        ffmpeg_ok = bool(ffmpeg_path and Path(ffmpeg_path).exists())
    except Exception:
        ffmpeg_ok = False

    doc_backend = detect_doc_backend()
    return {
        "status": "ok" if ffmpeg_ok else "degraded",
        "service": "doc2audio-zh-studio",
        "version": "1.0.0",
        "tts": {
            "engine": "edge-tts",
            "online": True,
            "voice_count": len(config.VOICES),
        },
        "ffmpeg": {"ok": ffmpeg_ok, "path": ffmpeg_path, "source": "imageio-ffmpeg"},
        "doc_parser": {
            "docx": True,
            "txt": True,
            "markdown": True,
            "doc": doc_backend["available"],
            "doc_engine": doc_backend["engine"],
            "word": doc_backend["word"],
            "libreoffice": doc_backend["libreoffice"],
        },
        "limits": {
            "max_upload_mb": config.MAX_UPLOAD_BYTES // (1024 * 1024),
            "max_segment_chars": config.MAX_SEGMENT_CHARS,
            "history_limit": config.HISTORY_LIMIT,
        },
    }


@app.get("/api/voices")
async def voices() -> Dict[str, Any]:
    return {
        "voices": config.VOICES,
        "default_female": "zh-CN-XiaoxiaoNeural",
        "default_male": "zh-CN-YunjianNeural",
        "presets": config.PAUSE_PRESETS,
        "pause_limits": config.PAUSE_LIMITS,
    }


@app.get("/api/voices/{voice_id}/preview")
async def voice_preview(voice_id: str):
    voice_id = voice_id.strip()
    if voice_id not in config.VOICE_MAP:
        raise HTTPException(status_code=404, detail="未找到该播音员。")
    try:
        path = await get_preview(voice_id)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"试听音频生成失败：{exc}") from exc
    return FileResponse(
        path,
        media_type="audio/mpeg",
        headers={"Cache-Control": "public, max-age=604800"},
    )


# ---------------------------------------------------------------------------
# 文本处理
# ---------------------------------------------------------------------------
@app.post("/api/parse-file")
async def parse_file_api(file: UploadFile = File(...)) -> Dict[str, Any]:
    filename = file.filename or "upload"
    ext = Path(filename).suffix.lower()
    if ext not in {".doc", ".docx", ".txt", ".md", ".markdown"}:
        raise HTTPException(
            status_code=400,
            detail=f"暂不支持 {ext or '该'} 格式，请上传 .docx / .doc / .txt / .md 文件。",
        )

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="上传的文件为空。")
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"文件超过 {config.MAX_UPLOAD_BYTES // (1024 * 1024)}MB 限制。",
        )

    suffix = ext if ext in {".doc", ".docx"} else ".txt"
    tmp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            delete=False, suffix=suffix, dir=str(config.TMP_DIR)
        ) as tmp:
            tmp.write(data)
            tmp_path = Path(tmp.name)

        parsed = await asyncio.to_thread(parse_file, tmp_path, filename)
    except DocParseError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass

    summary = parsed.summary()
    stats = text_stats(parsed.text, auto_pause=True)
    return {
        "text": parsed.text,
        "filename": filename,
        "suggested_name": default_filename(parsed.text),
        "file_type": parsed.file_type,
        "char_count": stats["char_count"],
        "structure": summary,
        "stats": stats,
    }


@app.post("/api/clean-text")
async def clean_text_api(payload: CleanTextRequest) -> Dict[str, Any]:
    original = payload.text or ""
    cleaned = clean_text(original)
    before_chars = len([c for c in original if not c.isspace()])
    after_chars = len([c for c in cleaned if not c.isspace()])
    return {
        "text": cleaned,
        "before": {
            "chars": before_chars,
            "lines": len([l for l in original.split("\n")]),
        },
        "after": {
            "chars": after_chars,
            "lines": len([l for l in cleaned.split("\n")]),
        },
        "removed_chars": max(0, before_chars - after_chars),
        "structure": structure_summary(iter_blocks(cleaned)),
    }


@app.post("/api/mark-pauses")
async def mark_pauses_api(payload: MarkPausesRequest) -> Dict[str, Any]:
    profile = _resolve_pause_profile(payload)
    marked = mark_pauses(
        payload.text or "",
        auto_pause=payload.auto_pause,
        pause_profile=profile,
    )
    return {
        "text": marked,
        "pause_profile": profile,
        "pause_count": count_pause_tokens(marked),
    }


@app.post("/api/stats")
async def stats_api(payload: StatsRequest) -> Dict[str, Any]:
    profile = _resolve_pause_profile(payload)
    stats = text_stats(
        payload.text or "",
        rate=payload.rate,
        auto_pause=payload.auto_pause,
        pause_profile=profile,
    )
    return stats


# ---------------------------------------------------------------------------
# 合成任务
# ---------------------------------------------------------------------------
@app.post("/api/synthesize")
async def synthesize(payload: SynthesizeRequest) -> Dict[str, Any]:
    text = payload.text or ""
    if not text.strip():
        raise HTTPException(status_code=400, detail="文本内容为空，请先输入或上传文档。")

    voice_id = (payload.voice_id or config.DEFAULT_VOICE_ID).strip()
    if voice_id not in config.VOICE_MAP:
        raise HTTPException(status_code=400, detail="所选播音员不存在，请重新选择。")

    stats = text_stats(text, rate=payload.rate, auto_pause=payload.auto_pause)
    if stats["speech_chars"] == 0:
        raise HTTPException(status_code=400, detail="文本中没有可朗读的文字内容。")
    if stats["estimated_seconds"] > 3 * 3600:
        raise HTTPException(status_code=400, detail="文本过长（预计超过 3 小时），请分段合成。")

    profile = _resolve_pause_profile(payload)
    filename = sanitize_filename(payload.filename or "")
    if not filename:
        filename = default_filename(text)

    state = task_manager.create()
    asyncio.create_task(
        task_manager.run(
            state,
            text=text,
            voice_id=voice_id,
            rate=payload.rate,
            auto_pause=payload.auto_pause,
            pause_profile=profile,
            filename=filename,
            source_name=payload.source_name or "",
        )
    )
    return {
        "task_id": state.task_id,
        "status": state.status,
        "filename": f"{filename}.mp3" if not filename.endswith(".mp3") else filename,
        "total_segments": stats["speech_segment_count"],
        "estimated_seconds": stats["estimated_seconds"],
    }


@app.get("/api/tasks/{task_id}")
async def task_status(task_id: str) -> Dict[str, Any]:
    state = task_manager.get(task_id)
    if state is None:
        raise HTTPException(status_code=404, detail="任务不存在或已过期。")
    return state.to_dict()


@app.post("/api/tasks/{task_id}/cancel")
async def task_cancel(task_id: str) -> Dict[str, Any]:
    state = task_manager.get(task_id)
    if state is None:
        raise HTTPException(status_code=404, detail="任务不存在或已过期。")
    ok = task_manager.cancel(task_id)
    return {
        "cancelled": ok,
        "status": state.status,
        "message": "已请求取消" if ok else "任务已结束，无法取消",
    }


# ---------------------------------------------------------------------------
# 音频播放 / 下载
# ---------------------------------------------------------------------------
@app.get("/api/audio/{filename}")
async def audio_file(request: Request, filename: str, download: int = Query(default=0)):
    safe_name = Path(filename).name
    path = (config.OUTPUT_DIR / safe_name).resolve()
    if not str(path).startswith(str(config.OUTPUT_DIR.resolve())) or not path.exists():
        raise HTTPException(status_code=404, detail="音频文件不存在。")

    file_size = path.stat().st_size
    media_type = _content_type(path)
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "no-cache"}

    if download:
        headers["Content-Disposition"] = (
            f"attachment; filename*=UTF-8''{_quote(filename)}"
        )

    range_header = request.headers.get("range")
    parsed = _parse_range_header(range_header or "", file_size)
    if parsed is None:
        return FileResponse(path, media_type=media_type, headers=headers)

    start, end = parsed
    length = end - start + 1

    def iter_chunk(chunk_size: int = 64 * 1024):
        with open(path, "rb") as fh:
            fh.seek(start)
            remaining = length
            while remaining > 0:
                chunk = fh.read(min(chunk_size, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    headers.update(
        {
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Content-Length": str(length),
        }
    )
    return StreamingResponse(iter_chunk(), status_code=206, media_type=media_type, headers=headers)


def _quote(text: str) -> str:
    from urllib.parse import quote

    return quote(text, safe="")


# ---------------------------------------------------------------------------
# 历史记录
# ---------------------------------------------------------------------------
@app.get("/api/history")
async def history_list() -> Dict[str, Any]:
    records = load_history()
    slim = []
    for rec in records:
        item = dict(rec)
        # 列表不返回全文，避免响应过大
        item.pop("text", None)
        slim.append(item)
    return {"records": slim, "total": len(slim), "limit": config.HISTORY_LIMIT}


@app.get("/api/history/{record_id}")
async def history_detail(record_id: str) -> Dict[str, Any]:
    for rec in load_history():
        if rec.get("id") == record_id:
            return rec
    raise HTTPException(status_code=404, detail="历史记录不存在。")


@app.delete("/api/history/{record_id}")
async def history_delete(record_id: str) -> Dict[str, Any]:
    ok = delete_history(record_id)
    if not ok:
        raise HTTPException(status_code=404, detail="历史记录不存在。")
    return {"deleted": True, "id": record_id}


# ---------------------------------------------------------------------------
# 异常处理
# ---------------------------------------------------------------------------
@app.exception_handler(DocParseError)
async def doc_parse_error_handler(request: Request, exc: DocParseError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})
