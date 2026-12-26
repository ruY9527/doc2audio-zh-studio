"""V3.2.0 回归与布局验收测试：全量 UI 布局重构、双主题、三页签、吸底 Dock、悬浮气泡条与宽屏工作台。"""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend import config
from backend.main import app

ROOT = Path(__file__).resolve().parent.parent
client = TestClient(app)


class TestV32UiLayoutRedesign:
    def test_v32_html_hooks_present(self):
        html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        for hook in (
            'href="/styles.css?v=3.5.0"',
            'src="/app.js?v=3.5.0"',
            'src="/engines.js?v=3.5.0"',
            'id="themeToggleBtn"',
            'id="topMoreBtn"',
            'id="topMoreMenu"',
            'id="globalDropOverlay"',
            'id="sampleTemplatesBar"',
            'id="selectionPopover"',
            'id="focusModeBtn"',
            'id="rightTabs"',
            'id="tabDotAudio"',
            'id="tabDotExport"',
            'id="actionDock"',
            'id="configSummaryStrip"',
            'id="rateQuickPills"',
            'id="subtitleStudioModal"',
            'id="chapterStudioModal"',
            'id="slideStudioModal"',
            'id="videoStudioModal"',
            'id="shortcutsModal"',
            'id="batchFilterBar"',
            'id="batchRetryFailedBtn"',
        ):
            assert hook in html, f"frontend/index.html 缺少 v3.2.0 钩子 {hook}"

    def test_v32_css_design_system_and_dark_theme(self):
        css = (ROOT / "frontend" / "styles.css").read_text(encoding="utf-8")
        for selector in (
            'html[data-theme="dark"]',
            ".engine-status-cluster",
            ".global-drop-overlay",
            ".selection-popover",
            ".right-console",
            ".right-tabs",
            ".action-dock",
            ".config-summary",
            ".result-dock",
            "body.focus-mode",
        ):
            assert selector in css, f"frontend/styles.css 缺少 {selector}"

    def test_v32_js_functions_and_interactions(self):
        js = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
        for fn in (
            "function applyThemeV32(",
            "function switchRightTab(",
            "function updateConfigSummaryV32(",
            "function updateSampleBarVisibility(",
            "function updateSelectionPopover(",
            "function initV32(",
        ):
            assert fn in js, f"frontend/app.js 缺少 {fn}"

    def test_v32_version_and_static_serving(self):
        assert config.VERSION == "3.5.0"
        assert app.version == "3.5.0"
        res_html = client.get("/")
        assert res_html.status_code == 200
        assert 'v=3.5.0' in res_html.text
        assert client.get("/styles.css").status_code == 200
        assert client.get("/app.js").status_code == 200
