"""V2.0 单元测试：指令标签解析、多角色分段、分章、字幕生成、PPT/PDF 解析、批量队列。"""
from __future__ import annotations

import asyncio
import io
import math
import re
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import config, subtitle_generator, text_processor
from backend.text_processor import (
    ChapterBlock,
    Segment,
    SpeechContext,
    build_segments,
    chapter_filename_stem,
    clean_text,
    effective_char_count,
    is_chapter_heading,
    merge_segments_for_synthesis,
    split_by_chapter,
    strip_control_tags,
    text_stats,
)

volume_to_str = config.volume_to_str
pitch_to_str = config.pitch_to_str

live = pytest.mark.skipif(
    not config.VOICE_MAP, reason="需要播音员配置"
)


# ============================================================
# 一、指令标签：角色
# ============================================================
class TestVoiceDirectives:
    def test_voice_full_id(self):
        segs = build_segments("[声音:zh-CN-YunjianNeural]大家好。", auto_pause=False)
        speech = [s for s in segs if s.type == "speech"]
        assert len(speech) == 1
        assert speech[0].voice_id == "zh-CN-YunjianNeural"
        assert "声音" not in speech[0].text
        assert "[声音" not in speech[0].text

    @pytest.mark.parametrize("token", ["晓晓", "晓伊", "晓北", "晓妮", "云健", "云希", "云扬", "云夏"])
    def test_voice_chinese_alias(self, token):
        segs = build_segments(f"[声音:{token}]正文。", auto_pause=False)
        speech = [s for s in segs if s.type == "speech"][0]
        assert speech.voice_id in config.VOICE_MAP
        assert token not in speech.text

    @pytest.mark.parametrize(
        "raw,expect",
        [
            ("[女声]", config.DEFAULT_FEMALE_VOICE_ID),
            ("[男声]", config.DEFAULT_MALE_VOICE_ID),
            ("[female]", config.DEFAULT_FEMALE_VOICE_ID),
            ("[male]", config.DEFAULT_MALE_VOICE_ID),
        ],
    )
    def test_gender_shortcut(self, raw, expect):
        segs = build_segments(f"{raw}内容。", auto_pause=False)
        speech = [s for s in segs if s.type == "speech"][0]
        assert speech.voice_id == expect

    def test_restore_default_voice(self):
        segs = build_segments(
            "[男声]男声内容。\n\n[默认声音]回到默认。", auto_pause=False
        )
        speech = [s for s in segs if s.type == "speech"]
        assert speech[0].voice_id == config.DEFAULT_MALE_VOICE_ID
        assert speech[1].voice_id is None

    def test_voice_switch_inserts_gap(self):
        segs = build_segments(
            "[男声]第一句。\n\n[女声]第二句。", auto_pause=False
        )
        pauses = [s for s in segs if s.type == "pause"]
        assert any(p.duration_ms == config.VOICE_SWITCH_GAP_MS for p in pauses)

    def test_no_gap_for_same_voice(self):
        segs = build_segments("[女声]第一句。\n\n[女声]第二句。", auto_pause=False)
        pauses = [s for s in segs if s.type == "pause"]
        assert not any(p.duration_ms == config.VOICE_SWITCH_GAP_MS for p in pauses)

    def test_unknown_voice_ignored(self):
        segs = build_segments("[声音:不存在的名字]正文内容。", auto_pause=False)
        speech = [s for s in segs if s.type == "speech"][0]
        assert speech.voice_id is None
        assert "不存在" not in speech.text

    def test_voice_carries_to_following_paragraphs(self):
        segs = build_segments(
            "[声音:云健]第一段。\n\n第二段仍然是他。\n\n[声音:晓晓]换成晓晓。",
            auto_pause=False,
        )
        speech = [s for s in segs if s.type == "speech"]
        assert speech[0].voice_id == "zh-CN-YunjianNeural"
        assert speech[1].voice_id == "zh-CN-YunjianNeural"
        assert speech[2].voice_id == "zh-CN-XiaoxiaoNeural"

    def test_bracket_variants(self):
        for raw in ["[声音:云健]", "［声音：云健］", "【声音:云健】"]:
            segs = build_segments(f"{raw}正文。", auto_pause=False)
            speech = [s for s in segs if s.type == "speech"][0]
            assert speech.voice_id == "zh-CN-YunjianNeural", raw

    def test_round_parenthesis_not_directive(self):
        segs = build_segments("（声音：云健）这里只是注释文字。", auto_pause=False)
        speech = [s for s in segs if s.type == "speech"][0]
        assert speech.voice_id is None
        assert "注释" in speech.text


