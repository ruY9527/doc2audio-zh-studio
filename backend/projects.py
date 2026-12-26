"""V3.5.0 连载项目空间（Projects / Series）与整季播客 RSS 2.0 `feed.xml` 生成。"""
from __future__ import annotations

import datetime as _dt
import html as _html
import json
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import config, publisher


def _store_path() -> Path:
    return config.DATA_DIR / "projects.json"


def _load_all() -> List[Dict[str, Any]]:
    p = _store_path()
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_all(items: List[Dict[str, Any]]) -> None:
    p = _store_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


def list_projects() -> List[Dict[str, Any]]:
    return _load_all()


def get_project(project_id: str) -> Optional[Dict[str, Any]]:
    for p in _load_all():
        if p.get("id") == project_id:
            return p
    return None


def create_project(
    *,
    name: str,
    author: str = "",
    description: str = "",
    base_url: str = "https://example.com/podcast/",
    default_voice_id: str = config.DEFAULT_VOICE_ID,
    default_mastering: str = "podcast_warm",
) -> Dict[str, Any]:
    clean_name = (name or "").strip()[:48]
    if not clean_name:
        raise ValueError("项目/专辑名称不能为空。")
    proj = {
        "id": "prj_" + uuid.uuid4().hex[:8],
        "name": clean_name,
        "author": (author or "Doc2Audio").strip()[:32],
        "description": (description or "").strip()[:300],
        "base_url": (base_url or "https://example.com/podcast/").strip(),
        "default_voice_id": default_voice_id or config.DEFAULT_VOICE_ID,
        "default_mastering": default_mastering or "podcast_warm",
        "episode_ids": [],
        "created_at": time.time(),
    }
    items = _load_all()
    items.insert(0, proj)
    _save_all(items)
    return proj


def delete_project(project_id: str) -> bool:
    items = _load_all()
    kept = [p for p in items if p.get("id") != project_id]
    if len(kept) == len(items):
        return False
    _save_all(kept)
    return True


def attach_episode(project_id: str, record_id: str) -> Optional[Dict[str, Any]]:
    items = _load_all()
    for p in items:
        if p.get("id") == project_id:
            ep_ids = list(p.get("episode_ids") or [])
            if record_id and record_id not in ep_ids:
                ep_ids.insert(0, record_id)
            p["episode_ids"] = ep_ids
            _save_all(items)
            return p
    return None


def build_project_rss_feed(project: Dict[str, Any], episodes: List[Dict[str, Any]]) -> str:
    """将项目及旗下剧集汇总为标准 Apple Podcasts / 小宇宙兼容 RSS 2.0 XML。"""
    title = _html.escape(str(project.get("name") or "Doc2Audio Podcast"))
    author = _html.escape(str(project.get("author") or "Doc2Audio"))
    desc = _html.escape(str(project.get("description") or title))
    base_url = str(project.get("base_url") or "https://example.com/podcast/").rstrip("/")
    now_rfc = _dt.datetime.now(_dt.timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000")

    item_blocks: List[str] = []
    for ep in episodes:
        af = str(ep.get("audio_filename") or "")
        if not af:
            continue
        p = config.OUTPUT_DIR / Path(af).name
        size = p.stat().st_size if p.exists() else 0
        item_blocks.append(
            publisher.generate_rss_item_xml(
                title=str(ep.get("title") or ep.get("filename") or af),
                audio_filename=Path(af).name,
                file_size_bytes=size,
                duration_ms=int(ep.get("duration_ms") or 0),
                artist=str(project.get("author") or ""),
                description=str(ep.get("text_preview") or ep.get("title") or ""),
                base_url=base_url,
            )
        )

    items_xml = "\n".join(item_blocks)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">\n'
        "<channel>\n"
        f"  <title>{title}</title>\n"
        f"  <link>{_html.escape(base_url)}</link>\n"
        "  <language>zh-cn</language>\n"
        f"  <itunes:author>{author}</itunes:author>\n"
        f"  <description>{desc}</description>\n"
        f"  <lastBuildDate>{now_rfc}</lastBuildDate>\n"
        f"{items_xml}\n"
        "</channel>\n"
        "</rss>\n"
    )
