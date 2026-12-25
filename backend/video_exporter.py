"""V2.3：PPT（.pptx）一键合成 1080p/720p 讲解视频（.mp4）。

三层跨平台画面渲染：
1. Windows PowerPoint / WPS COM 静帧导出；
2. LibreOffice --headless → PDF → PyMuPDF 渲染；
3. 纯 Python Pillow 1080p 演示卡片 / 用户自定义图片序列兜底。

所有 ffmpeg 调用统一走 :func:`audio_merger.run_hidden`（Windows 携带
``CREATE_NO_WINDOW``），并在 ``cwd=work_dir`` 下使用相对文件名传字幕，
彻底规避 Windows 盘符冒号在 filtergraph 中的转义问题。
"""
from __future__ import annotations

import asyncio
import importlib
import importlib.util
import math
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import config, subtitle_generator
from .audio_merger import (
    AudioDecodeError,
    build_track,
    duration_ms,
    ensure_ffmpeg,
    export_wav,
    load_audio,
    make_silence,
    mix_with_bgm,
    normalize_loudness,
    run_hidden,
)
from .bgm import bgm_manager
from .doc_parser import SlideScript, parse_pptx_slides
from .pronunciation import apply_to_segments, pronunciation_manager
from .task_manager import (
    STAGE_CANCELLED,
    STAGE_DONE,
    STAGE_FAILED,
    STAGE_MERGING,
    STAGE_PREPARING,
    STAGE_SUBTITLING,
    STAGE_SYNTHESIZING,
    SynthesisCancelled,
    TaskState,
    add_history,
    sanitize_filename,
)
from .text_processor import build_segments, merge_segments_for_synthesis
from .tts_engine import SegmentJob, synthesize_segments

# ---------------------------------------------------------------------------
# 上传会话（pptx + 可选自定义图片序列）
# ---------------------------------------------------------------------------
_staging_lock = threading.RLock()
_sessions: Dict[str, Dict[str, Any]] = {}


def stage_pptx(
    data: bytes,
    filename: str,
    images: Optional[Sequence[Tuple[str, bytes]]] = None,
) -> Dict[str, Any]:
    session_id = uuid.uuid4().hex[:12]
    work_dir = config.TMP_DIR / f"pptx_{session_id}"
    work_dir.mkdir(parents=True, exist_ok=True)
    pptx_path = work_dir / "source.pptx"
    pptx_path.write_bytes(data)
    image_paths: List[str] = []
    for index, (name, blob) in enumerate(images or []):
        ext = Path(name or "").suffix.lower()
        if ext not in (".png", ".jpg", ".jpeg", ".webp"):
            ext = ".png"
        path = work_dir / f"custom_{index:03d}{ext}"
        path.write_bytes(blob)
        image_paths.append(str(path))
    session = {
        "session_id": session_id,
        "work_dir": str(work_dir),
        "pptx_path": str(pptx_path),
        "filename": filename,
        "custom_images": image_paths,
        "created_at": time.time(),
    }
    with _staging_lock:
        if len(_sessions) > 40:
            for key in list(_sessions.keys())[: len(_sessions) - 20]:
                _sessions.pop(key, None)
        _sessions[session_id] = session
    return session


def get_session(session_id: str) -> Optional[Dict[str, Any]]:
    with _staging_lock:
        return _sessions.get(str(session_id or ""))


def drop_session(session_id: str) -> None:
    with _staging_lock:
        session = _sessions.pop(str(session_id or ""), None)
    if session:
        shutil.rmtree(session["work_dir"], ignore_errors=True)


# ---------------------------------------------------------------------------
# 渲染能力探测
# ---------------------------------------------------------------------------
def find_soffice() -> Optional[str]:
    candidates = [
        shutil.which("soffice"),
        shutil.which("libreoffice"),
        "/usr/bin/soffice",
        "/Applications/LibreOffice.app/Contents/MacOS/soffice",
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    ]
    for item in candidates:
        if item and Path(item).exists():
            return item
    return None


def powerpoint_available() -> bool:
    if not config.PLATFORM_ID == "windows":
        return False
    try:
        import win32com.client  # noqa: F401

        return True
    except Exception:
        return False