# ============================================================
# 二、指令标签：语速 / 音量 / 音高 / 语气
# ============================================================
class TestProsodyDirectives:
    @pytest.mark.parametrize(
        "raw,rate",
        [
            ("[语速 0.85x]", 0.85),
            ("[语速:1.2]", 1.2),
            ("[rate 0.9x]", 0.9),
            ("[慢速]", config.RATE_ALIASES["慢速"]),
            ("[快速]", config.RATE_ALIASES["快速"]),
        ],
    )
    def test_rate(self, raw, rate):
        segs = build_segments(f"{raw}正文内容。", auto_pause=False)
        speech = [s for s in segs if s.type == "speech"][0]
        assert speech.rate == pytest.approx(rate, abs=1e-3)

    def test_rate_clamped(self):
        segs = build_segments("[语速 5x]正文。", auto_pause=False)
        assert [s for s in segs if s.type == "speech"][0].rate == config.RATE_MAX
        segs = build_segments("[语速 0.1x]正文。", auto_pause=False)
        assert [s for s in segs if s.type == "speech"][0].rate == config.RATE_MIN

    def test_rate_restore(self):
        segs = build_segments("[语速 0.8x]慢。\n\n[恢复语速]恢复。", auto_pause=False)
        speech = [s for s in segs if s.type == "speech"]
        assert speech[0].rate == pytest.approx(0.8)
        assert speech[1].rate == pytest.approx(1.0)

    @pytest.mark.parametrize(
        "raw,vol",
        [("[音量 +15%]", "+15%"), ("[音量 -10%]", "-10%"), ("[volume +20%]", "+20%"),
         ("[轻声]", "-15%"), ("[响亮]", "+15%")],
    )
    def test_volume(self, raw, vol):
        segs = build_segments(f"{raw}正文。", auto_pause=False)
        assert [s for s in segs if s.type == "speech"][0].volume == vol

    def test_volume_clamped(self):
        segs = build_segments("[音量 +99%]正文。", auto_pause=False)
        assert [s for s in segs if s.type == "speech"][0].volume == volume_to_str(config.VOLUME_MAX)

    @pytest.mark.parametrize("raw,hz", [("[音高 +3Hz]", "+3Hz"), ("[pitch -2Hz]", "-2Hz")])
    def test_pitch(self, raw, hz):
        segs = build_segments(f"{raw}正文。", auto_pause=False)
        assert [s for s in segs if s.type == "speech"][0].pitch == hz

    def test_pitch_clamped(self):
        segs = build_segments("[音高 +30Hz]正文。", auto_pause=False)
        assert [s for s in segs if s.type == "speech"][0].pitch == pitch_to_str(config.PITCH_MAX)

    @pytest.mark.parametrize(
        "tone,expect",
        [
            ("热情", config.TONE_PRESETS["热情"]),
            ("沉稳", config.TONE_PRESETS["沉稳"]),
            ("温柔", config.TONE_PRESETS["温柔"]),
            ("播报", config.TONE_PRESETS["播报"]),
        ],
    )
    def test_tone_presets(self, tone, expect):
        segs = build_segments(f"[语气:{tone}]正文内容。", auto_pause=False)
        speech = [s for s in segs if s.type == "speech"][0]
        assert speech.rate == pytest.approx(expect["rate"], abs=1e-3)
        assert speech.volume == volume_to_str(expect["volume"])
        assert speech.pitch == pitch_to_str(expect["pitch"])

    def test_emphasis_wrap(self):
        segs = build_segments("[强调]重点内容[/强调]普通内容。", auto_pause=False)
        speech = [s for s in segs if s.type == "speech"]
        assert len(speech) == 2
        assert speech[0].rate == pytest.approx(config.EMPHASIS_EFFECT["rate"])
        assert speech[0].volume == volume_to_str(config.EMPHASIS_EFFECT["volume"])
        assert speech[1].rate == pytest.approx(1.0)
        assert "强调" not in speech[0].text
        assert "重点内容" in speech[0].text

    def test_soft_wrap(self):
        segs = build_segments("[轻声]悄悄话[/轻声]正常说话。", auto_pause=False)
        speech = [s for s in segs if s.type == "speech"]
        assert speech[0].volume == volume_to_str(config.SOFT_EFFECT["volume"])
        assert speech[1].volume == "+0%"

    def test_reset_all(self):
        segs = build_segments(
            "[声音:云健][语速 0.8x][语气:沉稳]一段。\n\n[恢复默认]回到起点。",
            auto_pause=False,
        )
        speech = [s for s in segs if s.type == "speech"]
        assert speech[0].voice_id == "zh-CN-YunjianNeural"
        last = speech[-1]
        assert last.voice_id is None
        assert last.rate == pytest.approx(1.0)
        assert last.volume == "+0%"
        assert last.pitch == "+0Hz"

    def test_tags_not_counted_as_chars(self):
        raw = "[声音:云健][语速 0.9x][强调]你好世界[/强调][恢复默认]"
        assert effective_char_count(raw) == len("你好世界")

    def test_tags_never_in_speech(self):
        raw = "[声音:晓晓][语气:温柔]第一句。[/语气]\n\n[时间:无关]第二句。"
        segs = merge_segments_for_synthesis(build_segments(raw))
        for s in segs:
            if s.type != "speech":
                continue
            for token in ("声音", "语气", "语速", "音高", "音量", "强调", "恢复默认"):
                assert token not in s.text, (token, s.text)


