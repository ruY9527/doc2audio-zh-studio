"""V3.4.0 播客与有声书发布套件：ID3/MP4 封面元数据注入、Shownotes 与 RSS 单集发布包。"""
from __future__ import annotations

import datetime as _dt
import html as _html
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import audio_merger


def fmt_timestamp(ms: int) -> str:
    """将毫秒格式化为播客/B站通用时间戳 ``MM:SS`` 或 ``HH:MM:SS``。"""
    sec = max(0, int(round((ms or 0) / 1000)))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def inject_audio_metadata(
    audio_path: Path,
    metadata: Optional[Dict[str, Any]] = None,
    *,
    cover_path: Optional[Path] = None,
) -> bool:
    """使用内置 ffmpeg 无损封装注入 ID3v2.3 / MP4 元数据与可选封面图。"""
    path = Path(audio_path)
    if not path.exists():
        return False
    meta = metadata or {}
    title = str(meta.get("title") or "").strip()
    artist = str(meta.get("artist") or "").strip()
    album = str(meta.get("album") or "").strip()
    comment = str(meta.get("comment") or "").strip()
    has_cover = bool(cover_path and Path(cover_path).exists())
    if not any([title, artist, album, comment, has_cover]):
        return False

    ext = path.suffix.lower()
    if ext not in (".mp3", ".m4a", ".m4b"):
        return False

    exe = audio_merger.ensure_ffmpeg()
    with tempfile.TemporaryDirectory(prefix="d2a_meta_") as tmp:
        tmp_out = Path(tmp) / f"tagged{ext}"
        cmd = [exe, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(path)]
        if has_cover:
            cmd += ["-i", str(Path(cover_path))]
            cmd += ["-map", "0:a", "-map", "1:v", "-c:a", "copy"]
            if ext == ".mp3":
                cmd += ["-c:v", "mjpeg", "-id3v2_version", "3", "-metadata:s:v", "title=Album cover", "-metadata:s:v", "comment=Cover (front)"]
            else:
                cmd += ["-c:v", "png", "-disposition:v:0", "attached_pic"]
        else:
            cmd += ["-c", "copy"]
            if ext == ".mp3":
                cmd += ["-id3v2_version", "3"]

        if title:
            cmd += ["-metadata", f"title={title}"]
        if artist:
            cmd += ["-metadata", f"artist={artist}"]
        if album:
            cmd += ["-metadata", f"album={album}"]
        if comment:
            cmd += ["-metadata", f"comment={comment}"]

        cmd.append(str(tmp_out))
        proc = audio_merger.run_hidden(cmd, capture_output=True, check=False)
        if proc.returncode == 0 and tmp_out.exists() and tmp_out.stat().st_size > 256:
            shutil.move(str(tmp_out), str(path))
            return True
    return False


def generate_shownotes(
    *,
    title: str,
    chapters: Optional[List[Dict[str, Any]]] = None,
    duration_label: str = "",
    artist: str = "",
    description: str = "",
    style: str = "markdown",
) -> str:
    """根据章节或分段边界生成小宇宙 / B站 / YouTube 通用 Shownotes 时间轴。"""
    clean_title = (title or "未命名单集").strip()
    ch_list = chapters or []
    lines: List[str] = []
    if style == "plain":
        lines.append(clean_title)
        if artist:
            lines.append(f"主播：{artist}")
        if duration_label:
            lines.append(f"总时长：{duration_label}")
        if description:
            lines.append("")
            lines.append(description.strip())
        lines.append("")
        lines.append("章节时间轴：")
        if ch_list:
            for ch in ch_list:
                ts = fmt_timestamp(int(ch.get("start_ms") or 0))
                cname = str(ch.get("title") or f"章节 {ch.get('chapter_index', '')}").strip()
                lines.append(f"{ts} {cname}")
        else:
            lines.append(f"00:00 {clean_title}")
    else:
        lines.append(f"# {clean_title}")
        meta_parts = []
        if artist:
            meta_parts.append(f"**主播**：{artist}")
        if duration_label:
            meta_parts.append(f"**时长**：{duration_label}")
        if meta_parts:
            lines.append("")
            lines.append(" · ".join(meta_parts))
        if description:
            lines.append("")
            lines.append(description.strip())
        lines.append("")
        lines.append("## 章节时间轴")
        if ch_list:
            for ch in ch_list:
                ts = fmt_timestamp(int(ch.get("start_ms") or 0))
                cname = str(ch.get("title") or f"章节 {ch.get('chapter_index', '')}").strip()
                lines.append(f"- `{ts}` {cname}")
        else:
            lines.append(f"- `00:00` {clean_title}")
    return "\n".join(lines).strip() + "\n"


