"""「不停顿 / 连读（No-Pause / Flow）」功能单元测试。

覆盖设计文档 2026-12-16 的全部验收点：零秒语法、点状标签、跨行合并、
句中标点音字分离、包裹型连读与无闭合容错、跨角色 Tight Join 与字幕游标、
防误伤，以及 clean_text / mark_pauses / 统计联动。

约定：任何 ffmpeg 调用都必须经过 ``audio_merger.ensure_ffmpeg()``；本文件
绝不硬编码 ``config.BUNDLED_FFMPEG``，只使用该函数返回的可执行文件路径。
"""
from __future__ import annotations

import math
import struct
import sys
import wave
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import audio_merger as am  # noqa: E402
from backend import config  # noqa: E402
from backend.pronunciation import (  # noqa: E402
    PronunciationRule,
    apply_to_segments,
)
from backend.text_processor import (  # noqa: E402
    MANUAL_PAUSE_MIN_MS,
    MANUAL_PAUSE_RE,
    build_segments,
    clean_text,
    count_no_pause_tokens,
    count_pause_tokens,
    detect_role,
    mark_pauses,
    merge_segments_for_synthesis,
    parse_pause_match_ms,
    strip_control_tags,
    text_stats,
)


# ---------------------------------------------------------------------------
# 1. 零秒与点状语法
# ---------------------------------------------------------------------------
class TestNoPauseSyntax:
    @pytest.mark.parametrize(
        "token",
        [
            "[不停顿]",
            "[无缝]",
            "[不换气]",
            "【不停顿】",
            "（不停顿）",
            "[nopause]",
            "[no pause]",
            "[no_pause]",
            "[no-pause]",
            "[nobreak]",
            "[no break]",
            "[NO PAUSE]",
            "[停顿 0秒]",
            "[停顿0s]",
            "[pause 0]",
            "[pause 0s]",
            "[break 0]",
            '<break time="0s"/>',
            '<break time="0ms"/>',
        ],
    )
    def test_point_tokens_parse_as_zero_and_never_leak(self, token):
        match = MANUAL_PAUSE_RE.search(token)
        assert match is not None, token
        assert parse_pause_match_ms(match) == 0
        assert count_pause_tokens(token) == 0
        assert count_no_pause_tokens(token) >= 1

        segs = build_segments(f"甲{token}乙", auto_pause=False)
        speech = [s for s in segs if s.type == "speech"]
        assert not any(s.type == "pause" for s in segs)
        assert len(speech) == 1
        assert speech[0].text == "甲乙"
        assert token not in speech[0].text
        assert token not in (speech[0].tts_text or "")

    def test_zero_is_not_clamped_but_small_positive_still_is(self):
        assert parse_pause_match_ms(MANUAL_PAUSE_RE.search("[停顿 0秒]")) == 0
        assert parse_pause_match_ms(MANUAL_PAUSE_RE.search("[停顿 0.01秒]")) == MANUAL_PAUSE_MIN_MS
        assert parse_pause_match_ms(MANUAL_PAUSE_RE.search("[停顿 1秒]")) == 1000

    def test_no_pause_does_not_split_segment(self):
        segs = build_segments("第一段。[不停顿]第二段。", auto_pause=False)
        assert [s.type for s in segs] == ["speech"]
        assert segs[0].text == "第一段。第二段。"
        # 音字分离：字幕保留句号，发声文本去掉紧邻 [不停顿] 的句号避免 edge-tts 停顿 0.7s
        assert segs[0].tts_text == "第一段第二段。"


