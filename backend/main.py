"""FastAPI 路由、静态资源挂载与 API 定义。"""
from __future__ import annotations

import asyncio
import mimetypes
import os
import subprocess
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from starlette.background import BackgroundTask

from fastapi import (
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from . import config, subtitle_generator, tts_engine, update_checker
from .audio_merger import (
    build_track,
    ensure_ffmpeg,
    export_mp3,
    ffmpeg_source,
    no_window_kwargs,
    run_hidden,
)
from .bgm import BGMError, bgm_manager, probe_duration_ms
from .presets import preset_manager
from .pronunciation import pronunciation_manager
from .doc_parser import (
    FILE_TYPE_LABELS,
    SUPPORTED_EXTENSIONS,
    DocParseError,
    detect_doc_backend,
    parse_file,
    parse_text_input,
)
from .task_manager import (
    ITEM_DONE,
    ITEM_FAILED,
    ITEM_LABELS,
    ITEM_PENDING,
    ITEM_RUNNING,
    STAGE_CANCELLED,
    STAGE_DONE,
    STAGE_FAILED,
    BatchItem,
    add_history,
    batch_manager,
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
    effective_char_count,
    extract_context_at_offset,
    iter_blocks,
    mark_pauses,
    split_by_chapter,
    structure_summary,
    text_stats,
)
from .tts_engine import get_preview, preview_cache_path

app = FastAPI(
    title="中文语音工坊 · Doc2Audio",
    description="把中文 Word/文本/PPT/PDF 转成连贯自然、带智能停顿的 MP3 音频。",
    version=config.VERSION,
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
    preset: Optional[str] = None
    parse_dialogue_prefix: bool = False


class SynthesizeRequest(BaseModel):
    text: str = ""
    voice_id: str = config.DEFAULT_VOICE_ID
    rate: float = 1.0
    auto_pause: bool = True
    pause_profile: Optional[Dict[str, Any]] = None
    preset: Optional[str] = None
    filename: str = ""
    source_name: str = ""
    # V2.0
    generate_subtitles: bool = True
    split_by_chapter: bool = False
    parse_dialogue_prefix: bool = False
    # V2.1
    use_pronunciation_dict: bool = False
    export_format: str = config.DEFAULT_EXPORT_FORMAT
    mp3_bitrate: str = "128k"
    loudnorm: bool = False
    bgm: Optional[Dict[str, Any]] = None


class BatchStartRequest(BaseModel):
    item_ids: List[str] = Field(default_factory=list)
    voice_id: str = config.DEFAULT_VOICE_ID
    rate: float = 1.0
    auto_pause: bool = True
    pause_profile: Optional[Dict[str, Any]] = None
    preset: Optional[str] = None
    generate_subtitles: bool = True
    parse_dialogue_prefix: bool = False
    items: Optional[List[Dict[str, Any]]] = None
    # V2.1
    use_pronunciation_dict: bool = False
    export_format: str = config.DEFAULT_EXPORT_FORMAT
    mp3_bitrate: str = "128k"
    loudnorm: bool = False
    bgm: Optional[Dict[str, Any]] = None


class PreviewSelectionRequest(BaseModel):
    """局部选中试听：前文上下文由 full_text[:selection_start] 自动推导。"""

    full_text: str = ""
    selection_start: int = 0
    selection_end: int = 0
    voice_id: str = config.DEFAULT_VOICE_ID
    rate: float = 1.0
    auto_pause: bool = False
    pause_profile: Optional[Dict[str, Any]] = None
    preset: Optional[str] = None
    parse_dialogue_prefix: bool = False
    use_pronunciation_dict: bool = True


class PronunciationRuleRequest(BaseModel):
    id: str = ""
    source: str = ""
    replacement: str = ""
    category: str = "自定义"
    enabled: bool = True
    case_sensitive: bool = False
    note: str = ""


class PronunciationTestRequest(BaseModel):
    source: str = ""
    replacement: str = ""
    voice_id: str = config.DEFAULT_VOICE_ID
    text: str = ""


class ScenePresetRequest(BaseModel):
    id: str = ""
    name: str = ""
    description: str = ""
    settings: Dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# 批量上传暂存区
# ---------------------------------------------------------------------------
_staging_lock = threading.RLock()
_staging: Dict[str, Dict[str, Any]] = {}


def _stage_put(payload: Dict[str, Any]) -> str:
    item_id = uuid.uuid4().hex[:12]
    with _staging_lock:
        if len(_staging) > config.MAX_BATCH_FILES * 4:
            # 只保留最近的条目，防止长时间运行内存膨胀
            for key in list(_staging.keys())[: len(_staging) - config.MAX_BATCH_FILES * 2]:
                _staging.pop(key, None)
        _staging[item_id] = payload
    return item_id


def _stage_get(item_id: str) -> Optional[Dict[str, Any]]:
    with _staging_lock:
        return _staging.get(item_id)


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
    suffix = path.suffix.lower()
    if suffix == ".mp3":
        return "audio/mpeg"
    if suffix == ".wav":
        return "audio/wav"
    if suffix in (".m4a", ".mp4"):
        return "audio/mp4"
    if suffix == ".srt":
        return "application/x-subrip; charset=utf-8"
    if suffix == ".vtt":
        return "text/vtt; charset=utf-8"
    if suffix == ".lrc":
        return "text/plain; charset=utf-8"
    if suffix == ".zip":
        return "application/zip"
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


def _stream_file(request: Request, path: Path, *, download: bool, download_name: str = ""):
    """带 Range 支持的流式响应（音频/字幕/压缩包共用）。"""
    file_size = path.stat().st_size
    media_type = _content_type(path)
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "no-cache"}
    is_text = path.suffix.lower() in {".srt", ".vtt", ".lrc"}
    if is_text:
        headers["Cache-Control"] = "no-cache"

    if download:
        name = download_name or path.name
        headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{_quote(name)}"

    range_header = request.headers.get("range")
    parsed = _parse_range_header(range_header or "", file_size)
    if parsed is None:
        if is_text:
            # 字幕文件很小，直接返回文本，浏览器可直接预览
            return Response(
                content=path.read_text(encoding="utf-8"),
                media_type=media_type,
                headers=headers,
            )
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


def _safe_child(base: Path, filename: str) -> Optional[Path]:
    """解析 base 目录下的文件，拒绝路径穿越。"""
    name = Path(filename).name
    if not name:
        return None
    path = (base / name).resolve()
    try:
        path.relative_to(base.resolve())
    except ValueError:
        return None
    return path if path.exists() else None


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
    icon = config.ASSETS_DIR / "app.ico"
    if icon.exists():
        return FileResponse(icon, media_type="image/x-icon")
    png = config.ASSETS_DIR / "app.png"
    if png.exists():
        return FileResponse(png, media_type="image/png")
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# 健康检查 / 播音员
# ---------------------------------------------------------------------------
@app.get("/api/health")
async def health() -> Dict[str, Any]:
    ffmpeg_path = None
    ffmpeg_ok = False
    ffmpeg_src = "unknown"
    try:
        ffmpeg_path = ensure_ffmpeg()
        ffmpeg_ok = bool(ffmpeg_path and Path(ffmpeg_path).exists())
        ffmpeg_src = ffmpeg_source()
    except Exception:
        ffmpeg_ok = False

    doc_backend = detect_doc_backend()
    return {
        "status": "ok" if ffmpeg_ok else "degraded",
        "service": "doc2audio-zh-studio",
        "version": config.VERSION,
        "desktop": config.desktop_info(),
        "tts": {
            "engine": "edge-tts",
            "online": True,
            "voice_count": len(config.VOICES),
        },
        "ffmpeg": {"ok": ffmpeg_ok, "path": ffmpeg_path, "source": ffmpeg_src},
        "doc_parser": {
            "docx": True,
            "txt": True,
            "markdown": True,
            "doc": doc_backend["available"],
            "doc_engine": doc_backend["engine"],
            "word": doc_backend["word"],
            "libreoffice": doc_backend["libreoffice"],
            "pptx": True,
            "pdf": True,
            "pptx_modes": list(config.PPTX_MODES),
            "extensions": sorted(SUPPORTED_EXTENSIONS),
        },
        "features": {
            "multi_role": True,
            "subtitles": list(config.SUBTITLE_FORMATS),
            "chapter_split": True,
            "batch": True,
            "prosody": True,
            "selection_preview": True,
            "pronunciation_dict": True,
            "bgm_mixing": True,
            "scene_presets": True,
            "project_files": True,
            "check_update": True,
            "export_formats": list(config.EXPORT_FORMATS),
        },
        "limits": {
            "max_upload_mb": config.MAX_UPLOAD_BYTES // (1024 * 1024),
            "max_segment_chars": config.MAX_SEGMENT_CHARS,
            "history_limit": config.HISTORY_LIMIT,
            "max_batch_files": config.MAX_BATCH_FILES,
            "batch_concurrency": config.BATCH_CONCURRENCY,
            "voice_switch_gap_ms": config.VOICE_SWITCH_GAP_MS,
            "slide_pause_ms": config.DEFAULT_SLIDE_PAUSE_MS,
        },
        "tone_presets": {k: v for k, v in config.TONE_PRESETS.items()},
        "rate_range": [config.RATE_MIN, config.RATE_MAX],
        "volume_range": [config.VOLUME_MIN, config.VOLUME_MAX],
        "pitch_range": [config.PITCH_MIN, config.PITCH_MAX],
    }


@app.get("/api/voices")
async def voices() -> Dict[str, Any]:
    return {
        "voices": config.VOICES,
        "default_female": config.DEFAULT_FEMALE_VOICE_ID,
        "default_male": config.DEFAULT_MALE_VOICE_ID,
        "presets": config.PAUSE_PRESETS,
        "pause_limits": config.PAUSE_LIMITS,
        "tone_presets": config.TONE_PRESETS,
        "rate_aliases": config.RATE_ALIASES,
        "volume_aliases": config.VOLUME_ALIASES,
        "rate_range": [config.RATE_MIN, config.RATE_MAX],
        "volume_range": [config.VOLUME_MIN, config.VOLUME_MAX],
        "pitch_range": [config.PITCH_MIN, config.PITCH_MAX],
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
async def parse_file_api(
    file: UploadFile = File(...),
    pptx_mode: str = Form(default="smart"),
    slide_pause_ms: int = Form(default=config.DEFAULT_SLIDE_PAUSE_MS),
) -> Dict[str, Any]:
    filename = file.filename or "upload"
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=(
                f"暂不支持 {ext or '该'} 格式，请上传 "
                ".docx / .doc / .txt / .md / .pptx / .pdf 文件。"
            ),
        )

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="上传的文件为空。")
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"文件超过 {config.MAX_UPLOAD_BYTES // (1024 * 1024)}MB 限制。",
        )

    suffix = ext if ext in {".doc", ".docx", ".pptx", ".pdf"} else ".txt"
    tmp_path: Optional[Path] = None
    try:
        import tempfile

        with tempfile.NamedTemporaryFile(
            delete=False, suffix=suffix, dir=str(config.TMP_DIR)
        ) as tmp:
            tmp.write(data)
            tmp_path = Path(tmp.name)

        parsed = await asyncio.to_thread(
            parse_file,
            tmp_path,
            filename,
            pptx_mode=pptx_mode,
            slide_pause_ms=slide_pause_ms,
        )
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
        "file_type_label": FILE_TYPE_LABELS.get(parsed.file_type, parsed.file_type.upper()),
        "char_count": stats["char_count"],
        "structure": summary,
        "stats": stats,
        "pptx_mode": pptx_mode if ext == ".pptx" else None,
        "slide_pause_ms": slide_pause_ms if ext == ".pptx" else None,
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
        parse_dialogue_prefix=payload.parse_dialogue_prefix,
    )
    chapters = split_by_chapter(payload.text or "")
    stats["chapter_count"] = len(chapters)
    stats["chapters"] = [{"index": c.index, "title": c.title} for c in chapters]
    return stats


