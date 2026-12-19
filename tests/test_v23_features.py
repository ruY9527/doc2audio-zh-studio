"""V2.3 离线测试：AI 改写 / PPTX 讲解视频 / M4B 章节有声书。

全程不联网、不请求真实 TTS、不触碰真实用户数据；ffmpeg 一律通过
``audio_merger.ensure_ffmpeg()`` 获取，绝不硬编码 ``BUNDLED_FFMPEG``。
"""
from __future__ import annotations

import asyncio
import math
import os
import re
import struct
import subprocess
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pptx import Presentation

import sys  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import ai_rewriter, audio_merger, config, video_exporter  # noqa: E402
from backend.doc_parser import parse_pptx_slides  # noqa: E402
from backend.main import app  # noqa: E402
from backend import task_manager  # noqa: E402
from backend.task_manager import TaskState  # noqa: E402
from backend.text_processor import Segment  # noqa: E402
from backend.tts_engine import BoundaryEvent, SynthesisResult  # noqa: E402

client = TestClient(app)


# ============================================================
# 公共工具
# ============================================================
@pytest.fixture
def isolated_ai(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "AI_SETTINGS_FILE", tmp_path / "ai_settings.json")
    return tmp_path


@pytest.fixture
def isolated_media(monkeypatch, tmp_path):
    paths = {
        "VIDEO_DIR": tmp_path / "videos",
        "OUTPUT_DIR": tmp_path / "outputs",
        "SUBTITLE_DIR": tmp_path / "subtitles",
        "TMP_DIR": tmp_path / "tmp",
        "ARCHIVE_DIR": tmp_path / "archives",
        "HISTORY_FILE": tmp_path / "history.json",
    }
    for name, path in paths.items():
        monkeypatch.setattr(config, name, path)
        if path.suffix != ".json":
            path.mkdir(parents=True, exist_ok=True)
    return tmp_path