def detect_capabilities() -> Dict[str, Any]:
    soffice = find_soffice()
    com = powerpoint_available()
    # PyMuPDF 是可选依赖：动态探测，避免桌面包被其 ONNX 模型拖大。
    pdf_ok = bool(
        importlib.util.find_spec("pymupdf") or importlib.util.find_spec("fitz")
    )
    try:
        from PIL import Image  # noqa: F401

        pillow_ok = True
    except ImportError:
        pillow_ok = False
    preferred = "powerpoint" if com else ("libreoffice" if soffice and pdf_ok else "pillow_card")
    return {
        "powerpoint": com,
        "libreoffice": bool(soffice and pdf_ok),
        "soffice_path": soffice or "",
        "pillow_card": pillow_ok,
        "preferred": preferred,
        "custom_images": True,
        "resolutions": list(config.VIDEO_RESOLUTIONS),
        "transitions": list(config.VIDEO_TRANSITIONS),
        "subtitle_modes": list(config.VIDEO_SUBTITLE_MODES),
    }


# ---------------------------------------------------------------------------
# 画面渲染
# ---------------------------------------------------------------------------
def _save_standard(path: Path, image) -> Path:
    from PIL import Image

    rgb = image.convert("RGB")
    rgb.save(path, format="PNG")
    return path