# ---------------------------------------------------------------------------
# V2.1：局部选中试听 / 读音词典 / BGM 曲库 / 场景预设
# ---------------------------------------------------------------------------
def _remove_temp(path: Path) -> None:
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


@app.post("/api/preview-selection")
async def preview_selection(payload: PreviewSelectionRequest):
    """试听长稿中的一小段，自动继承前文角色 / 语速 / 语气；不写历史、不落成品目录。"""
    from .pronunciation import apply_to_segments
    from .text_processor import merge_segments_for_synthesis

    full = payload.full_text or ""
    start = max(0, int(payload.selection_start or 0))
    end = min(len(full), int(payload.selection_end or 0))
    if end <= start:
        raise HTTPException(status_code=400, detail="请先选中一段文字再试听。")
    selected = full[start:end]
    count = effective_char_count(selected)
    if count == 0:
        raise HTTPException(status_code=400, detail="选中内容中没有可朗读的文字。")
    if count > config.SELECTION_PREVIEW_MAX_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"单次试听最多 {config.SELECTION_PREVIEW_MAX_CHARS} 字，请缩小选中范围。",
        )

    voice_id = (payload.voice_id or config.DEFAULT_VOICE_ID).strip()
    if voice_id not in config.VOICE_MAP:
        raise HTTPException(status_code=400, detail="所选播音员不存在，请重新选择。")
    profile = _resolve_pause_profile(payload)
    ctx = extract_context_at_offset(full, start, voice_id, payload.rate)
    use_dict = payload.use_pronunciation_dict

    segments = build_segments(
        selected,
        auto_pause=False,
        pause_profile=profile,
        parse_dialogue_prefix=payload.parse_dialogue_prefix,
        initial_context=ctx,
    )
    if use_dict:
        apply_to_segments(segments, pronunciation_manager.enabled())
    merged = merge_segments_for_synthesis(segments)
    speech_segments = [(i, s) for i, s in enumerate(merged) if s.type == "speech"]
    if not speech_segments:
        raise HTTPException(status_code=400, detail="选中内容中没有可合成语音的片段。")

    jobs = [
        tts_engine.SegmentJob(
            idx=compact,
            text=seg.tts_text or seg.text,
            voice_id=seg.voice_id or ctx.voice_id or voice_id,
            rate=seg.rate or ctx.rate,
            volume=seg.volume,
            pitch=seg.pitch,
        )
        for compact, (_, seg) in enumerate(speech_segments)
    ]
    path_map = {g: c for c, (g, _) in enumerate(speech_segments)}
    work_dir = config.TMP_DIR / f"selection_{uuid.uuid4().hex[:12]}"
    work_dir.mkdir(parents=True, exist_ok=True)
    result_path = work_dir / "preview.mp3"
    try:
        results = await tts_engine.synthesize_segments(
            jobs,
            ctx.voice_id or voice_id,
            work_dir,
            rate=payload.rate,
            collect_timing=False,
        )
        audio_paths = {g: results[c] for g, c in path_map.items() if c in results}
        audio, _stats = await asyncio.to_thread(
            build_track, merged, audio_paths, collect_timing=False
        )
        await asyncio.to_thread(export_mp3, audio, result_path)
    except Exception as exc:  # noqa: BLE001
        import shutil

        shutil.rmtree(work_dir, ignore_errors=True)
        raise HTTPException(status_code=502, detail=f"局部试听生成失败：{exc}") from exc

    return FileResponse(
        result_path,
        media_type="audio/mpeg",
        headers={
            "Cache-Control": "no-store",
            "X-Context-Voice": str(ctx.voice_id or voice_id),
        },
        background=BackgroundTask(
            lambda: __import__("shutil").rmtree(str(work_dir), ignore_errors=True)
        ),
    )


