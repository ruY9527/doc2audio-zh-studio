"""V2.5.0 功能与回归测试：音字分离细粒度对齐、视频字幕样式/短页转场、单页讲稿覆盖、字幕精校 v2 与快捷诊断。"""
from __future__ import annotations

from pathlib import Path

from backend import audio_merger, config, video_exporter
from backend.main import VideoSynthesizeRequest, app

ROOT = Path(__file__).resolve().parent.parent


class TestAudioSubtitleRemap:
    def test_remap_segment_events_preserves_multiple_clauses(self):
        events = [
            {"start_ms": 0, "end_ms": 1200, "text": "第一句 G M P 标准。"},
            {"start_ms": 1200, "end_ms": 2600, "text": "第二句虫塑流程。"},
        ]
        remapped = audio_merger._remap_segment_events(
            "第一句 GMP 标准。第二句重塑流程。",
            events,
        )
        assert len(remapped) == 2
        assert remapped[0]["text"] == "第一句 GMP 标准。"
        assert remapped[0]["start_ms"] == 0
        assert remapped[0]["end_ms"] == 1200
        assert remapped[1]["text"] == "第二句重塑流程。"
        assert remapped[1]["start_ms"] == 1200
        assert remapped[1]["end_ms"] == 2600

    def test_remap_segment_events_proportional_when_counts_differ(self):
        events = [
            {"start_ms": 100, "end_ms": 1000, "text": "前半"},
            {"start_ms": 1000, "end_ms": 2000, "text": "中段"},
            {"start_ms": 2000, "end_ms": 3100, "text": "后半"},
        ]
        remapped = audio_merger._remap_segment_events(
            "第一句很长的内容。第二句内容。",
            events,
        )
        assert len(remapped) == 2
        assert remapped[0]["start_ms"] == 100
        assert remapped[-1]["end_ms"] == 3100
        assert remapped[0]["end_ms"] == remapped[1]["start_ms"]


class TestVideoV25Features:
    def test_video_subtitle_style_presets(self):
        assert {"classic", "box", "compact"}.issubset(config.VIDEO_SUBTITLE_STYLES.keys())
        opts_ok = video_exporter.normalize_video_options({"subtitle_style": "box"})
        assert opts_ok["subtitle_style"] == "box"
        opts_fallback = video_exporter.normalize_video_options({"subtitle_style": "unknown"})
        assert opts_fallback["subtitle_style"] == config.VIDEO_DEFAULT_SUBTITLE_STYLE

    def test_video_request_supports_slide_overrides(self):
        req = VideoSynthesizeRequest(
            pptx_session_id="sess1",
            slide_overrides={"1": "自定义第1页讲稿", "2": "自定义第2页讲稿"},
        )
        assert req.slide_overrides["1"] == "自定义第1页讲稿"
        assert req.slide_overrides["2"] == "自定义第2页讲稿"


class TestV25FrontendAndReleaseWiring:
    def test_frontend_v25_hooks(self):
        html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
        css = (ROOT / "frontend" / "styles.css").read_text(encoding="utf-8")

        for hook in (
            'id="tagQuickbar"',
            'id="diagBadge"',
            'id="videoSubtitleStyle"',
            'id="slideScriptsPanel"',
            'id="subtitleUndoBtn"',
            'id="subtitleRedoBtn"',
            'id="subShiftInput"',
            'id="subFindInput"',
            'id="subReplaceInput"',
            "?v=3.3.0",
        ):
            assert hook in html, f"frontend/index.html 缺少 {hook}"

        for fn in (
            "function diagnoseControlTags(",
            "function initTagQuickbar(",
            "function initSubtitleToolsV25(",
            "function renderSlideScripts(",
            "function reuseHistoryParams(",
        ):
            assert fn in js, f"frontend/app.js 缺少 {fn}"

        assert ".tag-quickbar" in css
        assert ".diag-badge" in css
        assert ".subtitle-editor-tools" in css
        assert ".slide-scripts-panel" in css

    def test_version_and_docs_synced_250(self):
        assert config.VERSION == "3.3.0"
        assert app.version == "3.3.0"
        plan = ROOT / "plan" / "2026-12-25_v2.5.0_workflow-subtitle-video-polish-plan.md"
        assert plan.exists()
        releases = (ROOT / "docs" / "data" / "releases.js").read_text(encoding="utf-8")
        assert releases.index('version: "3.3.0"') < releases.index('version: "3.2.0"')
        first_block = releases.split('version: "3.3.0"', 1)[1].split('version: "3.2.0"', 1)[0]
        assert 'tag: "Latest"' in first_block
