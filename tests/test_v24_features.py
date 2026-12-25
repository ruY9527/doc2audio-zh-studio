"""V2.4.0 功能测试：可视化标签高亮、字幕在线微调与三格式同步、历史记录筛选、码率联动。"""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend import config, subtitle_generator
from backend.main import app

ROOT = Path(__file__).resolve().parent.parent
client = TestClient(app)


class TestSubtitleEditorBackend:
    def test_parse_subtitle_text_srt_and_vtt(self):
        srt = (
            "\ufeff1\r\n"
            "00:00:00,500 --> 00:00:02,000\r\n"
            "第一句字幕\r\n\r\n"
            "2\r\n"
            "00:00:02,100 --> 00:00:04,500\r\n"
            "第二句字幕\r\n"
        )
        lines = subtitle_generator.parse_subtitle_text(srt)
        assert len(lines) == 2
        assert lines[0].start_ms == 500
        assert lines[0].end_ms == 2000
        assert lines[0].text == "第一句字幕"
        assert lines[1].start_ms == 2100

        vtt = (
            "WEBVTT\n\n"
            "00:01.200 --> 00:03.400 align:start\n"
            "VTT 测试行\n"
        )
        vtt_lines = subtitle_generator.parse_subtitle_text(vtt)
        assert len(vtt_lines) == 1
        assert vtt_lines[0].start_ms == 1200
        assert vtt_lines[0].end_ms == 3400
        assert vtt_lines[0].text == "VTT 测试行"

    def test_subtitle_lines_get_and_put_sync_all_formats(self, tmp_path, monkeypatch):
        sub_dir = tmp_path / "subtitles"
        sub_dir.mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(config, "SUBTITLE_DIR", sub_dir)

        initial = [
            subtitle_generator.SubtitleLine(0, 1500, "你好世界"),
            subtitle_generator.SubtitleLine(1600, 3200, "欢迎使用中文语音工坊"),
        ]
        subtitle_generator.write_subtitles(initial, stem="demo_v24", out_dir=sub_dir, title="demo_v24")

        resp = client.get("/api/subtitles/demo_v24.srt/lines")
        assert resp.status_code == 200
        body = resp.json()
        assert body["count"] == 2
        assert body["lines"][0]["text"] == "你好世界"

        # 保存带重叠时间戳的编辑结果，应自动归一化并重写 srt / lrc / vtt
        save_resp = client.put(
            "/api/subtitles/demo_v24.srt",
            json={
                "lines": [
                    {"start_ms": 0, "end_ms": 2000, "text": "你好，世界！"},
                    {"start_ms": 1800, "end_ms": 3600, "text": "编辑后的第二行"},
                ]
            },
        )
        assert save_resp.status_code == 200
        saved = save_resp.json()
        assert saved["saved"] is True
        assert set(saved["updated_files"].keys()) == {"srt", "lrc", "vtt"}
        assert saved["lines"][1]["start_ms"] >= saved["lines"][0]["end_ms"]

        assert "你好，世界！" in (sub_dir / "demo_v24.srt").read_text(encoding="utf-8")
        assert "编辑后的第二行" in (sub_dir / "demo_v24.vtt").read_text(encoding="utf-8")
        assert "你好，世界！" in (sub_dir / "demo_v24.lrc").read_text(encoding="utf-8")

    def test_subtitle_editor_rejects_traversal_and_empty(self, tmp_path, monkeypatch):
        sub_dir = tmp_path / "subtitles"
        sub_dir.mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(config, "SUBTITLE_DIR", sub_dir)
        (sub_dir / "ok.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")

        assert client.get("/api/subtitles/..%2Fsecret.srt/lines").status_code in (400, 404)
        assert client.put("/api/subtitles/ok.srt", json={"lines": []}).status_code == 400
        assert client.get("/api/subtitles/ok.lrc/lines").status_code == 400


