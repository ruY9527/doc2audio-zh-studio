"""FastAPI 路由、静态资源挂载与 API 定义。"""
from __future__ import annotations

import asyncio
import base64
import hmac
import json
import mimetypes
import os
import shutil
import subprocess
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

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
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from pydantic import BaseModel, Field

from . import (
    ai_rewriter,
    config,
    subtitle_generator,
    tts_engine,
    update_checker,
    video_exporter,
)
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
# 可选访问口令（Docker / 局域网部署）
# ---------------------------------------------------------------------------
_ACCESS_COOKIE = "d2a_access"
_ACCESS_COOKIE_MAX_AGE = 7 * 24 * 3600
#: 免密放行的路径：健康检查（容器探活）与图标
_ACCESS_PUBLIC_PATHS = {"/api/health", "/favicon.ico"}


def _strip_token(url: str) -> str:
    """把 URL 里的 ``token`` 查询参数摘掉，避免出现在地址栏与历史记录里。"""
    parts = urlsplit(url)
    pairs = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "token"]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(pairs), parts.fragment))


def access_login_html(error: str = "") -> str:
    """口令输入页（不依赖前端构建，内联样式即可）。"""
    tip = (
        f'<p class="err">{error}</p>'
        if error
        else '<p class="tip">这是一台团队共享的语音工坊服务器，输入访问口令后即可开始使用。</p>'
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>需要访问口令 · 中文语音工坊</title>
<style>
  :root {{ color-scheme: light; }}
  * {{ box-sizing: border-box; }}
  body {{ margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
         background:#f5f7fa; font-family:"PingFang SC","Microsoft YaHei",system-ui,sans-serif;
         color:#1f2937; }}
  .card {{ width:min(92vw,380px); padding:36px 32px; background:#fff; border-radius:18px;
           box-shadow:0 18px 48px rgba(37,99,235,.12); text-align:center; }}
  h1 {{ margin:0 0 6px; font-size:18px; }}
  .sub {{ margin:0 0 22px; font-size:12.5px; color:#8a94a6; }}
  p.tip {{ font-size:13px; color:#56617a; line-height:1.7; }}
  p.err {{ font-size:13px; color:#d9534f; }}
  input {{ width:100%; padding:11px 13px; border:1px solid #dbe3ef; border-radius:10px;
           font-size:14px; outline:none; }}
  input:focus {{ border-color:#2563eb; box-shadow:0 0 0 3px rgba(37,99,235,.12); }}
  button {{ width:100%; margin-top:14px; padding:11px 0; border:0; border-radius:10px;
            background:#2563eb; color:#fff; font-size:14px; font-weight:600; cursor:pointer; }}
  button:hover {{ background:#1d4fd8; }}
  .foot {{ margin-top:14px; font-size:11.5px; color:#9aa4b6; }}
</style></head>
<body><div class="card">
  <h1>中文语音工坊 · Doc2Audio</h1>
  <p class="sub">团队共享服务器</p>
  {tip}
  <form method="get" action="">
    <input type="password" name="token" placeholder="请输入访问口令" autocomplete="current-password" autofocus />
    <button type="submit">进入工作台</button>
  </form>
  <p class="foot">口令由部署者通过环境变量 DOC2AUDIO_ACCESS_TOKEN 设置</p>
</div></body></html>"""


@app.middleware("http")
async def access_guard(request: Request, call_next):
    """设置了 ``DOC2AUDIO_ACCESS_TOKEN`` 时，对页面与 API 做一次口令校验。

    口令可通过 ``?token=``（只在首次跳转时出现）、``X-Access-Token`` 请求头
    或 ``d2a_access`` Cookie 提供；留空则完全跳过，本机与旧版行为不变。
    """
    token = config.ACCESS_TOKEN
    if not token:
        return await call_next(request)

    path = request.url.path
    if path in _ACCESS_PUBLIC_PATHS:
        return await call_next(request)

    query_token = request.query_params.get("token")
    provided = (
        query_token
        or request.headers.get("x-access-token")
        or request.cookies.get(_ACCESS_COOKIE)
    )
    if provided and hmac.compare_digest(str(provided), token):
        if query_token:
            response = RedirectResponse(url=_strip_token(str(request.url)), status_code=302)
            response.set_cookie(
                _ACCESS_COOKIE,
                token,
                max_age=_ACCESS_COOKIE_MAX_AGE,
                httponly=True,
                samesite="lax",
            )
            return response
        return await call_next(request)

    if path.startswith("/api/"):
        return JSONResponse(
            {"detail": "需要访问口令：请在页面输入，或请求头带上 X-Access-Token。"},
            status_code=401,
        )
    return HTMLResponse(access_login_html(), status_code=401)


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
    # V2.3
    cover_data_url: str = ""
    # V3.3
    voice_mastering: str = "raw"
    intro_id: str = ""
    outro_id: str = ""
    intro_crossfade_ms: int = 400
    # V3.4
    metadata: Optional[Dict[str, Any]] = None
    auto_bilingual: bool = False
    en_voice: str = "en-US-JennyNeural"
    ja_voice: str = "ja-JP-NanamiNeural"
    study_repeat: int = 1
    study_pause_sec: float = 0.0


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
    # V2.3
    cover_data_url: str = ""
    # V3.3
    voice_mastering: str = "raw"
    intro_id: str = ""
    outro_id: str = ""
    intro_crossfade_ms: int = 400
    # V3.4
    metadata: Optional[Dict[str, Any]] = None
    auto_bilingual: bool = False
    en_voice: str = "en-US-JennyNeural"
    ja_voice: str = "ja-JP-NanamiNeural"
    study_repeat: int = 1
    study_pause_sec: float = 0.0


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


# V2.3：AI 智能改写
class AISettingsRequest(BaseModel):
    provider: str = ""
    base_url: str = ""
    model: str = ""
    api_key: str = ""
    temperature: float = 0.7


class AITestRequest(BaseModel):
    settings: Optional[Dict[str, Any]] = None


class AIRewriteRequest(BaseModel):
    text: str = ""
    mode: str = "oral_script"
    options: Dict[str, Any] = Field(default_factory=dict)
    settings: Optional[Dict[str, Any]] = None
    stream: bool = False


# V2.3：PPT 转讲解视频
class VideoSynthesizeRequest(BaseModel):
    pptx_session_id: str = ""
    options: Dict[str, Any] = Field(default_factory=dict)
    voice_id: str = config.DEFAULT_VOICE_ID
    rate: float = 1.0
    auto_pause: bool = True
    pause_profile: Optional[Dict[str, Any]] = None
    filename: str = ""
    source_name: str = ""
    bgm: Optional[Dict[str, Any]] = None
    loudnorm: bool = False
    use_pronunciation_dict: bool = True
    slide_overrides: Dict[str, str] = Field(default_factory=dict)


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
    if suffix == ".mp4":
        return "video/mp4"
    if suffix in (".m4a", ".m4b"):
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


def _decode_cover_data_url(value: str) -> Optional[Path]:
    """把前端上传的封面 data URL 落到临时目录；空值返回 None。"""
    raw_value = (value or "").strip()
    if not raw_value:
        return None
    if not raw_value.startswith("data:image/") or "," not in raw_value:
        raise HTTPException(status_code=400, detail="封面图片格式不正确。")
    header, _, encoded = raw_value.partition(",")
    mime = header[5:].split(";", 1)[0].lower()
    ext = {
        "image/png": ".png",
        "image/jpeg": ".jpg",
        "image/jpg": ".jpg",
        "image/webp": ".webp",
    }.get(mime)
    if ext is None:
        raise HTTPException(status_code=400, detail="仅支持 PNG / JPG / WebP 封面。")
    try:
        blob = base64.b64decode(encoded, validate=False)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail="封面图片无法解码。") from exc
    if not blob or len(blob) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="封面图片为空或超过 10MB。")
    path = config.TMP_DIR / f"cover_{uuid.uuid4().hex[:12]}{ext}"
    path.write_bytes(blob)
    return path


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
_NO_CACHE_HEADERS = {
    "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
    "Pragma": "no-cache",
    "Expires": "0",
}


@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    page = config.FRONTEND_DIR / "index.html"
    if not page.exists():
        return HTMLResponse("<h1>前端页面缺失</h1>", status_code=500)
    return HTMLResponse(page.read_text(encoding="utf-8"), headers=_NO_CACHE_HEADERS)


@app.get("/styles.css")
async def styles() -> FileResponse:
    return FileResponse(
        config.FRONTEND_DIR / "styles.css",
        media_type="text/css",
        headers=_NO_CACHE_HEADERS,
    )


@app.get("/app.js")
async def app_js() -> FileResponse:
    return FileResponse(
        config.FRONTEND_DIR / "app.js",
        media_type="application/javascript; charset=utf-8",
        headers=_NO_CACHE_HEADERS,
    )


@app.get("/engines.js")
async def engines_js() -> FileResponse:
    return FileResponse(
        config.FRONTEND_DIR / "engines.js",
        media_type="application/javascript; charset=utf-8",
        headers=_NO_CACHE_HEADERS,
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
            "textutil": bool(doc_backend.get("textutil")),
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
            "ai_rewrite": True,
            "pptx_video": True,
            "m4b_audiobook": True,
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
    from .engines import engine_registry
    from .voice_cloning import voice_cloning_manager

    active = engine_registry.active()
    return {
        "voices": config.VOICES,
        "extra_voices": config.EXTRA_VOICES,
        "cloned_voices": voice_cloning_manager.list_dicts(),
        "active_engine": active.engine_id,
        "engine_capabilities": active.capabilities.to_dict(),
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
    if voice_id not in config.VOICE_MAP and voice_id not in config.EXTRA_VOICE_MAP:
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


# ---------------------------------------------------------------------------
# V2.3：AI 智能口播改写 / 双人播客
# ---------------------------------------------------------------------------
@app.get("/api/ai/settings")
async def ai_get_settings() -> Dict[str, Any]:
    return ai_rewriter.public_settings()


@app.post("/api/ai/settings")
async def ai_save_settings(payload: AISettingsRequest) -> Dict[str, Any]:
    try:
        return await asyncio.to_thread(
            ai_rewriter.save_settings,
            payload.model_dump(exclude_none=False),
        )
    except ai_rewriter.AIError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@app.post("/api/ai/test")
async def ai_test(payload: AITestRequest) -> Dict[str, Any]:
    settings = payload.settings or ai_rewriter.load_settings()
    try:
        return await ai_rewriter.test_connection(settings)
    except ai_rewriter.AIError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@app.post("/api/ai/rewrite")
async def ai_rewrite(payload: AIRewriteRequest):
    if payload.mode not in config.AI_REWRITE_MODES:
        raise HTTPException(status_code=400, detail="不支持的改写模式。")
    if not payload.text.strip():
        raise HTTPException(status_code=400, detail="正文为空，请先输入或上传文档。")
    settings = payload.settings or ai_rewriter.load_settings()
    if not payload.stream:
        try:
            return await ai_rewriter.rewrite_text(
                payload.text,
                payload.mode,
                payload.options,
                settings=settings,
            )
        except ai_rewriter.AIError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    async def events():
        async for name, data in ai_rewriter.iter_rewrite_events(
            payload.text,
            payload.mode,
            payload.options,
            settings=settings,
        ):
            yield f"data: {json.dumps({'event': name, **data}, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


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

    from .engines import is_valid_voice

    voice_id = (payload.voice_id or config.DEFAULT_VOICE_ID).strip()
    if not is_valid_voice(voice_id):
        raise HTTPException(status_code=400, detail="所选播音员不存在，请重新选择。")
    profile = _resolve_pause_profile(payload)
    ctx = extract_context_at_offset(full, start, voice_id, payload.rate)
    use_dict = payload.use_pronunciation_dict

    segments = build_segments(
        selected,
        auto_pause=payload.auto_pause,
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
            use_cache=False,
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

    from .engines import is_valid_voice

    voice_id = (payload.voice_id or config.DEFAULT_VOICE_ID).strip()
    if not is_valid_voice(voice_id):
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

    from .engines import is_valid_voice

    voice_id = (payload.voice_id or config.DEFAULT_VOICE_ID).strip()
    if not is_valid_voice(voice_id):
        raise HTTPException(status_code=400, detail="所选播音员不存在，请重新选择。")

    profile = _resolve_pause_profile(payload)
    stats = text_stats(
        text,
        rate=payload.rate,
        auto_pause=payload.auto_pause,
        pause_profile=profile,
        parse_dialogue_prefix=payload.parse_dialogue_prefix,
    )
    if stats["speech_chars"] == 0:
        raise HTTPException(status_code=400, detail="文本中没有可朗读的文字内容。")
    if stats["estimated_seconds"] > 3 * 3600:
        raise HTTPException(status_code=400, detail="文本过长（预计超过 3 小时），请分段合成。")

    filename = sanitize_filename(payload.filename or "")
    if not filename:
        filename = default_filename(text)

    cover_path = _decode_cover_data_url(payload.cover_data_url)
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
            cover_path=cover_path,
            voice_mastering=payload.voice_mastering,
            intro_id=payload.intro_id,
            outro_id=payload.outro_id,
            intro_crossfade_ms=payload.intro_crossfade_ms,
            metadata=payload.metadata,
            auto_bilingual=payload.auto_bilingual,
            en_voice=payload.en_voice,
            ja_voice=payload.ja_voice,
            study_repeat=payload.study_repeat,
            study_pause_sec=payload.study_pause_sec,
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
# V2.3：PPT 讲解视频
# ---------------------------------------------------------------------------
@app.get("/api/video/capabilities")
async def video_capabilities() -> Dict[str, Any]:
    return video_exporter.detect_capabilities()


@app.post("/api/video/upload-pptx")
async def video_upload_pptx(
    file: UploadFile = File(...),
    images: Optional[List[UploadFile]] = File(default=None),
    pptx_mode: str = Form(default="smart"),
) -> Dict[str, Any]:
    filename = file.filename or "slides.pptx"
    if Path(filename).suffix.lower() != ".pptx":
        raise HTTPException(status_code=400, detail="请上传 .pptx 演示文稿。")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="上传的文件为空。")
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"文件超过 {config.MAX_UPLOAD_BYTES // (1024 * 1024)}MB 限制。",
        )
    image_blobs: List[Tuple[str, bytes]] = []
    for item in images or []:
        blob = await item.read()
        if blob:
            image_blobs.append((item.filename or "", blob))
    session = video_exporter.stage_pptx(data, filename, image_blobs)
    try:
        slides = await asyncio.to_thread(
            video_exporter.parse_pptx_slides,
            Path(session["pptx_path"]),
            pptx_mode,
        )
    except Exception as exc:  # noqa: BLE001
        video_exporter.drop_session(session["session_id"])
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "pptx_session_id": session["session_id"],
        "filename": filename,
        "slides": [s.to_dict() for s in slides],
        "slide_count": len(slides),
        "custom_image_count": len(image_blobs),
        "capabilities": video_exporter.detect_capabilities(),
    }


@app.post("/api/video/synthesize-pptx")
async def video_synthesize(payload: VideoSynthesizeRequest) -> Dict[str, Any]:
    session = video_exporter.get_session(payload.pptx_session_id)
    if session is None:
        raise HTTPException(status_code=400, detail="PPT 会话不存在或已过期，请重新上传。")
    from .engines import is_valid_voice

    voice_id = (payload.voice_id or config.DEFAULT_VOICE_ID).strip()
    if not is_valid_voice(voice_id):
        raise HTTPException(status_code=400, detail="所选播音员不存在，请重新选择。")
    profile = _resolve_pause_profile(payload)
    state = task_manager.create()
    asyncio.create_task(
        video_exporter.synthesize_pptx_video(
            state,
            session_id=payload.pptx_session_id,
            options=payload.options,
            voice_id=voice_id,
            rate=payload.rate,
            auto_pause=payload.auto_pause,
            pause_profile=profile,
            filename=payload.filename or Path(session.get("filename") or "讲解视频").stem,
            source_name=payload.source_name or session.get("filename", ""),
            bgm=payload.bgm,
            loudnorm=payload.loudnorm,
            use_pronunciation_dict=payload.use_pronunciation_dict,
            slide_overrides=payload.slide_overrides,
        )
    )
    return {
        "task_id": state.task_id,
        "status": state.status,
        "pptx_session_id": payload.pptx_session_id,
    }


@app.get("/api/video/{filename}")
async def video_file(request: Request, filename: str, download: int = Query(default=0)):
    path = _safe_child(config.VIDEO_DIR, filename)
    if path is None or path.suffix.lower() != ".mp4":
        raise HTTPException(status_code=404, detail="视频文件不存在。")
    return _stream_file(request, path, download=bool(download), download_name=Path(filename).name)


# ---------------------------------------------------------------------------
# 音频播放 / 下载
# ---------------------------------------------------------------------------
@app.get("/api/audio/{filename}")
async def audio_file(request: Request, filename: str, download: int = Query(default=0)):
    path = _safe_child(config.OUTPUT_DIR, filename)
    if path is None:
        raise HTTPException(status_code=404, detail="音频文件不存在。")
    return _stream_file(request, path, download=bool(download), download_name=Path(filename).name)


class SubtitleSaveRequest(BaseModel):
    lines: List[Dict[str, Any]] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 字幕下载 / 在线编辑（V2.4）
# ---------------------------------------------------------------------------
@app.get("/api/subtitles/{filename}/lines")
async def subtitle_lines(filename: str) -> Dict[str, Any]:
    """解析 SRT / VTT 字幕文件为结构化时间轴数组，供前端在线微调。"""
    name = Path(filename).name
    if name != filename or "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="非法字幕文件名。")
    fmt = Path(name).suffix.lower().lstrip(".")
    if fmt not in {"srt", "vtt"}:
        raise HTTPException(
            status_code=400,
            detail="仅支持解析 .srt / .vtt 字幕文件进行在线编辑。",
        )
    path = _safe_child(config.SUBTITLE_DIR, name)
    if path is None:
        raise HTTPException(status_code=404, detail="字幕文件不存在。")
    content = path.read_text(encoding="utf-8")
    parsed = subtitle_generator.parse_subtitle_text(content)
    return {
        "filename": name,
        "lines": [line.to_dict() for line in parsed],
        "count": len(parsed),
    }


@app.put("/api/subtitles/{filename}")
async def subtitle_save(filename: str, payload: SubtitleSaveRequest) -> Dict[str, Any]:
    """保存前端编辑后的字幕时间轴，并原子同步重写同 stem 的全部已存在格式。"""
    name = Path(filename).name
    if name != filename or "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="非法字幕文件名。")
    fmt = Path(name).suffix.lower().lstrip(".")
    if fmt not in {"srt", "vtt", "lrc"}:
        raise HTTPException(status_code=400, detail="仅支持 .srt / .lrc / .vtt 字幕文件。")
    target = _safe_child(config.SUBTITLE_DIR, name)
    if target is None:
        raise HTTPException(status_code=404, detail="字幕文件不存在。")

    if not isinstance(payload.lines, list):
        raise HTTPException(status_code=400, detail="lines 必须是数组。")

    cleaned: List[subtitle_generator.SubtitleLine] = []
    for raw in payload.lines:
        if not isinstance(raw, dict):
            continue
        text = str(raw.get("text") or "").strip()
        if not text:
            continue
        try:
            start_ms = max(0, int(round(float(raw.get("start_ms", 0)))))
            end_ms = max(0, int(round(float(raw.get("end_ms", start_ms + config.SUBTITLE_MIN_DURATION_MS)))))
        except (TypeError, ValueError, OverflowError) as exc:
            raise HTTPException(status_code=400, detail=f"时间戳格式无效：{exc}") from exc
        if end_ms <= start_ms:
            end_ms = start_ms + config.SUBTITLE_MIN_DURATION_MS
        cleaned.append(
            subtitle_generator.SubtitleLine(
                start_ms=start_ms,
                end_ms=end_ms,
                text=text,
            )
        )

    if not cleaned:
        raise HTTPException(status_code=400, detail="至少需要保留一条有效字幕。")

    normalized = subtitle_generator.normalize_lines(cleaned)
    stem = target.stem
    updated_files: Dict[str, str] = {}

    for ext, formatter in subtitle_generator.FORMATTERS.items():
        candidate = _safe_child(config.SUBTITLE_DIR, f"{stem}.{ext}")
        if candidate is None or not candidate.exists():
            continue
        rendered = formatter(normalized, title=stem) if ext == "lrc" else formatter(normalized)
        subtitle_generator.atomic_write_text(candidate, rendered)
        updated_files[ext] = candidate.name

    return {
        "saved": True,
        "filename": name,
        "updated_files": updated_files,
        "lines": [line.to_dict() for line in normalized],
        "count": len(normalized),
    }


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
    from .engines import is_valid_voice

    voice_id = (payload.voice_id or config.DEFAULT_VOICE_ID).strip()
    if not is_valid_voice(voice_id):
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
            pause_profile=profile,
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
            "cover_path": _decode_cover_data_url(payload.cover_data_url),
        },
    )
    asyncio.create_task(batch_manager.run(batch, target_item_id=item_id))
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
    asyncio.create_task(batch_manager.run(batch, target_item_id=item_id))
    return {"retried": True, "batch": batch.to_dict()}


# ---------------------------------------------------------------------------
# 历史记录
# ---------------------------------------------------------------------------
@app.get("/api/history")
async def history_list(
    q: str = Query(default="", description="按标题/源文件名/播音员/文件名模糊搜索"),
    media_type: str = Query(default="all", description="筛选类型：all|audio|video|m4b"),
) -> Dict[str, Any]:
    records = load_history()
    keyword = (q or "").strip().lower()
    mtype = (media_type or "all").strip().lower()
    if mtype not in {"all", "audio", "video", "m4b"}:
        mtype = "all"

    slim = []
    for rec in records:
        rec_format = str(rec.get("export_format") or "").lower()
        rec_audio = str(rec.get("audio_filename") or "").lower()
        rec_video = str(rec.get("video_filename") or "").lower()
        rec_type = str(rec.get("type") or rec.get("media_type") or "").lower()

        is_video = bool(rec_video) or rec_type == "video"
        is_m4b = (not is_video) and (rec_format == "m4b" or rec_audio.endswith(".m4b"))

        if mtype == "video" and not is_video:
            continue
        if mtype == "m4b" and not is_m4b:
            continue
        if mtype == "audio" and (is_video or is_m4b):
            continue

        if keyword:
            haystack = " ".join(
                str(rec.get(k) or "")
                for k in (
                    "title",
                    "source_name",
                    "voice_name",
                    "voice_id",
                    "audio_filename",
                    "video_filename",
                    "export_format",
                )
            ).lower()
            if keyword not in haystack:
                continue

        item = dict(rec)
        # 列表不返回全文，避免响应过大
        item.pop("text", None)
        slim.append(item)
    return {
        "records": slim,
        "total": len(slim),
        "all_total": len(records),
        "limit": config.HISTORY_LIMIT,
        "q": q,
        "media_type": mtype,
    }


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
    "videos": "VIDEO_DIR",
    "subtitles": "SUBTITLE_DIR",
    "archives": "ARCHIVE_DIR",
    "data": "DATA_DIR",
    "logs": "LOGS_DIR",
}

_DESKTOP_CATEGORIES = {
    "audio": "OUTPUT_DIR",
    "video": "VIDEO_DIR",
    "subtitle": "SUBTITLE_DIR",
    "archive": "ARCHIVE_DIR",
}

#: Docker / 远程部署下统一的中文提示，前端也会依据 can_open_local_folder 隐藏按钮
_REMOTE_FOLDER_HINT = (
    "当前为容器/服务器部署模式，无法打开访客本地的资源管理器，"
    "请直接使用网页上的下载按钮获取文件。"
)


def desktop_platform_id() -> str:
    """当前桌面平台标识；每次调用都重新读 ``sys.platform``，方便测试模拟三端。"""
    return config.detect_platform_id()


def build_open_folder_command(
    target: Path, platform_id: Optional[str] = None
) -> Optional[List[str]]:
    """拼装「打开目录」命令。

    Windows 返回 ``None``，由调用方走 ``os.startfile`` / ``explorer``；
    macOS 用 ``open``，Linux 用 ``xdg-open``。
    """
    pid = platform_id or desktop_platform_id()
    if pid == "macos":
        return ["open", str(target)]
    if pid == "linux":
        return ["xdg-open", str(target)]
    return None


def build_reveal_command(
    path: Path,
    platform_id: Optional[str] = None,
    which: Optional[Any] = None,
) -> Optional[List[str]]:
    """拼装「在文件管理器中选中该文件」命令。

    Windows 返回 ``None``（走 ``explorer /select,``）；macOS 用 ``open -R``
    由 Finder 直接高亮；Linux 依次尝试 nautilus / dolphin / nemo 的
    ``--select``，再退到 ``dbus-send`` 的 FileManager1 接口，最后才
    ``xdg-open`` 打开父目录。
    """
    pid = platform_id or desktop_platform_id()
    finder = which or shutil.which
    if pid == "macos":
        return ["open", "-R", str(path)]
    if pid != "linux":
        return None

    for name in ("nautilus", "dolphin", "nemo"):
        if finder(name):
            return [name, "--select", str(path)]
    if finder("dbus-send"):
        return [
            "dbus-send",
            "--session",
            "--print-reply",
            "--dest=org.freedesktop.FileManager1",
            "/org/freedesktop/FileManager1",
            "org.freedesktop.FileManager1.ShowItems",
            f"array:string:{path.as_uri()}",
            "string:",
        ]
    return ["xdg-open", str(path.parent)]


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
    if config.IS_DOCKER:
        raise HTTPException(status_code=400, detail=_REMOTE_FOLDER_HINT)

    folder = getattr(config, attr)
    resolved = _resolve_inside_data(Path(folder))
    if resolved is None:
        raise HTTPException(status_code=400, detail="目标目录不合法。")
    try:
        resolved.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"无法创建目录：{exc}") from exc

    platform_id = desktop_platform_id()
    command = build_open_folder_command(resolved, platform_id)
    try:
        if command is None:
            # Windows：数据目录用 shell 打开，其余目录交给 explorer
            if os.name != "nt" or not hasattr(os, "startfile"):
                raise HTTPException(status_code=400, detail="当前系统不支持打开本地目录。")
            if target == "data":
                os.startfile(str(resolved))  # type: ignore[attr-defined]
            else:
                run_hidden(["explorer", str(resolved)])
        else:
            subprocess.Popen(command, **no_window_kwargs())  # noqa: S603 - 命令与路径均已校验
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"无法打开目录：{exc}") from exc
    return {
        "opened": True,
        "target": target,
        "path": str(resolved),
        "platform": platform_id,
    }


@app.post("/api/desktop/reveal-file")
async def desktop_reveal_file(payload: Dict[str, Any]) -> Dict[str, Any]:
    category = str(payload.get("category") or "audio").strip().lower()
    filename = str(payload.get("filename") or "").strip()
    attr = _DESKTOP_CATEGORIES.get(category)
    if attr is None:
        raise HTTPException(status_code=400, detail="未知的文件类别。")
    if not filename:
        raise HTTPException(status_code=400, detail="缺少文件名。")
    if config.IS_DOCKER:
        raise HTTPException(status_code=400, detail=_REMOTE_FOLDER_HINT)

    base = getattr(config, attr)
    path = _safe_child(base, filename)
    if path is None:
        raise HTTPException(status_code=404, detail="文件不存在或路径不合法。")
    resolved = _resolve_inside_data(path)
    if resolved is None:
        raise HTTPException(status_code=400, detail="目标路径不在允许的数据目录内。")

    platform_id = desktop_platform_id()
    command = build_reveal_command(resolved, platform_id)
    try:
        if command is None:
            if os.name != "nt":
                raise HTTPException(status_code=400, detail="当前系统不支持定位本地文件。")
            quoted = str(resolved).replace('"', "")
            subprocess.Popen(  # noqa: S603 - 参数已固定，路径已校验
                f'explorer /select,"{quoted}"',
                shell=False,
                **no_window_kwargs(),
            )
        elif platform_id == "linux":
            # nautilus --select / dbus-send 在部分桌面环境下会静默失败，
            # 失败时退到打开父目录，至少把用户带到文件旁边。
            if command[0] == "xdg-open":
                subprocess.Popen(command, **no_window_kwargs())  # noqa: S603
            else:
                done = subprocess.run(command, **no_window_kwargs(), timeout=8, check=False)
                if done.returncode != 0:
                    subprocess.Popen(  # noqa: S603
                        ["xdg-open", str(resolved.parent)], **no_window_kwargs()
                    )
        else:
            subprocess.Popen(command, **no_window_kwargs())  # noqa: S603
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"无法定位文件：{exc}") from exc
    return {
        "revealed": True,
        "category": category,
        "path": str(resolved),
        "platform": platform_id,
    }


# ---------------------------------------------------------------------------
# V3.0：可插拔语音引擎与真人声音克隆库
# ---------------------------------------------------------------------------
class EngineActiveRequest(BaseModel):
    engine_id: str = "edge"


@app.get("/api/engines")
async def engines_list() -> Dict[str, Any]:
    from .engines import engine_registry

    return engine_registry.list_public()


@app.post("/api/engines/active")
async def engines_set_active(payload: EngineActiveRequest) -> Dict[str, Any]:
    from .engines import engine_registry, set_active_engine

    try:
        set_active_engine(payload.engine_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return engine_registry.list_public()


@app.post("/api/engines/{engine_id}/config")
async def engines_update_config(engine_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    from .engines import engine_registry, update_engine_config

    try:
        updated = update_engine_config(engine_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"engine_id": engine_id, "config": updated, "state": engine_registry.list_public()}


@app.post("/api/engines/{engine_id}/health")
async def engines_health(engine_id: str) -> Dict[str, Any]:
    from .engines import engine_registry, load_engine_settings

    engine = engine_registry.get(engine_id)
    if engine is None:
        raise HTTPException(status_code=404, detail=f"未知的语音引擎：{engine_id}")
    cfg = load_engine_settings()["engines"].get(engine_id, {})
    return await engine.health_check(cfg)


class EnginePreviewRequest(BaseModel):
    text: str = "你好，这是一段语音引擎试听。"
    voice_id: str = ""
    rate: float = 1.0


@app.post("/api/engines/{engine_id}/preview")
async def engines_preview(engine_id: str, payload: EnginePreviewRequest):
    """V3.1：在引擎设置中心内一键试听目标引擎（不写历史、后台自动清理）。"""
    import shutil

    from .engines import EngineError, engine_registry, load_engine_settings

    engine = engine_registry.get(engine_id)
    if engine is None:
        raise HTTPException(status_code=404, detail=f"未知的语音引擎：{engine_id}")
    sample_text = (payload.text or "").strip() or "你好，这是一段语音引擎试听。"
    sample_text = sample_text[:120]
    cfg = load_engine_settings()["engines"].get(engine_id, {})
    voice = (payload.voice_id or "").strip()
    if not voice:
        if engine_id == "edge":
            voice = config.DEFAULT_VOICE_ID
        elif engine_id == "openai_compat":
            voice = str(cfg.get("default_voice") or "zf_xiaoxiao")
        else:
            voice = "default"

    work_dir = config.TMP_DIR / f"eng_preview_{uuid.uuid4().hex[:10]}"
    work_dir.mkdir(parents=True, exist_ok=True)
    dest = work_dir / "preview.mp3"
    try:
        result = await engine.synthesize_segment(
            sample_text,
            voice,
            dest,
            rate=float(payload.rate or 1.0),
            cfg=cfg,
        )
        out_path = Path(result.path) if hasattr(result, "path") else dest
        if not out_path.exists() or out_path.stat().st_size == 0:
            raise EngineError("试听音频生成为空。")
    except EngineError as exc:
        shutil.rmtree(work_dir, ignore_errors=True)
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except Exception as exc:  # noqa: BLE001
        shutil.rmtree(work_dir, ignore_errors=True)
        raise HTTPException(status_code=502, detail=f"引擎试听失败：{exc}") from exc

    return FileResponse(
        out_path,
        media_type="audio/mpeg",
        headers={"Cache-Control": "no-store"},
        background=BackgroundTask(lambda: shutil.rmtree(str(work_dir), ignore_errors=True)),
    )


@app.get("/api/cloned-voices")
async def cloned_voices_list() -> Dict[str, Any]:
    from .voice_cloning import voice_cloning_manager

    voices = voice_cloning_manager.list_dicts()
    return {"voices": voices, "total": len(voices)}


@app.post("/api/cloned-voices")
async def cloned_voices_create(
    file: UploadFile = File(...),
    name: str = Form(...),
    gender: str = Form(default="neutral"),
    prompt_text: str = Form(default=""),
) -> Dict[str, Any]:
    from .voice_cloning import VoiceCloneError, voice_cloning_manager

    data = await file.read()
    try:
        voice = await asyncio.to_thread(
            voice_cloning_manager.create,
            name=name,
            filename=file.filename or "sample.wav",
            data=data,
            gender=gender,
            prompt_text=prompt_text,
        )
    except VoiceCloneError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return {"voice": voice}


@app.delete("/api/cloned-voices/{voice_id}")
async def cloned_voices_delete(voice_id: str) -> Dict[str, Any]:
    from .voice_cloning import voice_cloning_manager

    if not voice_cloning_manager.delete(voice_id):
        raise HTTPException(status_code=404, detail="克隆声音不存在。")
    return {"deleted": True, "id": voice_id}


@app.get("/api/cloned-voices/{voice_id}/sample")
async def cloned_voices_sample(request: Request, voice_id: str):
    from .voice_cloning import voice_cloning_manager

    path = voice_cloning_manager.sample_path(voice_id)
    if path is None:
        raise HTTPException(status_code=404, detail="参考干声文件不存在。")
    return _stream_file(request, path, download=False, download_name=path.name)


# ---------------------------------------------------------------------------
# V3.3.0：增量缓存 / 读音体检 / 母带预设 / 音效与片头片尾 / 声波视频 / 网页直采
# ---------------------------------------------------------------------------
class PronInspectRequest(BaseModel):
    text: str = ""
    use_pronunciation_dict: bool = True


class WebClipRequest(BaseModel):
    url: str = ""


class WaveformVideoRequest(BaseModel):
    audio_filename: str = ""
    srt_filename: str = ""
    title: str = "中文语音工坊"
    subtitle_line: str = ""
    aspect: str = "16:9"
    theme: str = "tech_blue"
    wave_style: str = "cline"
    burn_subtitles: bool = True


@app.get("/api/cache/stats")
async def cache_stats() -> Dict[str, Any]:
    from .segment_cache import segment_cache

    return segment_cache.stats()


@app.delete("/api/cache")
async def cache_clear() -> Dict[str, Any]:
    from .segment_cache import segment_cache

    return segment_cache.clear()


@app.post("/api/pronunciation/inspect")
async def pronunciation_inspect(payload: PronInspectRequest) -> Dict[str, Any]:
    from .pronunciation_inspector import inspect_pronunciation

    return inspect_pronunciation(
        payload.text or "",
        use_pronunciation_dict=payload.use_pronunciation_dict,
    )


@app.get("/api/mastering-presets")
async def mastering_presets() -> Dict[str, Any]:
    from .audio_merger import VOICE_MASTERING_PRESETS

    return {
        "presets": [
            {"id": k, "label": v["label"], "desc": v["desc"]}
            for k, v in VOICE_MASTERING_PRESETS.items()
        ]
    }


@app.get("/api/sfx")
async def sfx_list() -> Dict[str, Any]:
    from . import sfx as sfx_mod

    return {"items": sfx_mod.list_sfx()}


@app.post("/api/sfx/upload")
async def sfx_upload(
    file: UploadFile = File(...),
    name: str = Form(""),
) -> Dict[str, Any]:
    from . import sfx as sfx_mod

    data = await file.read()
    try:
        item = sfx_mod.save_custom_sfx(name=name, filename=file.filename or "sfx.wav", data=data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"item": item}


@app.delete("/api/sfx/{sfx_id}")
async def sfx_delete(sfx_id: str) -> Dict[str, Any]:
    from . import sfx as sfx_mod

    if not sfx_mod.delete_custom_sfx(sfx_id):
        raise HTTPException(status_code=404, detail="自定义音效不存在或不可删除内置音效。")
    return {"deleted": True, "id": sfx_id}


@app.get("/api/sfx/{sfx_id}/preview")
async def sfx_preview(request: Request, sfx_id: str):
    from . import sfx as sfx_mod

    path = sfx_mod.resolve_sfx_path(sfx_id)
    if path is None or not path.exists():
        raise HTTPException(status_code=404, detail="音效文件不存在。")
    return _stream_file(request, path, download=False, download_name=path.name)


@app.get("/api/jingles")
async def jingles_list() -> Dict[str, Any]:
    from . import sfx as sfx_mod

    return {"items": sfx_mod.list_jingles()}


@app.post("/api/jingles/upload")
async def jingles_upload(
    file: UploadFile = File(...),
    name: str = Form(""),
) -> Dict[str, Any]:
    from . import sfx as sfx_mod

    data = await file.read()
    try:
        item = sfx_mod.save_jingle(name=name, filename=file.filename or "jingle.mp3", data=data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"item": item}


@app.delete("/api/jingles/{jingle_id}")
async def jingles_delete(jingle_id: str) -> Dict[str, Any]:
    from . import sfx as sfx_mod

    if not sfx_mod.delete_jingle(jingle_id):
        raise HTTPException(status_code=404, detail="片头/片尾音频不存在。")
    return {"deleted": True, "id": jingle_id}


@app.post("/api/video/synthesize-waveform")
async def synthesize_waveform_video(payload: WaveformVideoRequest) -> Dict[str, Any]:
    """V3.3.0：基于已有成品音频一键渲染声波图文视频 (.mp4)。"""
    from . import waveform_video

    safe_audio = Path(payload.audio_filename or "").name
    if not safe_audio:
        raise HTTPException(status_code=400, detail="请先生成或指定一段音频文件。")
    audio_path = config.OUTPUT_DIR / safe_audio
    if not audio_path.exists():
        raise HTTPException(status_code=404, detail="找不到对应的音频文件。")

    srt_path: Optional[Path] = None
    if payload.srt_filename:
        cand = config.SUBTITLE_DIR / Path(payload.srt_filename).name
        if cand.exists():
            srt_path = cand
    else:
        auto_srt = config.SUBTITLE_DIR / f"{audio_path.stem}.srt"
        if auto_srt.exists():
            srt_path = auto_srt

    safe_title = sanitize_filename(payload.title or audio_path.stem) or "声波视频"
    out_name = f"{safe_title}_waveform_{int(time.time()) % 100000}.mp4"
    dest_mp4 = config.VIDEO_DIR / out_name
    loop = asyncio.get_running_loop()
    try:
        await loop.run_in_executor(
            None,
            lambda: waveform_video.export_waveform_video(
                audio_path,
                dest_mp4,
                title=payload.title or audio_path.stem,
                subtitle_line=payload.subtitle_line or "",
                aspect=payload.aspect or "16:9",
                theme=payload.theme or "tech_blue",
                wave_style=payload.wave_style or "cline",
                srt_path=srt_path,
                burn_subtitles=payload.burn_subtitles,
            ),
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return {
        "video_filename": out_name,
        "video_url": f"/api/videos/{out_name}",
        "download_url": f"/api/videos/{out_name}?download=1",
        "aspect": payload.aspect,
        "theme": payload.theme,
    }


@app.post("/api/clip-url")
async def clip_url(payload: WebClipRequest) -> Dict[str, Any]:
    """V3.3.0：网页链接正文直采（内置严格 SSRF 防护）。"""
    from .web_clipper import WebClipperError, fetch_and_extract_url

    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(None, lambda: fetch_and_extract_url(payload.url))
    except WebClipperError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# V3.4.0：波形峰值 / 单段热重录 / 播客发布套件 / 自动监控文件夹 / A/B 声音对比
# ---------------------------------------------------------------------------
class ResynthesizeSegmentRequest(BaseModel):
    segment_index: int = 0
    old_text: str = ""
    new_text: str = ""
    voice_id: str = ""
    rate: Optional[float] = None


class ShownotesRequest(BaseModel):
    title: str = "未命名单集"
    artist: str = ""
    description: str = ""
    duration_label: str = ""
    chapters: List[Dict[str, Any]] = Field(default_factory=list)
    style: str = "markdown"


class PublishPackageRequest(BaseModel):
    audio_filename: str = ""
    title: str = ""
    artist: str = ""
    album: str = ""
    description: str = ""
    chapters: List[Dict[str, Any]] = Field(default_factory=list)
    duration_ms: int = 0
    duration_label: str = ""
    subtitles: Dict[str, str] = Field(default_factory=dict)
    cover_data_url: str = ""


class WatchConfigRequest(BaseModel):
    input_dir: Optional[str] = None
    output_dir: Optional[str] = None
    voice_id: Optional[str] = None
    rate: Optional[float] = None
    export_format: Optional[str] = None
    generate_subtitles: Optional[bool] = None
    voice_mastering: Optional[str] = None
    poll_seconds: Optional[int] = None


class ABCompareCandidate(BaseModel):
    label: str = ""
    voice_id: str = config.DEFAULT_VOICE_ID
    rate: float = 1.0
    voice_mastering: str = "raw"


class ABCompareRequest(BaseModel):
    text: str = ""
    candidates: List[ABCompareCandidate] = Field(default_factory=list)


@app.get("/api/audio/{filename}/peaks")
async def audio_peaks(filename: str, bars: int = 240) -> Dict[str, Any]:
    from .waveform_peaks import extract_waveform_peaks

    safe = Path(filename or "").name
    path = config.OUTPUT_DIR / safe
    if not safe or not path.exists():
        raise HTTPException(status_code=404, detail="找不到对应的音频文件。")
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, lambda: extract_waveform_peaks(path, bars=bars))


@app.get("/api/tasks/{task_id}/manifest")
async def task_manifest(task_id: str) -> Dict[str, Any]:
    from .waveform_peaks import load_manifest

    data = load_manifest(task_id)
    if data is None:
        raise HTTPException(status_code=404, detail="未找到该任务的分段清单。")
    return data


@app.post("/api/tasks/{task_id}/resynthesize-segment")
async def resynthesize_segment(task_id: str, payload: ResynthesizeSegmentRequest) -> Dict[str, Any]:
    """V3.4.0：单段原地改字/换声/调速并借助分段缓存 2 秒热重拼成品。"""
    from .waveform_peaks import load_manifest, save_manifest

    manifest = load_manifest(task_id)
    if manifest is None:
        raise HTTPException(status_code=404, detail="未找到该任务的分段清单，请先重新生成一次音频。")

    full_text = str(manifest.get("text") or "")
    old_t = (payload.old_text or "").strip()
    new_t = (payload.new_text or "").strip()
    if new_t:
        wrapped = new_t
        if payload.voice_id:
            vname = config.voice_display_name(payload.voice_id)
            wrapped = f"[声音:{vname}]{wrapped}[默认声音]"
        if payload.rate and abs(float(payload.rate) - float(manifest.get("rate") or 1.0)) >= 0.02:
            wrapped = f"[语速 {float(payload.rate):.2f}x]{wrapped}[恢复语速]"
        if old_t and old_t in full_text:
            full_text = full_text.replace(old_t, wrapped, 1)

    work_dir = config.TMP_DIR / f"rerec_{uuid.uuid4().hex[:10]}"
    record, _ = await task_manager.render_document(
        text=full_text,
        voice_id=str(manifest.get("voice_id") or config.DEFAULT_VOICE_ID),
        work_dir=work_dir,
        rate=float(manifest.get("rate") or 1.0),
        auto_pause=bool(manifest.get("auto_pause", True)),
        pause_profile=manifest.get("pause_profile"),
        filename=str(manifest.get("filename") or ""),
        source_name=str(manifest.get("source_name") or ""),
        generate_subtitles=bool(manifest.get("generate_subtitles", True)),
        parse_dialogue_prefix=bool(manifest.get("parse_dialogue_prefix", False)),
        use_pronunciation_dict=bool(manifest.get("use_pronunciation_dict", False)),
        export_format=str(manifest.get("export_format") or config.DEFAULT_EXPORT_FORMAT),
        mp3_bitrate=str(manifest.get("mp3_bitrate") or "128k"),
        loudnorm=bool(manifest.get("loudnorm", False)),
        bgm=manifest.get("bgm"),
        voice_mastering=str(manifest.get("voice_mastering") or "raw"),
        intro_id=str(manifest.get("intro_id") or ""),
        outro_id=str(manifest.get("outro_id") or ""),
        intro_crossfade_ms=int(manifest.get("intro_crossfade_ms") or 400),
        metadata=manifest.get("metadata"),
    )
    record["task_id"] = task_id
    manifest["text"] = full_text
    manifest["segments"] = record.get("segments_preview") or []
    manifest["audio_filename"] = record.get("audio_filename", "")
    manifest["subtitles"] = record.get("subtitles") or {}
    save_manifest(task_id, manifest)
    return {"result": record, "updated_text": full_text}


@app.post("/api/publish/shownotes")
async def publish_shownotes(payload: ShownotesRequest) -> Dict[str, Any]:
    from .publisher import generate_shownotes

    text = generate_shownotes(
        title=payload.title,
        chapters=payload.chapters,
        duration_label=payload.duration_label,
        artist=payload.artist,
        description=payload.description,
        style=payload.style or "markdown",
    )
    return {"shownotes": text, "style": payload.style or "markdown"}


@app.post("/api/publish/package")
async def publish_package(payload: PublishPackageRequest) -> Dict[str, Any]:
    from .publisher import build_podcast_package

    safe_audio = Path(payload.audio_filename or "").name
    audio_path = config.OUTPUT_DIR / safe_audio
    if not safe_audio or not audio_path.exists():
        raise HTTPException(status_code=404, detail="找不到对应的成品音频文件。")

    cover_path = _decode_cover_data_url(payload.cover_data_url)
    sub_paths = [
        config.SUBTITLE_DIR / Path(fname).name
        for fname in (payload.subtitles or {}).values()
        if fname
    ]
    safe_title = sanitize_filename(payload.title or audio_path.stem) or "podcast_episode"
    zip_name = f"{safe_title}_podcast_kit_{int(time.time()) % 100000}.zip"
    dest_zip = config.ARCHIVE_DIR / zip_name
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(
        None,
        lambda: build_podcast_package(
            audio_path=audio_path,
            dest_zip=dest_zip,
            title=payload.title or audio_path.stem,
            artist=payload.artist or "",
            album=payload.album or "",
            description=payload.description or "",
            chapters=payload.chapters,
            duration_ms=payload.duration_ms,
            duration_label=payload.duration_label,
            subtitle_paths=sub_paths,
            cover_path=cover_path,
        ),
    )
    return {
        "zip_filename": zip_name,
        "zip_url": f"/api/archives/{zip_name}",
        "download_url": f"/api/archives/{zip_name}?download=1",
    }


@app.get("/api/watch/config")
async def watch_get_config() -> Dict[str, Any]:
    from .watch_folder import watch_folder_service

    return watch_folder_service.get_config()


@app.post("/api/watch/config")
async def watch_save_config(payload: WatchConfigRequest) -> Dict[str, Any]:
    from .watch_folder import watch_folder_service

    try:
        return watch_folder_service.save_config(payload.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/watch/start")
async def watch_start() -> Dict[str, Any]:
    from .watch_folder import watch_folder_service

    try:
        return watch_folder_service.start()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/watch/stop")
async def watch_stop() -> Dict[str, Any]:
    from .watch_folder import watch_folder_service

    return watch_folder_service.stop()


@app.get("/api/watch/logs")
async def watch_logs() -> Dict[str, Any]:
    from .watch_folder import watch_folder_service

    return {"logs": watch_folder_service.logs()}


@app.post("/api/ab-compare")
async def ab_compare(payload: ABCompareRequest) -> Dict[str, Any]:
    """V3.4.0：一句短文本并发合成 2~4 个播音员/母带方案并排试听对比。"""
    from . import audio_merger as _am
    from .engines import is_valid_voice

    text = (payload.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="请输入用于对比试听的短句。")
    if len(text) > 120:
        raise HTTPException(status_code=400, detail="对比试听文本请控制在 120 字以内。")
    cands = (payload.candidates or [])[:4]
    if len(cands) < 1:
        raise HTTPException(status_code=400, detail="请至少选择 1 个对比方案。")

    work_dir = config.TMP_DIR / f"ab_{uuid.uuid4().hex[:10]}"
    work_dir.mkdir(parents=True, exist_ok=True)
    out_items: List[Dict[str, Any]] = []
    loop = asyncio.get_running_loop()

    for idx, c in enumerate(cands):
        vid = (c.voice_id or config.DEFAULT_VOICE_ID).strip()
        if not is_valid_voice(vid):
            vid = config.DEFAULT_VOICE_ID
        job = tts_engine.SegmentJob(idx=idx, text=text, voice_id=vid, rate=float(c.rate or 1.0))
        res_map = await tts_engine.synthesize_segments(
            [job], vid, work_dir, rate=float(c.rate or 1.0), collect_timing=False, use_cache=False
        )
        raw_path = res_map[idx].path
        final_name = f"ab_{uuid.uuid4().hex[:8]}.mp3"
        final_path = config.PREVIEW_DIR / final_name
        if c.voice_mastering and c.voice_mastering != "raw":
            audio = await loop.run_in_executor(None, lambda p=raw_path: _am.load_audio(p))
            mastered = await loop.run_in_executor(None, lambda a=audio, m=c.voice_mastering: _am.apply_voice_mastering(a, m))
            await loop.run_in_executor(None, lambda a=mastered, d=final_path: _am.export_mp3(a, d))
        else:
            import shutil

            shutil.copy2(raw_path, final_path)
        out_items.append(
            {
                "index": idx,
                "label": c.label or f"{config.voice_display_name(vid)} · {c.voice_mastering}",
                "voice_id": vid,
                "rate": float(c.rate or 1.0),
                "voice_mastering": c.voice_mastering or "raw",
                "audio_url": f"/api/ab-preview/{final_name}",
            }
        )
    return {"items": out_items}


@app.get("/api/ab-preview/{filename}")
async def ab_preview_file(request: Request, filename: str):
    safe = Path(filename or "").name
    if not safe.startswith("ab_") or not safe.endswith(".mp3"):
        raise HTTPException(status_code=404, detail="试听文件不存在。")
    path = config.PREVIEW_DIR / safe
    if not path.exists():
        raise HTTPException(status_code=404, detail="试听文件已过期或不存在。")
    return _stream_file(request, path, download=False, download_name=safe)


# ---------------------------------------------------------------------------
# V3.5.0：可插拔 ASR 录音转稿 / 一键流水线 / 连载项目空间与整季 RSS / 音频质检
# ---------------------------------------------------------------------------
class AsrConfigRequest(BaseModel):
    provider: Optional[str] = None
    base_url: Optional[str] = None
    model: Optional[str] = None
    api_key: Optional[str] = None
    language: Optional[str] = None
    remove_fillers: Optional[bool] = None


class WorkflowCreateRequest(BaseModel):
    name: str
    desc: str = ""
    steps: Dict[str, Any] = Field(default_factory=dict)


class WorkflowRunRequest(BaseModel):
    text: str = ""
    filename: str = ""


class ProjectCreateRequest(BaseModel):
    name: str
    author: str = ""
    description: str = ""
    base_url: str = "https://example.com/podcast/"
    default_voice_id: str = config.DEFAULT_VOICE_ID
    default_mastering: str = "podcast_warm"


@app.get("/api/asr/config")
async def asr_get_config() -> Dict[str, Any]:
    from .asr_engine import load_asr_config

    return load_asr_config(mask_key=True)


@app.post("/api/asr/config")
async def asr_save_config(payload: AsrConfigRequest) -> Dict[str, Any]:
    from .asr_engine import save_asr_config

    return save_asr_config(payload.model_dump(exclude_none=True))


@app.post("/api/asr/transcribe")
async def asr_transcribe(file: UploadFile = File(...)) -> Dict[str, Any]:
    from .asr_engine import transcribe_bytes

    data = await file.read()
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(None, lambda: transcribe_bytes(data, file.filename or "audio.wav"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/workflows")
async def workflows_list() -> Dict[str, Any]:
    from .workflows import list_workflows

    return {"items": list_workflows()}


@app.post("/api/workflows")
async def workflows_create(payload: WorkflowCreateRequest) -> Dict[str, Any]:
    from .workflows import create_workflow

    try:
        item = create_workflow(payload.name, payload.desc, payload.steps)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"item": item}


@app.delete("/api/workflows/{wf_id}")
async def workflows_delete(wf_id: str) -> Dict[str, Any]:
    from .workflows import delete_workflow

    if not delete_workflow(wf_id):
        raise HTTPException(status_code=404, detail="自定义流水线不存在或内置模板不可删除。")
    return {"deleted": True, "id": wf_id}


@app.post("/api/workflows/{wf_id}/run")
async def workflows_run(wf_id: str, payload: WorkflowRunRequest) -> Dict[str, Any]:
    from .workflows import get_workflow, send_webhook_notification

    wf = get_workflow(wf_id)
    if wf is None:
        raise HTTPException(status_code=404, detail="未找到指定流水线。")
    steps = wf.get("steps") or {}
    body = (payload.text or "").strip()
    if not body:
        raise HTTPException(status_code=400, detail="请先输入正文再运行流水线。")
    if steps.get("clean_text", True):
        body = clean_text(body)

    voice_id = str(steps.get("voice_id") or config.DEFAULT_VOICE_ID)
    rate = float(steps.get("rate") or 1.0)
    preset = str(steps.get("preset") or "standard")
    profile = config.PAUSE_PRESETS.get(preset) or config.DEFAULT_PAUSE_PROFILE
    state = task_manager.create()

    async def _run_and_notify() -> None:
        await task_manager.run(
            state,
            text=body,
            voice_id=voice_id,
            rate=rate,
            auto_pause=True,
            pause_profile=profile,
            filename=payload.filename or default_filename(body),
            generate_subtitles=bool(steps.get("generate_subtitles", True)),
            export_format=str(steps.get("export_format") or "mp3_192"),
            voice_mastering=str(steps.get("voice_mastering") or "raw"),
            auto_bilingual=bool(steps.get("auto_bilingual", False)),
            study_repeat=int(steps.get("study_repeat") or 1),
            study_pause_sec=float(steps.get("study_pause_sec") or 0.0),
        )
        wh = str(steps.get("webhook_url") or "").strip()
        if wh and state.status == "done" and state.result:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(
                None,
                lambda: send_webhook_notification(
                    wh,
                    {
                        "event": "workflow.completed",
                        "workflow": wf.get("name"),
                        "filename": state.result.get("audio_filename"),
                        "duration_label": state.result.get("duration_label"),
                        "char_count": state.result.get("char_count"),
                    },
                ),
            )

    asyncio.create_task(_run_and_notify())
    return {"task_id": state.task_id, "workflow": wf["name"], "status": state.status}


@app.get("/api/projects")
async def projects_list() -> Dict[str, Any]:
    from .projects import list_projects

    return {"items": list_projects()}


@app.post("/api/projects")
async def projects_create(payload: ProjectCreateRequest) -> Dict[str, Any]:
    from .projects import create_project

    try:
        item = create_project(
            name=payload.name,
            author=payload.author,
            description=payload.description,
            base_url=payload.base_url,
            default_voice_id=payload.default_voice_id,
            default_mastering=payload.default_mastering,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"item": item}


@app.delete("/api/projects/{project_id}")
async def projects_delete(project_id: str) -> Dict[str, Any]:
    from .projects import delete_project

    if not delete_project(project_id):
        raise HTTPException(status_code=404, detail="项目不存在。")
    return {"deleted": True, "id": project_id}


@app.post("/api/projects/{project_id}/attach/{record_id}")
async def projects_attach(project_id: str, record_id: str) -> Dict[str, Any]:
    from .projects import attach_episode

    proj = attach_episode(project_id, record_id)
    if proj is None:
        raise HTTPException(status_code=404, detail="项目不存在。")
    return {"item": proj}


@app.get("/api/projects/{project_id}/rss")
async def projects_rss(project_id: str):
    from fastapi.responses import Response
    from .projects import build_project_rss_feed, get_project

    proj = get_project(project_id)
    if proj is None:
        raise HTTPException(status_code=404, detail="项目不存在。")
    ep_ids = set(proj.get("episode_ids") or [])
    all_hist = load_history()
    episodes = [h for h in all_hist if h.get("id") in ep_ids]
    xml_text = build_project_rss_feed(proj, episodes)
    return Response(
        content=xml_text.encode("utf-8"),
        media_type="application/rss+xml; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{project_id}_feed.xml"'},
    )


@app.post("/api/audio/{filename}/qc")
async def audio_qc_check(filename: str) -> Dict[str, Any]:
    from .audio_qc import analyze_audio_qc

    safe = Path(filename or "").name
    path = config.OUTPUT_DIR / safe
    if not safe or not path.exists():
        raise HTTPException(status_code=404, detail="找不到对应的音频文件。")
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, lambda: analyze_audio_qc(path))


@app.post("/api/audio/{filename}/qc-fix")
async def audio_qc_fix(filename: str) -> Dict[str, Any]:
    from .audio_qc import fix_audio_loudness

    safe = Path(filename or "").name
    path = config.OUTPUT_DIR / safe
    if not safe or not path.exists():
        raise HTTPException(status_code=404, detail="找不到对应的音频文件。")
    loop = asyncio.get_running_loop()
    try:
        report = await loop.run_in_executor(None, lambda: fix_audio_loudness(path))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"fixed": True, "filename": safe, "qc": report}


# ---------------------------------------------------------------------------
# 异常处理
# ---------------------------------------------------------------------------
@app.exception_handler(DocParseError)
async def doc_parse_error_handler(request: Request, exc: DocParseError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})
