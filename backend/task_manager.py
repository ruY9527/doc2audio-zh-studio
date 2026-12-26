"""异步任务管理：进度追踪、取消支持、字幕联动、分章拆分、批量队列、历史持久化。"""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import config, subtitle_generator
from .audio_merger import build_track, duration_ms, export_audio, mix_with_bgm, normalize_loudness
from .bgm import bgm_manager
from .pronunciation import apply_to_segments, pronunciation_manager
from .text_processor import (
    Segment,
    build_segments,
    chapter_filename_stem,
    effective_char_count,
    merge_segments_for_synthesis,
    split_by_chapter as split_chapters,
    strip_control_tags,
    text_stats,
)
from .tts_engine import SynthesisCancelled, TTSError, SegmentJob, synthesize_segments

# 阶段常量
STAGE_QUEUED = "queued"
STAGE_PREPARING = "preparing"
STAGE_SYNTHESIZING = "synthesizing"
STAGE_MERGING = "merging"
STAGE_SUBTITLING = "subtitling"
STAGE_DONE = "done"
STAGE_FAILED = "failed"
STAGE_CANCELLED = "cancelled"

STAGE_LABELS = {
    STAGE_QUEUED: "排队中",
    STAGE_PREPARING: "正在清洗文本",
    STAGE_SYNTHESIZING: "正在合成语音",
    STAGE_MERGING: "正在无缝拼接 MP3",
    STAGE_SUBTITLING: "正在生成字幕",
    STAGE_DONE: "完成",
    STAGE_FAILED: "生成失败",
    STAGE_CANCELLED: "已取消",
}

# 批量条目状态
ITEM_PENDING = "pending"
ITEM_RUNNING = "running"
ITEM_DONE = "done"
ITEM_FAILED = "failed"

ITEM_LABELS = {
    ITEM_PENDING: "等待中",
    ITEM_RUNNING: "合成中",
    ITEM_DONE: "已完成",
    ITEM_FAILED: "失败",
}

ProgressCb = Callable[[int, str, int, int], None]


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
    for rec in records:
        # V2.1：旧记录缺字段时自动给默认值，100% 向后兼容 V1.0 / V2.0
        rec.setdefault("use_pronunciation_dict", False)
        rec.setdefault("export_format", config.DEFAULT_EXPORT_FORMAT)
        rec.setdefault("mp3_bitrate", "128k")
        rec.setdefault("loudnorm", False)
        rec.setdefault("bgm", {})
    records.sort(key=lambda r: r.get("created_at", 0), reverse=True)
    return records


def add_history(record: Dict[str, Any]) -> Dict[str, Any]:
    with _history_lock:
        records = _history_read()
        records = [r for r in records if r.get("id") != record.get("id")]
        records.insert(0, record)
        records.sort(key=lambda r: r.get("created_at", 0), reverse=True)
        overflow = records[config.HISTORY_LIMIT:]
        records = records[: config.HISTORY_LIMIT]
        for old in overflow:
            _delete_record_files(old)
        _history_write(records)
    return record


def get_history(record_id: str) -> Optional[Dict[str, Any]]:
    for rec in load_history():
        if rec.get("id") == record_id:
            return rec
    return None


def _unlink(path: Optional[Path]) -> None:
    if path is None:
        return
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


def _delete_record_files(record: Dict[str, Any]) -> None:
    """删除一条历史记录关联的全部产物：音频、字幕、分章音频、压缩包。"""
    filenames: List[str] = []
    if record.get("audio_filename"):
        filenames.append(str(record["audio_filename"]))

    subtitles = record.get("subtitles") or {}
    if isinstance(subtitles, dict):
        for name in subtitles.values():
            if name:
                _unlink(config.SUBTITLE_DIR / Path(str(name)).name)

    for chapter in record.get("chapters") or []:
        if not isinstance(chapter, dict):
            continue
        if chapter.get("filename"):
            filenames.append(str(chapter["filename"]))
        chapter_subs = chapter.get("subtitles") or {}
        if isinstance(chapter_subs, dict):
            for name in chapter_subs.values():
                if name:
                    _unlink(config.SUBTITLE_DIR / Path(str(name)).name)

    for name in filenames:
        _unlink(config.OUTPUT_DIR / Path(name).name)

    if record.get("video_filename"):
        _unlink(config.VIDEO_DIR / Path(str(record["video_filename"])).name)

    if record.get("zip_filename"):
        _unlink(config.ARCHIVE_DIR / Path(str(record["zip_filename"])).name)


def delete_history(record_id: str) -> bool:
    with _history_lock:
        records = _history_read()
        target = next((r for r in records if r.get("id") == record_id), None)
        if target is None:
            return False
        _delete_record_files(target)
        records = [r for r in records if r.get("id") != record_id]
        _history_write(records)
    return True