class TestHistorySearchAndFilter:
    def test_history_q_and_media_type(self, monkeypatch):
        sample = [
            {
                "id": "1",
                "title": "年度汇报",
                "filename": "report.mp3",
                "audio_filename": "report.mp3",
                "export_format": "mp3_192",
                "voice_name": "晓晓",
                "media_type": "audio",
            },
            {
                "id": "2",
                "title": "产品介绍PPT",
                "filename": "product.mp4",
                "video_filename": "product.mp4",
                "voice_name": "云希",
                "media_type": "video",
            },
            {
                "id": "3",
                "title": "三体有声书",
                "filename": "book.m4b",
                "audio_filename": "book.m4b",
                "export_format": "m4b",
                "voice_name": "云健",
                "media_type": "audio",
            },
        ]
        import backend.main as main_mod

        monkeypatch.setattr(main_mod, "load_history", lambda: sample)

        all_res = client.get("/api/history").json()
        assert all_res["total"] == 3
        assert all_res["all_total"] == 3

        vid_res = client.get("/api/history?media_type=video").json()
        assert [r["id"] for r in vid_res["records"]] == ["2"]
        assert vid_res["all_total"] == 3

        m4b_res = client.get("/api/history?media_type=m4b").json()
        assert [r["id"] for r in m4b_res["records"]] == ["3"]

        aud_res = client.get("/api/history?media_type=audio").json()
        assert [r["id"] for r in aud_res["records"]] == ["1"]

        q_res = client.get("/api/history?q=云希").json()
        assert [r["id"] for r in q_res["records"]] == ["2"]


class TestV24FrontendAndReleaseWiring:
    def test_frontend_bitrate_and_hooks(self):
        html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
        css = (ROOT / "frontend" / "styles.css").read_text(encoding="utf-8")

        for hook in (
            'id="editorBackdrop"',
            'id="highlightToggle"',
            'id="subtitleEditToggle"',
            'id="subtitleEditor"',
            'id="historySearch"',
            'id="historyFilters"',
            "?v=2.4.0",
        ):
            assert hook in html, f"frontend/index.html 缺少 {hook}"

        assert "function resolveMp3Bitrate(" in js
        assert "mp3_bitrate: '128k'" not in js
        assert ".editor-backdrop" in css
        assert ".sub-row.active" in css
        assert ".format-badge" in css

    def test_version_and_docs_synced_240(self):
        assert config.VERSION == "2.4.0"
        assert config.APP_VERSION == "2.4.0"
        assert app.version == "2.4.0"
        releases = (ROOT / "docs" / "data" / "releases.js").read_text(encoding="utf-8")
        assert releases.index('version: "2.4.0"') < releases.index('version: "2.3.0"')
        first_block = releases.split('version: "2.4.0"', 1)[1].split('version: "2.3.0"', 1)[0]
        assert 'tag: "Latest"' in first_block
        roadmap = (ROOT / "docs" / "data" / "roadmap.js").read_text(encoding="utf-8")
        done = roadmap.split('id: "doing"')[0]
        for token in ("可视化指令高亮编辑器", "字幕在线微调与点击跳转试听", "历史记录搜索与类型筛选"):
            assert token in done


class TestBugfixRegressions:
    def test_verify_build_and_frontend_version_240(self):
        verify = (ROOT / "scripts" / "verify_build.py").read_text(encoding="utf-8")
        js = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
        assert '"2.4.0"' in verify
        assert '"2.3.0"' not in verify
        assert "app_version: '2.4.0'" in js
        assert "app_version: '2.3.0'" not in js

    def test_frontend_highlight_zero_pause_and_player_cleanup(self):
        js = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
        assert "function isZeroPauseToken(" in js
        assert "function syncBackdropGeometry(" in js
        assert "setupChapters({ chapters: [] });" in js
        assert "editToggle.textContent = '✎ 编辑字幕';" in js
        assert "rec.type === 'video'" in js

    def test_flow_spans_does_not_pair_point_no_pause_with_flow_close(self):
        from backend import text_processor

        src = "[不停顿]甲。[连读]乙，丙[/连读]"
        spans = text_processor._flow_spans(src)
        assert len(spans) == 1
        assert src[spans[0][0] : spans[0][1]] == "[连读]乙，丙[/连读]"

    def test_update_checker_dict_type_hint_resolvable(self):
        import typing

        from backend import update_checker

        hints = typing.get_type_hints(update_checker.fetch_latest_release)
        assert hints["return"] is not None

    def test_batch_to_dict_hides_cover_path_and_video_request_has_dict_flag(self):
        from pathlib import Path

        from backend.main import VideoSynthesizeRequest
        from backend.task_manager import BatchTask

        batch = BatchTask(batch_id="b1", params={"voice_id": "v1", "cover_path": Path("/tmp/x.png")})
        assert "cover_path" not in batch.to_dict()["params"]
        req = VideoSynthesizeRequest()
        assert req.use_pronunciation_dict is True

    def test_video_synthesize_rejects_invalid_voice(self, monkeypatch):
        from backend import video_exporter

        monkeypatch.setattr(video_exporter, "get_session", lambda sid: {"session_id": sid, "filename": "a.pptx"})
        resp = client.post(
            "/api/video/synthesize-pptx",
            json={"pptx_session_id": "sess_ok", "voice_id": "not-a-real-voice"},
        )
        assert resp.status_code == 400

