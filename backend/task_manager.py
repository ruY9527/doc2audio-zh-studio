"""异步任务管理：进度追踪、取消支持、历史记录持久化。"""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import config
from .audio_merger import build_track, duration_ms, export_mp3
from .text_processor import (
    Segment,
    build_segments,
    merge_segments_for_synthesis,
    text_stats,
)
from .tts_engine import SynthesisCancelled, synthesize_segments

# 阶段常量
STAGE_QUEUED = "queued"
STAGE_PREPARING = "preparing"
STAGE_SYNTHESIZING = "synthesizing"
STAGE_MERGING = "merging"
STAGE_DONE = "done"
STAGE_FAILED = "failed"
STAGE_CANCELLED = "cancelled"

STAGE_LABELS = {
    STAGE_QUEUED: "排队中",
    STAGE_PREPARING: "正在清洗文本",
    STAGE_SYNTHESIZING: "正在合成语音",
    STAGE_MERGING: "正在无缝拼接 MP3",
    STAGE_DONE: "完成",
    STAGE_FAILED: "生成失败",
    STAGE_CANCELLED: "已取消",
}


@dataclass
class TaskState:
    task_id: str
    status: str = STAGE_QUEUED
    progress: int = 0
    stage_label: str = STAGE_LABELS[STAGE_QUEUED]
    message: str = ""
    error: str = ""
    total_segments: int = 0
    done_segments: int = 0
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    cancel_requested: bool = False
    result: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "status": self.status,
            "progress": self.progress,
            "stage_label": self.stage_label,
            "message": self.message,
            "error": self.error,
            "total_segments": self.total_segments,
            "done_segments": self.done_segments,
            "cancel_requested": self.cancel_requested,
            "elapsed_seconds": round(time.time() - self.created_at, 1),
            "result": self.result,
        }


# ---------------------------------------------------------------------------
# 历史记录
# ---------------------------------------------------------------------------
_history_lock = threading.RLock()


def _history_read() -> List[Dict[str, Any]]:
    path = config.HISTORY_FILE
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [d for d in data if isinstance(d, dict)]
        if isinstance(data, dict) and isinstance(data.get("records"), list):
            return [d for d in data["records"] if isinstance(d, dict)]
        return []
    except (json.JSONDecodeError, OSError):
        return []


def _history_write(records: List[Dict[str, Any]]) -> None:
    path = config.HISTORY_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def load_history() -> List[Dict[str, Any]]:
    with _history_lock:
        records = _history_read()
    records.sort(key=lambda r: r.get("created_at", 0), reverse=True)
    return records


def add_history(record: Dict[str, Any]) -> Dict[str, Any]:
    with _history_lock:
        records = _history_read()
        records = [r for r in records if r.get("id") != record.get("id")]
        records.insert(0, record)
        records.sort(key=lambda r: r.get("created_at", 0), reverse=True)
        # 超出上限时清理最旧记录及其文件
        overflow = records[config.HISTORY_LIMIT:]
        records = records[: config.HISTORY_LIMIT]
        for old in overflow:
            _delete_audio_file(old.get("audio_filename"))
        _history_write(records)
    return record


def get_history(record_id: str) -> Optional[Dict[str, Any]]:
    for rec in load_history():
        if rec.get("id") == record_id:
            return rec
    return None


def _delete_audio_file(filename: Optional[str]) -> None:
    if not filename:
        return
    path = config.OUTPUT_DIR / Path(filename).name
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


def delete_history(record_id: str) -> bool:
    with _history_lock:
        records = _history_read()
        target = next((r for r in records if r.get("id") == record_id), None)
        if target is None:
            return False
        _delete_audio_file(target.get("audio_filename"))
        records = [r for r in records if r.get("id") != record_id]
        _history_write(records)
    return True