def _font_path(size: int):
    from PIL import ImageFont

    candidates = [
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\msyhbd.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _wrap_text(text: str, font, max_width: int, draw) -> List[str]:
    lines: List[str] = []
    for paragraph in (text or "").splitlines():
        current = ""
        for char in paragraph:
            trial = current + char
            if current and draw.textlength(trial, font=font) > max_width:
                lines.append(current)
                current = char
            else:
                current = trial
        if current:
            lines.append(current)
    return lines


def render_pillow_card(
    slide: SlideScript,
    size: Tuple[int, int],
    index: int,
    total: int,
) -> Any:
    """纯 Pillow 1080p 演示卡片：清爽排版，零外部依赖。"""
    from PIL import Image, ImageDraw

    width, height = size
    image = Image.new("RGB", size, (18, 28, 48))
    draw = ImageDraw.Draw(image)
    # 简洁的装饰条，避免纯色卡片过于单调
    draw.rectangle((0, 0, width, 10), fill=(59, 130, 246))
    draw.rectangle((0, height - 6, width, height), fill=(30, 41, 59))

    title_font = _font_path(int(height * 0.062))
    body_font = _font_path(int(height * 0.036))
    meta_font = _font_path(int(height * 0.026))

    title = (slide.title or f"第 {index} 页").strip()
    title_lines = _wrap_text(title, title_font, width - 160, draw)[:3]
    y = int(height * 0.14)
    for line in title_lines:
        draw.text((80, y), line, font=title_font, fill=(255, 255, 255))
        y += int(height * 0.085)

    body = slide.body or slide.notes or slide.script
    body_lines = _wrap_text(body, body_font, width - 160, draw)
    max_lines = max(4, int((height - y - 110) / (height * 0.055)))
    for line in body_lines[:max_lines]:
        draw.text((80, y), line, font=body_font, fill=(214, 224, 240))
        y += int(height * 0.055)

    draw.text(
        (width - 190, height - 70),
        f"{index} / {total}",
        font=meta_font,
        fill=(148, 163, 184),
    )
    return image


def _render_with_powerpoint(pptx_path: Path, out_dir: Path, count: int) -> List[Path]:
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    app = None
    presentation = None
    try:
        app = win32com.client.DispatchEx("PowerPoint.Application")
        try:
            app.Visible = False
        except Exception:
            pass
        presentation = app.Presentations.Open(str(pptx_path), WithWindow=False)
        presentation.Export(str(out_dir), "PNG", 1920, 1080)
    finally:
        if presentation is not None:
            try:
                presentation.Close()
            except Exception:
                pass
        if app is not None:
            try:
                app.Quit()
            except Exception:
                pass
        pythoncom.CoUninitialize()
    files = sorted(out_dir.glob("Slide*.PNG"), key=lambda p: _natural_key(p.name))
    if not files:
        files = sorted(out_dir.glob("slide*.png"), key=lambda p: _natural_key(p.name))
    if not files:
        raise RuntimeError("PowerPoint 导出图片失败，请确认文件包含可见幻灯片。")
    return files[:count]


def _natural_key(name: str):
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", name)]


def _load_pymupdf():
    """按需加载 PyMuPDF（新包名 pymupdf / 旧别名 fitz 均可）。"""
    for name in ("pymupdf", "fitz"):
        try:
            return importlib.import_module(name)
        except ImportError:
            continue
    raise RuntimeError("当前环境缺少 PyMuPDF，LibreOffice 渲染不可用。")


def _render_with_libreoffice(
    pptx_path: Path, out_dir: Path, count: int
) -> List[Path]:
    fitz = _load_pymupdf()
    soffice = find_soffice()
    if not soffice:
        raise RuntimeError("未找到 LibreOffice。")
    run_hidden(
        [
            soffice,
            "--headless",
            "--norestore",
            "--convert-to",
            "pdf",
            "--outdir",
            str(out_dir),
            str(pptx_path),
        ],
        capture_output=True,
        check=False,
        timeout=300,
    )
    pdf = out_dir / "source.pdf"
    if not pdf.exists():
        pdf = next(iter(out_dir.glob("*.pdf")), None)
    if pdf is None or not Path(pdf).exists():
        raise RuntimeError("LibreOffice 未能把 PPTX 转成 PDF。")
    document = fitz.open(str(pdf))
    images: List[Path] = []
    try:
        for page_index, page in enumerate(document):
            if page_index >= count:
                break
            pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
            path = out_dir / f"slide_{page_index:04d}.png"
            pix.save(str(path))
            images.append(path)
    finally:
        document.close()
    return images


def render_slide_images(
    pptx_path: Path,
    work_dir: Path,
    slides: Sequence[SlideScript],
    *,
    engine: str = "auto",
    custom_images: Optional[Sequence[Path]] = None,
) -> Tuple[List[Path], str]:
    """返回等长于 ``slides`` 的 PNG 路径列表与实际使用的引擎名。"""
    from PIL import Image, ImageOps

    work_dir = Path(work_dir)
    out_dir = work_dir / "slides"
    out_dir.mkdir(parents=True, exist_ok=True)
    total = len(slides)

    if custom_images:
        images: List[Path] = []
        for index, source in enumerate(custom_images[:total]):
            with Image.open(source) as raw:
                fitted = ImageOps.pad(raw.convert("RGB"), (1920, 1080), color=(0, 0, 0))
            images.append(_save_standard(out_dir / f"slide_{index:04d}.png", fitted))
        while len(images) < total:
            images.append(images[-1] if images else _save_standard(
                out_dir / "slide_0000.png", render_pillow_card(slides[0], (1920, 1080), 1, total)
            ))
        return images, "custom_images"

    chosen = engine or "auto"
    if chosen == "auto":
        chosen = detect_capabilities()["preferred"]

    sourced: List[Path] = []
    used = chosen
    try:
        if chosen == "powerpoint":
            sourced = _render_with_powerpoint(Path(pptx_path), out_dir, total)
        elif chosen == "libreoffice":
            sourced = _render_with_libreoffice(Path(pptx_path), out_dir, total)
        else:
            used = "pillow_card"
    except Exception:
        sourced = []
        used = "pillow_card"

    images: List[Path] = []
    for index, slide in enumerate(slides):
        if index < len(sourced):
            with Image.open(sourced[index]) as raw:
                fitted = ImageOps.pad(raw.convert("RGB"), (1920, 1080), color=(0, 0, 0))
            image = fitted
        else:
            image = render_pillow_card(slide, (1920, 1080), index + 1, total)
        images.append(_save_standard(out_dir / f"slide_{index:04d}.png", image))
    return images, used


# ---------------------------------------------------------------------------
# ffmpeg 视频合成
# ---------------------------------------------------------------------------
def normalize_video_options(payload: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    raw = payload if isinstance(payload, dict) else {}
    resolution = str(raw.get("resolution") or config.VIDEO_DEFAULT_RESOLUTION).strip()
    if resolution not in config.VIDEO_RESOLUTIONS:
        resolution = config.VIDEO_DEFAULT_RESOLUTION
    transition = str(raw.get("transition") or "none").strip()
    if transition not in config.VIDEO_TRANSITIONS:
        transition = "none"
    subtitle_mode = str(raw.get("subtitle_mode") or config.VIDEO_DEFAULT_SUBTITLE_MODE).strip()
    if subtitle_mode not in config.VIDEO_SUBTITLE_MODES:
        subtitle_mode = config.VIDEO_DEFAULT_SUBTITLE_MODE
    subtitle_style = str(raw.get("subtitle_style") or config.VIDEO_DEFAULT_SUBTITLE_STYLE).strip().lower()
    if subtitle_style not in config.VIDEO_SUBTITLE_STYLES:
        subtitle_style = config.VIDEO_DEFAULT_SUBTITLE_STYLE

    def _ms(key: str, default: int, lo: int, hi: int) -> int:
        try:
            value = int(round(float(raw.get(key, default))))
        except (TypeError, ValueError):
            value = default
        return max(lo, min(hi, value))

    return {
        "resolution": resolution,
        "transition": transition,
        "subtitle_mode": subtitle_mode,
        "subtitle_style": subtitle_style,
        "slide_pause_ms": _ms("slide_pause_ms", config.VIDEO_SLIDE_PAUSE_MS, 0, 5000),
        "empty_slide_ms": _ms("empty_slide_ms", config.VIDEO_EMPTY_SLIDE_MS, 500, 10000),
        "engine": str(raw.get("engine") or "auto").strip(),
        "pptx_mode": str(raw.get("pptx_mode") or "smart").strip(),
    }


def build_video(
    images: Sequence[Path],
    audio_path: Path,
    durations_ms: Sequence[int],
    dest: Path,
    *,
    resolution: str = config.VIDEO_DEFAULT_RESOLUTION,
    transition: str = "none",
    subtitle_srt: Optional[Path] = None,
    subtitle_style: str = config.VIDEO_DEFAULT_SUBTITLE_STYLE,
    work_dir: Optional[Path] = None,
) -> Path:
    """用内置 ffmpeg 把图片序列 + 音轨合成 MP4。

    ``cwd=work_dir`` 且 concat / 字幕全部使用相对文件名，避免 Windows 盘符
    冒号在 filtergraph 中被当作选项分隔符。
    """
    if not images:
        raise RuntimeError("没有可合成的图片序列。")
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    work = Path(work_dir or (config.TMP_DIR / f"video_{uuid.uuid4().hex[:10]}"))
    work.mkdir(parents=True, exist_ok=True)

    w, h = config.VIDEO_RESOLUTIONS.get(resolution, config.VIDEO_RESOLUTIONS[config.VIDEO_DEFAULT_RESOLUTION]).split("x")
    width, height = int(w), int(h)
    concat_lines: List[str] = []
    for index, image in enumerate(images):
        target = work / f"frame_{index:04d}.png"
        if Path(image).resolve() != target.resolve():
            shutil.copyfile(image, target)
        duration = max(1, int(durations_ms[index])) / 1000.0
        concat_lines.append(f"file 'frame_{index:04d}.png'")
        concat_lines.append(f"duration {duration:.3f}")
    # concat demuxer 的尾帧坑：末尾重复最后一张（duration 可省略）
    concat_lines.append(f"file 'frame_{len(images) - 1:04d}.png'")
    (work / "concat.txt").write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

    filters = [
        f"scale={width}:{height}:force_original_aspect_ratio=decrease",
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black",
    ]
    if transition == "fade":
        cursor = 0.0
        base_fade = float(config.VIDEO_FADE_SECONDS)
        for index, duration_ms_i in enumerate(durations_ms):
            dur_s = max(0.05, int(duration_ms_i) / 1000.0)
            # 短页安全钳制：淡入/淡出各不超过单页时长的 35%，防止重叠闪黑
            fade = min(base_fade, dur_s * 0.35)
            start = cursor
            end = cursor + dur_s
            if index > 0:
                filters.append(f"fade=t=in:st={start:.3f}:d={fade:.3f}")
            if index < len(durations_ms) - 1:
                filters.append(f"fade=t=out:st={max(start, end - fade):.3f}:d={fade:.3f}")
            cursor = end
    if subtitle_srt is not None:
        shutil.copyfile(subtitle_srt, work / "subs.srt")
        style_str = config.VIDEO_SUBTITLE_STYLES.get(
            subtitle_style,
            config.VIDEO_SUBTITLE_STYLES[config.VIDEO_DEFAULT_SUBTITLE_STYLE],
        )
        filters.append(f"subtitles=subs.srt:force_style='{style_str}'")

    cmd = [
        ensure_ffmpeg(),
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        "concat.txt",
        "-i",
        str(Path(audio_path).resolve()),
        "-vf",
        ",".join(filters),
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(config.VIDEO_FPS),
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        "-shortest",
        str(dest.resolve()),
    ]
    proc = run_hidden(cmd, cwd=work, capture_output=True, check=False)
    if proc.returncode != 0 or not dest.exists() or dest.stat().st_size == 0:
        detail = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"视频合成失败：{detail[-600:] or 'ffmpeg 返回非零退出码'}")
    return dest


# ---------------------------------------------------------------------------
# 异步任务：逐页配音 → 音画同步 → 字幕 → MP4
# ---------------------------------------------------------------------------
def _update_state(
    state: TaskState,
    *,
    status: Optional[str] = None,
    progress: Optional[int] = None,
    label: Optional[str] = None,
    message: Optional[str] = None,
) -> None:
    from .task_manager import STAGE_LABELS

    if status:
        state.status = status
        state.stage_label = STAGE_LABELS.get(status, state.stage_label)
    if label:
        state.stage_label = label
    if progress is not None:
        state.progress = max(0, min(100, int(progress)))
    if message is not None:
        state.message = message
    state.updated_at = time.time()


async def synthesize_pptx_video(
    state: TaskState,
    *,
    session_id: str,
    options: Optional[Dict[str, Any]] = None,
    voice_id: str = config.DEFAULT_VOICE_ID,
    rate: float = 1.0,
    auto_pause: bool = True,
    pause_profile: Optional[Dict[str, int]] = None,
    filename: str = "",
    source_name: str = "",
    bgm: Optional[Dict[str, Any]] = None,
    loudnorm: bool = False,
    use_pronunciation_dict: bool = True,
    slide_overrides: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """任务入口：产出 MP4 + 外挂 SRT，并写入历史记录。"""
    work_dir = config.TMP_DIR / f"video_task_{state.task_id}"
    work_dir.mkdir(parents=True, exist_ok=True)
    opts = normalize_video_options(options)
    session = get_session(session_id)
    if session is None:
        raise ValueError("PPT 会话已过期，请重新上传。")

    def check_cancel() -> None:
        if state.cancel_requested:
            raise SynthesisCancelled()

    try:
        _update_state(state, status=STAGE_PREPARING, progress=2, message="正在提取幻灯片…")
        await asyncio.sleep(0)
        slides = parse_pptx_slides(Path(session["pptx_path"]), mode=opts["pptx_mode"])
        if not slides:
            raise ValueError("该 PPT 中没有幻灯片。")
        # V2.5：应用前端逐页讲稿微调覆盖（无需重传 PPTX）
        if isinstance(slide_overrides, dict) and slide_overrides:
            for idx_i, slide in enumerate(slides):
                key_1 = str(idx_i + 1)
                key_0 = str(idx_i)
                if key_1 in slide_overrides:
                    slide.script = str(slide_overrides[key_1] or "")
                elif key_0 in slide_overrides:
                    slide.script = str(slide_overrides[key_0] or "")
        custom = [Path(p) for p in session.get("custom_images") or []]
        images, used_engine = await asyncio.to_thread(
            render_slide_images,
            Path(session["pptx_path"]),
            work_dir,
            slides,
            engine=opts["engine"],
            custom_images=custom,
        )

        loop = asyncio.get_running_loop()
        voice_parts: List[Any] = []
        events: List[Dict[str, Any]] = []
        cursor_ms = 0
        slide_durations: List[int] = []
        speech_total = 0

        for index, slide in enumerate(slides):
            check_cancel()
            pct = 5 + int(70 * index / max(1, len(slides)))
            _update_state(
                state,
                status=STAGE_SYNTHESIZING,
                progress=pct,
                label=f"正在合成第 {index + 1}/{len(slides)} 页配音",
            )
            if slide.script.strip():
                segments = build_segments(
                    slide.script,
                    auto_pause=auto_pause,
                    pause_profile=pause_profile,
                )
                if use_pronunciation_dict:
                    apply_to_segments(segments, pronunciation_manager.enabled())
                merged = merge_segments_for_synthesis(segments)
                speech_segments = [(i, s) for i, s in enumerate(merged) if s.type == "speech"]
                jobs = [
                    SegmentJob(
                        idx=compact,
                        text=seg.tts_text or seg.text,
                        voice_id=seg.voice_id or voice_id,
                        rate=seg.rate or rate,
                        volume=seg.volume,
                        pitch=seg.pitch,
                    )
                    for compact, (_, seg) in enumerate(speech_segments)
                ]
                results = await synthesize_segments(
                    jobs,
                    voice_id,
                    work_dir / f"slide_{index:04d}",
                    rate=rate,
                    cancel_check=lambda: state.cancel_requested,
                    collect_timing=True,
                )
                audio_paths = {
                    global_index: results[compact]
                    for compact, (global_index, _seg) in enumerate(speech_segments)
                    if compact in results
                }
                piece, stats = await loop.run_in_executor(
                    None,
                    lambda: build_track(merged, audio_paths, collect_timing=True),
                )
                slide_ms = duration_ms(piece)
                for event in stats.get("events") or []:
                    events.append(
                        {
                            "start_ms": cursor_ms + int(event["start_ms"]),
                            "end_ms": cursor_ms + int(event["end_ms"]),
                            "text": str(event.get("text") or ""),
                        }
                    )
            else:
                slide_ms = int(opts["empty_slide_ms"])
                piece = make_silence(slide_ms)
            voice_parts.append(piece)
            cursor_ms += slide_ms
            speech_total += slide_ms
            slide_durations.append(slide_ms)
            if index < len(slides) - 1 and opts["slide_pause_ms"] > 0:
                gap = make_silence(opts["slide_pause_ms"])
                voice_parts.append(gap)
                cursor_ms += opts["slide_pause_ms"]
                speech_total += opts["slide_pause_ms"]
                # 翻页停顿属于当前页的展示时长，画面与人声必须一起停住
                slide_durations[-1] += opts["slide_pause_ms"]

        if not voice_parts:
            raise ValueError("所有页面都为空，无法生成视频。")
        combined = voice_parts[0]
        for piece in voice_parts[1:]:
            combined = combined + piece

        intro_ms = 0
        outro_ms = 0
        bgm_cfg = config.normalize_bgm_config(bgm)
        bgm_cfg["loudnorm"] = bool(bgm_cfg["loudnorm"] or loudnorm)
        if bgm_cfg["enabled"] and bgm_cfg["bgm_id"]:
            bgm_path = bgm_manager.audio_path(bgm_cfg["bgm_id"])
            if bgm_path is None:
                raise ValueError("所选背景音乐已不存在，请重新选择。")
            _update_state(state, status=STAGE_MERGING, progress=78, message="正在混音与响度均衡…")
            combined = await loop.run_in_executor(
                None,
                lambda: mix_with_bgm(
                    combined,
                    bgm_path,
                    volume=bgm_cfg["volume"],
                    intro_ms=bgm_cfg["intro_ms"],
                    outro_ms=bgm_cfg["outro_ms"],
                    ducking=bgm_cfg["ducking"],
                    loudnorm=bgm_cfg["loudnorm"],
                    work_dir=work_dir,
                ),
            )
            intro_ms = bgm_cfg["intro_ms"]
            outro_ms = bgm_cfg["outro_ms"]
            if slide_durations:
                slide_durations[0] += intro_ms
                slide_durations[-1] += outro_ms
        elif bgm_cfg["loudnorm"]:
            _update_state(state, status=STAGE_MERGING, progress=78, message="正在做响度均衡…")
            combined = await loop.run_in_executor(
                None,
                lambda: normalize_loudness(combined, work_dir=work_dir),
            )

        check_cancel()
        total_ms = duration_ms(combined)
        audio_path = work_dir / "narration.wav"
        await loop.run_in_executor(None, lambda: export_wav(combined, audio_path))

        stem = sanitize_filename(filename or source_name or "PPT讲解视频") or "PPT讲解视频"
        stem = Path(stem).stem
        video_name = _unique_video_name(f"{stem}.mp4")
        output_stem = Path(video_name).stem
        srt_path: Optional[Path] = None
        srt_filename = ""
        if opts["subtitle_mode"] != "none" and events:
            _update_state(state, status=STAGE_SUBTITLING, progress=88, message="正在生成字幕…")
            for event in events:
                event["start_ms"] = int(event["start_ms"]) + intro_ms
                event["end_ms"] = int(event["end_ms"]) + intro_ms
            lines = subtitle_generator.normalize_lines(subtitle_generator.build_lines(events))
            lines = subtitle_generator.spread_lines(lines, intro_ms + speech_total)
            if lines:
                srt_text = subtitle_generator.to_srt(lines)
                srt_filename = f"{output_stem}.srt"
                config.SUBTITLE_DIR.mkdir(parents=True, exist_ok=True)
                (config.SUBTITLE_DIR / srt_filename).write_text(srt_text, encoding="utf-8")
                srt_path = work_dir / "subs.srt"
                srt_path.write_text(srt_text, encoding="utf-8")

        _update_state(state, status=STAGE_MERGING, progress=92, message="正在编码 MP4…")
        dest = config.VIDEO_DIR / video_name
        await loop.run_in_executor(
            None,
            lambda: build_video(
                images,
                audio_path,
                slide_durations,
                dest,
                resolution=opts["resolution"],
                transition=opts["transition"],
                subtitle_srt=srt_path if opts["subtitle_mode"] == "burn" else None,
                subtitle_style=opts["subtitle_style"],
                work_dir=work_dir / "ffmpeg",
            ),
        )
        check_cancel()
        created = datetime.now()
        record = {
            "id": uuid.uuid4().hex[:12],
            "media_type": "video",
            "filename": video_name,
            "video_filename": video_name,
            "video_url": f"/api/video/{video_name}",
            "download_url": f"/api/video/{video_name}?download=1",
            "srt_filename": srt_filename,
            "srt_url": f"/api/subtitles/{srt_filename}" if srt_filename else "",
            "title": stem,
            "source_name": source_name or session.get("filename", ""),
            "text": "\n".join(s.script for s in slides if s.script),
            "voice_id": voice_id,
            "voice_name": config.voice_display_name(voice_id),
            "rate": rate,
            "duration_ms": total_ms,
            "duration_label": _format_ms(total_ms),
            "slide_count": len(slides),
            "render_engine": used_engine,
            "video_options": opts,
            "subtitles": {"srt": srt_filename} if srt_filename else {},
            "subtitle_urls": {"srt": f"/api/subtitles/{srt_filename}"} if srt_filename else {},
            "export_format": "mp4",
            "bgm": bgm_cfg,
            "created_at": created.timestamp(),
            "created_at_label": created.strftime("%Y-%m-%d %H:%M:%S"),
        }
        add_history(record)
        _update_state(state, status=STAGE_DONE, progress=100, message="讲解视频已生成")
        state.result = record
        return record
    except SynthesisCancelled:
        _update_state(state, status=STAGE_CANCELLED, progress=0, message="任务已取消")
        raise
    except Exception as exc:  # noqa: BLE001
        msg = str(exc) if isinstance(exc, (ValueError, RuntimeError, AudioDecodeError)) else f"生成失败：{exc}"
        state.error = msg
        _update_state(state, status=STAGE_FAILED, message=msg)
        raise
    finally:
        # PPT 源会话由 upload-pptx 管理，这里只清理任务工作目录
        shutil.rmtree(work_dir, ignore_errors=True)


def _unique_video_name(name: str) -> str:
    candidate = Path(name).name
    if not candidate.lower().endswith(".mp4"):
        candidate += ".mp4"
    path = config.VIDEO_DIR / candidate
    if not path.exists():
        return candidate
    for index in range(2, 1000):
        new_name = f"{Path(candidate).stem}_{index}{Path(candidate).suffix}"
        if not (config.VIDEO_DIR / new_name).exists():
            return new_name
    return f"{uuid.uuid4().hex[:8]}.mp4"


def _format_ms(ms: int) -> str:
    total = max(0, int(ms)) // 1000
    return f"{total // 60:02d}:{total % 60:02d}"