# ============================================================
# 三、对话前缀识别
# ============================================================
class TestDialoguePrefix:
    def test_prefix_switches_voice(self):
        segs = build_segments(
            "晓晓：你好呀。\n云健：很高兴见到你。", auto_pause=False, parse_dialogue_prefix=True
        )
        speech = [s for s in segs if s.type == "speech"]
        assert speech[0].voice_id == "zh-CN-XiaoxiaoNeural"
        assert speech[1].voice_id == "zh-CN-YunjianNeural"
        assert "晓晓" not in speech[0].text
        assert "你好呀" in speech[0].text

    def test_gender_prefix(self):
        segs = build_segments("女：第一句。\n男：第二句。", auto_pause=False, parse_dialogue_prefix=True)
        speech = [s for s in segs if s.type == "speech"]
        assert speech[0].voice_id == config.DEFAULT_FEMALE_VOICE_ID
        assert speech[1].voice_id == config.DEFAULT_MALE_VOICE_ID

    def test_disabled_by_default(self):
        segs = build_segments("晓晓：你好呀。", auto_pause=False)
        speech = [s for s in segs if s.type == "speech"][0]
        assert speech.voice_id is None
        assert "晓晓" in speech.text


# ============================================================
# 四、Segment 扩展字段
# ============================================================
class TestSegmentFields:
    def test_defaults(self):
        s = Segment(type="speech", text="甲乙")
        assert s.voice_id is None
        assert s.rate is None
        assert s.volume == "+0%"
        assert s.pitch == "+0Hz"
        assert s.chapter_index == 0
        assert s.chapter_title == ""

    def test_to_dict_contains_new_fields(self):
        d = Segment(type="speech", text="x", voice_id="zh-CN-YunjianNeural").to_dict()
        for key in ("voice_id", "rate", "volume", "pitch", "chapter_index", "chapter_title"):
            assert key in d


# ============================================================
# 五、分章
# ============================================================
CHAPTER_TEXT = """前言部分内容。

第一章 项目背景

这是第一章的正文内容。

第二章 实现方案

这是第二章的正文内容。"""


class TestChapterSplit:
    def test_is_chapter_heading(self):
        assert is_chapter_heading("第一章 项目背景")
        assert is_chapter_heading("第二篇 实践")
        assert is_chapter_heading("一、总体说明")
        assert not is_chapter_heading("这是普通正文的一句话。")

    def test_split_returns_chapters(self):
        chapters = split_by_chapter(CHAPTER_TEXT)
        assert len(chapters) == 3
        assert chapters[0].title == "前言"
        assert chapters[1].title.startswith("第一章")
        assert chapters[2].title.startswith("第二章")

    def test_split_less_than_two_returns_empty(self):
        assert split_by_chapter("第一章 唯一章节\n\n正文。") == []
        assert split_by_chapter("没有章节的普通文本。") == []

    def test_chapter_filename_stem(self):
        chapters = split_by_chapter(CHAPTER_TEXT)
        stem = chapter_filename_stem(chapters[1], total=len(chapters))
        assert re.match(r"^\d{2}_", stem)
        assert "第一章" in stem

    def test_segments_carry_chapter_info(self):
        chapters = split_by_chapter(CHAPTER_TEXT)
        segs = build_segments(chapters[1].text, auto_pause=False,
                              chapter_index=chapters[1].index,
                              chapter_title=chapters[1].title)
        assert all(s.chapter_index == chapters[1].index for s in segs)
        assert all(s.chapter_title == chapters[1].title for s in segs)


