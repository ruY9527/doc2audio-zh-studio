"""V3.4.0 功能与回归测试：可视化波形峰值、播客发布套件、CLI/WatchFolder、双语精听与前端接线。"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import audio_merger, bilingual, cli, config, publisher, sfx, waveform_peaks
from backend.engines import is_valid_voice
from backend.main import app
from backend.watch_folder import WatchFolderService

ROOT = Path(__file__).resolve().parent.parent
client = TestClient(app)


class TestV34WaveformPeaksAndManifest:
    def test_extract_waveform_peaks_from_audio(self):
        wav = sfx.resolve_sfx_path("bell")
        assert wav is not None
        res = waveform_peaks.extract_waveform_peaks(wav, bars=64)
        assert res["bars"] == 64
        assert len(res["peaks"]) == 64
        assert res["duration_ms"] > 200
        assert max(res["peaks"]) > 0.5

    def test_manifest_save_and_load(self, tmp_path: Path, monkeypatch):
        monkeypatch.setattr(config, "DATA_DIR", tmp_path)
        waveform_peaks.save_manifest("t_demo", {"task_id": "t_demo", "text": "你好", "segments": []})
        loaded = waveform_peaks.load_manifest("t_demo")
        assert loaded is not None
        assert loaded["text"] == "你好"


class TestV34PublisherKit:
    def test_shownotes_and_rss_and_zip_package(self, tmp_path: Path):
        chime = sfx.resolve_sfx_path("chime")
        assert chime is not None
        mp3_path = tmp_path / "ep01.mp3"
        audio_merger.export_mp3(audio_merger.load_audio(chime), mp3_path)

        ok = publisher.inject_audio_metadata(
            mp3_path,
            {"title": "第一期", "artist": "测试主播", "album": "测试播客", "comment": "简介"},
        )
        assert ok is True
        assert mp3_path.stat().st_size > 500

        chapters = [
            {"chapter_index": 1, "title": "开场", "start_ms": 0},
            {"chapter_index": 2, "title": "核心复盘", "start_ms": 95000},
        ]
        md = publisher.generate_shownotes(title="第一期", chapters=chapters, artist="测试主播")
        assert "`00:00` 开场" in md
        assert "`01:35` 核心复盘" in md

        zip_path = tmp_path / "ep01_kit.zip"
        publisher.build_podcast_package(
            audio_path=mp3_path,
            dest_zip=zip_path,
            title="第一期",
            artist="测试主播",
            chapters=chapters,
            duration_ms=120000,
        )
        assert zip_path.exists()
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = set(zf.namelist())
            assert "ep01.mp3" in names
            assert "shownotes.md" in names
            assert "podcast_item.xml" in names

    def test_shownotes_api(self):
        r = client.post(
            "/api/publish/shownotes",
            json={
                "title": "季度复盘",
                "chapters": [{"title": "总结", "start_ms": 65000}],
                "style": "plain",
            },
        )
        assert r.status_code == 200
        assert "01:05 总结" in r.json()["shownotes"]


class TestV34CliAndWatchFolder:
    def test_cli_inspect_json(self, tmp_path: Path, capsys):
        draft = tmp_path / "draft.txt"
        draft.write_text("银行的 KPI 在 2026-12-26 公布。", encoding="utf-8")
        code = cli.run_cli(["inspect", str(draft), "--json"])
        assert code == 0
        out = json.loads(capsys.readouterr().out)
        assert out["total"] >= 3

    def test_watch_folder_rejects_same_in_out_dir(self, tmp_path: Path, monkeypatch):
        monkeypatch.setattr(config, "DATA_DIR", tmp_path)
        svc = WatchFolderService()
        same_dir = tmp_path / "inbox"
        same_dir.mkdir()
        with pytest.raises(ValueError, match="不能是同一个文件夹"):
            svc.save_config({"input_dir": str(same_dir), "output_dir": str(same_dir)})

    def test_watch_api_endpoints(self):
        r = client.get("/api/watch/config")
        assert r.status_code == 200
        assert "running" in r.json()
        r2 = client.get("/api/watch/logs")
        assert r2.status_code == 200
        assert "logs" in r2.json()


class TestV34BilingualAndExtraVoices:
    def test_extra_voices_valid_and_resolvable(self):
        assert len(config.EXTRA_VOICES) >= 10
        assert is_valid_voice("zh-HK-HiuGaaiNeural")
        assert is_valid_voice("en-US-JennyNeural")
        assert is_valid_voice("ja-JP-NanamiNeural")
        assert config.resolve_voice_token("粤语女声") == "zh-HK-HiuGaaiNeural"
        assert config.resolve_voice_token("Jenny") == "en-US-JennyNeural"

        r = client.get("/api/voices")
        assert r.status_code == 200
        body = r.json()
        assert len(body["voices"]) == 8
        assert len(body["extra_voices"]) >= 10

    def test_bilingual_auto_switch_and_study_mode(self):
        src = "今天学习一句英语：\nPractice makes perfect.\nおはようございます。"
        out = bilingual.apply_bilingual_and_study_mode(
            src,
            auto_bilingual=True,
            study_repeat=2,
            study_pause_sec=2.0,
        )
        assert "[voice:en-US-JennyNeural]" in out
        assert "[voice:ja-JP-NanamiNeural]" in out
        assert out.count("Practice makes perfect.") == 2
        assert "[停顿 2秒]" in out
        assert "[默认声音]" in out


class TestV34FrontendAndVersionSync:
    def test_v34_frontend_hooks_and_version_sync(self):
        html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
        for hook in (
            'href="/styles.css?v=3.5.0"',
            'src="/app.js?v=3.5.0"',
            'id="outlineToggleBtn"',
            'id="outlineSidebar"',
            'id="waveformCanvas"',
            'id="openPublishKitBtn"',
            'id="publishKitModal"',
            'id="watchFolderBtn"',
            'id="watchFolderModal"',
            'id="abCompareModal"',
            'id="autoBilingualToggle"',
            'id="studyRepeatSelect"',
            'id="metaArtistInput"',
            'data-gender="dialect"',
            'data-gender="foreign"',
        ):
            assert hook in html, f"frontend/index.html 缺少 v3.4.0 钩子 {hook}"
        assert "function initV34(" in js
        assert config.VERSION == "3.5.0"
        assert app.version == "3.5.0"