# ---------------------------------------------------------------------------
# 单个文档的完整渲染（单篇任务与批量任务共用）
# ---------------------------------------------------------------------------
async def render_document(
    *,
    text: str,
    voice_id: str,
    work_dir: Path,
    rate: float = 1.0,
    auto_pause: bool = True,
    pause_profile: Optional[Dict[str, int]] = None,
    filename: str = "",
    source_name: str = "",
    blocks: Optional[List[Tuple[str, str]]] = None,
    generate_subtitles: bool = True,
    split_by_chapter: bool = False,
    parse_dialogue_prefix: bool = False,
    on_progress: Optional[ProgressCb] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    progress_base: int = 0,
    progress_span: int = 100,
    use_pronunciation_dict: bool = False,
    export_format: str = config.DEFAULT_EXPORT_FORMAT,
    mp3_bitrate: str = "128k",
    loudnorm: bool = False,
    bgm: Optional[Dict[str, Any]] = None,
    cover_path: Optional[Path] = None,
    voice_mastering: str = "raw",
    intro_id: str = "",
    outro_id: str = "",
    intro_crossfade_ms: int = 400,
    metadata: Optional[Dict[str, Any]] = None,
    auto_bilingual: bool = False,
    en_voice: str = "en-US-JennyNeural",
    ja_voice: str = "ja-JP-NanamiNeural",
    study_repeat: int = 1,
    study_pause_sec: float = 0.0,
) -> Tuple[Dict[str, Any], int]:
    """把一份文档渲染成 MP3（可含字幕、可分章），返回 ``(record, 语音块数)``。

    所有进度按 ``progress_base + span * 内部百分比`` 归一到调用方的时间轴上，
    单篇任务直接把 ``span`` 设为 100，批量任务按条目份额切分。
    """

    def report(inner_pct: int, label: str, done: int = 0, total: int = 0) -> None:
        if on_progress is None:
            return
        pct = progress_base + int(progress_span * max(0, min(100, inner_pct)) / 100)
        on_progress(pct, label, done, total)

    def check_cancel() -> None:
        if cancel_check and cancel_check():
            raise SynthesisCancelled()

    report(2, "正在清洗并切分文本…")
    await asyncio.sleep(0)

    body = (text or "").strip()
    if not body:
        raise ValueError("文本内容为空，请先输入或上传文档。")

    # V3.4.0：双语自动切声与外语精听跟读编排
    if auto_bilingual or int(study_repeat or 1) > 1 or float(study_pause_sec or 0) > 0:
        from .bilingual import apply_bilingual_and_study_mode

        body = apply_bilingual_and_study_mode(
            body,
            auto_bilingual=auto_bilingual,
            en_voice=en_voice,
            ja_voice=ja_voice,
            study_repeat=study_repeat,
            study_pause_sec=study_pause_sec,
        )

    chapters = split_chapters(body, blocks=blocks) if split_by_chapter else []
    loop = asyncio.get_running_loop()
    work_dir.mkdir(parents=True, exist_ok=True)

    total_segments = 0

    if chapters:
        chapter_results: List[Dict[str, Any]] = []
        share = 86 / max(1, len(chapters))
        for ch_index, chapter in enumerate(chapters):
            check_cancel()
            base = 4 + int(share * ch_index)
            chapter_span = share
            child = await render_single_track(
                text=chapter.text,
                voice_id=voice_id,
                work_dir=work_dir / f"chapter_{chapter.index:02d}",
                rate=rate,
                auto_pause=auto_pause,
                pause_profile=pause_profile,
                stem=chapter_filename_stem(chapter, total=len(chapters)),
                generate_subtitles=generate_subtitles,
                parse_dialogue_prefix=parse_dialogue_prefix,
                chapter_index=chapter.index,
                chapter_title=chapter.title,
                on_progress=on_progress,
                cancel_check=cancel_check,
                progress_base=base,
                progress_span=chapter_span,
                use_pronunciation_dict=use_pronunciation_dict,
                export_format=export_format,
                mp3_bitrate=mp3_bitrate,
                loudnorm=loudnorm,
                bgm=bgm,
                cover_path=cover_path,
                voice_mastering=voice_mastering,
                intro_id=intro_id,
                outro_id=outro_id,
                intro_crossfade_ms=intro_crossfade_ms,
            )
            total_segments += child["segment_count"]
            chapter_results.append(
                {
                    "index": chapter.index,
                    "title": chapter.title,
                    "filename": child["audio_filename"],
                    "audio_url": child["audio_url"],
                    "download_url": child["download_url"],
                    "subtitles": child["subtitles"],
                    "subtitle_urls": child["subtitle_urls"],
                    "duration_ms": child["duration_ms"],
                    "duration_label": child["duration_label"],
                    "char_count": child["char_count"],
                }
            )

        report(92, "正在打包分章音频…")
        check_cancel()
        base_stem = sanitize_filename(filename) or sanitize_filename(source_name) or "分章音频"
        base_stem = Path(base_stem).stem or "分章音频"
        zip_name = _unique_archive_name(f"{base_stem}_分章音频.zip")
        files: List[Path] = []
        for item in chapter_results:
            files.append(config.OUTPUT_DIR / item["filename"])
            for name in (item.get("subtitles") or {}).values():
                files.append(config.SUBTITLE_DIR / name)
        await loop.run_in_executor(None, _write_zip, files, config.ARCHIVE_DIR / zip_name)

        total_ms = sum(int(item["duration_ms"]) for item in chapter_results)
        total_chars = sum(int(item["char_count"]) for item in chapter_results)
        primary = chapter_results[0]
        record = _build_record(
            audio_filename=primary["filename"],
            duration_ms=total_ms,
            char_count=total_chars,
            segment_count=total_segments,
            voice_id=voice_id,
            rate=rate,
            source_name=source_name,
            text=body,
            auto_pause=auto_pause,
            pause_profile=pause_profile,
            subtitles=primary["subtitles"],
            subtitle_urls=primary["subtitle_urls"],
            chapters=chapter_results,
            zip_filename=zip_name,
            generate_subtitles=generate_subtitles,
            split_by_chapter=True,
            parse_dialogue_prefix=parse_dialogue_prefix,
            title_override=Path(primary["filename"]).stem,
            use_pronunciation_dict=use_pronunciation_dict,
            export_format=export_format,
            mp3_bitrate=mp3_bitrate,
            loudnorm=loudnorm,
            bgm=bgm,
        )
        add_history(record)
        report(100, "合成完成")
        return record, total_segments

    # 单文件路径
    stem = sanitize_filename(filename) or sanitize_filename(source_name) or ""
    stem = Path(stem).stem if stem else default_stem(body)
    result = await render_single_track(
        text=body,
        voice_id=voice_id,
        work_dir=work_dir,
        rate=rate,
        auto_pause=auto_pause,
        pause_profile=pause_profile,
        stem=stem,
        generate_subtitles=generate_subtitles,
        parse_dialogue_prefix=parse_dialogue_prefix,
        chapter_index=0,
        chapter_title="",
        on_progress=on_progress,
        cancel_check=cancel_check,
        progress_base=4,
        progress_span=92,
        use_pronunciation_dict=use_pronunciation_dict,
        export_format=export_format,
        mp3_bitrate=mp3_bitrate,
        loudnorm=loudnorm,
        bgm=bgm,
        cover_path=cover_path,
        voice_mastering=voice_mastering,
        intro_id=intro_id,
        outro_id=outro_id,
        intro_crossfade_ms=intro_crossfade_ms,
        metadata=metadata,
    )
    total_segments = result["segment_count"]
    record = _build_record(
        audio_filename=result["audio_filename"],
        duration_ms=result["duration_ms"],
        char_count=result["char_count"],
        segment_count=total_segments,
        voice_id=voice_id,
        rate=rate,
        source_name=source_name,
        text=body,
        auto_pause=auto_pause,
        pause_profile=pause_profile,
        subtitles=result["subtitles"],
        subtitle_urls=result["subtitle_urls"],
        chapters=[],
        zip_filename="",
        generate_subtitles=generate_subtitles,
        split_by_chapter=False,
        parse_dialogue_prefix=parse_dialogue_prefix,
        title_override=Path(result["audio_filename"]).stem,
        use_pronunciation_dict=use_pronunciation_dict,
        export_format=export_format,
        mp3_bitrate=mp3_bitrate,
        loudnorm=loudnorm,
        bgm=bgm,
    )
    record["cache_hits"] = int(result.get("cache_hits") or 0)
    record["voice_mastering"] = voice_mastering
    record["segments_preview"] = result.get("segments_preview") or []
    record["chapters_timeline"] = result.get("chapters_timeline") or []
    add_history(record)
    report(100, "合成完成")
    return record, total_segments