@app.get("/api/pronunciation")
async def pronunciation_list() -> Dict[str, Any]:
    rules = pronunciation_manager.list_dicts()
    return {
        "rules": rules,
        "total": len(rules),
        "enabled_count": sum(1 for r in rules if r.get("enabled")),
    }


@app.post("/api/pronunciation")
async def pronunciation_upsert(payload: PronunciationRuleRequest) -> Dict[str, Any]:
    try:
        rule = pronunciation_manager.upsert(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"rule": rule.to_dict(), "saved": True}


@app.delete("/api/pronunciation/{rule_id}")
async def pronunciation_delete(rule_id: str) -> Dict[str, Any]:
    if not pronunciation_manager.delete(rule_id):
        raise HTTPException(status_code=404, detail="词典规则不存在。")
    return {"deleted": True, "id": rule_id}


@app.post("/api/pronunciation/import")
async def pronunciation_import(file: UploadFile = File(...)) -> Dict[str, Any]:
    name = (file.filename or "").lower()
    ext = Path(name).suffix.lower()
    if ext not in (".json", ".csv"):
        raise HTTPException(status_code=400, detail="仅支持导入 .json / .csv 词典。")
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="导入文件为空。")
    try:
        added = pronunciation_manager.import_rules(
            raw.decode("utf-8-sig", errors="replace"), fmt=ext.lstrip(".")
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"imported": added, "total": len(pronunciation_manager.list())}


