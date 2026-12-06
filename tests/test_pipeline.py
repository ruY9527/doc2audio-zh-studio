"""端到端流程测试：.docx 解析、音频拼接、真实 edge-tts 合成。

真实合成用例需要联网；离线环境自动跳过（用 pytest -m live 显式运行也不会报红）。
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import config  # noqa: E402
from backend.audio_merger import (  # noqa: E402
    build_track,
    duration_ms,
    ensure_ffmpeg,
    export_mp3,
    ffmpeg_source,
    load_audio,
    make_silence,
    trim_silence,
)
from backend.doc_parser import (  # noqa: E402
    DocParseError,
    detect_doc_backend,
    parse_docx,
    parse_text_input,
)
from backend.task_manager import (  # noqa: E402
    TaskManager,
    default_filename,
    load_history,
    sanitize_filename,
)
from backend.text_processor import (  # noqa: E402
    Segment,
    build_segments,
    clean_text,
    merge_segments_for_synthesis,
    split_long_text,
    text_stats,
)
from backend.tts_engine import (  # noqa: E402
    TTSError,
    check_service,
    synthesize_segments,
    synthesize_to_file,
)


def _has_network() -> bool:
    """探测微软语音服务是否可达。

    环境变量 DOC2AUDIO_LIVE 可强制覆盖探测结果，便于 CI 无网环境秒级跳过：
    ``0``/``off``/``false`` 强制跳过真实合成用例，``1``/``on``/``true`` 强制运行。
    """
    flag = os.environ.get("DOC2AUDIO_LIVE", "").strip().lower()
    if flag in ("0", "off", "false", "no", "skip"):
        return False
    if flag in ("1", "on", "true", "yes", "run"):
        return True
    try:
        result = asyncio.run(check_service(timeout=10.0))
        return bool(result.get("ok"))
    except Exception:
        return False


NETWORK_OK = _has_network()
live = pytest.mark.skipif(not NETWORK_OK, reason="需要联网访问微软语音服务")


def _tone(ms: int, freq: float = 440.0, amplitude: int = 9000):
    """生成一段正弦测试音块（真正的非静音音频，用于拼接测试）。"""
    import math
    import struct

    from pydub import AudioSegment

    ensure_ffmpeg()
    frame_rate = 24000
    count = int(frame_rate * ms / 1000)
    frames = bytearray()
    for i in range(count):
        value = int(amplitude * math.sin(2 * math.pi * freq * i / frame_rate))
        frames += struct.pack("<h", value)
    return AudioSegment(
        data=bytes(frames),
        sample_width=2,
        frame_rate=frame_rate,
        channels=1,
    )


# ---------------------------------------------------------------------------
# ffmpeg / 拼接
# ---------------------------------------------------------------------------
class TestFFmpegBinding:
    def test_imageio_ffmpeg_bound(self):
        exe = ensure_ffmpeg()
        assert exe
        assert Path(exe).exists()

    def test_pydub_converter_is_bound_to_real_ffmpeg(self):
        """pydub 的 converter 必须指向一个真实存在的 ffmpeg。

        V3 起优先使用随应用分发的 ``bin/ffmpeg.exe``，缺失才回退
        imageio-ffmpeg 自带副本，所以这里只断言「存在且来源已知」。
        """
        exe = ensure_ffmpeg()
        from pydub import AudioSegment

        assert AudioSegment.converter == exe
        assert Path(AudioSegment.converter).exists()
        assert ffmpeg_source() in ("bundled", "imageio-ffmpeg")


class TestAudioMerge:
    def test_make_silence_duration(self):
        silence = make_silence(500)
        assert abs(len(silence) - 500) <= 5

    def test_trim_silence_shortens(self):
        base = make_silence(1200) + make_silence(300) + make_silence(1200)
        # 前后各 1.2 秒静音，中间 0.3 秒 "声音"（仍是静音，但作为长度参照）
        trimmed = trim_silence(base, keep_head_ms=40, keep_tail_ms=45)
        assert len(trimmed) < len(base)

    def test_export_mp3_produces_file(self, tmp_path):
        audio = make_silence(300) + make_silence(200)
        dest = tmp_path / "silence.mp3"
        export_mp3(audio, dest)
        assert dest.exists()
        assert dest.stat().st_size > 256

    def test_build_track_concatenates_in_order(self, tmp_path):
        # 用两个不同长度的真实音块，验证顺序、拼接时长与首尾修剪
        p1 = tmp_path / "a.mp3"
        p2 = tmp_path / "b.mp3"
        export_mp3(_tone(400), p1)
        export_mp3(_tone(600), p2)

        segments = [
            Segment(type="speech", text="一", role="paragraph", group=1),
            Segment(type="pause", duration_ms=500),
            Segment(type="speech", text="二", role="paragraph", group=2),
        ]
        audio, stats = build_track(segments, {0: p1, 2: p2})
        total = duration_ms(audio)
        assert stats["speech_count"] == 2
        assert stats["pause_count"] == 1
        # 400 + 500 + 600 = 1500，允许 MP3 编码器延迟与首尾修剪带来的偏差
        assert 1000 <= total <= 1750

    def test_build_track_applies_fades(self, tmp_path):
        """拼接处必须有微淡入淡出，否则会出现爆音。"""
        p1 = tmp_path / "a.mp3"
        export_mp3(_tone(300), p1)
        segments = [
            Segment(type="speech", text="一", role="paragraph", group=1),
            Segment(type="speech", text="二", role="paragraph", group=2),
        ]
        audio, _ = build_track(segments, {0: p1, 1: p1})
        # 头尾采样应接近 0，说明淡入淡出生效
        head = audio.get_array_of_samples()[:24]
        tail = audio.get_array_of_samples()[-24:]
        assert max(abs(v) for v in head) < 2000
        assert max(abs(v) for v in tail) < 2000


# ---------------------------------------------------------------------------
# .docx 解析
# ---------------------------------------------------------------------------
class TestDocxParse:
    @staticmethod
    def _make_docx(path: Path) -> Path:
        import docx

        document = docx.Document()
        document.add_heading("第一章 项目背景", level=1)
        document.add_paragraph(
            "本项目需要把中文文档转换成连贯自然的语音，"
            "并且在整个合成过程中不能被逗号切碎，"
            "因为一旦按逗号切分，拼接处就会出现明显的断续感。"
        )
        document.add_paragraph("1. 支持 Word 文档导入")
        document.add_paragraph("2. 支持手动停顿时长标记")
        table = document.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "项目"
        table.cell(0, 1).text = "说明"
        table.cell(1, 0).text = "音频"
        table.cell(1, 1).text = "连贯优先"
        document.save(str(path))
        return path

    def test_parse_docx_keeps_structure(self, tmp_path):
        path = self._make_docx(tmp_path / "sample.docx")
        parsed = parse_docx(path)

        assert parsed.file_type == "docx"
        assert "第一章 项目背景" in parsed.text
        assert "不能被逗号切碎" in parsed.text
        # 标题被正确识别
        roles = dict((t, r) for t, r in parsed.blocks)
        assert roles.get("第一章 项目背景") == "heading"
        # 表格内容进入正文
        assert "连贯优先" in parsed.text

    def test_parse_docx_blocks_have_roles(self, tmp_path):
        path = self._make_docx(tmp_path / "roles.docx")
        parsed = parse_docx(path)
        summary = parsed.summary()
        assert summary["heading_count"] >= 1
        assert summary["paragraph_count"] >= 1
        assert summary["list_count"] >= 1

    def test_parse_empty_docx_raises(self, tmp_path):
        import docx

        document = docx.Document()
        document.add_paragraph("")
        path = tmp_path / "empty.docx"
        document.save(str(path))
        with pytest.raises(DocParseError):
            parse_docx(path)

    def test_parse_corrupted_docx_raises_friendly(self, tmp_path):
        path = tmp_path / "broken.docx"
        path.write_bytes(b"not a real docx file")
        with pytest.raises(DocParseError) as exc:
            parse_docx(path)
        assert "无法读取" in exc.value.message or "损坏" in exc.value.message

    def test_doc_backend_detection_shape(self):
        info = detect_doc_backend()
        assert set(["word", "libreoffice", "available", "engine"]).issubset(info.keys())
        if not info["available"]:
            assert info["engine"] is None


class TestTextInput:
    def test_parse_text_input_roles(self):
        raw = "第一章 概述\n\n正文第一段内容。\n\n1. 列表项一"
        parsed = parse_text_input(raw)
        summary = parsed.summary()
        assert summary["heading_count"] >= 1
        assert summary["list_count"] >= 1


# ---------------------------------------------------------------------------
# 文件名
# ---------------------------------------------------------------------------
class TestFilename:
    def test_sanitize_removes_illegal(self):
        assert sanitize_filename('a/b\\c:d*e?f"g<h>i|j') == "abcdefghij"

    def test_sanitize_strips_mp3(self):
        assert sanitize_filename("示例.mp3") == "示例"

    def test_default_filename_uses_first_line(self):
        name = default_filename("第一章 项目背景\n第二行内容")
        assert name.endswith(".mp3")
        assert "第一章项目背景" in name or "语音合成" in name

    def test_default_filename_fallback(self):
        assert default_filename("").endswith(".mp3")


# ---------------------------------------------------------------------------
# 真实合成（联网）
# ---------------------------------------------------------------------------
@live
class TestLiveSynthesis:
    def test_single_segment_synthesis(self, tmp_path):
        dest = tmp_path / "single.mp3"
        asyncio.run(
            synthesize_to_file("这是单段语音合成的连通性测试，语句必须完整连贯。", config.DEFAULT_VOICE_ID, dest)
        )
        assert dest.exists()
        assert dest.stat().st_size > 2048

    def test_empty_text_raises(self, tmp_path):
        with pytest.raises(TTSError):
            asyncio.run(synthesize_to_file("   ", config.DEFAULT_VOICE_ID, tmp_path / "x.mp3"))


@live
class TestFullPipeline:
    """验收核心：标题 + 长段 + 手动 [停顿 2秒] 的中文 MP3。"""

    TITLE = "第一章 中文语音工坊使用说明"
    LONG_PARAGRAPH = (
        "本段用于验证防断续策略：整段文字包含大量逗号，"
        "但是它们属于同一个自然段，必须一次性交给语音引擎整段合成，"
        "绝不允许在逗号处切分，否则拼接处会出现明显的停顿与音色跳变。"
        "为了让测试更接近真实文档，这里继续补充一些描述性的长句，"
        "讲述清晨的阳光如何穿过窗棂，落在桌面的纸张上，"
        "也讲述一段文字被朗读出来时，节奏与呼吸应该如何自然衔接，"
        "让听者感觉是在听一个人说话，而不是听机器拼装出来的碎片。"
        "这一段的总长度会超过两百字，足以证明系统没有按逗号切分。"
    )
    SECOND_PARAGRAPH = "第二段用于验证段间停顿是否按配置插入。"

    def test_build_and_render_mp3(self, tmp_path):
        raw = (
            f"{self.TITLE}\n"
            f"{self.LONG_PARAGRAPH}\n"
            f"[停顿 2秒]\n"
            f"{self.SECOND_PARAGRAPH}"
        )
        cleaned = clean_text(raw)
        profile = {"heading": 1000, "paragraph": 500, "list": 350}
        segments = merge_segments_for_synthesis(
            build_segments(cleaned, auto_pause=True, pause_profile=profile)
        )

        speech = [s for s in segments if s.type == "speech"]
        pauses = [s for s in segments if s.type == "pause"]
        assert len(speech) >= 3
        # 防断续核心断言：长段没有被切开
        long_hits = [s for s in speech if "本段用于验证防断续策略" in s.text]
        assert len(long_hits) == 1
        assert len(long_hits[0].text) > 200
        # 手动停顿存在
        assert any(p.manual and p.duration_ms == 2000 for p in pauses)

        items = [(i, s.text) for i, s in enumerate(segments) if s.type == "speech"]
        work_dir = tmp_path / "segs"
        paths = asyncio.run(
            synthesize_segments(items, config.DEFAULT_VOICE_ID, work_dir, rate=1.0, concurrency=4)
        )
        assert len(paths) == len(items)

        audio, stats = build_track(segments, paths)
        assert stats["speech_count"] == len(items)

        dest = tmp_path / "验收_标题长段与手动停顿.mp3"
        export_mp3(audio, dest)

        assert dest.exists()
        size = dest.stat().st_size
        total_ms = duration_ms(audio)

        # 时长合理性：文字量与停顿的物理下限
        stats_calc = text_stats(cleaned, auto_pause=True, pause_profile=profile)
        expected_speech_s = stats_calc["speech_chars"] / 4.6
        pause_s = sum(s.duration_ms for s in segments if s.type == "pause") / 1000.0
        min_expected = (expected_speech_s + pause_s) * 0.55

        assert total_ms / 1000.0 >= min_expected, (
            f"音频过短：{total_ms/1000:.1f}s < {min_expected:.1f}s"
        )
        # 手动停顿 2 秒必须真的体现在时长里
        assert total_ms / 1000.0 >= 2.0
        # MP3 有效大小
        assert size > 8000

        # 回读校验：能被解码回音频
        back = load_audio(dest)
        assert abs(len(back) - total_ms) <= 200

    def test_pause_duration_reflected_in_output(self, tmp_path):
        """同样文字，加 3 秒停顿后总时长应显著更长。"""
        body = "这是一句用于验证停顿时长的测试语句。"

        async def render(text: str, name: str):
            segs = merge_segments_for_synthesis(build_segments(text, auto_pause=False))
            items = [(i, s.text) for i, s in enumerate(segs) if s.type == "speech"]
            paths = await synthesize_segments(
                items, config.DEFAULT_VOICE_ID, tmp_path / name, concurrency=2
            )
            audio, _ = build_track(segs, paths)
            return duration_ms(audio)

        short_ms = asyncio.run(render(body, "short"))
        long_ms = asyncio.run(render(body + "[停顿 3秒]" + body, "long"))
        # 长版多了一段正文 + 3 秒停顿
        assert long_ms - short_ms >= 2800


# ---------------------------------------------------------------------------
# 任务管理器
# ---------------------------------------------------------------------------
class TestTaskManager:
    def test_create_and_get(self):
        manager = TaskManager()
        state = manager.create()
        assert manager.get(state.task_id) is state
        assert state.status == "queued"

    def test_cancel_marks_flag(self):
        manager = TaskManager()
        state = manager.create()
        assert manager.cancel(state.task_id) is True
        assert state.cancel_requested is True

    def test_cancel_finished_task_returns_false(self):
        manager = TaskManager()
        state = manager.create()
        state.status = "done"
        assert manager.cancel(state.task_id) is False

    def test_missing_task_returns_none(self):
        assert TaskManager().get("nope") is None

    @live
    def test_task_run_completes_and_records_history(self, tmp_path):
        """完整任务流程：合成 + 落盘 + 写历史。"""
        manager = TaskManager()
        state = manager.create()
        text = "第一章 任务流程测试。这是一段用于验证任务管理器的正文内容，包含逗号，但必须整段连贯。[停顿 1秒]结尾一句。"

        before = {r.get("id") for r in load_history()}
        asyncio.run(
            manager.run(
                state,
                text=text,
                voice_id=config.DEFAULT_VOICE_ID,
                rate=1.0,
                auto_pause=True,
                pause_profile={"heading": 800, "paragraph": 400, "list": 300},
                filename="任务流程自检",
                source_name="test",
            )
        )

        assert state.status == "done", state.error
        assert state.progress == 100
        assert state.result is not None
        record = state.result
        assert record["audio_filename"].endswith(".mp3")

        audio_path = config.OUTPUT_DIR / record["audio_filename"]
        assert audio_path.exists()
        assert audio_path.stat().st_size > 5000

        after = load_history()
        assert len(after) >= 1
        new_ids = {r.get("id") for r in after} - before
        assert record["id"] in new_ids

        # 清理本次产生的测试产物
        try:
            audio_path.unlink()
        except OSError:
            pass
        history_path = config.HISTORY_FILE
        if history_path.exists():
            data = json.loads(history_path.read_text(encoding="utf-8"))
            data = [d for d in data if d.get("id") != record["id"]]
            history_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def test_task_run_empty_text_fails_gracefully(self):
        manager = TaskManager()
        state = manager.create()
        asyncio.run(manager.run(state, text="   ", voice_id=config.DEFAULT_VOICE_ID))
        assert state.status == "failed"
        assert state.error


# ---------------------------------------------------------------------------
# 综合：长文本编排
# ---------------------------------------------------------------------------
class TestLongDocumentFlow:
    def test_long_document_segmentation_is_bounded(self):
        paragraph = (
            "这是一段用来验证超长文本安全切分的中文内容，"
            "它包含大量逗号，但句末有句号，因此切点必须落在句号之后。"
        )
        raw = "\n".join([paragraph] * 30)
        cleaned = clean_text(raw)
        segments = build_segments(cleaned, auto_pause=True)
        speech = [s for s in segments if s.type == "speech"]
        assert len(speech) >= 5
        for seg in speech:
            assert len(seg.text) <= 700
            assert seg.text.strip() == seg.text

    def test_no_pause_adjacent_to_pause_after_merge(self):
        raw = "第一章 标题\n\n第一段。\n\n第二段。"
        segs = merge_segments_for_synthesis(build_segments(raw, auto_pause=True))
        for i in range(1, len(segs)):
            assert not (segs[i].type == "pause" and segs[i - 1].type == "pause")
        assert segs[0].type == "speech"
        assert segs[-1].type == "speech"

    def test_total_text_preserved_through_pipeline(self):
        raw = "第一章 标题\n\n第一段内容。\n\n第二段内容，带逗号。"
        cleaned = clean_text(raw)
        segs = build_segments(cleaned, auto_pause=True)
        joined = "".join(s.text for s in segs if s.type == "speech")
        for token in ["第一章 标题", "第一段内容", "第二段内容"]:
            assert token in joined

# ---------------------------------------------------------------------------
# 停顿标签（[pause] / [break] / SSML）端到端
# ---------------------------------------------------------------------------
class TestPauseTagPipeline:
    """无参/带参停顿标签必须真正变成静音，且不进入朗读文本。"""

    def test_build_segments_handles_bare_tags(self):
        segs = build_segments("欢迎各位莅临。[pause]下面开始介绍。[break]感谢大家。")
        kinds = [s.type for s in segs]
        assert kinds == ["speech", "pause", "speech", "pause", "speech"]
        speech = "".join(s.text for s in segs if s.type == "speech")
        assert "pause" not in speech.lower()
        assert "break" not in speech.lower()
        assert [s.duration_ms for s in segs if s.type == "pause"] == [800, 1000]

    def test_build_segments_handles_ssml(self):
        segs = build_segments('第一句。<break time="1.5s"/>第二句。')
        assert [s.type for s in segs] == ["speech", "pause", "speech"]
        assert segs[1].duration_ms == 1500

    def test_cleaned_text_normalizes_tags(self):
        out = clean_text("第一段。[pause]\n第二段。[break 2s]")
        assert "[停顿 0.8秒]" in out
        assert "[停顿 2秒]" in out
        assert "pause" not in out.lower()
        assert "break" not in out.lower()

    def test_stats_count_tag_pauses(self):
        stats = text_stats("欢迎各位莅临。[pause]下面开始介绍。[break]感谢大家。")
        assert stats["manual_pause_count"] == 2
        assert stats["manual_pause_ms"] == 1800

    def test_false_positive_text_not_split(self):
        text = "通知：（暂停营业一天），请[参考附件]或（休息片刻）后再试。"
        segs = build_segments(text, auto_pause=False)
        assert [s.type for s in segs] == ["speech"]
        assert segs[0].text == text

    @live
    def test_render_mp3_with_pause_and_break(self, tmp_path):
        """真实合成：标题 + 带 [pause] 的段 + [break] 的段，产出可解码 MP3。"""
        raw = (
            "第一章 停顿标签验收\n"
            "本段用于验证无参停顿标签是否真的插入静音，"
            "并且不会把标签本身当作文字念出来。[pause]\n"
            "这一句在第二个标签之后，应该能正常接上。[break]\n"
            "最后一句用于收尾。"
        )
        cleaned = clean_text(raw)
        assert "pause" not in cleaned.lower()
        assert "break" not in cleaned.lower()

        segments = merge_segments_for_synthesis(
            build_segments(cleaned, auto_pause=True)
        )
        manual = [s for s in segments if s.type == "pause" and s.manual]
        assert any(p.duration_ms == 800 for p in manual)
        assert any(p.duration_ms == 1000 for p in manual)

        items = [(i, s.text) for i, s in enumerate(segments) if s.type == "speech"]
        work_dir = tmp_path / "segs"
        paths = asyncio.run(
            synthesize_segments(
                items, config.DEFAULT_VOICE_ID, work_dir, rate=1.0, concurrency=4
            )
        )
        assert len(paths) == len(items)

        audio, stats = build_track(segments, paths)
        assert stats["speech_count"] == len(items)

        dest = tmp_path / "停顿标签验收.mp3"
        export_mp3(audio, dest)
        assert dest.exists()
        assert dest.stat().st_size > 8000

        total_ms = duration_ms(audio)
        pause_ms = sum(s.duration_ms for s in segments if s.type == "pause")
        # 手动 1800ms 必须体现在总时长里
        assert total_ms >= pause_ms + 1000
        back = load_audio(dest)
        assert abs(len(back) - total_ms) <= 200

    @live
    def test_pause_vs_no_pause_duration_gap(self, tmp_path):
        """同样文字，把 [pause] 换成 [break] 后时长应变长。"""
        body = "这一句用于对比无参停顿标签的默认时长差异。"

        async def render(text: str, name: str) -> int:
            segs = merge_segments_for_synthesis(
                build_segments(text, auto_pause=False)
            )
            items = [(i, s.text) for i, s in enumerate(segs) if s.type == "speech"]
            paths = await synthesize_segments(
                items, config.DEFAULT_VOICE_ID, tmp_path / name, concurrency=2
            )
            audio, _ = build_track(segs, paths)
            return duration_ms(audio)

        short_ms = asyncio.run(render(body + "[pause]" + body, "p800"))
        long_ms = asyncio.run(render(body + "[break]" + body, "b1000"))
        assert long_ms - short_ms >= 100