# ---------------------------------------------------------------------------
# 任务管理
# ---------------------------------------------------------------------------
class TaskManager:
    def __init__(self) -> None:
        self._tasks: Dict[str, TaskState] = {}
        self._lock = threading.RLock()

    def create(self) -> TaskState:
        task_id = uuid.uuid4().hex[:16]
        state = TaskState(task_id=task_id)
        with self._lock:
            self._tasks[task_id] = state
            self._prune()
        return state

    def get(self, task_id: str) -> Optional[TaskState]:
        with self._lock:
            return self._tasks.get(task_id)

    def cancel(self, task_id: str) -> bool:
        state = self.get(task_id)
        if state is None:
            return False
        if state.status in (STAGE_DONE, STAGE_FAILED, STAGE_CANCELLED):
            return False
        state.cancel_requested = True
        state.message = "正在取消…"
        state.updated_at = time.time()
        return True

    def _prune(self) -> None:
        """只保留最近 200 个任务状态，避免内存无限增长。"""
        if len(self._tasks) <= 200:
            return
        ordered = sorted(self._tasks.items(), key=lambda kv: kv[1].created_at)
        for task_id, state in ordered[: len(self._tasks) - 200]:
            if state.status in (STAGE_DONE, STAGE_FAILED, STAGE_CANCELLED):
                self._tasks.pop(task_id, None)

    # -- 状态推进 ---------------------------------------------------------
    def _update(
        self,
        state: TaskState,
        *,
        status: Optional[str] = None,
        progress: Optional[int] = None,
        label: Optional[str] = None,
        message: Optional[str] = None,
    ) -> None:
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

    # -- 主流程 -----------------------------------------------------------
    async def run(
        self,
        state: TaskState,
        *,
        text: str,
        voice_id: str,
        rate: float = 1.0,
        auto_pause: bool = True,
        pause_profile: Optional[Dict[str, int]] = None,
        filename: str = "",
        source_name: str = "",
    ) -> None:
        work_dir = config.TMP_DIR / f"task_{state.task_id}"
        try:
            self._update(state, status=STAGE_PREPARING, progress=3, message="正在清洗并切分文本…")
            await asyncio.sleep(0)

            if not (text or "").strip():
                raise ValueError("文本内容为空，请先输入或上传文档。")

            blocks = None
            segments = build_segments(
                text,
                auto_pause=auto_pause,
                pause_profile=pause_profile,
                blocks=blocks,
            )
            merged = merge_segments_for_synthesis(segments)
            speech_items = [(i, s.text) for i, s in enumerate(merged) if s.type == "speech"]

            if not speech_items:
                raise ValueError("没有可合成的有效文字内容。")

            state.total_segments = len(speech_items)
            self._update(
                state,
                status=STAGE_SYNTHESIZING,
                progress=6,
                message=f"共 {len(speech_items)} 个语音块，开始并发合成…",
            )

            if state.cancel_requested:
                raise SynthesisCancelled()

            work_dir.mkdir(parents=True, exist_ok=True)

            progress_base = 6
            progress_span = 84

            async def on_progress(done: int, total: int) -> None:
                pct = progress_base + int(progress_span * done / max(1, total))
                self._update(
                    state,
                    progress=pct,
                    label=f"正在合成第 {done}/{total} 段",
                )
                state.done_segments = done

            audio_paths = await synthesize_segments(
                speech_items,
                voice_id,
                work_dir,
                rate=rate,
                concurrency=config.CONCURRENCY,
                on_progress=on_progress,
                cancel_check=lambda: state.cancel_requested,
            )

            if state.cancel_requested:
                raise SynthesisCancelled()

            self._update(state, status=STAGE_MERGING, progress=92, message="正在修剪静音并拼接…")
            loop = asyncio.get_running_loop()
            audio, stats = await loop.run_in_executor(
                None, build_track, merged, audio_paths
            )

            total_ms = duration_ms(audio)
            if total_ms <= 0:
                raise ValueError("合成结果为空音频，请缩短文本或更换播音员后重试。")

            final_name = self._unique_filename(filename)
            dest = config.OUTPUT_DIR / final_name
            await loop.run_in_executor(None, export_mp3, audio, dest)

            voice_meta = config.VOICE_MAP.get(voice_id, {})
            record_id = uuid.uuid4().hex[:12]
            created = datetime.now()
            record = {
                "id": record_id,
                "filename": final_name,
                "audio_filename": final_name,
                "audio_url": f"/api/audio/{final_name}",
                "download_url": f"/api/audio/{final_name}?download=1",
                "title": Path(final_name).stem,
                "voice_id": voice_id,
                "voice_name": voice_meta.get("name", voice_id),
                "gender_label": voice_meta.get("gender_label", ""),
                "rate": rate,
                "char_count": sum(len(s.text) for s in merged if s.type == "speech"),
                "duration_ms": total_ms,
                "duration_label": _format_ms(total_ms),
                "source_name": source_name,
                "text": text,
                "auto_pause": auto_pause,
                "pause_profile": pause_profile or {},
                "segment_count": len(speech_items),
                "created_at": created.timestamp(),
                "created_at_label": created.strftime("%Y-%m-%d %H:%M:%S"),
            }
            add_history(record)

            self._update(state, status=STAGE_DONE, progress=100, message="合成完成")
            state.result = record
        except SynthesisCancelled:
            self._update(
                state,
                status=STAGE_CANCELLED,
                progress=0,
                message="任务已取消",
            )
        except asyncio.CancelledError:
            self._update(state, status=STAGE_CANCELLED, progress=0, message="任务已取消")
            raise
        except Exception as exc:  # noqa: BLE001
            from .tts_engine import TTSError

            if isinstance(exc, TTSError):
                msg = exc.message
            elif isinstance(exc, ValueError):
                msg = str(exc)
            else:
                msg = f"生成失败：{exc}"
            state.error = msg
            self._update(state, status=STAGE_FAILED, message=msg)
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)

    @staticmethod
    def _unique_filename(requested: str) -> str:
        base = sanitize_filename(requested) or default_filename("")
        stem = Path(base).stem or "audio"
        candidate = f"{stem}.mp3"
        counter = 1
        while (config.OUTPUT_DIR / candidate).exists():
            candidate = f"{stem}_{counter}.mp3"
            counter += 1
        return candidate


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------
_ILLEGAL_FILENAME_RE = re.compile(r'[\\/:*?"<>|\r\n\t\x00-\x1f]')


def sanitize_filename(name: str, max_len: int = 80) -> str:
    if not name:
        return ""
    name = _ILLEGAL_FILENAME_RE.sub("", name).strip().strip(".")
    name = name.replace("..", ".")
    if name.lower().endswith(".mp3"):
        name = name[:-4]
    name = name.strip()
    if len(name) > max_len:
        name = name[:max_len].rstrip()
    return name


def default_filename(text: str) -> str:
    plain = re.sub(r"\[停顿\s*\d+(?:\.\d+)?\s*(?:秒钟|秒|s|S)?\]", "", text or "")
    first_line = next((l.strip() for l in plain.split("\n") if l.strip()), "")
    chars = re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", first_line)
    stem = "".join(chars[:15]) or "语音合成"
    stamp = datetime.now().strftime("%m%d_%H%M")
    return sanitize_filename(f"{stem}_{stamp}") + ".mp3"


def _format_ms(ms: int) -> str:
    total = int(round(ms / 1000))
    minutes, sec = divmod(total, 60)
    if minutes >= 60:
        hours, minutes = divmod(minutes, 60)
        return f"{hours}:{minutes:02d}:{sec:02d}"
    return f"{minutes}:{sec:02d}"


task_manager = TaskManager()