# ============================================================
# 六、字幕生成
# ============================================================
def _ms(clock: str) -> int:
    """把 00:00:01,200 转毫秒。"""
    m = re.match(r"(\d+):(\d+):(\d+)[,.](\d+)", clock.strip())
    assert m, clock
    return ((int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))) * 1000
            + int(m.group(4)))


class TestSubtitleGenerator:
    def test_split_long_sentence(self):
        text = "这是一句非常长的中文句子它的长度远远超过了二十二个字的硬性上限所以必须被智能断行处理才行。"
        lines = subtitle_generator.split_subtitle_text(text)
        assert len(lines) >= 2
        for line in lines:
            assert len(line) <= config.SUBTITLE_HARD_MAX

    def test_split_prefers_punctuation(self):
        text = "第一小句，第二小句，第三小句，第四小句，第五小句，第六小句，第七小句。"
        lines = subtitle_generator.split_subtitle_text(text)
        for line in lines[:-1]:
            assert line.rstrip()[-1] in "，。！？；：、,.!?;:" or len(line) <= config.SUBTITLE_MAX_CHARS

    def test_normalize_no_overlap(self):
        lines = [
            subtitle_generator.SubtitleLine(0, 2000, "甲"),
            subtitle_generator.SubtitleLine(1500, 3000, "乙"),
            subtitle_generator.SubtitleLine(1000, 1200, "丙"),
        ]
        out = subtitle_generator.normalize_lines(lines)
        for prev, cur in zip(out, out[1:]):
            assert cur.start_ms >= prev.end_ms

    def test_build_lines_from_events(self):
        events = [
            {"start_ms": 0, "end_ms": 2000, "text": "第一句话内容比较短。"},
            {"start_ms": 2000, "end_ms": 4500, "text": "第二句话内容稍微长一点点。"},
        ]
        lines = subtitle_generator.build_lines(events)
        assert len(lines) >= 2
        assert lines[0].start_ms == 0
        assert lines[-1].end_ms == 4500

    def test_format_clock(self):
        assert subtitle_generator.format_clock(0) == "00:00:00.000"
        assert subtitle_generator.format_clock(1250) == "00:00:01.250"
        assert subtitle_generator.format_clock(3661001) == "01:01:01.001"

    def test_to_srt(self):
        lines = [subtitle_generator.SubtitleLine(0, 1200, "第一句"), 
                 subtitle_generator.SubtitleLine(1200, 3000, "第二句")]
        srt = subtitle_generator.to_srt(lines)
        assert "1\n00:00:00,000 --> 00:00:01,200\n第一句" in srt
        assert "2\n00:00:01,200 --> 00:00:03,000\n第二句" in srt

    def test_to_lrc(self):
        lines = [subtitle_generator.SubtitleLine(0, 1200, "第一句")]
        lrc = subtitle_generator.to_lrc(lines, title="测试")
        assert "[ti:测试]" in lrc
        assert "[00:00.00]第一句" in lrc

    def test_to_vtt(self):
        lines = [subtitle_generator.SubtitleLine(0, 1200, "第一句")]
        vtt = subtitle_generator.to_vtt(lines)
        assert vtt.startswith("WEBVTT")
        assert "00:00:00.000 --> 00:00:01.200" in vtt

    def test_write_all_formats(self, tmp_path):
        lines = [subtitle_generator.SubtitleLine(0, 1500, "字幕测试内容")]
        out = subtitle_generator.write_subtitles(lines, stem="unittest_sub", out_dir=tmp_path)
        assert set(out.keys()) == {"srt", "lrc", "vtt"}
        for fmt, name in out.items():
            path = tmp_path / name
            assert path.exists()
            assert path.read_text(encoding="utf-8")
            path.unlink()

    def test_fallback_events(self):
        events = subtitle_generator.fallback_events("第一句。第二句。", 0, 4000)
        assert len(events) == 2
        assert events[0]["start_ms"] == 0
        assert events[-1]["end_ms"] == 4000

    def test_spread_lines_tail_aligned(self):
        lines = [subtitle_generator.SubtitleLine(0, 1000, "甲"),
                 subtitle_generator.SubtitleLine(1000, 2000, "乙")]
        out = subtitle_generator.spread_lines(lines, 5000)
        assert out[-1].end_ms == 5000

    def test_srt_roundtrip_parsable(self):
        lines = [
            subtitle_generator.SubtitleLine(0, 1375, "第一章,开场"),
            subtitle_generator.SubtitleLine(2375, 4598, "欢迎各位莅临今天的分享。"),
        ]
        srt = subtitle_generator.to_srt(lines)
        blocks = [b for b in srt.split("\n\n") if b.strip()]
        assert len(blocks) == 2
        stamps = re.findall(r"(\d+:\d+:\d+,\d+) --> (\d+:\d+:\d+,\d+)", srt)
        assert len(stamps) == 2
        assert _ms(stamps[0][0]) == 0
        assert _ms(stamps[1][0]) == 2375


