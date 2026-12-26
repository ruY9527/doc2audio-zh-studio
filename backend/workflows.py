"""V3.5.0 一键工作流流水线（Pipeline Presets）与 Webhook 异步回调。"""
from __future__ import annotations

import json
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import config

BUILTIN_WORKFLOWS: List[Dict[str, Any]] = [
    {
        "id": "wf_daily_podcast",
        "name": "🎙 每日资讯播客流",
        "desc": "智能清洗 + 播客暖声母带 + MP3 192k + 同步字幕",
        "builtin": True,
        "steps": {
            "clean_text": True,
            "voice_id": "zh-CN-XiaoxiaoNeural",
            "rate": 1.05,
            "preset": "standard",
            "voice_mastering": "podcast_warm",
            "export_format": "mp3_192",
            "generate_subtitles": True,
            "auto_bilingual": False,
            "study_repeat": 1,
            "study_pause_sec": 0.0,
            "waveform_video_aspect": "",
            "webhook_url": "",
        },
    },
    {
        "id": "wf_short_video",
        "name": "📱 短视频口播直出流",
        "desc": "智能清洗 + 紧凑节奏 1.08x + 课程清晰 + 9:16 竖屏声波视频",
        "builtin": True,
        "steps": {
            "clean_text": True,
            "voice_id": "zh-CN-XiaoyiNeural",
            "rate": 1.08,
            "preset": "compact",
            "voice_mastering": "course_clear",
            "export_format": "mp3_192",
            "generate_subtitles": True,
            "auto_bilingual": False,
            "study_repeat": 1,
            "study_pause_sec": 0.0,
            "waveform_video_aspect": "9:16",
            "webhook_url": "",
        },
    },
    {
        "id": "wf_bilingual_study",
        "name": "🎓 外语精听教材流",
        "desc": "自动双语切声 + 外语每句 2 遍 + 2 秒跟读留白 + 双语字幕",
        "builtin": True,
        "steps": {
            "clean_text": True,
            "voice_id": "zh-CN-XiaoxiaoNeural",
            "rate": 0.95,
            "preset": "relaxed",
            "voice_mastering": "course_clear",
            "export_format": "mp3_192",
            "generate_subtitles": True,
            "auto_bilingual": True,
            "study_repeat": 2,
            "study_pause_sec": 2.0,
            "waveform_video_aspect": "",
            "webhook_url": "",
        },
    },
    {
        "id": "wf_audiobook_m4b",
        "name": "📚 有声书章节流",
        "desc": "舒缓停顿 + 播客暖声 + M4B 带章节书签与封面",
        "builtin": True,
        "steps": {
            "clean_text": True,
            "voice_id": "zh-CN-YunjianNeural",
            "rate": 0.95,
            "preset": "relaxed",
            "voice_mastering": "podcast_warm",
            "export_format": "m4b",
            "generate_subtitles": True,
            "auto_bilingual": False,
            "study_repeat": 1,
            "study_pause_sec": 0.0,
            "waveform_video_aspect": "",
            "webhook_url": "",
        },
    },
]


def _store_path() -> Path:
    return config.DATA_DIR / "workflows.json"


def _load_custom() -> List[Dict[str, Any]]:
    p = _store_path()
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_custom(items: List[Dict[str, Any]]) -> None:
    p = _store_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


def list_workflows() -> List[Dict[str, Any]]:
    return [dict(w) for w in BUILTIN_WORKFLOWS] + _load_custom()


def get_workflow(wf_id: str) -> Optional[Dict[str, Any]]:
    for w in list_workflows():
        if w.get("id") == wf_id:
            return w
    return None


def create_workflow(name: str, desc: str, steps: Dict[str, Any]) -> Dict[str, Any]:
    clean_name = (name or "").strip()[:32]
    if not clean_name:
        raise ValueError("流水线名称不能为空。")
    item = {
        "id": "wf_" + uuid.uuid4().hex[:8],
        "name": clean_name,
        "desc": (desc or "自定义一键流水线").strip()[:80],
        "builtin": False,
        "steps": dict(steps or {}),
        "created_at": time.time(),
    }
    customs = _load_custom()
    customs.append(item)
    _save_custom(customs)
    return item


def delete_workflow(wf_id: str) -> bool:
    customs = _load_custom()
    kept = [w for w in customs if w.get("id") != wf_id]
    if len(kept) == len(customs):
        return False
    _save_custom(kept)
    return True


def send_webhook_notification(webhook_url: str, payload: Dict[str, Any]) -> bool:
    """任务完成后发送轻量 JSON Webhook 回调（5 秒超时，不阻塞主任务）。"""
    url = (webhook_url or "").strip()
    if not url or not url.startswith(("http://", "https://")):
        return False
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "Doc2AudioWebhook/3.5"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False