def _tone_wav(path: Path, ms: int = 900, freq: float = 440.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        frames = bytearray()
        for index in range(int(24000 * ms / 1000)):
            frames += struct.pack("<h", int(7000 * math.sin(2 * math.pi * freq * index / 24000)))
        wf.writeframes(bytes(frames))
    return path


def _solid_png(path: Path, color=(30, 90, 180), size=(1920, 1080)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, format="PNG")
    return path


def _ffmpeg_probe(path: Path) -> str:
    """用内置 ffmpeg 读取容器信息（无 ffprobe 也能验证流与章节）。"""
    exe = audio_merger.ensure_ffmpeg()
    proc = subprocess.run(
        [exe, "-hide_banner", "-i", str(path), "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=False,
    )
    return (proc.stderr or "") + (proc.stdout or "")


def _probe_duration_ms(info: str) -> int:
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", info)
    if not match:
        return 0
    hours, minutes, seconds = match.groups()
    return int((int(hours) * 3600 + int(minutes) * 60 + float(seconds)) * 1000)


def _build_pptx(path: Path) -> Path:
    prs = Presentation()
    first = prs.slides.add_slide(prs.slide_layouts[1])
    first.shapes.title.text = "项目背景"
    first.placeholders[1].text = "这是一段用于测试的正文内容。"
    first.notes_slide.notes_text_frame.text = "第一页的演讲者备注，用于生成讲稿。"
    second = prs.slides.add_slide(prs.slide_layouts[1])
    second.shapes.title.text = "未来展望"
    second.placeholders[1].text = "第二页只有正文，没有备注。"
    prs.save(str(path))
    return path


# ============================================================
# 一、AI 改写：配置安全 / 四模式 / 流式 / 分块
# ============================================================
class TestAIRewriter:
    def test_settings_never_leak_key_and_mask_preserves(self, isolated_ai):
        public = ai_rewriter.save_settings(
            {"provider": "deepseek", "api_key": "sk-abcdefghijklmnop", "model": "deepseek-chat"}
        )
        assert "api_key" not in public
        assert public["has_api_key"] is True
        assert public["api_key_masked"].startswith("sk-")
        assert "****" in public["api_key_masked"]
        assert "abcdefghijklmnop" not in str(public)
        assert len(public["presets"]) == 5
        assert {p["id"] for p in public["presets"]} == {
            "deepseek", "qwen", "siliconflow", "kimi", "ollama"
        }

        # 传空 / 掩码都不得覆盖原密钥
        ai_rewriter.save_settings({"api_key": "", "model": "deepseek-chat"})
        assert ai_rewriter.load_settings()["api_key"] == "sk-abcdefghijklmnop"
        ai_rewriter.save_settings({"api_key": public["api_key_masked"]})
        assert ai_rewriter.load_settings()["api_key"] == "sk-abcdefghijklmnop"

    def test_api_settings_endpoint_masks_key(self, isolated_ai):
        resp = client.post(
            "/api/ai/settings",
            json={"provider": "kimi", "api_key": "sk-secret-123456", "model": "moonshot-v1-8k"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert "sk-secret-123456" not in str(body)
        assert body["has_api_key"] is True
        got = client.get("/api/ai/settings").json()
        assert "sk-secret-123456" not in str(got)
        assert got["provider"] == "kimi"

    def test_build_messages_for_four_modes(self):
        modes = ["oral_script", "dual_podcast", "summary_audio", "rhythm_only"]
        for mode in modes:
            messages = ai_rewriter.build_messages(
                "原始正文", mode, {"host_a": "云健", "host_b": "晓晓", "target_minutes": 5}
            )
            assert messages[0]["role"] == "system"
            assert "原始正文" in messages[1]["content"]
            system = messages[0]["content"]
            if mode == "dual_podcast":
                assert "云健" in system and "晓晓" in system and "[声音:" in system
            if mode == "summary_audio":
                assert "5 分钟" in system and "1300" in system
            if mode == "rhythm_only":
                assert "禁止增删改原文任何有效文字" in system

    @pytest.mark.asyncio
    async def test_four_modes_with_mock_transport(self, monkeypatch):
        captured: list = []

        async def fake_chat(messages, settings=None, on_chunk=None):
            captured.append(messages[0]["content"])
            mode = "dual" if "双人播客对话" in messages[0]["content"] else (
                "summary" if "精华速听" in messages[0]["content"] else (
                    "rhythm" if "无损自动标节奏" in messages[0]["content"] else "oral"
                )
            )
            replies = {
                "oral": "这是一段适合朗读的口播稿。[停顿 1秒][强调]重点[/强调]",
                "dual": "[声音:云健]大家好。[声音:晓晓]我们开始吧。",
                "summary": "精华摘要：核心结论是三点。",
                "rhythm": "原文一字不改。[停顿 1秒]第二句。",
            }
            if on_chunk:
                on_chunk(replies[mode][:5])
                on_chunk(replies[mode][5:])
            return replies[mode]

        monkeypatch.setattr(ai_rewriter, "chat_completion", fake_chat)
        source = "原文一字不改。第二句。"
        oral = await ai_rewriter.rewrite_text(source, "oral_script")
        assert "[停顿 1秒]" in oral["text"] and oral["chunks"] == 1

        dual = await ai_rewriter.rewrite_text(
            source, "dual_podcast", {"host_a": "云健", "host_b": "晓晓"}
        )
        assert "[声音:云健]" in dual["text"] and "[声音:晓晓]" in dual["text"]

        summary = await ai_rewriter.rewrite_text(source, "summary_audio", {"target_minutes": 1})
        assert "精华摘要" in summary["text"]

        rhythm = await ai_rewriter.rewrite_text(source, "rhythm_only")
        assert rhythm["fidelity_ok"] is True
        assert len(captured) == 4

    @pytest.mark.asyncio
    async def test_rhythm_fidelity_detects_tampering(self, monkeypatch):
        async def bad_chat(messages, settings=None, on_chunk=None):
            return "原文被模型擅自改写了。[停顿 1秒]"

        monkeypatch.setattr(ai_rewriter, "chat_completion", bad_chat)
        result = await ai_rewriter.rewrite_text("原文一字不改。", "rhythm_only")
        assert result["fidelity_ok"] is False
        assert ai_rewriter.fidelity_ok("原文。", "[语气:沉稳]原文。[停顿 1秒]") is True

    @pytest.mark.asyncio
    async def test_long_text_chunking(self, monkeypatch):
        source = "\n\n".join(["这是第{}自然段，用于验证分块改写。".format(i) for i in range(220)])
        assert len(source) > config.AI_MAX_CHARS_PER_REQUEST
        chunks = ai_rewriter.split_text_chunks(source)
        assert len(chunks) >= 2
        assert all(len(c) <= config.AI_MAX_CHARS_PER_REQUEST for c in chunks)
        assert "".join(c.replace("\n", "") for c in chunks) == source.replace("\n", "")

        calls = 0

        async def fake_chat(messages, settings=None, on_chunk=None):
            nonlocal calls
            calls += 1
            return messages[1]["content"].replace("【原文开始】\n", "").split("\n【原文结束】")[0]

        monkeypatch.setattr(ai_rewriter, "chat_completion", fake_chat)
        result = await ai_rewriter.rewrite_text(source, "oral_script")
        assert result["chunks"] == len(chunks) == calls

    def test_rewrite_api_stream_and_json(self, isolated_ai, monkeypatch):
        async def fake_chat(messages, settings=None, on_chunk=None):
            text = "口播改写结果：第一段。[停顿 1秒]第二段。"
            if on_chunk:
                on_chunk(text[:8])
                on_chunk(text[8:])
            return text

        monkeypatch.setattr(ai_rewriter, "chat_completion", fake_chat)
        payload = {"text": "原文内容。", "mode": "oral_script", "stream": False}
        resp = client.post("/api/ai/rewrite", json=payload)
        assert resp.status_code == 200
        assert "第一段" in resp.json()["text"]

        streamed = client.post("/api/ai/rewrite", json={**payload, "stream": True})
        assert streamed.status_code == 200
        assert "text/event-stream" in streamed.headers["content-type"]
        assert '"event": "delta"' in streamed.text
        assert '"event": "done"' in streamed.text

    def test_ai_test_endpoint(self, isolated_ai, monkeypatch):
        async def fake_chat(messages, settings=None, on_chunk=None):
            return "OK"

        monkeypatch.setattr(ai_rewriter, "chat_completion", fake_chat)
        resp = client.post("/api/ai/test", json={})
        assert resp.status_code == 200
        assert resp.json()["ok"] is True


# ============================================================
# 二、PPTX → MP4 讲解视频
# ============================================================
class TestPPTXVideo:
    def test_parse_pptx_slides(self, tmp_path):
        pptx = _build_pptx(tmp_path / "sample.pptx")
        slides = parse_pptx_slides(pptx)
        assert len(slides) == 2
        assert slides[0].title == "项目背景"
        assert "演讲者备注" in slides[0].notes
        assert slides[0].script == slides[0].notes  # smart：备注优先
        assert slides[1].notes == ""
        assert "第二页" in slides[1].script
        notes_only = parse_pptx_slides(pptx, mode="notes_only")
        assert notes_only[0].script.strip()
        assert notes_only[1].script == ""

    def test_render_slide_images_pillow_card(self, tmp_path):
        pptx = _build_pptx(tmp_path / "sample.pptx")
        slides = parse_pptx_slides(pptx)
        images, engine = video_exporter.render_slide_images(
            pptx, tmp_path / "work", slides, engine="pillow_card"
        )
        assert engine == "pillow_card"
        assert len(images) == 2
        for image in images:
            assert image.exists() and image.stat().st_size > 1000
            with Image.open(image) as raw:
                assert raw.size == (1920, 1080)

    @pytest.mark.parametrize("burn_subtitles", [False, True])
    def test_build_video_720p_streams(self, isolated_media, tmp_path, burn_subtitles):
        images = [
            _solid_png(tmp_path / "s0.png", (30, 90, 180)),
            _solid_png(tmp_path / "s1.png", (180, 90, 30)),
        ]
        audio = _tone_wav(tmp_path / "audio.wav", ms=2000)
        srt = tmp_path / "subs.srt"
        srt.write_text(
            "1\n00:00:00,100 --> 00:00:00,900\n第一页字幕\n\n"
            "2\n00:00:01,100 --> 00:00:01,900\n第二页字幕\n",
            encoding="utf-8",
        )
        dest = tmp_path / "video.mp4"
        video_exporter.build_video(
            images,
            audio,
            [1000, 1000],
            dest,
            resolution="720p",
            transition="fade" if burn_subtitles else "none",
            subtitle_srt=srt if burn_subtitles else None,
            work_dir=tmp_path / "ffmpeg_work",
        )
        assert dest.exists() and dest.stat().st_size > 5000
        assert dest.read_bytes()[:12][4:8] == b"ftyp"
        info = _ffmpeg_probe(dest)
        assert "Video: h264" in info
        assert "Audio: aac" in info
        assert "1280x720" in info
        if burn_subtitles:
            # 烧录后字幕进入视频帧，不应再是独立字幕流
            assert "Subtitle:" not in info

    def test_ffmpeg_calls_use_create_no_window(self, isolated_media, tmp_path, monkeypatch):
        if os.name != "nt":
            pytest.skip("CREATE_NO_WINDOW 仅 Windows 有意义")
        real_run = audio_merger.subprocess.run
        captured = []

        def spy(cmd, **kwargs):
            captured.append(kwargs)
            return real_run(cmd, **kwargs)

        monkeypatch.setattr(audio_merger.subprocess, "run", spy)
        images = [_solid_png(tmp_path / "a.png"), _solid_png(tmp_path / "b.png", (200, 20, 20))]
        audio = _tone_wav(tmp_path / "a.wav", ms=800)
        video_exporter.build_video(
            images, audio, [400, 400], tmp_path / "nw.mp4", work_dir=tmp_path / "nw_work"
        )
        assert captured
        assert any(
            kw.get("creationflags") == audio_merger.CREATE_NO_WINDOW for kw in captured
        )

    @pytest.mark.asyncio
    async def test_end_to_end_synthesize_with_mock_tts(self, isolated_media, monkeypatch):
        pptx = _build_pptx(isolated_media / "sample.pptx")
        session = video_exporter.stage_pptx(pptx.read_bytes(), "sample.pptx")

        async def fake_synthesize(items, voice_id, out_dir, **kwargs):
            out_dir = Path(out_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            results = {}
            for index, job in enumerate(items):
                path = out_dir / f"seg_{index:03d}.wav"
                _tone_wav(path, ms=600)
                results[job.idx] = SynthesisResult(
                    path=path,
                    events=[BoundaryEvent(offset_ms=0, duration_ms=350, text=job.text[:6])],
                    raw_duration_ms=600,
                    text=job.text,
                )
            return results

        monkeypatch.setattr(video_exporter, "synthesize_segments", fake_synthesize)
        state = TaskState(task_id="v23_video_test")
        record = await video_exporter.synthesize_pptx_video(
            state,
            session_id=session["session_id"],
            options={"resolution": "720p", "engine": "pillow_card", "subtitle_mode": "burn"},
        )
        assert state.status == "done"
        assert record["media_type"] == "video"
        assert record["slide_count"] == 2
        video_path = config.VIDEO_DIR / record["video_filename"]
        assert video_path.exists() and video_path.stat().st_size > 5000
        assert "Video: h264" in _ffmpeg_probe(video_path)
        assert record["srt_filename"] and (config.SUBTITLE_DIR / record["srt_filename"]).exists()

        resp = client.get(f"/api/video/{record['video_filename']}")
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("video/mp4")
        ranged = client.get(
            f"/api/video/{record['video_filename']}", headers={"Range": "bytes=0-99"}
        )
        assert ranged.status_code == 206
        video_exporter.drop_session(session["session_id"])

    @pytest.mark.asyncio
    async def test_bgm_intro_outro_alignment(self, isolated_media, monkeypatch):
        """BGM 前奏/尾奏必须同步加到首尾页与字幕游标。"""
        pptx = _build_pptx(isolated_media / "bgm.pptx")
        session = video_exporter.stage_pptx(pptx.read_bytes(), "bgm.pptx")
        bgm_wav = _tone_wav(isolated_media / "bgm.wav", ms=1200, freq=220.0)
        monkeypatch.setattr(video_exporter.bgm_manager, "audio_path", lambda _id: bgm_wav)

        async def fake_synthesize(items, voice_id, out_dir, **kwargs):
            out_dir = Path(out_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            return {
                job.idx: SynthesisResult(
                    path=_tone_wav(out_dir / f"seg_{job.idx}.wav", ms=600),
                    events=[BoundaryEvent(offset_ms=0, duration_ms=400, text=job.text[:4])],
                    raw_duration_ms=600,
                    text=job.text,
                )
                for job in items
            }

        monkeypatch.setattr(video_exporter, "synthesize_segments", fake_synthesize)
        state = TaskState(task_id="v23_bgm_video")
        record = await video_exporter.synthesize_pptx_video(
            state,
            session_id=session["session_id"],
            options={
                "resolution": "720p",
                "engine": "pillow_card",
                "subtitle_mode": "burn",
                "slide_pause_ms": 1000,
            },
            bgm={
                "enabled": True,
                "bgm_id": "test-bgm",
                "intro_ms": 200,
                "outro_ms": 300,
                "volume": 0.1,
                "ducking": True,
                "loudnorm": False,
            },
        )
        assert state.status == "done"
        video = config.VIDEO_DIR / record["video_filename"]
        info = _ffmpeg_probe(video)
        actual_ms = _probe_duration_ms(info)
        # 画面总时长必须等于「逐页语音 + 翻页停顿 + BGM 前奏/尾奏」后的整条音轨时长
        assert actual_ms > 2500
        assert abs(actual_ms - int(record["duration_ms"])) <= 200
        srt_text = (config.SUBTITLE_DIR / record["srt_filename"]).read_text(encoding="utf-8")
        assert "00:00:00,200" in srt_text  # 全局字幕游标同步 +intro_ms
        video_exporter.drop_session(session["session_id"])

    def test_reveal_video_category(self, isolated_media, tmp_path):
        video = config.VIDEO_DIR / "demo.mp4"
        video.write_bytes(b"ftypdemo")
        resp = client.post(
            "/api/desktop/reveal-file", json={"category": "video", "filename": "demo.mp4"}
        )
        # Docker 环境下会返回 400 提示；本机环境应受理并定位
        assert resp.status_code in (200, 400)
        if resp.status_code == 200:
            assert resp.json()["category"] == "video"


# ============================================================
# 三、M4B 章节有声书
# ============================================================
class TestM4BAudiobook:
    def test_ffmetadata_escape_and_offsets(self, tmp_path):
        path = audio_merger.write_ffmetadata(
            tmp_path / "meta.txt",
            title="项目=说明; #1\n第二行",
            chapters=[
                {"start_ms": 0, "end_ms": 500, "title": "第一章\\开场"},
                {"start_ms": 500, "end_ms": 1000, "title": "第二章;重点"},
            ],
            intro_ms=300,
        )
        text = path.read_text(encoding="utf-8")
        assert text.startswith(";FFMETADATA1")
        assert "title=项目\\=说明\\; \\#1\\n第二行" in text
        assert "[CHAPTER]" in text and text.count("[CHAPTER]") == 2
        assert "START=0" in text and "END=800" in text  # 前奏并入第一章
        assert "START=800" in text and "END=1300" in text
        assert "第一章\\\\开场" in text and "第二章\\;重点" in text

    def test_build_track_collects_chapters(self, tmp_path):
        first = _tone_wav(tmp_path / "1.wav", ms=300)
        second = _tone_wav(tmp_path / "2.wav", ms=400)
        segments = [
            Segment(type="speech", text="第一章", chapter_index=1, chapter_title="第一章 背景"),
            Segment(type="speech", text="正文内容", chapter_index=1, chapter_title="第一章 背景"),
            Segment(type="speech", text="第二章", chapter_index=2, chapter_title="第二章 展望"),
        ]
        audio, stats = audio_merger.build_track(
            segments, {0: first, 1: second, 2: first}, collect_chapters=True
        )
        chapters = stats["chapters"]
        assert len(chapters) == 2
        assert chapters[0]["title"] == "第一章 背景"
        assert chapters[1]["title"] == "第二章 展望"
        assert chapters[0]["end_ms"] <= chapters[1]["start_ms"]
        assert chapters[-1]["end_ms"] == audio_merger.duration_ms(audio)

    def test_export_m4b_has_chapters_and_cover(self, isolated_media, tmp_path):
        audio = audio_merger.load_audio(_tone_wav(tmp_path / "voice.wav", ms=1500))
        cover = _solid_png(tmp_path / "cover.png", (10, 60, 130), size=(320, 320))
        dest = isolated_media / "book.m4b"
        audio_merger.export_m4b(
            audio,
            dest,
            chapters=[
                {"start_ms": 0, "end_ms": 600, "title": "第一章 项目背景"},
                {"start_ms": 600, "end_ms": 1200, "title": "第二章 未来展望"},
            ],
            cover_path=cover,
            title="测试有声书",
            intro_ms=200,
        )
        assert dest.exists() and dest.stat().st_size > 3000
        assert dest.read_bytes()[:12][4:8] == b"ftyp"
        info = _ffmpeg_probe(dest)
        assert "Chapter" in info
        assert info.count("Chapter") >= 2
        assert "Audio: aac" in info
        assert "Video: png" in info and ("attached_pic" in info or "attached pic" in info)

    def test_export_audio_routes_m4b_kwargs(self, isolated_media, tmp_path, monkeypatch):
        captured = {}

        def fake_export(audio, dest, **kwargs):
            captured.update(kwargs)
            path = Path(dest)
            path.write_bytes(b"m4b")
            return path

        monkeypatch.setattr(audio_merger, "export_m4b", fake_export)
        audio = audio_merger.make_silence(200)
        chapters = [{"start_ms": 0, "end_ms": 200, "title": "章节"}]
        result = audio_merger.export_audio(
            audio, tmp_path / "book", "m4b", chapters=chapters, intro_ms=150
        )
        assert result.suffix == ".m4b"
        assert captured["chapters"] == chapters
        assert captured["intro_ms"] == 150

    @pytest.mark.asyncio
    async def test_render_document_auto_detects_m4b_chapters(self, isolated_media, monkeypatch):
        """整条音轨一次合成，但按一级标题自动记录章节边界。"""

        async def fake_synthesize(items, voice_id, out_dir, **kwargs):
            out_dir = Path(out_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            return {
                job.idx: SynthesisResult(
                    path=_tone_wav(out_dir / f"seg_{job.idx}.wav", ms=400),
                    events=[BoundaryEvent(offset_ms=0, duration_ms=300, text=job.text[:4])],
                    raw_duration_ms=400,
                    text=job.text,
                )
                for job in items
            }

        monkeypatch.setattr(task_manager, "synthesize_segments", fake_synthesize)
        text = "第一章 项目背景\n这是第一章的正文内容。\n\n第二章 未来展望\n这是第二章的正文内容。"
        record, _ = await task_manager.render_document(
            text=text,
            voice_id=config.DEFAULT_VOICE_ID,
            work_dir=isolated_media / "work",
            filename="章节测试",
            export_format="m4b",
            generate_subtitles=False,
        )
        path = config.OUTPUT_DIR / record["audio_filename"]
        assert path.suffix == ".m4b" and path.exists()
        info = _ffmpeg_probe(path)
        assert info.count("Chapter") >= 2
        assert "第一章 项目背景" in info and "第二章 未来展望" in info
        assert "Video: png" in info

    def test_m4b_download_content_type(self, isolated_media):
        m4b = config.OUTPUT_DIR / "book.m4b"
        m4b.write_bytes(b"ftypm4b")
        resp = client.get("/api/audio/book.m4b")
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("audio/mp4")


# ============================================================
# 四、版本、CI 与仓库卫生
# ============================================================
class TestV23ReleaseWiring:
    def test_version_and_assets_synced(self):
        assert config.VERSION == "2.3.0"
        assert config.APP_VERSION == "2.3.0"
        assert (ROOT / "data" / "videos" / ".gitkeep").exists()
        assert "m4b" in config.EXPORT_FORMATS
        assert config.VIDEO_DIR.name == "videos"

        ci = (ROOT / "scripts" / "ci_check.py").read_text(encoding="utf-8")
        assert "2.3.0" in ci
        assert "V2.3 仓库卫生" in ci
        workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        assert "videos" in workflow
        assert "ai_settings" in workflow

        html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        for needle in ("aiRewriteBtn", "exportVideoMode", "m4bOptions", "videoPlayer"):
            assert needle in html
        releases = (ROOT / "docs" / "data" / "releases.js").read_text(encoding="utf-8")
        assert releases.index('version: "2.3.0"') < releases.index('version: "2.2.0"')
        roadmap = (ROOT / "docs" / "data" / "roadmap.js").read_text(encoding="utf-8")
        done = roadmap.split('id: "doing"')[0]
        for token in ("AI 一键润色为口播稿", "PPT 一键讲解视频", "M4B"):
            assert token in done

    def test_health_exposes_v23_features(self):
        body = client.get("/api/health").json()
        assert body["version"] == "2.3.0"
        for name in ("ai_rewrite", "pptx_video", "m4b_audiobook"):
            assert body["features"][name] is True
        assert "m4b" in body["features"]["export_formats"]


class TestBugfixRegressions:
    def test_empty_pronunciation_dict_does_not_resurrect_defaults(self, tmp_path, monkeypatch):
        from backend.pronunciation import PronunciationManager

        monkeypatch.setattr(config, "PRONUNCIATION_FILE", tmp_path / "pron.json")
        mgr = PronunciationManager()
        mgr._write([])
        assert mgr.list(force=True) == []

    def test_ai_fidelity_supports_no_pause_and_soft_tags(self):
        original = "你好，世界。欢迎大家。"
        rewritten = "[声音:晓晓]你好，[不停顿]世界。[连读][轻声]欢迎大家。[/轻声][/连读]"
        assert ai_rewriter.fidelity_ok(original, rewritten) is True

    def test_delete_history_removes_video_file(self, tmp_path, monkeypatch):
        from backend import task_manager

        monkeypatch.setattr(config, "VIDEO_DIR", tmp_path / "videos")
        monkeypatch.setattr(config, "OUTPUT_DIR", tmp_path / "outputs")
        monkeypatch.setattr(config, "SUBTITLE_DIR", tmp_path / "subs")
        monkeypatch.setattr(config, "ARCHIVE_DIR", tmp_path / "archives")
        monkeypatch.setattr(config, "HISTORY_FILE", tmp_path / "history.json")
        config.VIDEO_DIR.mkdir(parents=True, exist_ok=True)
        mp4 = config.VIDEO_DIR / "demo.mp4"
        mp4.write_bytes(b"fake mp4")
        task_manager.add_history({"id": "vid1", "media_type": "video", "video_filename": "demo.mp4"})
        assert task_manager.delete_history("vid1") is True
        assert not mp4.exists()

    def test_pronunciation_import_respects_case_sensitive(self, tmp_path, monkeypatch):
        import json
        from backend.pronunciation import PronunciationManager

        monkeypatch.setattr(config, "PRONUNCIATION_FILE", tmp_path / "pron.json")
        mgr = PronunciationManager()
        mgr._write([])
        payload = json.dumps([
            {"source": "GMP", "replacement": "G M P", "case_sensitive": True},
            {"source": "gmp", "replacement": "小写", "case_sensitive": True},
        ])
        assert mgr.import_rules(payload, fmt="json") == 2