# ============================================================
# 七、PPT / PDF 解析
# ============================================================
def _make_pptx(path: Path) -> None:
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    blank = prs.slide_layouts[6]

    # 第 1 页：有备注 → smart 模式读备注
    s1 = prs.slides.add_slide(blank)
    tb = s1.shapes.add_textbox(Inches(1), Inches(1), Inches(6), Inches(1))
    tb.text_frame.text = "封面标题"
    s1.notes_slide.notes_text_frame.text = "这一页用备注来朗读，备注里写了完整介绍。"

    # 第 2 页：无备注 → 读标题与正文
    s2 = prs.slides.add_slide(blank)
    tb2 = s2.shapes.add_textbox(Inches(1), Inches(1), Inches(6), Inches(1))
    tb2.text_frame.text = "使用流程"
    tb3 = s2.shapes.add_textbox(Inches(1), Inches(2), Inches(6), Inches(2))
    tb3.text_frame.text = "第一步上传文档。第二步选择播音员。"

    prs.save(str(path))


def _make_pdf(path: Path) -> None:
    pymupdf = pytest.importorskip("pymupdf")
    doc = pymupdf.open()
    header = "公司内部资料 严禁外传"
    body1 = ["第一段正文在这里，句子被硬换行打断，", "需要合并成一句话。"]
    body2 = ["第二段正文补足内容，", "让有效字符足够多。"]
    for page_no in range(1, 4):
        page = doc.new_page()
        y = 60
        page.insert_text((50, y), header, fontname="china-s", fontsize=12)
        y += 40
        for line in body1 + body2:
            page.insert_text((50, y), line, fontname="china-s", fontsize=12)
            y += 22
        page.insert_text((280, 780), f"- {page_no} -", fontname="china-s", fontsize=10)
    doc.save(str(path))
    doc.close()


class TestPptxParsing:
    def test_smart_mode_prefers_notes(self, tmp_path):
        from backend.doc_parser import parse_file

        pptx = tmp_path / "demo.pptx"
        _make_pptx(pptx)
        parsed = parse_file(pptx, "demo.pptx", pptx_mode="smart")
        assert "这一页用备注来朗读" in parsed.text
        assert "[停顿" in parsed.text
        assert "使用流程" in parsed.text
        assert "第一步上传文档" in parsed.text
        assert parsed.file_type == "pptx"

    def test_notes_only(self, tmp_path):
        from backend.doc_parser import parse_file

        pptx = tmp_path / "demo.pptx"
        _make_pptx(pptx)
        parsed = parse_file(pptx, "demo.pptx", pptx_mode="notes_only")
        assert "备注里写了完整介绍" in parsed.text
        assert "使用流程" not in parsed.text

    def test_slides_and_notes(self, tmp_path):
        from backend.doc_parser import parse_file

        pptx = tmp_path / "demo.pptx"
        _make_pptx(pptx)
        parsed = parse_file(pptx, "demo.pptx", pptx_mode="slides_and_notes")
        assert "封面标题" in parsed.text
        assert "备注里写了完整介绍" in parsed.text
        assert "使用流程" in parsed.text

    def test_slide_pause_appended(self, tmp_path):
        from backend.doc_parser import parse_file

        pptx = tmp_path / "demo.pptx"
        _make_pptx(pptx)
        parsed = parse_file(pptx, "demo.pptx", pptx_mode="smart", slide_pause_ms=800)
        assert "[停顿 0.8秒]" in parsed.text

    def test_empty_pptx_raises(self, tmp_path):
        from pptx import Presentation

        from backend.doc_parser import DocParseError, parse_file

        prs = Presentation()
        prs.slides.add_slide(prs.slide_layouts[6])
        path = tmp_path / "empty.pptx"
        prs.save(str(path))
        with pytest.raises(DocParseError):
            parse_file(path, "empty.pptx", pptx_mode="notes_only")