@app.get("/api/pronunciation/export")
async def pronunciation_export(
    fmt: str = Query(default="json", alias="format"),
) -> Response:
    fmt = (fmt or "json").lower()
    if fmt not in ("json", "csv"):
        raise HTTPException(status_code=400, detail="仅支持导出 json / csv。")
    content = pronunciation_manager.export(fmt=fmt)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8" if fmt == "csv" else "application/json; charset=utf-8",
        headers={
            "Content-Disposition": (
                f"attachment; filename*=UTF-8''{_quote('pronunciation_dict.' + fmt)}"
            )
        },
    )


@app.post("/api/pronunciation/test")
async def pronunciation_test(payload: PronunciationTestRequest):
    """用当前播音员念出替换后的效果（不入库、不落历史）。"""
    from .pronunciation import PronunciationRule, apply_pronunciation_dict

    voice_id = (payload.voice_id or config.DEFAULT_VOICE_ID).strip()
    if voice_id not in config.VOICE_MAP:
        raise HTTPException(status_code=400, detail="所选播音员不存在，请重新选择。")
    source = (payload.source or "").strip()
    sample = (payload.text or source).strip()
    if not sample:
        raise HTTPException(status_code=400, detail="请输入要测试的原词。")
    rule = PronunciationRule(
        id="test",
        source=source or sample,
        replacement=payload.replacement or "",
        enabled=True,
    )
    tts_text = apply_pronunciation_dict(sample, [rule]) if rule.replacement else sample
    work_dir = config.TMP_DIR / f"pron_test_{uuid.uuid4().hex[:10]}"
    dest = work_dir / "test.mp3"
    work_dir.mkdir(parents=True, exist_ok=True)
    try:
        await tts_engine.synthesize_to_file(tts_text, voice_id, dest)
    except Exception as exc:  # noqa: BLE001
        import shutil

        shutil.rmtree(work_dir, ignore_errors=True)
        raise HTTPException(status_code=502, detail=f"读音试听失败：{exc}") from exc
    return FileResponse(
        dest,
        media_type="audio/mpeg",
        headers={"Cache-Control": "no-store", "X-TTS-Text": _quote(tts_text)},
        background=BackgroundTask(
            lambda: __import__("shutil").rmtree(str(work_dir), ignore_errors=True)
        ),
    )


