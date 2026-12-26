"""V3.4.0 自动监控文件夹服务（Watch Folder Service）。

后台轻量轮询指定输入目录：
- 发现新增 .docx / .doc / .pptx / .pdf / .txt / .md 文档且文件大小稳定后，自动转换为音频 + 字幕；
- 按内容 SHA-256 记录已处理状态至 ``DATA_DIR/watch_state.json``，绝不重复转换；
- 强制校验输入/输出目录不得重合，Docker 模式下支持 ``DOC2AUDIO_WATCH_ROOT`` 白名单限制。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import config, doc_parser, task_manager

ALLOWED_WATCH_EXTS = {".docx", ".doc", ".pptx", ".pdf", ".txt", ".md", ".markdown"}


class WatchFolderService:
    def __init__(self) -> None:
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._logs: List[Dict[str, Any]] = []
        self._seen_sizes: Dict[str, int] = {}

    @property
    def _config_path(self) -> Path:
        return config.DATA_DIR / "watch_config.json"

    @property
    def _state_path(self) -> Path:
        return config.DATA_DIR / "watch_state.json"

    def get_config(self) -> Dict[str, Any]:
        default_cfg = {
            "enabled": False,
            "input_dir": "",
            "output_dir": "",
            "voice_id": config.DEFAULT_VOICE_ID,
            "rate": 1.0,
            "export_format": "mp3_128",
            "generate_subtitles": True,
            "voice_mastering": "raw",
            "poll_seconds": 3,
        }
        if self._config_path.exists():
            try:
                raw = json.loads(self._config_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    default_cfg.update(raw)
            except Exception:
                pass
        default_cfg["running"] = self._running
        return default_cfg

    def save_config(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        cfg = self.get_config()
        for k in ("input_dir", "output_dir", "voice_id", "rate", "export_format", "generate_subtitles", "voice_mastering", "poll_seconds"):
            if k in patch and patch[k] is not None:
                cfg[k] = patch[k]
        self._validate_dirs(cfg.get("input_dir", ""), cfg.get("output_dir", ""))
        cfg["poll_seconds"] = max(2, min(60, int(cfg.get("poll_seconds") or 3)))
        self._config_path.parent.mkdir(parents=True, exist_ok=True)
        save_copy = {k: v for k, v in cfg.items() if k != "running"}
        self._config_path.write_text(json.dumps(save_copy, ensure_ascii=False, indent=2), encoding="utf-8")
        return self.get_config()

    def _validate_dirs(self, input_dir: str, output_dir: str) -> None:
        in_s = (input_dir or "").strip()
        out_s = (output_dir or "").strip()
        if not in_s:
            return
        in_p = Path(in_s).expanduser().resolve()
        watch_root = os.environ.get("DOC2AUDIO_WATCH_ROOT", "").strip()
        if watch_root:
            root_p = Path(watch_root).expanduser().resolve()
            if root_p != in_p and root_p not in in_p.parents:
                raise ValueError(f"安全策略限制：监听目录必须位于 {root_p} 之下。")
        if out_s:
            out_p = Path(out_s).expanduser().resolve()
            if in_p == out_p:
                raise ValueError("监听输入目录与输出目录不能是同一个文件夹，以防循环触发。")

    def _load_processed(self) -> Dict[str, float]:
        if not self._state_path.exists():
            return {}
        try:
            data = json.loads(self._state_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_processed(self, state: Dict[str, float]) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        self._state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    def _log(self, level: str, message: str) -> None:
        self._logs.insert(
            0,
            {
                "time": time.strftime("%H:%M:%S"),
                "level": level,
                "message": message,
            },
        )
        del self._logs[50:]

    def logs(self) -> List[Dict[str, Any]]:
        return list(self._logs)

    def start(self) -> Dict[str, Any]:
        cfg = self.get_config()
        in_dir = (cfg.get("input_dir") or "").strip()
        if not in_dir:
            raise ValueError("请先配置监听输入目录。")
        in_p = Path(in_dir).expanduser().resolve()
        if not in_p.exists() or not in_p.is_dir():
            raise ValueError(f"监听目录不存在：{in_p}")
        self._validate_dirs(in_dir, cfg.get("output_dir", ""))

        if not self._running:
            self._running = True
            self._task = asyncio.create_task(self._loop())
            self._log("info", f"开始监听目录：{in_p}")
        return self.get_config()

    def stop(self) -> Dict[str, Any]:
        self._running = False
        if self._task and not self._task.done():
            self._task.cancel()
        self._task = None
        self._log("info", "已停止文件夹自动监听")
        return self.get_config()

    async def scan_once(self) -> int:
        """执行单次扫描并处理稳定新文件，返回本次新处理文件数。"""
        cfg = self.get_config()
        in_s = (cfg.get("input_dir") or "").strip()
        if not in_s:
            return 0
        in_p = Path(in_s).expanduser().resolve()
        if not in_p.exists():
            return 0
        out_s = (cfg.get("output_dir") or "").strip()
        out_p = Path(out_s).expanduser().resolve() if out_s else config.OUTPUT_DIR
        out_p.mkdir(parents=True, exist_ok=True)

        processed = self._load_processed()
        handled = 0
        for f in sorted(in_p.iterdir()):
            if not f.is_file() or f.suffix.lower() not in ALLOWED_WATCH_EXTS:
                continue
            try:
                size = f.stat().st_size
            except OSError:
                continue
            if size == 0:
                continue
            prev_size = self._seen_sizes.get(str(f))
            self._seen_sizes[str(f)] = size
            if prev_size is not None and prev_size != size:
                continue  # 仍在写入中，等下一次轮询

            raw_bytes = f.read_bytes()
            digest = hashlib.sha256(raw_bytes).hexdigest()
            if digest in processed:
                continue

            try:
                parsed = doc_parser.parse_file(f, f.name)
                text = parsed.text or ""
                if not text.strip():
                    processed[digest] = time.time()
                    self._save_processed(processed)
                    continue
                work_dir = config.TMP_DIR / f"watch_{digest[:10]}"
                rec, _ = await task_manager.render_document(
                    text=text,
                    voice_id=str(cfg.get("voice_id") or config.DEFAULT_VOICE_ID),
                    work_dir=work_dir,
                    rate=float(cfg.get("rate") or 1.0),
                    auto_pause=True,
                    filename=f.stem,
                    source_name=f.name,
                    generate_subtitles=bool(cfg.get("generate_subtitles", True)),
                    export_format=str(cfg.get("export_format") or "mp3_128"),
                    voice_mastering=str(cfg.get("voice_mastering") or "raw"),
                )
                src_audio = config.OUTPUT_DIR / rec["audio_filename"]
                if src_audio.exists() and out_p != config.OUTPUT_DIR:
                    shutil.copy2(src_audio, out_p / src_audio.name)
                    for sub_name in (rec.get("subtitles") or {}).values():
                        sp = config.SUBTITLE_DIR / sub_name
                        if sp.exists():
                            shutil.copy2(sp, out_p / sp.name)
                processed[digest] = time.time()
                self._save_processed(processed)
                handled += 1
                self._log("ok", f"已自动转换：{f.name} → {rec['audio_filename']}")
            except Exception as exc:
                self._log("error", f"转换失败 {f.name}：{exc}")
        return handled

    async def _loop(self) -> None:
        while self._running:
            try:
                await self.scan_once()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._log("error", f"监听扫描异常：{exc}")
            cfg = self.get_config()
            await asyncio.sleep(max(2, int(cfg.get("poll_seconds") or 3)))


watch_folder_service = WatchFolderService()