async def render_single_track(
    *,
    text: str,
    voice_id: str,
    work_dir: Path,
    rate: float,
    auto_pause: bool,
    pause_profile: Optional[Dict[str, int]],
    stem: str,
    generate_subtitles: bool,
    parse_dialogue_prefix: bool,
    chapter_index: int,
    chapter_title: str,
    on_progress: Optional[ProgressCb],
    cancel_check: Optional[Callable[[], bool]],
    progress_base: int,
    progress_span: int,
    use_pronunciation_dict: bool = False,
    export_format: str = config.DEFAULT_EXPORT_FORMAT,
    mp3_bitrate: str = "128k",
    loudnorm: bool = False,
    bgm: Optional[Dict[str, Any]] = None,
    cover_path: Optional[Path] = None,
    voice_mastering: str = "raw",
    intro_id: str = "",
    outro_id: str = "",
    intro_crossfade_ms: int = 400,
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """渲染一条音轨（单章或单文件）：合成 → 拼接 → BGM 后期 → 导出 → 字幕。"""

    def report(inner_pct: int, label: str, done: int = 0, total: int = 0) -> None:
        if on_progress is None:
            return
        pct = progress_base + int(progress_span * max(0, min(100, inner_pct)) / 100)
        on_progress(pct, label, done, total)

    def check_cancel() -> None:
        if cancel_check and cancel_check():
            raise SynthesisCancelled()

    segments = build_segments(
        text,
        auto_pause=auto_pause,
        pause_profile=pause_profile,
        parse_dialogue_prefix=parse_dialogue_prefix,
        chapter_index=chapter_index,
        chapter_title=chapter_title,
    )
    if use_pronunciation_dict:
        apply_to_segments(segments, pronunciation_manager.enabled())

    fmt = config.normalize_export_format(export_format)
    # M4B 需要一级标题的毫秒级边界：整条音轨仍一次合成，仅给片段打章节标记。
    if fmt == "m4b" and not chapter_title:
        chapter_blocks = [b for b in split_chapters(text) if b.index > 0]
        if chapter_blocks:
            current_index = 0
            current_title = ""
            next_idx = 0
            for seg in segments:
                bare = strip_control_tags(seg.text).strip() if seg.type == "speech" else ""
                if next_idx < len(chapter_blocks):
                    cand = chapter_blocks[next_idx]
                    if bare and (bare == cand.title or (seg.role == "heading" and bare.startswith(cand.title))):
                        current_index = cand.index
                        current_title = cand.title
                        next_idx += 1
                seg.chapter_index = current_index
                seg.chapter_title = current_title

    merged = merge_segments_for_synthesis(segments)
    speech_segments = [(i, s) for i, s in enumerate(merged) if s.type == "speech"]
    if not speech_segments:
        raise ValueError("没有可合成的有效文字内容。")

    jobs: List[SegmentJob] = []
    for job_index, (_, seg) in enumerate(speech_segments):
        jobs.append(
            SegmentJob(
                idx=job_index,
                text=seg.tts_text or seg.text,  # 音字分离：只把读音文本喂给 edge-tts
                voice_id=seg.voice_id or voice_id,
                rate=seg.rate or rate,
                volume=seg.volume,
                pitch=seg.pitch,
            )
        )

    # 把全局（merged）索引映射到紧凑的语音块索引，供 build_track 取文件
    path_key_by_global_index: Dict[int, int] = {}
    for compact_index, (global_index, _seg) in enumerate(speech_segments):
        path_key_by_global_index[global_index] = compact_index

    report(8, f"共 {len(jobs)} 个语音块，开始并发合成…", 0, len(jobs))
    check_cancel()

    async def on_synth(done: int, total: int) -> None:
        inner = 10 + int(74 * done / max(1, total))
        report(inner, f"正在合成第 {done}/{total} 段", done, total)

    cache_stats: Dict[str, int] = {}
    synth_results = await synthesize_segments(
        jobs,
        voice_id,
        work_dir,
        rate=rate,
        concurrency=config.CONCURRENCY,
        on_progress=on_synth,
        cancel_check=cancel_check,
        collect_timing=generate_subtitles,
        cache_stats_out=cache_stats,
    )
    check_cancel()

    audio_paths: Dict[int, Any] = {}
    for global_index, compact_index in path_key_by_global_index.items():
        if compact_index in synth_results:
            audio_paths[global_index] = synth_results[compact_index]

    report(86, "正在修剪静音并拼接…")
    loop = asyncio.get_running_loop()
    audio, stats = await loop.run_in_executor(
        None,
        lambda: build_track(
            merged,
            audio_paths,
            collect_timing=generate_subtitles or fmt == "m4b",
            collect_chapters=fmt == "m4b" or bool(chapter_title),
        ),
    )

    voice_total_ms = duration_ms(audio)
    if voice_total_ms <= 0:
        raise ValueError("合成结果为空音频，请缩短文本或更换播音员后重试。")

    # --- V3.3.0 人声母带 EQ 预设 --------------------------------------------
    from . import audio_merger as _am, sfx as _sfx

    if voice_mastering and voice_mastering != "raw":
        report(88, f"正在施加人声母带预设…")
        audio = await loop.run_in_executor(
            None, lambda: _am.apply_voice_mastering(audio, voice_mastering)
        )

    # --- BGM 后期：循环 + 淡入淡出 + 闪避 + 响度标准化 ----------------------
    bgm_cfg = config.normalize_bgm_config(bgm)
    bgm_cfg["loudnorm"] = bool(bgm_cfg["loudnorm"] or loudnorm)
    intro_ms = 0
    final_audio = audio
    bgm_applied = False
    if bgm_cfg["enabled"] and bgm_cfg["bgm_id"]:
        bgm_path = bgm_manager.audio_path(bgm_cfg["bgm_id"])
        if bgm_path is None:
            raise ValueError("所选背景音乐已不存在，请重新选择。")
        report(90, "正在铺底背景音乐并做响度均衡…")
        final_audio = await loop.run_in_executor(
            None,
            lambda: mix_with_bgm(
                audio,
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
        bgm_applied = True
    elif bgm_cfg["loudnorm"]:
        report(90, "正在做响度均衡…")
        final_audio = await loop.run_in_executor(
            None,
            lambda: normalize_loudness(audio, work_dir=work_dir),
        )

    # --- V3.3.0 片头 / 片尾拼接（字幕自动顺延） ------------------------------
    intro_path = _sfx.resolve_jingle_path(intro_id) if intro_id else None
    outro_path = _sfx.resolve_jingle_path(outro_id) if outro_id else None
    if intro_path or outro_path:
        report(92, "正在拼接片头/片尾音频…")
        final_audio, jingle_offset_ms = await loop.run_in_executor(
            None,
            lambda: _am.concat_intro_outro(
                final_audio,
                intro_path=intro_path,
                outro_path=outro_path,
                crossfade_ms=intro_crossfade_ms,
            ),
        )
        intro_ms += jingle_offset_ms

    total_ms = duration_ms(final_audio)
    fmt = config.normalize_export_format(export_format)
    ext = config.EXPORT_FORMATS[fmt]["ext"]
    audio_filename = _unique_output_name(f"{stem}{ext}")
    dest = config.OUTPUT_DIR / audio_filename
    export_kwargs: Dict[str, Any] = {}
    if fmt == "m4b":
        export_kwargs = {
            "chapters": stats.get("chapters") or [],
            "cover_path": cover_path,
            "title": Path(audio_filename).stem,
            "intro_ms": intro_ms,
        }
    await loop.run_in_executor(
        None,
        lambda: export_audio(final_audio, dest, fmt, bitrate=mp3_bitrate, **export_kwargs),
    )

    # V3.4.0：MP3/M4A 注入 ID3/MP4 标题/作者/专辑/简介与封面元数据
    if metadata and fmt != "m4b":
        from .publisher import inject_audio_metadata

        await loop.run_in_executor(
            None,
            lambda: inject_audio_metadata(dest, metadata, cover_path=cover_path),
        )

    subtitles: Dict[str, str] = {}
    subtitle_urls: Dict[str, str] = {}
    if generate_subtitles:
        report(94, "正在生成字幕…")
        check_cancel()
        subtitle_stem = Path(audio_filename).stem
        # 关键对齐：BGM 前奏留白必须同步加到全局字幕游标上。
        events = [dict(e) for e in (stats.get("events") or [])]
        for event in events:
            event["start_ms"] = int(event.get("start_ms") or 0) + intro_ms
            event["end_ms"] = int(event.get("end_ms") or 0) + intro_ms
        lines: List[subtitle_generator.SubtitleLine] = []
        if events:
            lines = subtitle_generator.build_lines(events)
        if not lines:
            speech_text = "".join(s.text for s in merged if s.type == "speech")
            lines = subtitle_generator.build_lines(
                subtitle_generator.fallback_events(
                    speech_text, intro_ms, intro_ms + voice_total_ms
                )
            )
        # 字幕最后一行的尾巴对齐到人声结束处，不拖到 BGM 尾奏里
        lines = subtitle_generator.spread_lines(lines, intro_ms + voice_total_ms)
        if lines:
            subtitles = subtitle_generator.write_subtitles(
                lines,
                stem=subtitle_stem,
                title=subtitle_stem,
                out_dir=config.SUBTITLE_DIR,
            )
            subtitle_urls = {
                fmt_key: f"/api/subtitles/{name}" for fmt_key, name in subtitles.items()
            }

    segments_preview = [
        {
            "index": idx_j,
            "text": (j.text or "")[:120],
            "voice_id": j.voice_id or voice_id,
            "rate": j.rate,
            "volume": j.volume,
            "pitch": j.pitch,
        }
        for idx_j, j in enumerate(jobs[:80])
    ]
    return {
        "audio_filename": audio_filename,
        "audio_url": f"/api/audio/{audio_filename}",
        "download_url": f"/api/audio/{audio_filename}?download=1",
        "duration_ms": total_ms,
        "duration_label": _format_ms(total_ms),
        "char_count": sum(effective_char_count(s.text) for s in merged if s.type == "speech"),
        "segment_count": len(jobs),
        "cache_hits": int(cache_stats.get("hits") or 0),
        "segments_preview": segments_preview,
        "chapters_timeline": stats.get("chapters") or [],
        "subtitles": subtitles,
        "subtitle_urls": subtitle_urls,
        "export_format": fmt,
        "bgm_applied": bgm_applied,
    }


def _write_zip(files: List[Path], dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in files:
            path = Path(path)
            if path.exists():
                zf.write(path, arcname=path.name)
    return dest


def _build_record(
    *,
    audio_filename: str,
    duration_ms: int,
    char_count: int,
    segment_count: int,
    voice_id: str,
    rate: float,
    source_name: str,
    text: str,
    auto_pause: bool,
    pause_profile: Optional[Dict[str, int]],
    subtitles: Dict[str, str],
    subtitle_urls: Dict[str, str],
    chapters: List[Dict[str, Any]],
    zip_filename: str,
    generate_subtitles: bool,
    split_by_chapter: bool,
    parse_dialogue_prefix: bool,
    title_override: str = "",
    use_pronunciation_dict: bool = False,
    export_format: str = config.DEFAULT_EXPORT_FORMAT,
    mp3_bitrate: str = "128k",
    loudnorm: bool = False,
    bgm: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    voice_meta = config.VOICE_MAP.get(voice_id, {})
    stats = text_stats(
        text,
        rate=rate,
        auto_pause=auto_pause,
        pause_profile=pause_profile,
        parse_dialogue_prefix=parse_dialogue_prefix,
    )
    created = datetime.now()
    return {
        "id": uuid.uuid4().hex[:12],
        "filename": audio_filename,
        "audio_filename": audio_filename,
        "audio_url": f"/api/audio/{audio_filename}",
        "download_url": f"/api/audio/{audio_filename}?download=1",
        "title": title_override or Path(audio_filename).stem,
        "voice_id": voice_id,
        "voice_name": voice_meta.get("name", voice_id),
        "gender_label": voice_meta.get("gender_label", ""),
        "rate": rate,
        "char_count": char_count,
        "duration_ms": duration_ms,
        "duration_label": _format_ms(duration_ms),
        "source_name": source_name,
        "text": text,
        "auto_pause": auto_pause,
        "pause_profile": pause_profile or {},
        "segment_count": segment_count,
        "subtitles": subtitles,
        "subtitle_urls": subtitle_urls,
        "chapters": chapters,
        "zip_filename": zip_filename,
        "zip_url": f"/api/archives/{zip_filename}" if zip_filename else "",
        "generate_subtitles": generate_subtitles,
        "split_by_chapter": split_by_chapter,
        "parse_dialogue_prefix": parse_dialogue_prefix,
        # V2.1 字段（旧记录读取时由 load_history 自动补默认值）
        "use_pronunciation_dict": bool(use_pronunciation_dict),
        "export_format": config.normalize_export_format(export_format),
        "mp3_bitrate": str(mp3_bitrate or "128k"),
        "loudnorm": bool(loudnorm),
        "bgm": config.normalize_bgm_config(bgm),
        "voice_count": stats.get("voice_count", 1),
        "voice_names": stats.get("voice_names", []),
        "created_at": created.timestamp(),
        "created_at_label": created.strftime("%Y-%m-%d %H:%M:%S"),
    }


# ---------------------------------------------------------------------------
# 任务管理（单篇）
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
        blocks: Optional[List[Tuple[str, str]]] = None,
        generate_subtitles: bool = True,
        split_by_chapter: bool = False,
        parse_dialogue_prefix: bool = False,
        use_pronunciation_dict: bool = False,
        export_format: str = config.DEFAULT_EXPORT_FORMAT,
        mp3_bitrate: str = "128k",
        loudnorm: bool = False,
        bgm: Optional[Dict[str, Any]] = None,
        cover_path: Optional[Path] = None,
        voice_mastering: str = "raw",
        intro_id: str = "",
        outro_id: str = "",
        intro_crossfade_ms: int = 400,
        metadata: Optional[Dict[str, Any]] = None,
        auto_bilingual: bool = False,
        en_voice: str = "en-US-JennyNeural",
        ja_voice: str = "ja-JP-NanamiNeural",
        study_repeat: int = 1,
        study_pause_sec: float = 0.0,
    ) -> None:
        work_dir = config.TMP_DIR / f"task_{state.task_id}"
        try:
            self._update(state, status=STAGE_PREPARING, progress=2, message="正在清洗并切分文本…")
            await asyncio.sleep(0)

            stage_by_pct = [
                (86, STAGE_SYNTHESIZING),
                (92, STAGE_MERGING),
                (96, STAGE_SUBTITLING),
            ]

            def on_progress(pct: int, label: str, done: int, total: int) -> None:
                status = STAGE_SYNTHESIZING
                for threshold, stage in stage_by_pct:
                    if pct >= threshold:
                        status = stage
                if total and done:
                    state.done_segments = done
                    state.total_segments = total
                self._update(state, status=status, progress=pct, label=label)

            record, seg_count = await render_document(
                text=text,
                voice_id=voice_id,
                work_dir=work_dir,
                rate=rate,
                auto_pause=auto_pause,
                pause_profile=pause_profile,
                filename=filename,
                source_name=source_name,
                blocks=blocks,
                generate_subtitles=generate_subtitles,
                split_by_chapter=split_by_chapter,
                parse_dialogue_prefix=parse_dialogue_prefix,
                on_progress=on_progress,
                cancel_check=lambda: state.cancel_requested,
                use_pronunciation_dict=use_pronunciation_dict,
                export_format=export_format,
                mp3_bitrate=mp3_bitrate,
                loudnorm=loudnorm,
                bgm=bgm,
                cover_path=cover_path,
                voice_mastering=voice_mastering,
                intro_id=intro_id,
                outro_id=outro_id,
                intro_crossfade_ms=intro_crossfade_ms,
                metadata=metadata,
                auto_bilingual=auto_bilingual,
                en_voice=en_voice,
                ja_voice=ja_voice,
                study_repeat=study_repeat,
                study_pause_sec=study_pause_sec,
            )
            record["task_id"] = state.task_id
            # V3.4.0：持久化分段清单供可视化波形时间轴与单段热重录使用
            try:
                from .waveform_peaks import save_manifest

                save_manifest(
                    state.task_id,
                    {
                        "task_id": state.task_id,
                        "text": text,
                        "voice_id": voice_id,
                        "rate": rate,
                        "auto_pause": auto_pause,
                        "pause_profile": pause_profile,
                        "filename": filename,
                        "source_name": source_name,
                        "generate_subtitles": generate_subtitles,
                        "parse_dialogue_prefix": parse_dialogue_prefix,
                        "use_pronunciation_dict": use_pronunciation_dict,
                        "export_format": export_format,
                        "mp3_bitrate": mp3_bitrate,
                        "loudnorm": loudnorm,
                        "bgm": bgm,
                        "voice_mastering": voice_mastering,
                        "intro_id": intro_id,
                        "outro_id": outro_id,
                        "intro_crossfade_ms": intro_crossfade_ms,
                        "metadata": metadata or {},
                        "segments": record.get("segments_preview") or [],
                        "audio_filename": record.get("audio_filename", ""),
                        "subtitles": record.get("subtitles") or {},
                    },
                )
            except Exception:
                pass
            state.total_segments = state.total_segments or seg_count
            self._update(state, status=STAGE_DONE, progress=100, message="合成完成")
            state.result = record
        except SynthesisCancelled:
            self._update(state, status=STAGE_CANCELLED, progress=0, message="任务已取消")
        except asyncio.CancelledError:
            self._update(state, status=STAGE_CANCELLED, progress=0, message="任务已取消")
            raise
        except Exception as exc:  # noqa: BLE001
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
            if cover_path is not None:
                _unlink(Path(cover_path))

    @staticmethod
    def _unique_filename(requested: str) -> str:
        base = sanitize_filename(requested) or default_filename("")
        return _unique_output_name(f"{Path(base).stem or 'audio'}.mp3")


# ---------------------------------------------------------------------------
# 批量任务
# ---------------------------------------------------------------------------
@dataclass
class BatchItem:
    item_id: str
    filename: str
    source_name: str
    file_type: str
    text: str
    blocks: List[Tuple[str, str]] = field(default_factory=list)
    char_count: int = 0
    status: str = ITEM_PENDING
    progress: int = 0
    error: str = ""
    result: Optional[Dict[str, Any]] = None
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "item_id": self.item_id,
            "filename": self.filename,
            "source_name": self.source_name,
            "file_type": self.file_type,
            "file_type_label": config.FILE_TYPE_LABELS.get(self.file_type, self.file_type.upper()),
            "char_count": self.char_count,
            "status": self.status,
            "status_label": ITEM_LABELS.get(self.status, self.status),
            "progress": self.progress,
            "error": self.error,
            "text_preview": _preview_text(self.text),
        }
        if self.result:
            payload.update(
                {
                    "audio_filename": self.result.get("audio_filename", ""),
                    "audio_url": self.result.get("audio_url", ""),
                    "download_url": self.result.get("download_url", ""),
                    "subtitles": self.result.get("subtitles", {}),
                    "subtitle_urls": self.result.get("subtitle_urls", {}),
                    "duration_ms": self.result.get("duration_ms", 0),
                    "duration_label": self.result.get("duration_label", ""),
                }
            )
        return payload


@dataclass
class BatchTask:
    batch_id: str
    items: List[BatchItem] = field(default_factory=list)
    status: str = "pending"
    progress: int = 0
    message: str = ""
    cancel_requested: bool = False
    zip_filename: str = ""
    params: Dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        safe_params = {k: v for k, v in (self.params or {}).items() if k != "cover_path"}
        return {
            "batch_id": self.batch_id,
            "status": self.status,
            "progress": self.progress,
            "message": self.message,
            "cancel_requested": self.cancel_requested,
            "count": len(self.items),
            "done_count": sum(1 for i in self.items if i.status == ITEM_DONE),
            "failed_count": sum(1 for i in self.items if i.status == ITEM_FAILED),
            "items": [i.to_dict() for i in self.items],
            "zip_filename": self.zip_filename,
            "zip_url": f"/api/archives/{self.zip_filename}" if self.zip_filename else "",
            "created_at": self.created_at,
            "params": safe_params,
        }


class BatchManager:
    """批量转换队列：单文件失败不中断整批，全部完成后自动打包 .zip。"""

    def __init__(self) -> None:
        self._batches: Dict[str, BatchTask] = {}
        self._lock = threading.RLock()

    # -- 生命周期 ---------------------------------------------------------
    def create(self, items: List[BatchItem], params: Dict[str, Any]) -> BatchTask:
        batch_id = uuid.uuid4().hex[:16]
        batch = BatchTask(batch_id=batch_id, items=items, params=params)
        with self._lock:
            self._batches[batch_id] = batch
            self._prune()
        return batch

    def get(self, batch_id: str) -> Optional[BatchTask]:
        with self._lock:
            return self._batches.get(batch_id)

    def cancel(self, batch_id: str) -> bool:
        batch = self.get(batch_id)
        if batch is None:
            return False
        if batch.status in ("done", "failed", "cancelled"):
            return False
        batch.cancel_requested = True
        batch.message = "正在取消…"
        batch.updated_at = time.time()
        return True

    def retry(self, batch_id: str, item_id: str) -> Optional[BatchItem]:
        batch = self.get(batch_id)
        if batch is None:
            return None
        target = next((i for i in batch.items if i.item_id == item_id), None)
        if target is None:
            return None
        with target._lock:
            target.status = ITEM_PENDING
            target.progress = 0
            target.error = ""
            target.result = None
        batch.cancel_requested = False
        batch.message = "已重新排队"
        batch.updated_at = time.time()
        return target

    def _prune(self) -> None:
        if len(self._batches) <= 60:
            return
        ordered = sorted(self._batches.items(), key=lambda kv: kv[1].created_at)
        for batch_id, batch in ordered[: len(self._batches) - 60]:
            if batch.status in ("done", "failed", "cancelled"):
                self._batches.pop(batch_id, None)

    # -- 执行 -------------------------------------------------------------
    async def run(self, batch: BatchTask, *, target_item_id: Optional[str] = None) -> None:
        with self._lock:
            if target_item_id is None and batch.status == "running":
                return
            batch.status = "running"
            batch.message = "正在处理批量队列…"
            batch.updated_at = time.time()

        if target_item_id is not None:
            pending = [i for i in batch.items if i.item_id == target_item_id and i.status == ITEM_PENDING]
        else:
            pending = [i for i in batch.items if i.status in (ITEM_PENDING, ITEM_FAILED)]
        if not pending:
            if target_item_id is None:
                batch.status = "done"
                batch.progress = 100
                batch.updated_at = time.time()
            return

        semaphore = asyncio.Semaphore(max(1, config.BATCH_CONCURRENCY))
        share = 96 / max(1, len(batch.items))
        index_of = {item.item_id: idx for idx, item in enumerate(batch.items)}

        def refresh_progress() -> None:
            with self._lock:
                total = len(batch.items)
                if total == 0:
                    batch.progress = 0
                else:
                    acc = sum(min(100, i.progress) for i in batch.items)
                    batch.progress = max(0, min(99, int(acc / total)))
                batch.updated_at = time.time()

        async def work(item: BatchItem) -> None:
            if batch.cancel_requested:
                return
            async with semaphore:
                if batch.cancel_requested:
                    return
                idx = index_of[item.item_id]
                base = int(share * idx) + 2
                span = share
                with item._lock:
                    item.status = ITEM_RUNNING
                    item.progress = 1
                    item.error = ""
                refresh_progress()

                def on_progress(pct: int, label: str, done: int, total: int) -> None:
                    with item._lock:
                        item.progress = max(0, min(100, pct))
                    refresh_progress()

                work_dir = config.TMP_DIR / f"batch_{batch.batch_id}_{item.item_id}"
                try:
                    record, _ = await render_document(
                        text=item.text,
                        voice_id=batch.params["voice_id"],
                        work_dir=work_dir,
                        rate=batch.params["rate"],
                        auto_pause=batch.params["auto_pause"],
                        pause_profile=batch.params.get("pause_profile"),
                        filename=Path(item.filename).stem,
                        source_name=item.source_name,
                        blocks=item.blocks,
                        generate_subtitles=batch.params["generate_subtitles"],
                        parse_dialogue_prefix=batch.params.get("parse_dialogue_prefix", False),
                        use_pronunciation_dict=batch.params.get("use_pronunciation_dict", False),
                        export_format=batch.params.get("export_format", config.DEFAULT_EXPORT_FORMAT),
                        mp3_bitrate=batch.params.get("mp3_bitrate", "128k"),
                        loudnorm=batch.params.get("loudnorm", False),
                        bgm=batch.params.get("bgm"),
                        cover_path=batch.params.get("cover_path"),
                        on_progress=on_progress,
                        cancel_check=lambda: batch.cancel_requested,
                        progress_base=base,
                        progress_span=span,
                    )
                    with item._lock:
                        item.status = ITEM_DONE
                        item.progress = 100
                        item.result = record
                except SynthesisCancelled:
                    with item._lock:
                        item.status = ITEM_FAILED
                        item.error = "已取消"
                except Exception as exc:  # noqa: BLE001
                    if isinstance(exc, TTSError):
                        msg = exc.message
                    elif isinstance(exc, ValueError):
                        msg = str(exc)
                    else:
                        msg = f"生成失败：{exc}"
                    with item._lock:
                        item.status = ITEM_FAILED
                        item.progress = 100
                        item.error = msg
                finally:
                    shutil.rmtree(work_dir, ignore_errors=True)
                    refresh_progress()

        try:
            await asyncio.gather(*(work(i) for i in pending))
        finally:
            if target_item_id is None:
                cover = batch.params.get("cover_path")
                if cover is not None:
                    _unlink(Path(cover))
                    batch.params["cover_path"] = None

        if batch.cancel_requested:
            batch.status = "cancelled"
            batch.message = "批量任务已取消"
            for item in batch.items:
                if item.status in (ITEM_PENDING, ITEM_RUNNING):
                    with item._lock:
                        item.status = ITEM_FAILED
                        item.error = "已取消"
            batch.updated_at = time.time()
            return

        done_items = [i for i in batch.items if i.status == ITEM_DONE]
        failed = [i for i in batch.items if i.status == ITEM_FAILED]

        if done_items:
            zip_name = _unique_archive_name(f"批量音频_{datetime.now().strftime('%m%d_%H%M')}.zip")
            files: List[Path] = []
            for item in done_items:
                if not item.result:
                    continue
                files.append(config.OUTPUT_DIR / item.result["audio_filename"])
                for name in (item.result.get("subtitles") or {}).values():
                    files.append(config.SUBTITLE_DIR / name)
            if files:
                loop = asyncio.get_running_loop()
                await loop.run_in_executor(
                    None, _write_zip, files, config.ARCHIVE_DIR / zip_name
                )
                batch.zip_filename = zip_name

        batch.progress = 100
        if failed and not done_items:
            batch.status = "failed"
            batch.message = f"全部 {len(failed)} 个文件处理失败"
        elif failed:
            batch.status = "done"
            batch.message = f"完成 {len(done_items)} 个，失败 {len(failed)} 个"
        else:
            batch.status = "done"
            batch.message = f"全部 {len(done_items)} 个文件已完成"
        batch.updated_at = time.time()


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------
_ILLEGAL_FILENAME_RE = re.compile(r'[\\/:*?"<>|\r\n\t\x00-\x1f]')


def sanitize_filename(name: str, max_len: int = 80) -> str:
    if not name:
        return ""
    name = _ILLEGAL_FILENAME_RE.sub("", str(name)).strip().strip(".")
    name = name.replace("..", ".")
    if name.lower().endswith(".mp3"):
        name = name[:-4]
    name = name.strip()
    if len(name) > max_len:
        name = name[:max_len].rstrip()
    return name


def default_stem(text: str) -> str:
    plain = strip_control_tags(text or "")
    first_line = next((l.strip() for l in plain.split("\n") if l.strip()), "")
    chars = re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", first_line)
    stem = "".join(chars[:15]) or "语音合成"
    stamp = datetime.now().strftime("%m%d_%H%M")
    return sanitize_filename(f"{stem}_{stamp}") or "语音合成"


def default_filename(text: str) -> str:
    return default_stem(text) + ".mp3"


def _unique_output_name(name: str, *, default_ext: str = ".mp3") -> str:
    base = sanitize_filename(name) or "语音合成"
    path = Path(base)
    stem = path.stem or "语音合成"
    allowed_exts = {info["ext"] for info in config.EXPORT_FORMATS.values()}
    ext = path.suffix.lower() if path.suffix.lower() in allowed_exts else default_ext
    candidate = f"{stem}{ext}"
    counter = 1
    while (config.OUTPUT_DIR / candidate).exists():
        candidate = f"{stem}_{counter}{ext}"
        counter += 1
    return candidate


def _unique_archive_name(name: str) -> str:
    safe = sanitize_filename(Path(name).stem) or "archives"
    candidate = f"{safe}.zip"
    counter = 1
    while (config.ARCHIVE_DIR / candidate).exists():
        candidate = f"{safe}_{counter}.zip"
        counter += 1
    return candidate


def _preview_text(text: str, limit: int = 60) -> str:
    plain = re.sub(r"\s+", " ", strip_control_tags(text or "")).strip()
    return plain[:limit] + ("…" if len(plain) > limit else "")


def _format_ms(ms: int) -> str:
    total = int(round(ms / 1000))
    minutes, sec = divmod(total, 60)
    if minutes >= 60:
        hours, minutes = divmod(minutes, 60)
        return f"{hours}:{minutes:02d}:{sec:02d}"
    return f"{minutes}:{sec:02d}"


task_manager = TaskManager()
batch_manager = BatchManager()