class TestPdfParsing:
    def test_header_footer_removed_and_lines_merged(self, tmp_path):
        from backend.doc_parser import parse_file

        pdf = tmp_path / "demo.pdf"
        _make_pdf(pdf)
        parsed = parse_file(pdf, "demo.pdf")
        assert "公司内部资料" not in parsed.text
        assert "严禁外传" not in parsed.text
        assert not re.search(r"^\s*-\s*\d+\s*-\s*$", parsed.text, re.MULTILINE)
        assert "第一段正文在这里，句子被硬换行打断，需要合并成一句话。" in parsed.text
        assert parsed.file_type == "pdf"

    def test_supported_extensions(self):
        from backend.doc_parser import SUPPORTED_EXTENSIONS

        for ext in (".docx", ".doc", ".txt", ".md", ".pptx", ".pdf"):
            assert ext in SUPPORTED_EXTENSIONS


# ============================================================
# 八、批量队列
# ============================================================
class TestBatchManager:
    def test_batch_create_and_status(self):
        from backend.task_manager import BatchItem, batch_manager

        items = [
            BatchItem(item_id="a1", filename="a.txt", source_name="a", file_type="txt",
                      text="第一份文件的内容。", char_count=9),
            BatchItem(item_id="a2", filename="b.txt", source_name="b", file_type="txt",
                      text="第二份文件的内容。", char_count=9),
        ]
        batch = batch_manager.create(items, {"voice_id": config.DEFAULT_VOICE_ID})
        assert batch.batch_id
        assert batch.to_dict()["count"] == 2
        assert batch.to_dict()["done_count"] == 0
        got = batch_manager.get(batch.batch_id)
        assert got is batch

    def test_batch_cancel_flag(self):
        from backend.task_manager import BatchItem, batch_manager

        items = [BatchItem(item_id="c1", filename="c.txt", source_name="c", file_type="txt",
                           text="可取消的内容。", char_count=7)]
        batch = batch_manager.create(items, {"voice_id": config.DEFAULT_VOICE_ID})
        assert batch_manager.cancel(batch.batch_id) is True
        assert batch.cancel_requested is True

    def test_batch_item_to_dict_fields(self):
        from backend.task_manager import BatchItem

        d = BatchItem(item_id="x", filename="x.docx", source_name="x.docx",
                      file_type="docx", text="内容。", char_count=3).to_dict()
        for key in ("item_id", "filename", "file_type", "file_type_label",
                    "char_count", "status", "status_label", "text_preview"):
            assert key in d


# ============================================================
# 九、统计与清洗兼容
# ============================================================
class TestStatsCompat:
    def test_voice_count(self):
        stats = text_stats("[声音:云健]男声。[声音:晓晓]女声。")
        assert stats["voice_count"] >= 2
        assert "zh-CN-YunjianNeural" in stats["voice_ids"]

    def test_effective_char_count_excludes_tags(self):
        raw = "[声音:云健]你好[停顿 1秒]世界"
        assert effective_char_count(raw) == 4

    def test_clean_text_normalizes_pause_tags(self):
        assert "[停顿 0.8秒]" in clean_text("正文。[pause]")

    def test_v1_pause_tags_still_work(self):
        for token in ("[pause]", "[break]", "[pause 1.5s]", "<break time=\"1s\"/>", "[停顿 2秒]"):
            segs = build_segments(f"甲{token}乙。", auto_pause=False)
            pauses = [s for s in segs if s.type == "pause"]
            assert len(pauses) == 1, token
            assert pauses[0].manual is True

    def test_strip_control_tags(self):
        assert strip_control_tags("[声音:云健]你好[强调]世界[/强调]") == "你好世界"
