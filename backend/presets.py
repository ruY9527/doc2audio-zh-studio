"""场景预设模板（V2.1）：内置 3 套中文场景 + 用户自定义保存/删除。

预设只保存界面参数，不保存正文；与 ``.d2a`` 工程文件互补。
"""
from __future__ import annotations

import json
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import config


def _preset(
    preset_id: str,
    name: str,
    description: str,
    *,
    voice_id: str,
    rate: float,
    pause_preset: str,
    subtitles: bool = True,
    loudnorm: bool = False,
    intro_ms: int = config.BGM_DEFAULT_INTRO_MS,
) -> Dict[str, Any]:
    return {
        "id": preset_id,
        "name": name,
        "description": description,
        "builtin": True,
        "settings": {
            "voice_id": voice_id,
            "rate": rate,
            "preset": pause_preset,
            "auto_pause": True,
            "pause_profile": dict(config.PAUSE_PRESETS[pause_preset]),
            "generate_subtitles": subtitles,
            "split_by_chapter": False,
            "parse_dialogue_prefix": False,
            "use_pronunciation_dict": True,
            "export_format": config.DEFAULT_EXPORT_FORMAT,
            "mp3_bitrate": "128k",
            "loudnorm": loudnorm,
            "bgm": config.normalize_bgm_config(
                {"enabled": False, "intro_ms": intro_ms, "loudnorm": loudnorm}
            ),
        },
    }


BUILTIN_PRESETS: List[Dict[str, Any]] = [
    _preset(
        "builtin_exhibition",
        "展厅 / 企业讲解",
        "沉稳男声开场、舒缓停顿，适合车间参观与展台讲解",
        voice_id=config.DEFAULT_MALE_VOICE_ID,
        rate=0.95,
        pause_preset="relaxed",
        loudnorm=True,
    ),
    _preset(
        "builtin_audiobook",
        "标准有声书 / 长文",
        "温暖女声、标准停顿，长文连贯耐听",
        voice_id=config.DEFAULT_FEMALE_VOICE_ID,
        rate=1.0,
        pause_preset="standard",
    ),
    _preset(
        "builtin_news",
        "快节奏新闻 / 播报",
        "新闻男播、紧凑停顿，信息密度高",
        voice_id="zh-CN-YunyangNeural",
        rate=1.1,
        pause_preset="compact",
    ),
]


class PresetManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()

    @property
    def path(self) -> Path:
        return Path(config.PRESETS_FILE)

    def _read_custom(self) -> List[Dict[str, Any]]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        items = data.get("presets") if isinstance(data, dict) else data
        if not isinstance(items, list):
            return []
        return [i for i in items if isinstance(i, dict) and i.get("id")]

    def _write_custom(self, items: List[Dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(
                {"schema_version": "2.1", "presets": items},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    def list(self) -> List[Dict[str, Any]]:
        with self._lock:
            custom = self._read_custom()
        result: List[Dict[str, Any]] = []
        for item in BUILTIN_PRESETS:
            result.append(json.loads(json.dumps(item, ensure_ascii=False)))
        for item in custom:
            normalized = dict(item)
            normalized["builtin"] = False
            settings = dict(normalized.get("settings") or {})
            settings["bgm"] = config.normalize_bgm_config(settings.get("bgm"))
            settings["export_format"] = config.normalize_export_format(
                settings.get("export_format")
            )
            normalized["settings"] = settings
            result.append(normalized)
        return result

    def save(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        name = str(payload.get("name") or "").strip()
        if not name:
            raise ValueError("预设名称不能为空。")
        settings = dict(payload.get("settings") or {})
        if not settings:
            raise ValueError("预设参数不能为空。")
        settings["bgm"] = config.normalize_bgm_config(settings.get("bgm"))
        settings["export_format"] = config.normalize_export_format(
            settings.get("export_format")
        )
        preset_id = str(payload.get("id") or "").strip()
        with self._lock:
            custom = self._read_custom()
            if preset_id and preset_id.startswith("builtin_"):
                # 内置预设「存为」→ 复制成一份自定义预设
                preset_id = ""
            for idx, item in enumerate(custom):
                if preset_id and item.get("id") == preset_id:
                    custom[idx] = {
                        "id": preset_id,
                        "name": name,
                        "description": str(payload.get("description") or ""),
                        "builtin": False,
                        "settings": settings,
                    }
                    break
            else:
                preset_id = "custom_" + uuid.uuid4().hex[:8]
                custom.append(
                    {
                        "id": preset_id,
                        "name": name,
                        "description": str(payload.get("description") or ""),
                        "builtin": False,
                        "settings": settings,
                    }
                )
            self._write_custom(custom)
        return {
            "id": preset_id,
            "name": name,
            "description": str(payload.get("description") or ""),
            "builtin": False,
            "settings": settings,
        }

    def delete(self, preset_id: str) -> bool:
        if preset_id.startswith("builtin_"):
            return False
        with self._lock:
            custom = self._read_custom()
            kept = [i for i in custom if i.get("id") != preset_id]
            if len(kept) == len(custom):
                return False
            self._write_custom(kept)
            return True


preset_manager = PresetManager()
