"""V3.3.0 声波图文视频导出（Audio-to-Video Waveform Exporter）。

无需 PPT，直接把任意纯文本/音频 + 同步字幕渲染为适合 B站 / 抖音 / 视频号 /
小红书 / 播客切片发布的 MP4 视频：
- 支持 16:9（1280×720）、9:16（720×1280）、1:1（1080×1080）三种画幅；
- 4 套内置高颜值视觉主题（Pillow 绘制背景与标题卡片，无 Pillow 时自动回退纯 ffmpeg）；
- 实时动态音频波形（ffmpeg showwaves 滤镜）+ 底部可选烧录字幕；
- 全部外部进程走 ``audio_merger.run_hidden``，Windows 桌面版绝不闪黑窗。
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from . import audio_merger

ASPECT_DIMENSIONS: Dict[str, Tuple[int, int]] = {
    "16:9": (1280, 720),
    "9:16": (720, 1280),
    "1:1": (1080, 1080),
}

WAVEFORM_THEMES: Dict[str, Dict[str, Any]] = {
    "tech_blue": {
        "label": "极简科技蓝",
        "bg_top": (15, 23, 42),
        "bg_bottom": (30, 58, 138),
        "accent": "#60a5fa",
        "text": (248, 250, 252),
        "sub": (191, 219, 254),
        "hex_bg": "0x0f172a",
    },
    "podcast_gold": {
        "label": "深夜播客黑金",
        "bg_top": (18, 18, 22),
        "bg_bottom": (42, 34, 24),
        "accent": "#f59e0b",
        "text": (254, 243, 199),
        "sub": (217, 179, 120),
        "hex_bg": "0x18181b",
    },
    "paper_warm": {
        "label": "纸感书卷米白",
        "bg_top": (250, 247, 240),
        "bg_bottom": (235, 228, 214),
        "accent": "#2563eb",
        "text": (30, 41, 59),
        "sub": (100, 116, 139),
        "hex_bg": "0xfaf7f0",
    },
    "sunset_orange": {
        "label": "暖阳渐变橙",
        "bg_top": (67, 20, 7),
        "bg_bottom": (154, 52, 18),
        "accent": "#fdba74",
        "text": (255, 247, 237),
        "sub": (254, 215, 170),
        "hex_bg": "0x431407",
    },
}


def _find_cjk_font() -> Optional[str]:
    candidates = [
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    return None


def _render_backdrop_png(
    dest: Path,
    *,
    width: int,
    height: int,
    theme_id: str,
    title: str,
    subtitle_line: str,
) -> bool:
    """用 Pillow 绘制渐变背景与居中文案卡片；Pillow 不可用时返回 False 走纯 ffmpeg 兜底。"""
    try:
        from PIL import Image, ImageDraw, ImageFont  # type: ignore
    except Exception:
        return False

    theme = WAVEFORM_THEMES.get(theme_id) or WAVEFORM_THEMES["tech_blue"]
    top = theme["bg_top"]
    bot = theme["bg_bottom"]
    img = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(img)

    # 垂直线性渐变
    for y in range(height):
        ratio = y / max(1, height - 1)
        r = int(top[0] + (bot[0] - top[0]) * ratio)
        g = int(top[1] + (bot[1] - top[1]) * ratio)
        b = int(top[2] + (bot[2] - top[2]) * ratio)
        draw.line([(0, y), (width, y)], fill=(r, g, b))

    font_path = _find_cjk_font()
    title_size = max(28, int(min(width, height) * 0.058))
    sub_size = max(18, int(min(width, height) * 0.028))
    try:
        title_font = ImageFont.truetype(font_path, title_size) if font_path else ImageFont.load_default()
        sub_font = ImageFont.truetype(font_path, sub_size) if font_path else ImageFont.load_default()
    except Exception:
        title_font = ImageFont.load_default()
        sub_font = ImageFont.load_default()

    clean_title = (title or "中文语音工坊 · Doc2Audio").strip()[:36]
    clean_sub = (subtitle_line or "Doc2Audio · 中文有声内容工坊").strip()[:48]

    # 居中绘制标题与副标题（放在画面上半区，留出中下部给动态波形与字幕）
    y_title = int(height * 0.24)
    tb = draw.textbbox((0, 0), clean_title, font=title_font)
    tw = tb[2] - tb[0]
    draw.text(((width - tw) // 2, y_title), clean_title, fill=theme["text"], font=title_font)

    sb = draw.textbbox((0, 0), clean_sub, font=sub_font)
    sw = sb[2] - sb[0]
    draw.text(((width - sw) // 2, y_title + (tb[3] - tb[1]) + 22), clean_sub, fill=theme["sub"], font=sub_font)

    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest, "PNG")
    return True


def _escape_ffmpeg_sub_path(path: Path) -> str:
    raw = str(path.resolve()).replace("\\", "/")
    raw = raw.replace(":", "\\:")
    raw = raw.replace("'", "\\'")
    return raw


def export_waveform_video(
    audio_path: Path,
    dest_mp4: Path,
    *,
    title: str = "中文语音工坊",
    subtitle_line: str = "",
    aspect: str = "16:9",
    theme: str = "tech_blue",
    wave_style: str = "cline",
    srt_path: Optional[Path] = None,
    burn_subtitles: bool = True,
) -> Path:
    """将音频渲染为带动态声波与可选烧录字幕的 MP4 视频。"""
    audio_path = Path(audio_path)
    if not audio_path.exists():
        raise FileNotFoundError(f"找不到音频文件：{audio_path}")

    width, height = ASPECT_DIMENSIONS.get(aspect, ASPECT_DIMENSIONS["16:9"])
    theme_spec = WAVEFORM_THEMES.get(theme) or WAVEFORM_THEMES["tech_blue"]
    mode_map = {"line": "line", "bars": "p2p", "mirror": "cline", "cline": "cline"}
    wave_mode = mode_map.get(wave_style, "cline")

    wave_w = int(width * 0.78)
    wave_h = max(120, int(height * 0.20))
    wave_x = (width - wave_w) // 2
    wave_y = int(height * 0.50)

    exe = audio_merger.ensure_ffmpeg()
    dest_mp4 = Path(dest_mp4)
    dest_mp4.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="d2a_wave_") as tmp:
        bg_png = Path(tmp) / "bg.png"
        has_bg = _render_backdrop_png(
            bg_png,
            width=width,
            height=height,
            theme_id=theme,
            title=title,
            subtitle_line=subtitle_line,
        )

        accent_hex = theme_spec["accent"]
        wave_chain = f"[1:a]showwaves=s={wave_w}x{wave_h}:mode={wave_mode}:colors={accent_hex}:rate=25[wave];[0:v][wave]overlay={wave_x}:{wave_y}:shortest=1"

        if burn_subtitles and srt_path and Path(srt_path).exists():
            esc_srt = _escape_ffmpeg_sub_path(Path(srt_path))
            font_sz = 20 if aspect == "16:9" else 16
            style = f"FontSize={font_sz},PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=2,MarginV=42"
            filter_complex = f"{wave_chain},subtitles='{esc_srt}':force_style='{style}'[vout]"
        else:
            filter_complex = f"{wave_chain}[vout]"

        cmd = [exe, "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
        if has_bg:
            cmd += ["-loop", "1", "-framerate", "25", "-i", str(bg_png)]
        else:
            cmd += ["-f", "lavfi", "-i", f"color=c={theme_spec['hex_bg']}:s={width}x{height}:r=25"]

        cmd += [
            "-i", str(audio_path),
            "-filter_complex", filter_complex,
            "-map", "[vout]",
            "-map", "1:a",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", "192k",
            "-shortest",
            "-movflags", "+faststart",
            str(dest_mp4),
        ]
        proc = audio_merger.run_hidden(cmd, capture_output=True, check=False)
        if proc.returncode != 0 or not dest_mp4.exists() or dest_mp4.stat().st_size < 1024:
            detail = proc.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"声波视频渲染失败：{detail or 'ffmpeg 返回异常'}")

    return dest_mp4