# ---------------------------------------------------------------------------
# 2. 跨行合并 / 跨角色紧接
# ---------------------------------------------------------------------------
class TestCrossLineAndVoiceSwitch:
    def test_cross_line_merge_single_speech_no_pause(self):
        raw = "欢迎莅临湖北研妆实业[不停顿]\n智能化生产车间。"
        segs = build_segments(raw, auto_pause=True)
        assert [s.type for s in segs] == ["speech"]
        assert segs[0].text == "欢迎莅临湖北研妆实业智能化生产车间。"
        assert "[不停顿]" not in segs[0].text

    def test_next_line_starting_tag_merges_and_kills_auto_pause(self):
        raw = "第一段内容。\n[不停顿]第二段内容。"
        segs = build_segments(raw, auto_pause=True)
        assert [s.type for s in segs] == ["speech"]
        assert segs[0].text == "第一段内容。第二段内容。"

    def test_voice_switch_suppresses_300ms_gap(self):
        raw = "[声音:云健]准备好了吗？[不停顿][声音:晓晓]准备好了！"
        segs = build_segments(raw, auto_pause=True)
        assert [s.type for s in segs] == ["speech", "speech"]
        assert not any(s.type == "pause" and s.duration_ms == config.VOICE_SWITCH_GAP_MS for s in segs)
        assert segs[0].voice_id == config.DEFAULT_MALE_VOICE_ID
        assert segs[1].voice_id == config.DEFAULT_FEMALE_VOICE_ID
        assert segs[0].tight_join is True
        assert segs[1].tight_join is False

    @pytest.mark.parametrize(
        "raw",
        [
            "第一章 绪论[不停顿]\n这是正文内容。",
            "1. 第一项[不停顿]\n第二项内容。",
        ],
    )
    def test_heading_and_list_cross_line_merge(self, raw):
        segs = build_segments(raw, auto_pause=True)
        assert [s.type for s in segs] == ["speech"]
        assert "[不停顿]" not in segs[0].text

    def test_long_chunk_suppresses_segment_join_gap(self):
        raw = "甲" * 600 + "[不停顿]\n" + "乙" * 10
        segs = build_segments(raw, auto_pause=True)
        assert not any(
            s.type == "pause" and s.duration_ms == config.SEGMENT_JOIN_GAP_MS
            for s in segs
        )
        speech = [s for s in segs if s.type == "speech"]
        assert len(speech) == 2
        # 前块标紧接，后块正常收尾；中间绝不插入 120ms 切块停顿
        assert speech[0].tight_join is True

    def test_manual_pause_still_wins_over_no_pause(self):
        segs = build_segments("甲[停顿 1秒]乙", auto_pause=False)
        assert [s.duration_ms for s in segs if s.type == "pause"] == [1000]


# ---------------------------------------------------------------------------
# 3. 句中标点消停：音字分离
# ---------------------------------------------------------------------------
class TestInlinePunctuationSeparation:
    def test_display_keeps_punctuation_tts_drops_weak_pause(self):
        raw = "我们专注于研发、[不停顿]生产、[不停顿]销售一体化。"
        segs = build_segments(raw, auto_pause=False)
        assert len(segs) == 1
        assert segs[0].text == "我们专注于研发、生产、销售一体化。"
        assert segs[0].tts_text == "我们专注于研发生产销售一体化。"
        assert "、" in segs[0].text
        assert "、" not in segs[0].tts_text

    def test_comma_and_space_are_removed_only_from_tts(self):
        segs = build_segments("今天， [不停顿]我们出发", auto_pause=False)
        assert len(segs) == 1
        assert segs[0].text == "今天，我们出发"
        assert segs[0].tts_text == "今天我们出发"

    def test_pronunciation_dict_layers_on_top_of_no_pause(self):
        raw = "[连读]研发、GMP、生产[/连读]"
        segs = build_segments(raw, auto_pause=False)
        assert len(segs) == 1
        assert segs[0].text == "研发、GMP、生产"
        assert segs[0].tts_text == "研发GMP生产"
        rules = [
            PronunciationRule(
                id="test_gmp", source="GMP", replacement="G M P", enabled=True
            )
        ]
        apply_to_segments(segs, rules)
        assert segs[0].text == "研发、GMP、生产"
        assert segs[0].tts_text == "研发G M P生产"


# ---------------------------------------------------------------------------
# 4. 包裹型连读
# ---------------------------------------------------------------------------
class TestFlowWrap:
    def test_wrap_across_lines_single_segment(self):
        raw = "[连读]一车间、二车间、\n三车间全部达标。[/连读]"
        segs = build_segments(raw, auto_pause=True)
        assert [s.type for s in segs] == ["speech"]
        assert segs[0].text == "一车间、二车间、三车间全部达标。"
        assert segs[0].tts_text == "一车间二车间三车间全部达标。"
        assert "连读" not in segs[0].text

    @pytest.mark.parametrize(
        "open_tag,close_tag",
        [
            ("[连读]", "[/连读]"),
            ("[不停顿]", "[/不停顿]"),
            ("[flow]", "[/flow]"),
            ("[nopause]", "[/nopause]"),
        ],
    )
    def test_wrap_aliases(self, open_tag, close_tag):
        raw = f"{open_tag}甲、乙，丙{close_tag}"
        segs = build_segments(raw, auto_pause=False)
        assert len(segs) == 1
        assert segs[0].text == "甲、乙，丙"
        assert segs[0].tts_text == "甲乙丙"

    def test_unclosed_wrap_falls_back_to_point_tag(self):
        raw = "[连读]一车间、二车间、\n三车间全部达标。"
        segs = build_segments(raw, auto_pause=True)
        joined = "".join(s.text for s in segs if s.type == "speech")
        assert "一车间、二车间、" in joined
        assert "三车间全部达标。" in joined
        assert "连读" not in joined
        assert all("连读" not in (s.tts_text or "") for s in segs if s.type == "speech")

    def test_strip_control_tags_removes_wrap_markers(self):
        assert strip_control_tags("[连读]甲、乙[/连读]") == "甲、乙"
        assert strip_control_tags("甲[不停顿]乙") == "甲乙"


