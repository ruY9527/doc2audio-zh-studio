"""V3.5.0 功能与回归测试：AI 导演、ASR 抽音与口癖清洗、一键流水线、连载项目与整季 RSS、音频质检与修复。"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from fastapi.testclient import TestClient

from backend import ai_rewriter, asr_engine, audio_merger, audio_qc, config, projects, sfx, workflows
from backend.main import app

ROOT = Path(__file__).resolve().parent.parent
client = TestClient(app)


class TestV35AiDirectorAndAsr:
    def test_audio_drama_mode_builds_prompt(self):
        assert "audio_drama" in config.AI_REWRITE_MODES
        msgs = ai_rewriter.build_messages("两位同事讨论新版本发布。", "audio_drama")
        assert len(msgs) == 2
        assert "广播剧" in msgs[0]["content"]
        assert "[音效:" in msgs[0]["content"]

    def test_asr_extract_wav_and_clean_fillers(self, tmp_path: Path):
        chime = sfx.resolve_sfx_path("chime")
        assert chime is not None
        out_wav = tmp_path / "out_16k.wav"
        asr_engine.extract_16k_mono_wav(chime, out_wav)
        assert out_wav.exists() and out_wav.stat().st_size > 1000

        cleaned = asr_engine.clean_transcript("嗯，大家好，那个今天我们来聊聊，呃，播客制作。", remove_fillers=True)
        assert "大家好" in cleaned
        assert "嗯" not in cleaned
        assert "那个" not in cleaned

    def test_asr_config_api(self, tmp_path: Path, monkeypatch):
        monkeypatch.setattr(config, "DATA_DIR", tmp_path)
        r = client.post("/api/asr/config", json={"model": "whisper-1", "api_key": "sk-1234567890abcd"})
        assert r.status_code == 200
        body = r.json()
        assert body["model"] == "whisper-1"
        assert body["has_api_key"] is True
        assert "****" in body["api_key"]


class TestV35WorkflowsAndProjects:
    def test_workflows_builtin_and_crud(self, tmp_path: Path, monkeypatch):
        monkeypatch.setattr(config, "DATA_DIR", tmp_path)
        items = workflows.list_workflows()
        assert len(items) >= 4
        created = workflows.create_workflow("我的测试流", "测试说明", {"rate": 1.1})
        assert workflows.get_workflow(created["id"]) is not None
        assert workflows.delete_workflow(created["id"]) is True
        assert workflows.delete_workflow("wf_daily_podcast") is False

        r = client.get("/api/workflows")
        assert r.status_code == 200
        assert len(r.json()["items"]) >= 4

    def test_projects_crud_and_rss_xml(self, tmp_path: Path, monkeypatch):
        monkeypatch.setattr(config, "DATA_DIR", tmp_path)
        proj = projects.create_project(name="AI 科普第一季", author="测试主理人", base_url="https://demo.site/pod/")
        attached = projects.attach_episode(proj["id"], "rec_001")
        assert attached is not None and "rec_001" in attached["episode_ids"]

        rss_xml = projects.build_project_rss_feed(
            attached,
            [{"id": "rec_001", "title": "第 1 集：开篇", "audio_filename": "ep1.mp3", "duration_ms": 62000}],
        )
        root = ET.fromstring(rss_xml)
        assert root.tag == "rss"
        assert "AI 科普第一季" in rss_xml
        assert "第 1 集：开篇" in rss_xml

        r = client.get(f"/api/projects/{proj['id']}/rss")
        assert r.status_code == 200
        assert "application/rss+xml" in r.headers["content-type"]
        assert projects.delete_project(proj["id"]) is True


class TestV35AudioQc:
    def test_analyze_and_fix_audio_qc(self, tmp_path: Path):
        bell = sfx.resolve_sfx_path("bell")
        assert bell is not None
        # 构造一段带 3 秒静音的音频验证静音检出 + LUFS 测量 + 一键修复
        tone = audio_merger.load_audio(bell)
        padded = tone + audio_merger.make_silence(3200) + tone
        mp3_path = tmp_path / "qc_sample.mp3"
        audio_merger.export_mp3(padded, mp3_path)

        report = audio_qc.analyze_audio_qc(mp3_path, long_silence_sec=2.5)
        assert report["integrated_lufs"] is not None
        assert report["true_peak_db"] is not None
        assert len(report["long_silences"]) >= 1

        fixed_report = audio_qc.fix_audio_loudness(mp3_path, target_lufs=-16.0)
        assert fixed_report["integrated_lufs"] is not None
        assert mp3_path.exists() and mp3_path.stat().st_size > 1000


class TestV35FrontendAndVersionSync:
    def test_v35_frontend_hooks_and_version_sync(self):
        html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
        for hook in (
            'href="/styles.css?v=3.5.0"',
            'src="/app.js?v=3.5.0"',
            'id="editorViewSwitch"',
            'id="scriptStudioView"',
            'data-ai-mode="audio_drama"',
            'id="asrImportBtn"',
            'id="asrModal"',
            'id="workflowsBtn"',
            'id="workflowsModal"',
            'id="projectsBtn"',
            'id="projectsModal"',
            'id="openAudioQcBtn"',
            'id="audioQcModal"',
        ):
            assert hook in html, f"frontend/index.html 缺少 v3.5.0 钩子 {hook}"
        assert "function initV35(" in js
        assert config.VERSION == "3.5.0"
        assert app.version == "3.5.0"