@app.get("/api/bgm")
async def bgm_list() -> Dict[str, Any]:
    tracks = bgm_manager.list()
    return {"tracks": tracks, "total": len(tracks)}


@app.post("/api/bgm/upload")
async def bgm_upload(file: UploadFile = File(...)) -> Dict[str, Any]:
    data = await file.read()
    try:
        track = bgm_manager.upload(file.filename or "bgm", data)
    except BGMError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    return {"track": track, "uploaded": True}


@app.get("/api/bgm/{bgm_id}/audio")
async def bgm_audio(request: Request, bgm_id: str):
    path = bgm_manager.audio_path(bgm_id)
    if path is None:
        raise HTTPException(status_code=404, detail="背景音乐不存在。")
    return _stream_file(request, path, download=False)


@app.delete("/api/bgm/{bgm_id}")
async def bgm_delete(bgm_id: str) -> Dict[str, Any]:
    if not bgm_manager.delete(bgm_id):
        raise HTTPException(status_code=404, detail="背景音乐不存在。")
    return {"deleted": True, "id": bgm_id}


@app.get("/api/presets")
async def presets_list() -> Dict[str, Any]:
    items = preset_manager.list()
    return {"presets": items, "total": len(items)}


@app.post("/api/presets")
async def presets_save(payload: ScenePresetRequest) -> Dict[str, Any]:
    try:
        preset = preset_manager.save(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"preset": preset, "saved": True}


@app.delete("/api/presets/{preset_id}")
async def presets_delete(preset_id: str) -> Dict[str, Any]:
    if not preset_manager.delete(preset_id):
        raise HTTPException(status_code=400, detail="内置预设不可删除，或自定义预设不存在。")
    return {"deleted": True, "id": preset_id}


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

    stats = text_stats(
        text,
        rate=payload.rate,
        auto_pause=payload.auto_pause,
        parse_dialogue_prefix=payload.parse_dialogue_prefix,
    )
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
            generate_subtitles=payload.generate_subtitles,
            split_by_chapter=payload.split_by_chapter,
            parse_dialogue_prefix=payload.parse_dialogue_prefix,
            use_pronunciation_dict=payload.use_pronunciation_dict,
            export_format=payload.export_format,
            mp3_bitrate=payload.mp3_bitrate,
            loudnorm=payload.loudnorm,
            bgm=payload.bgm,
        )
    )
    ext = config.export_extension(payload.export_format)
    return {
        "task_id": state.task_id,
        "status": state.status,
        "filename": f"{filename}{ext}" if not filename.lower().endswith(ext) else filename,
        "total_segments": stats["speech_segment_count"],
        "estimated_seconds": stats["estimated_seconds"],
        "generate_subtitles": payload.generate_subtitles,
        "split_by_chapter": payload.split_by_chapter,
        "voice_count": stats.get("voice_count", 1),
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
    path = _safe_child(config.OUTPUT_DIR, filename)
    if path is None:
        raise HTTPException(status_code=404, detail="音频文件不存在。")
    return _stream_file(request, path, download=bool(download), download_name=Path(filename).name)


# ---------------------------------------------------------------------------
# 字幕下载
# ---------------------------------------------------------------------------
@app.get("/api/subtitles/{filename}")
async def subtitle_file(
    request: Request,
    filename: str,
    download: int = Query(default=0),
):
    name = Path(filename).name
    fmt = Path(name).suffix.lower().lstrip(".")
    if fmt not in config.SUBTITLE_FORMATS:
        raise HTTPException(
            status_code=400,
            detail="仅支持 .srt / .lrc / .vtt 字幕文件。",
        )
    path = _safe_child(config.SUBTITLE_DIR, name)
    if path is None:
        raise HTTPException(status_code=404, detail="字幕文件不存在。")
    return _stream_file(request, path, download=bool(download), download_name=name)


# ---------------------------------------------------------------------------
# 压缩包（分章 / 批量）
# ---------------------------------------------------------------------------
@app.get("/api/archives/{filename}")
async def archive_file(
    request: Request,
    filename: str,
    download: int = Query(default=1),
):
    name = Path(filename).name
    if not name.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="仅支持 .zip 压缩包。")
    path = _safe_child(config.ARCHIVE_DIR, name)
    if path is None:
        raise HTTPException(status_code=404, detail="压缩包不存在。")
    return _stream_file(request, path, download=bool(download), download_name=name)