def generate_rss_item_xml(
    *,
    title: str,
    audio_filename: str,
    file_size_bytes: int,
    duration_ms: int,
    artist: str = "",
    description: str = "",
    base_url: str = "https://example.com/episodes/",
) -> str:
    """生成兼容 Apple Podcasts / 小宇宙标准的 RSS 2.0 `<item>` 片段。"""
    pub_date = _dt.datetime.now(_dt.timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000")
    dur = fmt_timestamp(duration_ms)
    url = base_url.rstrip("/") + "/" + audio_filename
    return (
        "<item>\n"
        f"  <title>{_html.escape(title or audio_filename)}</title>\n"
        f"  <description>{_html.escape(description or title or '')}</description>\n"
        f"  <itunes:author>{_html.escape(artist or 'Doc2Audio')}</itunes:author>\n"
        f"  <itunes:duration>{dur}</itunes:duration>\n"
        f"  <pubDate>{pub_date}</pubDate>\n"
        f'  <enclosure url="{_html.escape(url)}" length="{int(file_size_bytes)}" type="audio/mpeg" />\n'
        f"  <guid isPermaLink=\"false\">{_html.escape(audio_filename)}</guid>\n"
        "</item>\n"
    )


def build_podcast_package(
    *,
    audio_path: Path,
    dest_zip: Path,
    title: str,
    artist: str = "",
    album: str = "",
    description: str = "",
    chapters: Optional[List[Dict[str, Any]]] = None,
    duration_ms: int = 0,
    duration_label: str = "",
    subtitle_paths: Optional[List[Path]] = None,
    cover_path: Optional[Path] = None,
) -> Path:
    """打包完整的播客单集发布包（带 ID3 音频 + 字幕 + shownotes.md + RSS item XML）。"""
    audio_path = Path(audio_path)
    if not audio_path.exists():
        raise FileNotFoundError(f"音频文件不存在：{audio_path}")

    dest_zip = Path(dest_zip)
    dest_zip.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="d2a_pkg_") as tmp:
        tmp_dir = Path(tmp)
        staged_audio = tmp_dir / audio_path.name
        shutil.copy2(audio_path, staged_audio)
        inject_audio_metadata(
            staged_audio,
            {"title": title, "artist": artist, "album": album, "comment": description},
            cover_path=cover_path,
        )

        shownotes_md = generate_shownotes(
            title=title,
            chapters=chapters,
            duration_label=duration_label,
            artist=artist,
            description=description,
            style="markdown",
        )
        rss_xml = generate_rss_item_xml(
            title=title,
            audio_filename=staged_audio.name,
            file_size_bytes=staged_audio.stat().st_size,
            duration_ms=duration_ms,
            artist=artist,
            description=description,
        )

        with zipfile.ZipFile(dest_zip, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(staged_audio, arcname=staged_audio.name)
            zf.writestr("shownotes.md", shownotes_md.encode("utf-8"))
            zf.writestr("podcast_item.xml", rss_xml.encode("utf-8"))
            for sp in (subtitle_paths or []):
                p = Path(sp)
                if p.exists():
                    zf.write(p, arcname=p.name)
            if cover_path and Path(cover_path).exists():
                cp = Path(cover_path)
                zf.write(cp, arcname=f"cover{cp.suffix.lower()}")

    return dest_zip