# ---------------------------------------------------------------------------
# 5. 防误伤 / 清洗 / 标注 / 统计联动
# ---------------------------------------------------------------------------
class TestCompatibility:
    def test_plain_text_never_mistaken_for_tag(self):
        raw = "（不停顿地工作）和[连读规则]"
        assert MANUAL_PAUSE_RE.search(raw) is None
        segs = build_segments(raw, auto_pause=False)
        assert len(segs) == 1
        assert segs[0].text == raw
        assert segs[0].tts_text == ""

    def test_clean_text_keeps_user_tags(self):
        raw = "第一段。[不停顿]\n第二段。[连读]甲、乙[/连读]"
        out = clean_text(raw)
        assert "[不停顿]" in out
        assert "[连读]甲、乙[/连读]" in out

    def test_mark_pauses_does_not_append_after_no_pause(self):
        out = mark_pauses("第一段[不停顿]\n第二段。", auto_pause=True)
        first, second = [line for line in out.split("\n\n") if line.strip()]
        assert "[停顿" not in first
        assert "[停顿" in second

        # 跨行 [连读]...[/连读] 内部行尾绝不强插停顿，但 [/连读] 结束后的正常段落停顿保留
        multiline = mark_pauses("[连读]第一行\n第二行[/连读]\n第三段。", auto_pause=True)
        parts = [line for line in multiline.split("\n\n") if line.strip()]
        assert "[停顿" not in parts[0]
        assert "[停顿" in parts[1]

        # 下一行以 [停顿 0秒] 开头时，前一行尾不补默认停顿
        zero_next = mark_pauses("第一段。\n[停顿 0秒]第二段。", auto_pause=True)
        zparts = [line for line in zero_next.split("\n\n") if line.strip()]
        assert "[停顿" not in zparts[0]

    def test_flow_wrap_does_not_eat_surrounding_pauses_or_punct(self):
        # 成对 [连读]...[/连读] 只作用于区间内部，绝不吃掉前后段落停顿
        raw = "第一段。\n[连读]一车间、二车间[/连读]\n第三段。"
        segs = build_segments(raw, auto_pause=True)
        pauses = [s for s in segs if s.type == "pause"]
        speech = [s for s in segs if s.type == "speech"]
        assert len(speech) == 3
        assert len(pauses) == 2
        assert speech[1].text == "一车间、二车间"
        assert speech[1].tts_text == "一车间二车间"

        # 句中 [连读] 不吞前面不属于连读区间的逗号
        inline = build_segments("你好，[连读]一车间、二车间[/连读]", auto_pause=False)
        assert len(inline) == 1
        assert inline[0].text == "你好，一车间、二车间"
        assert inline[0].tts_text == "你好，一车间二车间"

    def test_next_line_zero_second_pause_and_multi_weak_puncts(self):
        segs = build_segments("第一段。\n[停顿 0秒]第二段。", auto_pause=True)
        assert [s.type for s in segs] == ["speech"]
        assert segs[0].text == "第一段。第二段。"

        segs2 = build_segments("今天[不停顿]，；我们出发", auto_pause=False)
        assert len(segs2) == 1
        assert segs2[0].text == "今天，；我们出发"
        assert segs2[0].tts_text == "今天我们出发"

    def test_stats_exclude_no_pause_from_positive_pauses(self):
        stats = text_stats("甲[不停顿]乙[停顿 2秒]丙[停顿 0秒]丁")
        assert stats["char_count"] == 4
        assert stats["manual_pause_count"] == 1
        assert stats["manual_pause_ms"] == 2000
        assert stats["no_pause_count"] == 2

    def test_detect_role_ignores_tags(self):
        assert detect_role("[不停顿]") == "paragraph"
        assert detect_role("[连读]短标题[/连读]", is_first_block=True) == "heading"


