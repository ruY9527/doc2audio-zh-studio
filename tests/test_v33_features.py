"""V3.3.0 功能与回归测试：增量分段缓存、读音体检、母带与音效、声波图文视频、网页直采与前端接线。"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import audio_merger, config, sfx, text_processor, waveform_video, web_clipper
from backend.main import app
from backend.pronunciation_inspector import inspect_pronunciation
from backend.segment_cache import SegmentCache, compute_segment_key

ROOT = Path(__file__).resolve().parent.parent
client = TestClient(app)


class TestV33SegmentCache:
    def test_compute_key_and_roundtrip(self, tmp_path: Path):
        cache = SegmentCache(cache_dir=tmp_path / "cache", max_mb=20)
        k1 = compute_segment_key(
            engine_id="edge",
            voice_id="zh-CN-XiaoxiaoNeural",
            rate=1.0,
            volume="+0%",
            pitch="+0Hz",
            text="你好世界",
        )
        k2 = compute_segment_key(
            engine_id="edge",
            voice_id="zh-CN-XiaoxiaoNeural",
            rate=1.0,
            volume="+0%",
            pitch="+0Hz",
            text="你好世界",
        )
        k3 = compute_segment_key(
            engine_id="edge",
            voice_id="zh-CN-XiaoxiaoNeural",
            rate=1.2,
            volume="+0%",
            pitch="+0Hz",
            text="你好世界",
        )
        assert k1 == k2
        assert k1 != k3

        src = tmp_path / "src.mp3"
        src.write_bytes(b"ID3" + b"\x00" * 1200)
        events = [{"offset_ms": 0, "duration_ms": 500, "text": "你好世界"}]
        assert cache.put(k1, src, events, 500, text="你好世界") is True

        dest = tmp_path / "hit.mp3"
        meta = cache.get(k1, dest)
        assert meta is not None
        assert dest.exists()
        assert meta["raw_duration_ms"] == 500
        assert len(meta["events"]) == 1

        st = cache.stats()
        assert st["count"] == 1
        assert st["size_bytes"] > 1000

        cleared = cache.clear()
        assert cleared["removed_files"] >= 2
        assert cache.stats()["count"] == 0

    def test_cache_api_endpoints(self):
        r = client.get("/api/cache/stats")
        assert r.status_code == 200
        body = r.json()
        assert "count" in body and "max_mb" in body


class TestV33PronunciationInspector:
    def test_inspect_polyphone_acronym_and_symbols(self):
        sample = (
            "[声音:晓晓] 2026-12-26 银行会计完成校对，KPI 与 SaaS 转化率达 10%~20%，"
            "机房面积 100㎡，版本 v3.3.0。[停顿 1秒]"
        )
        res = inspect_pronunciation(sample, use_pronunciation_dict=False)
        terms = {it["term"] for it in res["items"]}
        assert "银行" in terms
        assert "会计" in terms
        assert "校对" in terms
        assert "KPI" in terms
        assert "SaaS" in terms
        assert "2026-12-26" in terms
        assert "10%~20%" in terms
        assert "100㎡" in terms
        assert "v3.3.0" in terms
        # 指令标签里的英文或关键词绝不能误报
        assert "声音" not in terms

    def test_inspect_api(self):
        r = client.post(
            "/api/pronunciation/inspect",
            json={"text": "银行的 KPI 指标在 2026-12-26 公布。", "use_pronunciation_dict": False},
        )
        assert r.status_code == 200
        data = r.json()
        assert data["total"] >= 3


class TestV33MasteringSfxAndJingles:
    def test_sfx_tag_parsed_and_stripped_from_subtitles(self):
        text = "第一段开始。[音效:叮咚]第二段继续。"
        assert text_processor.strip_control_tags(text) == "第一段开始。第二段继续。"
        segs = text_processor.build_segments(text, auto_pause=False)
        kinds = [s.type for s in segs]
        assert "sfx" in kinds
        sfx_seg = [s for s in segs if s.type == "sfx"][0]
        assert sfx_seg.text == "叮咚"

    def test_builtin_sfx_and_mastering_and_jingles(self):
        items = sfx.list_sfx()
        assert len(items) >= 8
        chime_path = sfx.resolve_sfx_path("叮咚")
        assert chime_path is not None and chime_path.exists()

        # 加载内置音效，测试母带 EQ 与片头/片尾拼接
        base_audio = audio_merger.load_audio(chime_path)
        warm = audio_merger.apply_voice_mastering(base_audio, "podcast_warm")
        assert len(warm) > 0

        merged, intro_offset = audio_merger.concat_intro_outro(
            base_audio,
            intro_path=chime_path,
            outro_path=chime_path,
            crossfade_ms=100,
        )
        assert len(merged) > len(base_audio)
        assert intro_offset > 0

    def test_sfx_and_mastering_apis(self):
        r1 = client.get("/api/sfx")
        assert r1.status_code == 200
        assert len(r1.json()["items"]) >= 8

        r2 = client.get("/api/sfx/chime/preview")
        assert r2.status_code == 200
        assert len(r2.content) > 500

        r3 = client.get("/api/mastering-presets")
        assert r3.status_code == 200
        ids = {p["id"] for p in r3.json()["presets"]}
        assert {"raw", "podcast_warm", "course_clear", "radio_vintage"}.issubset(ids)

        r4 = client.get("/api/jingles")
        assert r4.status_code == 200


class TestV33WaveformVideo:
    def test_export_waveform_video_end_to_end(self, tmp_path: Path):
        chime = sfx.resolve_sfx_path("bell")
        assert chime is not None
        out_mp4 = tmp_path / "wave_test.mp4"
        result = waveform_video.export_waveform_video(
            chime,
            out_mp4,
            title="声波视频测试",
            subtitle_line="Doc2Audio v3.3.0",
            aspect="16:9",
            theme="tech_blue",
            wave_style="cline",
            burn_subtitles=False,
        )
        assert result.exists()
        assert result.stat().st_size > 4096


class TestV33WebClipperAndFrontend:
    @pytest.mark.parametrize(
        "bad_url",
        [
            "http://127.0.0.1:8000/api/health",
            "http://localhost/admin",
            "http://192.168.1.1/",
            "http://10.0.0.1/",
            "file:///etc/passwd",
            "ftp://example.com/a.txt",
        ],
    )
    def test_ssrf_blocked(self, bad_url: str):
        with pytest.raises(web_clipper.WebClipperError):
            web_clipper.validate_public_url(bad_url)

    def test_extract_article_from_html(self):
        html = (
            "<html><head><title>测试文章标题</title><style>body{color:red}</style></head>"
            "<body><nav>首页 关于我们</nav><article><h1>第一章</h1>"
            "<p>这是第一段非常清晰的中文正文内容，用来验证提取效果。</p>"
            "<p>这是第二段正文内容，不包含广告脚本。</p></article>"
            "<script>alert(1)</script><footer>版权所有</footer></body></html>"
        )
        res = web_clipper.extract_article_from_html(html)
        assert res["title"] == "测试文章标题"
        assert "非常清晰的中文正文内容" in res["text"]
        assert "alert(1)" not in res["text"]
        assert "版权所有" not in res["text"]

    def test_clip_url_api_rejects_local(self):
        r = client.post("/api/clip-url", json={"url": "http://127.0.0.1:8000/"})
        assert r.status_code == 400

    def test_v33_frontend_hooks_and_version_sync(self):
        html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
        for hook in (
            'href="/styles.css?v=3.3.0"',
            'src="/app.js?v=3.3.0"',
            'id="clipUrlBtn"',
            'id="pronInspectBtn"',
            'id="pronInspectModal"',
            'id="masteringPresetSelect"',
            'id="introJingleSelect"',
            'id="outroJingleSelect"',
            'id="openWaveVideoBtn"',
            'id="waveVideoModal"',
            'id="openSegmentStudioBtn"',
            'id="segmentStudioModal"',
            'id="castBoardBtn"',
            'id="castBoardModal"',
            'id="clearCacheBtn"',
            'id="sfxQuickRow"',
        ):
            assert hook in html, f"frontend/index.html 缺少 v3.3.0 钩子 {hook}"
        assert "function initV33(" in js
        assert config.VERSION == "3.3.0"
        assert app.version == "3.3.0"