# ---------------------------------------------------------------------------
# 批量转换
# ---------------------------------------------------------------------------
@app.post("/api/batch/upload")
async def batch_upload(
    files: List[UploadFile] = File(...),
    pptx_mode: str = Form(default="smart"),
    slide_pause_ms: int = Form(default=config.DEFAULT_SLIDE_PAUSE_MS),
) -> Dict[str, Any]:
    if not files:
        raise HTTPException(status_code=400, detail="请至少选择一个文件。")
    if len(files) > config.MAX_BATCH_FILES:
        raise HTTPException(
            status_code=400,
            detail=f"单批最多支持 {config.MAX_BATCH_FILES} 个文件，请分批上传。",
        )

    import tempfile

    items: List[Dict[str, Any]] = []
    for upload in files:
        filename = upload.filename or "upload"
        ext = Path(filename).suffix.lower()
        if ext not in SUPPORTED_EXTENSIONS:
            items.append(
                {
                    "item_id": "",
                    "filename": filename,
                    "file_type": ext.lstrip(".") or "unknown",
                    "file_type_label": (ext.lstrip(".") or "?").upper(),
                    "char_count": 0,
                    "status": ITEM_FAILED,
                    "status_label": ITEM_LABELS[ITEM_FAILED],
                    "error": f"暂不支持 {ext or '该'} 格式",
                }
            )
            continue

        data = await upload.read()
        if not data:
            items.append(
                {
                    "item_id": "",
                    "filename": filename,
                    "file_type": ext.lstrip("."),
                    "file_type_label": (ext.lstrip(".") or "?").upper(),
                    "char_count": 0,
                    "status": ITEM_FAILED,
                    "status_label": ITEM_LABELS[ITEM_FAILED],
                    "error": "文件为空",
                }
            )
            continue
        if len(data) > config.MAX_UPLOAD_BYTES:
            items.append(
                {
                    "item_id": "",
                    "filename": filename,
                    "file_type": ext.lstrip("."),
                    "file_type_label": (ext.lstrip(".") or "?").upper(),
                    "char_count": 0,
                    "status": ITEM_FAILED,
                    "status_label": ITEM_LABELS[ITEM_FAILED],
                    "error": f"超过 {config.MAX_UPLOAD_BYTES // (1024 * 1024)}MB 限制",
                }
            )
            continue

        suffix = ext if ext in {".doc", ".docx", ".pptx", ".pdf"} else ".txt"
        tmp_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(
                delete=False, suffix=suffix, dir=str(config.TMP_DIR)
            ) as tmp:
                tmp.write(data)
                tmp_path = Path(tmp.name)
            parsed = await asyncio.to_thread(
                parse_file,
                tmp_path,
                filename,
                pptx_mode=pptx_mode,
                slide_pause_ms=slide_pause_ms,
            )
        except DocParseError as exc:
            items.append(
                {
                    "item_id": "",
                    "filename": filename,
                    "file_type": ext.lstrip("."),
                    "file_type_label": (ext.lstrip(".") or "?").upper(),
                    "char_count": 0,
                    "status": ITEM_FAILED,
                    "status_label": ITEM_LABELS[ITEM_FAILED],
                    "error": exc.message,
                }
            )
            continue
        except Exception as exc:  # noqa: BLE001
            items.append(
                {
                    "item_id": "",
                    "filename": filename,
                    "file_type": ext.lstrip("."),
                    "file_type_label": (ext.lstrip(".") or "?").upper(),
                    "char_count": 0,
                    "status": ITEM_FAILED,
                    "status_label": ITEM_LABELS[ITEM_FAILED],
                    "error": f"解析失败：{exc}",
                }
            )
            continue
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

        stats = text_stats(parsed.text, auto_pause=True)
        item_id = _stage_put(
            {
                "filename": filename,
                "text": parsed.text,
                "blocks": parsed.blocks,
                "source_name": parsed.source_name,
                "file_type": parsed.file_type,
            }
        )
        items.append(
            {
                "item_id": item_id,
                "filename": filename,
                "file_type": parsed.file_type,
                "file_type_label": FILE_TYPE_LABELS.get(
                    parsed.file_type, parsed.file_type.upper()
                ),
                "char_count": stats["char_count"],
                "status": ITEM_PENDING,
                "status_label": ITEM_LABELS[ITEM_PENDING],
                "error": "",
                "text_preview": parsed.text.replace("\n", " ")[:60],
            }
        )

    ok_count = sum(1 for i in items if i.get("item_id"))
    return {
        "items": items,
        "total": len(items),
        "ready": ok_count,
        "failed": len(items) - ok_count,
        "pptx_mode": pptx_mode,
        "slide_pause_ms": slide_pause_ms,
    }