# ---------------------------------------------------------------------------
# 6. 音频 Tight Join 与字幕游标
# ---------------------------------------------------------------------------
class _FakeSource:
    """模拟 TTS 产物：真实音频路径 + 边界事件，不联网。"""

    def __init__(self, path: Path, events):
        self.path = str(path)
        self.events = events


def _write_wav_with_silence(path: Path, lead_ms=150, body_ms=800, tail_ms=150) -> Path:
    """生成 24kHz 单声道 WAV：静音 + 220Hz 正弦 + 静音。"""
    sample_rate = 24000
    lead = lead_ms * sample_rate // 1000
    body = body_ms * sample_rate // 1000
    tail = tail_ms * sample_rate // 1000
    frames = []
    for i in range(lead + body + tail):
        value = 0
        if lead <= i < lead + body:
            value = int(8000 * math.sin(2 * math.pi * 220 * (i - lead) / sample_rate))
        frames.append(struct.pack("<h", value))
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(b"".join(frames))
    return path


class TestTightJoinAudio:
    def test_tight_join_shortens_track_and_shifts_subtitle_cursor(self, tmp_path):
        # 先通过统一入口绑定 ffmpeg（绝不硬编码 BUNDLED_FFMPEG）
        assert Path(am.ensure_ffmpeg()).exists()
        left = _write_wav_with_silence(tmp_path / "left.wav")
        right = _write_wav_with_silence(tmp_path / "right.wav")
        sources = {
            0: _FakeSource(
                left, [{"offset_ms": 150, "duration_ms": 500, "text": "准备好了吗？"}]
            ),
            1: _FakeSource(
                right, [{"offset_ms": 150, "duration_ms": 500, "text": "准备好了！"}]
            ),
        }

        from backend.text_processor import Segment

        segments = [
            Segment(type="speech", text="准备好了吗？"),
            Segment(type="speech", text="准备好了！"),
        ]
        normal_audio, normal = am.build_track(segments, sources, collect_timing=True)
        segments[0].tight_join = True
        tight_audio, tight = am.build_track(segments, sources, collect_timing=True)

        assert normal["speech_count"] == 2
        assert tight["speech_count"] == 2
        expected_saving = (
            config.TRIM_KEEP_HEAD_MS
            - config.TIGHT_JOIN_KEEP_MS
            + config.TRIM_KEEP_TAIL_MS
            - config.TIGHT_JOIN_KEEP_MS
            + config.TIGHT_JOIN_CROSSFADE_MS
        )
        assert normal["total_ms"] - tight["total_ms"] == pytest.approx(
            expected_saving, abs=2
        )
        assert abs(len(tight_audio) - tight["total_ms"]) <= 2

        normal_events = [e for e in normal["events"] if e["text"] == "准备好了！"]
        tight_events = [e for e in tight["events"] if e["text"] == "准备好了！"]
        assert normal_events and tight_events
        shift = normal_events[0]["start_ms"] - tight_events[0]["start_ms"]
        assert shift == pytest.approx(expected_saving, abs=2)

    def test_chained_tight_join_keeps_cursor_alignment(self, tmp_path):
        assert Path(am.ensure_ffmpeg()).exists()
        paths = [
            _write_wav_with_silence(tmp_path / f"chain_{i}.wav")
            for i in range(3)
        ]
        sources = {
            i: _FakeSource(
                path, [{"offset_ms": 150, "duration_ms": 500, "text": f"第{i}句"}]
            )
            for i, path in enumerate(paths)
        }

        from backend.text_processor import Segment

        segments = [Segment(type="speech", text=f"第{i}句") for i in range(3)]
        _, normal = am.build_track(segments, sources, collect_timing=True)
        segments[0].tight_join = True
        segments[1].tight_join = True
        audio, tight = am.build_track(segments, sources, collect_timing=True)
        assert tight["speech_count"] == 3
        assert normal["total_ms"] - tight["total_ms"] == pytest.approx(154, abs=4)
        assert abs(len(audio) - tight["total_ms"]) <= 2
        assert [e["text"] for e in tight["events"]] == ["第0句", "第1句", "第2句"]

    def test_merged_segments_keep_tight_join_flag(self, tmp_path):
        raw = "[声音:云健]准备好了吗？[不停顿][声音:晓晓]准备好了！"
        segments = merge_segments_for_synthesis(build_segments(raw, auto_pause=True))
        assert len(segments) == 2
        assert segments[0].tight_join is True
