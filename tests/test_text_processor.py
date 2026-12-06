"""文本处理单元测试：清洗、标题/列表识别、自动停顿、手动停顿、超长段安全切分。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.text_processor import (  # noqa: E402
    MANUAL_PAUSE_RE,
    _ROLE_HEADING,
    _ROLE_LIST,
    _ROLE_PARAGRAPH,
    build_segments,
    clean_text,
    count_pause_tokens,
    detect_role,
    format_pause_token,
    mark_pauses,
    merge_segments_for_synthesis,
    normalize_pause_tokens,
    parse_pause_match_ms,
    split_long_text,
    split_by_manual_pause,
    text_stats,
)


# ---------------------------------------------------------------------------
# 清洗
# ---------------------------------------------------------------------------
class TestCleanText:
    def test_removes_zero_width_and_control_chars(self):
        raw = "中\u200b文\u200c测\ufeff试\x00文本"
        assert clean_text(raw) == "中文测试文本"

    def test_collapses_extra_spaces_and_blank_lines(self):
        raw = "第一行    内容\n\n\n\n第二行   内容"
        out = clean_text(raw)
        assert "第一行 内容" in out
        assert "第二行 内容" in out
        assert "\n\n\n" not in out

    def test_drops_page_numbers_and_decorations(self):
        raw = "正文第一段。\n\n- 3 -\n\n==========\n\n正文第二段。"
        out = clean_text(raw)
        assert "- 3 -" not in out
        assert "=====" not in out
        assert "正文第一段。" in out
        assert "正文第二段。" in out

    def test_merges_broken_lines_inside_paragraph(self):
        # Word 里被硬回车打断的句子应重新合并成一段
        raw = "这是一个被硬回车打断的\n长句子，应该合并成一段。"
        out = clean_text(raw)
        assert "这是一个被硬回车打断的长句子，应该合并成一段。" in out
        assert out.count("\n") == 0

    def test_keeps_heading_boundaries(self):
        raw = "第一章 绪论\n\n这是正文内容，足够长并且以句号结束。"
        out = clean_text(raw)
        lines = [l for l in out.split("\n") if l.strip()]
        assert len(lines) == 2
        assert lines[0] == "第一章 绪论"

    def test_windows_and_mac_newlines(self):
        assert "A。\nB。" in clean_text("A。\r\nB。")
        assert "A。\nB。" in clean_text("A。\rB。")

    def test_empty_input(self):
        assert clean_text("") == ""
        assert clean_text("   \n\t  \n ") == ""


# ---------------------------------------------------------------------------
# 角色识别
# ---------------------------------------------------------------------------
class TestDetectRole:
    @pytest.mark.parametrize(
        "text",
        [
            "第一章 总则",
            "第三节 实施细则",
            "一、总体要求",
            "（二）具体措施",
            "1 背景介绍",
            "2.3.1 实现细节",
        ],
    )
    def test_heading_patterns(self, text):
        assert detect_role(text) == _ROLE_HEADING

    @pytest.mark.parametrize(
        "text",
        [
            "1. 第一项内容说明",
            "• 要点说明",
            "- 减号列表项",
            "（3）括号数字列表",
            "* 星号列表",
        ],
    )
    def test_list_patterns(self, text):
        assert detect_role(text) == _ROLE_LIST

    def test_paragraph_with_comma(self):
        text = "这是一段正常的中文段落，虽然有很多逗号，但它是完整的一句话。"
        assert detect_role(text) == _ROLE_PARAGRAPH

    def test_heading_style_name(self):
        assert detect_role("任意文字", "Heading 1") == _ROLE_HEADING
        assert detect_role("任意文字", "标题 2") == _ROLE_HEADING

    def test_list_style_name(self):
        assert detect_role("任意文字", "List Paragraph") == _ROLE_LIST

    def test_first_short_line_is_heading(self):
        assert detect_role("关于人工智能的思考", is_first_block=True) == _ROLE_HEADING


# ---------------------------------------------------------------------------
# 手动停顿
# ---------------------------------------------------------------------------
class TestManualPause:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("[停顿 1秒]", 1),
            ("[停顿1秒]", 1),
            ("[停顿 2.5秒]", 1),
            ("[停顿 0.8s]", 1),
            ("[停顿 1S]", 1),
            ("【停顿 3秒】", 1),
            ("（停顿 0.5 秒）", 1),
            ("[ 停顿 ： 1.2 秒 ]", 1),
        ],
    )
    def test_token_count(self, raw, expected):
        assert count_pause_tokens(raw) == expected

    def test_pause_duration_mapping(self):
        parts = split_by_manual_pause("前面内容[停顿 2秒]后面内容")
        assert parts[0][0] == "前面内容"
        assert parts[0][1] == 2000
        assert parts[-1][1] is None

    def test_pause_clamped_to_range(self):
        # 低于 100ms 抬到 100ms，高于 10000ms 压到 10000ms
        assert split_by_manual_pause("A[停顿 0.01秒]B")[0][1] == 100
        assert split_by_manual_pause("A[停顿 30秒]B")[0][1] == 10000

    def test_format_token_roundtrip(self):
        assert format_pause_token(1000) == "[停顿 1秒]"
        assert format_pause_token(500) == "[停顿 0.5秒]"
        assert format_pause_token(2000) == "[停顿 2秒]"


# ---------------------------------------------------------------------------
# 超长段安全切分
# ---------------------------------------------------------------------------
class TestSplitLongText:
    def test_short_text_untouched(self):
        text = "这是一个很短的段落。" * 3
        assert split_long_text(text) == [text]

    def test_long_paragraph_split_at_sentence_end(self):
        sentence = "这是一句用来填充长度的完整句子，里面有逗号但不会被切开。"
        text = sentence * 40  # 约 1080 字
        chunks = split_long_text(text, max_chars=600)
        assert len(chunks) >= 2
        for chunk in chunks:
            assert len(chunk) <= 700  # 允许窗口内收尾标点的少量溢出
            assert chunk  # 无空块

    def test_never_split_at_comma_only(self):
        # 全文只有一个逗号，没有句末标点：不允许在逗号处碎裂
        body = "甲" * 300 + "，" + "乙" * 300
        chunks = split_long_text(body, max_chars=600)
        # 总长 601，切不开也只能整块或硬切，但绝不能在逗号处产生语义碎块
        assert "".join(chunks) == body

    def test_comma_rich_text_no_comma_split(self):
        # 每个句子内部有 3 个逗号，句末有句号：切点必须落在句号之后
        text = "这是一段有很多逗号的中文文本，需要保持连贯，不能被逗号切碎。" * 40
        chunks = split_long_text(text, max_chars=600)
        assert len(chunks) >= 2
        for chunk in chunks:
            assert not chunk.rstrip().endswith("，")
            assert not chunk.rstrip().endswith("、")
        assert "".join(chunks) == text

    def test_pathological_no_sentence_end_still_keeps_intact(self):
        # 全篇没有句末标点（病态文本）：允许退到逗号，但文本零丢失
        text = "这是一段没有句号的长文本，只能靠逗号兜底，" * 40
        chunks = split_long_text(text, max_chars=600)
        assert "".join(chunks) == text
        assert all(len(c) <= 800 for c in chunks)


# ---------------------------------------------------------------------------
# 停顿编排
# ---------------------------------------------------------------------------
class TestBuildSegments:
    def test_short_paragraph_is_single_speech_segment(self):
        # 核心防断续：200 字多逗号自然段必须整段一块
        text = "，".join(["这是需要连贯朗读的中文片段"] * 15) + "。"
        assert len(text) > 180
        segs = build_segments(text, auto_pause=True)
        speech = [s for s in segs if s.type == "speech"]
        assert len(speech) == 1
        assert speech[0].text == text.strip()

    def test_multi_comma_paragraph_not_split(self):
        text = "春天来了，小草绿了，花儿开了，鸟儿叫了，人们走出家门，感受温暖，心情舒畅。"
        segs = build_segments(text, auto_pause=True)
        speech = [s for s in segs if s.type == "speech"]
        assert len(speech) == 1

    def test_heading_gets_longer_pause_than_paragraph(self):
        text = "第一章 绪论\n这是第一段正文内容。\n这是第二段正文内容。"
        profile = {"heading": 1000, "paragraph": 500, "list": 350}
        segs = build_segments(text, auto_pause=True, pause_profile=profile)
        pauses = [s.duration_ms for s in segs if s.type == "pause"]
        assert 1000 in pauses
        assert pauses.count(500) >= 1

    def test_manual_pause_inserted(self):
        text = "第一段内容。[停顿 2秒]第二段内容。"
        segs = build_segments(text, auto_pause=False)
        pauses = [s for s in segs if s.type == "pause"]
        assert any(p.manual and p.duration_ms == 2000 for p in pauses)

    def test_manual_pause_overrides_auto_pause(self):
        text = "第一段内容。[停顿 2秒]\n第二段内容。"
        profile = {"heading": 1000, "paragraph": 500, "list": 350}
        segs = build_segments(text, auto_pause=True, pause_profile=profile)
        pauses = [s.duration_ms for s in segs if s.type == "pause"]
        # 手动 2000ms 存在，且该块末尾不再叠加 500ms
        assert 2000 in pauses
        assert pauses.count(500) == 0

    def test_auto_pause_off_produces_no_pause(self):
        text = "第一段。\n第二段。\n第三段。"
        segs = build_segments(text, auto_pause=False)
        assert not any(s.type == "pause" for s in segs)

    def test_no_leading_or_trailing_pause(self):
        text = "开头的段落。\n结尾的段落。"
        segs = build_segments(text, auto_pause=True)
        assert segs[0].type == "speech"
        assert segs[-1].type == "speech"

    def test_list_role_uses_list_pause(self):
        text = "说明如下：\n1. 第一条\n2. 第二条"
        profile = {"heading": 1000, "paragraph": 500, "list": 300}
        segs = build_segments(text, auto_pause=True, pause_profile=profile)
        pauses = [s.duration_ms for s in segs if s.type == "pause"]
        assert 300 in pauses

    def test_merge_adjacent_pauses(self):
        segs = build_segments("A。\n\nB。", auto_pause=True, pause_profile={"paragraph": 500})
        merged = merge_segments_for_synthesis(segs)
        for i in range(1, len(merged)):
            assert not (merged[i].type == "pause" and merged[i - 1].type == "pause")

    def test_all_speech_text_preserved(self):
        text = "第一段完整内容。\n第二段完整内容。"
        segs = build_segments(text, auto_pause=True)
        joined = "".join(s.text for s in segs if s.type == "speech")
        assert "第一段完整内容" in joined
        assert "第二段完整内容" in joined


# ---------------------------------------------------------------------------
# 统计
# ---------------------------------------------------------------------------
class TestStats:
    def test_char_count_excludes_whitespace_and_tokens(self):
        text = "你好世界[停顿 2秒]\n第二段"
        stats = text_stats(text)
        assert stats["char_count"] == len("你好世界第二段")

    def test_manual_pause_counted(self):
        stats = text_stats("A[停顿 1秒]B[停顿 2秒]C")
        assert stats["manual_pause_count"] == 2
        assert stats["manual_pause_ms"] == 3000

    def test_estimate_increases_with_pauses(self):
        base = text_stats("测试文本。" * 20, auto_pause=False)
        with_pause = text_stats("测试文本。[停顿 5秒]" + "测试文本。" * 20, auto_pause=False)
        assert with_pause["estimated_seconds"] > base["estimated_seconds"]

    def test_estimate_scales_inversely_with_rate(self):
        slow = text_stats("测试文本。" * 20, rate=0.75, auto_pause=False)
        fast = text_stats("测试文本。" * 20, rate=1.5, auto_pause=False)
        assert slow["estimated_seconds"] > fast["estimated_seconds"]

    def test_paragraph_count(self):
        stats = text_stats("第一段。\n第二段。\n第三段。")
        assert stats["paragraph_count"] == 3

# ---------------------------------------------------------------------------
# 多格式停顿标签（[pause] / [break] / SSML）
# ---------------------------------------------------------------------------
class TestPauseTagVariants:
    @pytest.mark.parametrize(
        "raw,expected_ms",
        [
            # 无参标签 → 语义默认时长
            ("[pause]", 800),
            ("[停顿]", 800),
            ("[break]", 1000),
            ("[silence]", 1000),
            ("[short pause]", 400),
            ("[short_pause]", 400),
            ("[短停顿]", 400),
            ("[long pause]", 1500),
            ("[long_pause]", 1500),
            ("[长停顿]", 1500),
            # 带参标签
            ("[pause 1.5s]", 1500),
            ("[pause: 2]", 2000),
            ("[pause=500ms]", 500),
            ("[pause 500]", 500),
            ("[pause 1.5]", 1500),
            ("[pause:500ms]", 500),
            ("[break 1s]", 1000),
            ("[break 2]", 2000),
            ('[break time="1.2s"]', 1200),
            ("[break=800ms]", 800),
            ("[silence 500ms]", 500),
            # 中文标签
            ("[停顿 1秒]", 1000),
            ("[停顿1.5秒]", 1500),
            ("【停顿：2s】", 2000),
            ("[停顿 500毫秒]", 500),
            ("[停顿 500ms]", 500),
            ("（停顿 0.5 秒）", 500),
            # SSML
            ('<break time="1s"/>', 1000),
            ('<break time="1.5s" />', 1500),
            ('<break time="500ms"/>', 500),
            ("<break/>", 1000),
            ("<break />", 1000),
            ('<pause time="2s"/>', 2000),
            # 大小写
            ("[PAUSE]", 800),
            ("[Short Pause]", 400),
            ("[BREAK=2S]", 2000),
        ],
    )
    def test_parse_variants(self, raw, expected_ms):
        match = MANUAL_PAUSE_RE.search(raw)
        assert match is not None, raw
        assert parse_pause_match_ms(match) == expected_ms

    @pytest.mark.parametrize(
        "raw",
        [
            "[pause]",
            "[break]",
            "[停顿]",
            "[short pause]",
            "[long pause]",
            "[silence]",
            "[pause 1.5s]",
            "[break 2s]",
            '<break time="800ms"/>',
            "<break/>",
            "[PAUSE]",
        ],
    )
    def test_token_recognized_exactly_once(self, raw):
        assert count_pause_tokens(raw) == 1

    @pytest.mark.parametrize(
        "raw",
        [
            "（暂停营业）",
            "[参考附件]",
            "（休息片刻）",
            "[第一章]",
            "[参考来源]",
            "（此处略去）",
            "[休息时间]",
            "通知：（暂停营业一天），请[参考附件]或（休息片刻）后再试。",
        ],
    )
    def test_no_false_positive(self, raw):
        assert count_pause_tokens(raw) == 0
        assert MANUAL_PAUSE_RE.search(raw) is None

    def test_bare_speech_keeps_content(self):
        text = "通知：（暂停营业一天），请[参考附件]或（休息片刻）后再试。"
        segs = build_segments(text, auto_pause=False)
        assert [s.type for s in segs] == ["speech"]
        assert segs[0].text == text

    def test_no_param_token_clamped(self):
        # 无参标签不会抛异常，且落在合法区间
        for token in ("[pause]", "[break]", "[short pause]", "[long pause]"):
            ms = split_by_manual_pause(f"A{token}B")[0][1]
            assert 100 <= ms <= 10000

    def test_normalize_pause_tokens(self):
        assert normalize_pause_tokens("第一段。[pause]") == "第一段。[停顿 0.8秒]"
        assert normalize_pause_tokens("第二段。[break 2s]") == "第二段。[停顿 2秒]"
        assert normalize_pause_tokens('<break time="500ms"/>') == "[停顿 0.5秒]"
        assert normalize_pause_tokens("[PAUSE]") == "[停顿 0.8秒]"

    def test_clean_text_normalizes_by_default(self):
        out = clean_text("第一段。[pause]\n第二段。[break 2s]")
        assert "[停顿 0.8秒]" in out
        assert "[停顿 2秒]" in out
        assert "pause" not in out.lower()
        assert "break" not in out.lower()

    def test_clean_text_can_skip_normalization(self):
        out = clean_text("[pause]", normalize_pauses=False)
        assert out == "[pause]"

    def test_unclean_text_still_synthesizes(self):
        # 不点清洗直接合成：标签也必须变成静音，绝不进入 speech
        segs = build_segments("欢迎各位莅临。[pause]下面开始介绍。[break]感谢大家。")
        kinds = [s.type for s in segs]
        assert kinds == ["speech", "pause", "speech", "pause", "speech"]
        speech_text = "".join(s.text for s in segs if s.type == "speech")
        assert "pause" not in speech_text.lower()
        assert "break" not in speech_text.lower()
        pauses = [s.duration_ms for s in segs if s.type == "pause"]
        assert pauses == [800, 1000]
        assert all(s.manual for s in segs if s.type == "pause")

    def test_ssml_inline_turns_into_pause(self):
        segs = build_segments('第一句。<break time="1.5s"/>第二句。')
        assert [s.type for s in segs] == ["speech", "pause", "speech"]
        assert segs[1].duration_ms == 1500
        assert segs[1].manual is True

    def test_consecutive_tags_merged(self):
        segs = merge_segments_for_synthesis(build_segments("甲。[pause][break]乙。"))
        pauses = [s for s in segs if s.type == "pause"]
        assert len(pauses) == 1
        assert pauses[0].duration_ms == 1800

    def test_consecutive_tags_capped(self):
        # 连续标签合并后受单次静音上限（10000ms）保护
        text = "甲。" + "[long pause]" * 12 + "乙。"
        segs = merge_segments_for_synthesis(build_segments(text))
        pauses = [s for s in segs if s.type == "pause"]
        assert pauses and pauses[0].duration_ms <= 10000

    def test_lone_tag_line_is_not_heading(self):
        assert detect_role("[pause]") == _ROLE_PARAGRAPH
        assert detect_role("[break]") == _ROLE_PARAGRAPH
        assert detect_role("<break/>") == _ROLE_PARAGRAPH

    def test_mark_pauses_does_not_duplicate(self):
        out = mark_pauses("第一段。[pause]\n第二段。", auto_pause=True)
        assert out.count("[停顿") == 2
        assert "pause" not in out.lower()

    def test_stats_excludes_tags(self):
        stats = text_stats("欢迎各位莅临。[pause]下面开始介绍。[break]感谢大家。")
        assert stats["char_count"] == len("欢迎各位莅临。下面开始介绍。感谢大家。")
        assert stats["manual_pause_count"] == 2
        assert stats["manual_pause_ms"] == 1800

    def test_stats_manual_ms_matches_parse(self):
        stats = text_stats("A[short pause]B[long pause]C")
        assert stats["manual_pause_ms"] == 1900