@app.post("/api/batch/start")
async def batch_start(payload: BatchStartRequest) -> Dict[str, Any]:
    voice_id = (payload.voice_id or config.DEFAULT_VOICE_ID).strip()
    if voice_id not in config.VOICE_MAP:
        raise HTTPException(status_code=400, detail="所选播音员不存在，请重新选择。")

    overrides: Dict[str, Dict[str, Any]] = {}
    for item in payload.items or []:
        if isinstance(item, dict) and item.get("item_id"):
            overrides[str(item["item_id"])] = item

    requested = list(payload.item_ids or list(overrides.keys()))
    if not requested:
        raise HTTPException(status_code=400, detail="没有待处理的文件，请先上传。")
    if len(requested) > config.MAX_BATCH_FILES:
        raise HTTPException(
            status_code=400,
            detail=f"单批最多支持 {config.MAX_BATCH_FILES} 个文件。",
        )

    profile = _resolve_pause_profile(payload)
    batch_items: List[BatchItem] = []
    for item_id in requested:
        staged = _stage_get(item_id)
        if staged is None:
            raise HTTPException(
                status_code=400,
                detail="部分文件已过期，请重新上传后再启动批量转换。",
            )
        text = staged["text"]
        override = overrides.get(item_id) or {}
        if isinstance(override.get("text"), str) and override["text"].strip():
            text = override["text"]
        stats = text_stats(
            text,
            rate=payload.rate,
            auto_pause=payload.auto_pause,
            parse_dialogue_prefix=payload.parse_dialogue_prefix,
        )
        if stats["speech_chars"] == 0:
            continue
        batch_items.append(
            BatchItem(
                item_id=item_id,
                filename=staged["filename"],
                source_name=staged.get("source_name", ""),
                file_type=staged.get("file_type", "text"),
                text=text,
                blocks=staged.get("blocks") or [],
                char_count=stats["char_count"],
            )
        )

    if not batch_items:
        raise HTTPException(status_code=400, detail="没有可朗读的文字内容。")

    batch = batch_manager.create(
        batch_items,
        {
            "voice_id": voice_id,
            "rate": payload.rate,
            "auto_pause": payload.auto_pause,
            "pause_profile": profile,
            "generate_subtitles": payload.generate_subtitles,
            "parse_dialogue_prefix": payload.parse_dialogue_prefix,
            "use_pronunciation_dict": payload.use_pronunciation_dict,
            "export_format": payload.export_format,
            "mp3_bitrate": payload.mp3_bitrate,
            "loudnorm": payload.loudnorm,
            "bgm": payload.bgm,
        },
    )
    asyncio.create_task(batch_manager.run(batch))
    return batch.to_dict()


@app.get("/api/batch/{batch_id}")
async def batch_status(batch_id: str) -> Dict[str, Any]:
    batch = batch_manager.get(batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail="批量任务不存在或已过期。")
    return batch.to_dict()


@app.post("/api/batch/{batch_id}/cancel")
async def batch_cancel(batch_id: str) -> Dict[str, Any]:
    batch = batch_manager.get(batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail="批量任务不存在或已过期。")
    ok = batch_manager.cancel(batch_id)
    return {
        "cancelled": ok,
        "status": batch.status,
        "message": "已请求取消" if ok else "任务已结束，无法取消",
    }


@app.post("/api/batch/{batch_id}/retry/{item_id}")
async def batch_retry(batch_id: str, item_id: str) -> Dict[str, Any]:
    batch = batch_manager.get(batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail="批量任务不存在或已过期。")
    item = batch_manager.retry(batch_id, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="该文件不在当前批量任务中。")
    asyncio.create_task(batch_manager.run(batch))
    return {"retried": True, "batch": batch.to_dict()}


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
# 桌面端辅助（本地目录打开 / 文件定位）
# ---------------------------------------------------------------------------
_DESKTOP_FOLDERS = {
    "outputs": "OUTPUT_DIR",
    "subtitles": "SUBTITLE_DIR",
    "archives": "ARCHIVE_DIR",
    "data": "DATA_DIR",
    "logs": "LOGS_DIR",
}

_DESKTOP_CATEGORIES = {
    "audio": "OUTPUT_DIR",
    "subtitle": "SUBTITLE_DIR",
    "archive": "ARCHIVE_DIR",
}


def _resolve_inside_data(candidate: Path) -> Optional[Path]:
    """把候选路径解析为绝对路径，并确认它确实落在 BASE_DIR 之内。

    安全边界用 ``DATA_DIR`` 与 ``RESOURCE_DIR`` 的共同父目录，这样源码态
    （data 在项目内）和安装态（data 在 %LOCALAPPDATA%）都能覆盖，而任何
    ``..`` 穿越、盘符跳转、UNC 路径都会被拒掉。
    """
    try:
        resolved = candidate.expanduser().resolve()
    except Exception:
        return None
    allowed_roots = []
    for root in (config.DATA_DIR, config.RESOURCE_DIR):
        try:
            allowed_roots.append(root.resolve())
        except Exception:
            continue
    for root in allowed_roots:
        try:
            resolved.relative_to(root)
            return resolved
        except ValueError:
            continue
    return None


@app.get("/api/desktop/info")
async def desktop_info() -> Dict[str, Any]:
    info = config.desktop_info()
    try:
        ffmpeg_path = ensure_ffmpeg()
        ffmpeg_ok = bool(ffmpeg_path and Path(ffmpeg_path).exists())
        source = ffmpeg_source()
    except Exception:
        ffmpeg_path = None
        ffmpeg_ok = False
        source = "unknown"
    doc_backend = detect_doc_backend()
    info.update(
        {
            "ffmpeg_ok": ffmpeg_ok,
            "ffmpeg_path": ffmpeg_path,
            "ffmpeg_source": source,
            "doc_supported": doc_backend["available"],
            "doc_engine": doc_backend["engine"],
            "folders": {key: str(getattr(config, attr)) for key, attr in _DESKTOP_FOLDERS.items()},
        }
    )
    return info


@app.get("/api/desktop/check-update")
async def desktop_check_update() -> Dict[str, Any]:
    """检查 GitHub Releases 最新版本；网络不可达时优雅降级，不抛 500。"""
    return await asyncio.to_thread(
        update_checker.check_update,
        config.VERSION,
        timeout=config.UPDATE_CHECK_TIMEOUT_SECONDS,
    )


@app.post("/api/desktop/open-folder")
async def desktop_open_folder(payload: Dict[str, Any]) -> Dict[str, Any]:
    target = str(payload.get("target") or "outputs").strip().lower()
    attr = _DESKTOP_FOLDERS.get(target)
    if attr is None:
        raise HTTPException(status_code=400, detail="未知的目标目录。")
    folder = getattr(config, attr)
    resolved = _resolve_inside_data(Path(folder))
    if resolved is None:
        raise HTTPException(status_code=400, detail="目标目录不合法。")
    try:
        resolved.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"无法创建目录：{exc}") from exc

    if os.name != "nt":
        raise HTTPException(status_code=400, detail="该功能仅在 Windows 桌面版可用。")
    try:
        if target == "data":
            os.startfile(str(resolved))  # type: ignore[attr-defined]
        else:
            run_hidden(["explorer", str(resolved)])
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"无法打开目录：{exc}") from exc
    return {"opened": True, "target": target, "path": str(resolved)}


@app.post("/api/desktop/reveal-file")
async def desktop_reveal_file(payload: Dict[str, Any]) -> Dict[str, Any]:
    category = str(payload.get("category") or "audio").strip().lower()
    filename = str(payload.get("filename") or "").strip()
    attr = _DESKTOP_CATEGORIES.get(category)
    if attr is None:
        raise HTTPException(status_code=400, detail="未知的文件类别。")
    if not filename:
        raise HTTPException(status_code=400, detail="缺少文件名。")

    base = getattr(config, attr)
    path = _safe_child(base, filename)
    if path is None:
        raise HTTPException(status_code=404, detail="文件不存在或路径不合法。")
    resolved = _resolve_inside_data(path)
    if resolved is None:
        raise HTTPException(status_code=400, detail="目标路径不在允许的数据目录内。")

    if os.name != "nt":
        raise HTTPException(status_code=400, detail="该功能仅在 Windows 桌面版可用。")
    try:
        quoted = str(resolved).replace('"', "")
        subprocess.Popen(  # noqa: S603 - 参数已固定，路径已校验
            f'explorer /select,"{quoted}"',
            shell=False,
            **no_window_kwargs(),
        )
    except Exception:
        try:
            run_hidden(["explorer", f"/select,{resolved}"])
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"无法定位文件：{exc}") from exc
    return {"revealed": True, "category": category, "path": str(resolved)}


# ---------------------------------------------------------------------------
# 异常处理
# ---------------------------------------------------------------------------
@app.exception_handler(DocParseError)
async def doc_parse_error_handler(request: Request, exc: DocParseError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})
