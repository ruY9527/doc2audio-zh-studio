"""V2.1 测试：局部试听上下文继承、读音词典音字分离、BGM 闪避与字幕偏移、
预设/工程、多格式导出、检查更新与版本同步。全部可离线运行。
"""
from __future__ import annotations

import io
import json
import math
import os
import struct
import sys
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import audio_merger, config, subtitle_generator, tts_engine, update_checker
from backend.bgm import bgm_manager
from backend.main import app
from backend.presets import PresetManager, preset_manager
from backend.pronunciation import (
    PronunciationManager,
    PronunciationRule,
    apply_pronunciation_dict,
    apply_to_segments,
)
from backend.task_manager import render_single_track
from backend.text_processor import (
    Segment,
    build_segments,
    extract_context_at_offset,
)
from backend.tts_engine import BoundaryEvent, SynthesisResult


@pytest.fixture
def isolated_data(monkeypatch, tmp_path):
    """把全部可写数据隔离到 tmp_path，避免污染真实 data/。"""
    paths = {
        "PRONUNCIATION_FILE": tmp_path / "pronunciation_dict.json",
        "PRESETS_FILE": tmp_path / "presets.json",
        "BGM_DIR": tmp_path / "bgm",
        "BGM_INDEX_FILE": tmp_path / "bgm_index.json",
        "OUTPUT_DIR": tmp_path / "outputs",
        "SUBTITLE_DIR": tmp_path / "subtitles",
        "TMP_DIR": tmp_path / "tmp",
        "ARCHIVE_DIR": tmp_path / "archives",
        "HISTORY_FILE": tmp_path / "history.json",
    }
    for name, path in paths.items():
        monkeypatch.setattr(config, name, path)
    for path in paths.values():
        path.mkdir(parents=True, exist_ok=True) if path.suffix != ".json" else None
    return tmp_path


def _tone_wav(path: Path, ms: int = 1000, freq: float = 440.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        frames = bytearray()
        for i in range(int(24000 * ms / 1000)):
            frames += struct.pack("<h", int(9000 * math.sin(2 * math.pi * freq * i / 24000)))
        wf.writeframes(bytes(frames))
    return path


# ============================================================
# 一、局部试听：前文上下文继承
# ============================================================
class TestSelectionPreview:
    def test_extract_context_inherits_voice_rate_volume_pitch(self):
        full = (
            "开场白。\n\n[声音:云健][语气:沉稳][语速 0.9x][音量 +8%][音高 -2Hz]"
            "这里是第五段的正文。"
        )
        offset = full.index("这里是")
        ctx = extract_context_at_offset(full, offset, config.DEFAULT_VOICE_ID, 1.1)
        assert ctx.voice_id == "zh-CN-YunjianNeural"
        assert ctx.rate == pytest.approx(0.9)
        assert ctx.volume == 8
        assert ctx.pitch == -2
        assert ctx.tone == "沉稳"

    def test_extract_context_falls_back_to_panel_rate(self):
        ctx = extract_context_at_offset("普通文字。", 3, config.DEFAULT_VOICE_ID, 1.2)
        assert ctx.voice_id == config.DEFAULT_VOICE_ID
        assert ctx.rate == pytest.approx(1.2)
        assert ctx.volume == 0 and ctx.pitch == 0

    def test_build_segments_accepts_initial_context(self):
        prefix = "[声音:云健][语速 0.85x][音量 -10%]"
        ctx = extract_context_at_offset(
            prefix + "前文。", len(prefix), config.DEFAULT_VOICE_ID, 1.0
        )
        segs = build_segments("选中片段。", auto_pause=False, initial_context=ctx)
        speech = [s for s in segs if s.type == "speech"][0]
        assert speech.voice_id == "zh-CN-YunjianNeural"
        assert speech.rate == pytest.approx(0.85)
        assert speech.volume == "-10%"

    def test_preview_api_returns_audio_without_history(self, isolated_data, monkeypatch):
        seen = []

        async def fake_synth(text, voice_id, dest, **kwargs):
            seen.append((text, voice_id, kwargs.get("rate")))
            audio_merger.export_mp3(audio_merger.make_silence(300), Path(dest))
            return SynthesisResult(path=Path(dest), text=text, events=[])

        monkeypatch.setattr(tts_engine, "synthesize_to_file", fake_synth)
        full = "[声音:云健][语气:沉稳]第一段。\n\n这里是选中的试听内容。"
        payload = {
            "full_text": full,
            "selection_start": full.index("这里是"),
            "selection_end": full.index("试听内容。") + len("试听内容。"),
            "voice_id": config.DEFAULT_VOICE_ID,
            "rate": 1.0,
            "use_pronunciation_dict": False,
        }
        client = TestClient(app)
        before = config.HISTORY_FILE.read_bytes() if config.HISTORY_FILE.exists() else b""
        resp = client.post("/api/preview-selection", json=payload)
        after = config.HISTORY_FILE.read_bytes() if config.HISTORY_FILE.exists() else b""
        assert resp.status_code == 200, resp.text
        assert resp.headers["content-type"].startswith("audio/mpeg")
        assert resp.content[:3] == b"ID3"
        assert seen and seen[0][0] == "这里是选中的试听内容。"
        assert seen[0][1] == "zh-CN-YunjianNeural"
        assert before == after

    def test_preview_rejects_empty_and_too_long(self, isolated_data):
        client = TestClient(app)
        assert client.post("/api/preview-selection", json={
            "full_text": "abc", "selection_start": 1, "selection_end": 1
        }).status_code == 400
        long_text = "字" * 900
        assert client.post("/api/preview-selection", json={
            "full_text": long_text, "selection_start": 0, "selection_end": len(long_text)
        }).status_code == 400


# ============================================================
# 二、读音词典：CRUD / 长词优先 / 词边界 / 导入导出
# ============================================================
class TestPronunciation:
    def test_defaults_and_crud(self, isolated_data):
        manager = PronunciationManager()
        rules = manager.list()
        sources = {r.source for r in rules}
        for token in ("GMP", "ISO", "OEM", "SKU", "B2B", "SOP", "KPI", "ROI"):
            assert token in sources
        assert next(r for r in rules if r.source == "重塑").enabled is False
        saved = manager.upsert({
            "source": "GMP", "replacement": "吉姆匹", "category": "测试", "enabled": False
        })
        found = next(r for r in manager.list() if r.id == saved.id)
        assert found.replacement == "吉姆匹" and found.enabled is False
        assert manager.delete(saved.id) is True
        assert manager.delete(saved.id) is False

    def test_longest_first_and_word_boundary(self):
        rules = [
            PronunciationRule(id="1", source="ISO", replacement="I S O"),
            PronunciationRule(id="2", source="ISO9001", replacement="I S O 九零零一"),
        ]
        out = apply_pronunciation_dict("符合 ISO9001 与 ISO 标准。", rules)
        assert "I S O 九零零一" in out
        assert "I S O 标准" in out
        assert "九零零一标准" not in out

        mp = [PronunciationRule(id="3", source="MP", replacement="M P")]
        assert apply_pronunciation_dict("SIMPLE", mp) == "SIMPLE"
        assert apply_pronunciation_dict("GMP 认证", mp) == "GMP 认证"
        assert apply_pronunciation_dict("MP 认证", mp) == "M P 认证"

    def test_case_insensitive_and_json_csv_io(self, isolated_data):
        manager = PronunciationManager()
        csv_text = manager.export(fmt="csv")
        assert csv_text.startswith("source,replacement,category,enabled")
        assert json.loads(manager.export())["schema_version"] == "2.1"

        before = len(manager.list())
        added = manager.import_rules(
            json.dumps({"rules": [{"source": "GMP", "replacement": "G M P"},
                                  {"source": "QMS", "replacement": "Q M S"}]}),
            fmt="json",
        )
        assert added == 1  # GMP 去重，只新增 QMS
        assert len(manager.list()) == before + 1
        applied = apply_pronunciation_dict("通过 qms 审核。", manager.enabled())
        assert "Q M S" in applied

    def test_api_crud_and_export(self, isolated_data):
        client = TestClient(app)
        created = client.post("/api/pronunciation", json={
            "source": "API测试", "replacement": "A P I", "category": "测试"
        })
        assert created.status_code == 200
        rule_id = created.json()["rule"]["id"]
        assert client.get("/api/pronunciation").json()["total"] >= 13
        assert client.delete(f"/api/pronunciation/{rule_id}").status_code == 200
        assert client.get("/api/pronunciation/export?format=csv").status_code == 200
        assert client.get("/api/pronunciation/export?format=xml").status_code == 400


# ============================================================
# 三、音字分离：tts_text 发声 / text 出字幕
# ============================================================
class TestSoundTextSeparation:
    def test_segments_keep_original_text(self):
        rules = [
            PronunciationRule(id="1", source="GMP", replacement="G M P"),
            PronunciationRule(id="2", source="重塑", replacement="虫塑"),
        ]
        segs = build_segments("我们执行GMP标准并重塑流程。", auto_pause=False)
        apply_to_segments(segs, rules)
        speech = [s for s in segs if s.type == "speech"][0]
        assert "GMP" in speech.text and "重塑" in speech.text
        assert "虫塑" not in speech.text
        assert "G M P" in speech.tts_text and "虫塑" in speech.tts_text

    def test_subtitles_never_contain_homophone_replacements(self, tmp_path):
        rules = [
            PronunciationRule(id="1", source="GMP", replacement="G M P"),
            PronunciationRule(id="2", source="重塑", replacement="虫塑"),
        ]
        segs = build_segments("我们执行GMP标准并重塑流程。", auto_pause=False)
        apply_to_segments(segs, rules)
        speech = [s for s in segs if s.type == "speech"][0]

        audio_path = tmp_path / "seg.mp3"
        audio_merger.export_mp3(audio_merger.make_silence(1200), audio_path)
        source = SynthesisResult(
            path=audio_path,
            text=speech.tts_text,
            events=[
                BoundaryEvent(offset_ms=0, duration_ms=400, text="G M P"),
                BoundaryEvent(offset_ms=400, duration_ms=500, text="标准并虫塑流程"),
            ],
        )
        audio, stats = audio_merger.build_track(segs, {0: source}, collect_timing=True)
        assert audio_merger.duration_ms(audio) > 0
        events = stats["events"]
        assert events and all("虫塑" not in e["text"] and "G M P" not in e["text"] for e in events)
        assert "GMP" in "".join(e["text"] for e in events)

        lines = subtitle_generator.build_lines(events)
        written = subtitle_generator.write_subtitles(
            lines, stem="音字分离测试", out_dir=tmp_path / "subs"
        )
        for name in written.values():
            content = (tmp_path / "subs" / name).read_text(encoding="utf-8")
            assert "GMP" in content and "重塑" in content
            assert "虫塑" not in content and "G M P" not in content


# ============================================================
# 四、BGM 混音 / 闪避 / 响度 / 多格式导出
# ============================================================
class TestBGMMixing:
    def test_mix_duration_ducking_loudnorm_and_no_window(self, tmp_path, monkeypatch):
        bgm = _tone_wav(tmp_path / "bgm.wav", 2000, 220)
        voice = _tone_wav(tmp_path / "voice.wav", 1000, 660)
        audio = audio_merger.load_audio(voice)

        calls = []
        original_run = audio_merger.subprocess.run

        def spy(cmd, **kwargs):
            calls.append(kwargs)
            return original_run(cmd, **kwargs)

        monkeypatch.setattr(audio_merger.subprocess, "run", spy)
        mixed = audio_merger.mix_with_bgm(
            audio, bgm, volume=0.15, intro_ms=1000, outro_ms=1500,
            ducking=True, loudnorm=True, work_dir=tmp_path / "work",
        )
        assert abs(audio_merger.duration_ms(mixed) - 3500) <= 40
        commands = audio_merger.last_bgm_commands()
        assert len(commands) == 1
        joined = " ".join(commands[0])
        assert "sidechaincompress" in joined
        assert "threshold=0.02:ratio=6:attack=80:release=450" in joined
        assert "loudnorm=I=-16:TP=-1.5:LRA=11" in joined
        assert "-stream_loop" in commands[0]
        assert audio_merger._last_bgm_error == ""

        if os.name == "nt":
            assert calls, "应至少调用一次 ffmpeg"
            assert all(c.get("creationflags") == audio_merger.CREATE_NO_WINDOW for c in calls)

    def test_no_ducking_chain_still_produces_audio(self, tmp_path):
        bgm = _tone_wav(tmp_path / "bgm.wav", 1500, 180)
        voice = _tone_wav(tmp_path / "voice.wav", 800, 520)
        mixed = audio_merger.mix_with_bgm(
            audio_merger.load_audio(voice), bgm, intro_ms=200, outro_ms=300,
            ducking=False, loudnorm=False, work_dir=tmp_path / "w",
        )
        assert abs(audio_merger.duration_ms(mixed) - 1300) <= 40
        joined = " ".join(audio_merger.last_bgm_commands()[0])
        assert "sidechaincompress" not in joined

    def test_bgm_upload_list_stream_delete(self, isolated_data):
        data = _tone_wav(isolated_data / "src.wav", 500).read_bytes()
        client = TestClient(app)
        resp = client.post("/api/bgm/upload", files={"file": ("轻音乐.wav", data, "audio/wav")})
        assert resp.status_code == 200, resp.text
        track = resp.json()["track"]
        assert track["id"].startswith("bgm_")
        assert client.get("/api/bgm").json()["total"] == 1
        stream = client.get(f"/api/bgm/{track['id']}/audio")
        assert stream.status_code == 200 and stream.content[:4] == b"RIFF"
        assert client.delete(f"/api/bgm/{track['id']}").status_code == 200
        assert client.get("/api/bgm").json()["total"] == 0
        bad = client.post("/api/bgm/upload", files={"file": ("x.txt", b"abc", "text/plain")})
        assert bad.status_code == 400

    @pytest.mark.parametrize("fmt,magic", [
        ("mp3_128", b"ID3"),
        ("mp3_192", b"ID3"),
        ("mp3_320", b"ID3"),
        ("wav", b"RIFF"),
        ("m4a", b"ftyp"),
    ])
    def test_all_export_formats(self, tmp_path, fmt, magic):
        audio = audio_merger.make_silence(600)
        dest = audio_merger.export_audio(audio, tmp_path / f"out_{fmt}", fmt)
        assert dest.exists() and dest.stat().st_size > 200
        head = dest.read_bytes()[:32]
        assert magic in head

    def test_mp3_bitrates_are_distinct(self, tmp_path):
        exe = audio_merger.ensure_ffmpeg()
        audio = audio_merger.make_silence(2500)
        files = [
            audio_merger.export_mp3(audio, tmp_path / f"b{b}.mp3", b)
            for b in ("128k", "192k", "320k")
        ]
        reported = []
        for path in files:
            import subprocess

            proc = subprocess.run(
                [exe, "-hide_banner", "-i", str(path), "-f", "null", "-"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            line = next((l for l in proc.stderr.splitlines() if "Audio: mp3" in l), "")
            reported.append(line)
        assert "128 kb/s" in reported[0]
        assert "192 kb/s" in reported[1]
        assert "320 kb/s" in reported[2]


# ============================================================
# 五、BGM 前奏与字幕全局游标对齐
# ============================================================
class TestSubtitleIntroAlignment:
    def test_render_shifts_subtitle_by_intro(self, isolated_data, monkeypatch):
        from backend import task_manager

        bgm_bytes = _tone_wav(isolated_data / "bed.wav", 2000, 200).read_bytes()
        track = bgm_manager.upload("bed.wav", bgm_bytes)

        async def fake_synth(items, voice_id, out_dir, **kwargs):
            results = {}
            for item in items:
                dest = Path(out_dir) / f"seg_{item.idx:05d}.mp3"
                raw = _tone_wav(Path(out_dir) / f"raw_{item.idx:05d}.wav", 900, 660)
                audio_merger.export_mp3(audio_merger.load_audio(raw), dest)
                results[item.idx] = SynthesisResult(
                    path=dest,
                    events=[BoundaryEvent(offset_ms=0, duration_ms=800, text="测试字幕内容")],
                    text=getattr(item, "text", ""),
                )
            return results

        monkeypatch.setattr(task_manager, "synthesize_segments", fake_synth)
        result = __import__("asyncio").run(
            render_single_track(
                text="测试字幕内容。",
                voice_id=config.DEFAULT_VOICE_ID,
                work_dir=isolated_data / "work",
                rate=1.0,
                auto_pause=False,
                pause_profile=None,
                stem="前奏对齐",
                generate_subtitles=True,
                parse_dialogue_prefix=False,
                chapter_index=0,
                chapter_title="",
                on_progress=None,
                cancel_check=None,
                progress_base=0,
                progress_span=100,
                bgm={
                    "enabled": True,
                    "bgm_id": track["id"],
                    "volume": 0.15,
                    "intro_ms": 1000,
                    "outro_ms": 1500,
                    "ducking": True,
                },
            )
        )
        assert result["audio_filename"].endswith(".mp3")
        # 1000ms 前奏 + 约 900ms 人声 + 1500ms 尾奏
        assert 3100 <= result["duration_ms"] <= 3700
        srt = (config.SUBTITLE_DIR / result["subtitles"]["srt"]).read_text(encoding="utf-8")
        first_stamp = srt.splitlines()[1].split(" --> ")[0]
        hour, minute, rest = first_stamp.split(":")
        sec, milli = rest.split(",")
        start_ms = ((int(hour) * 60 + int(minute)) * 60 + int(sec)) * 1000 + int(milli)
        assert start_ms >= 1000, f"字幕没有随前奏后移：{srt[:120]}"
        assert "测试字幕内容" in srt


# ============================================================
# 六、预设 / 工程 / 多格式参数透传
# ============================================================
class TestPresetsAndProject:
    def test_presets_builtin_and_crud(self, isolated_data):
        manager = PresetManager()
        items = manager.list()
        assert len(items) == 3
        assert all(i["builtin"] for i in items)
        assert {i["settings"]["voice_id"] for i in items} >= {
            config.DEFAULT_MALE_VOICE_ID, config.DEFAULT_FEMALE_VOICE_ID
        }
        saved = manager.save({
            "name": "我的预设",
            "settings": {"voice_id": config.DEFAULT_VOICE_ID, "rate": 1.05, "bgm": {"enabled": True}},
        })
        assert saved["id"].startswith("custom_")
        assert len(PresetManager().list()) == 4
        assert manager.delete(saved["id"]) is True
        assert manager.delete("builtin_news") is False

    def test_presets_api(self, isolated_data):
        client = TestClient(app)
        data = client.get("/api/presets").json()
        assert data["total"] == 3
        created = client.post("/api/presets", json={
            "name": "接口预设", "settings": {"rate": 1.1}
        })
        assert created.status_code == 200
        assert client.delete("/api/presets/" + created.json()["preset"]["id"]).status_code == 200

    def test_synthesize_accepts_v21_fields(self, isolated_data, monkeypatch):
        captured = {}

        def fake_run(state, **kwargs):
            captured.update(kwargs)
            state.status = "done"

            async def noop():
                return None

            return noop()

        monkeypatch.setattr("backend.main.task_manager.create", lambda: type(
            "S", (), {"task_id": "x", "status": "queued", "to_dict": lambda self: {}}
        )())
        monkeypatch.setattr("backend.main.task_manager.run", fake_run)
        client = TestClient(app)
        resp = client.post("/api/synthesize", json={
            "text": "测试文本。",
            "export_format": "wav",
            "use_pronunciation_dict": True,
            "loudnorm": True,
            "bgm": {"enabled": True, "bgm_id": "bgm_x", "intro_ms": 1000},
        })
        assert resp.status_code == 200, resp.text
        assert resp.json()["filename"].endswith(".wav")
        assert captured["export_format"] == "wav"
        assert captured["use_pronunciation_dict"] is True
        assert captured["bgm"]["intro_ms"] == 1000


# ============================================================
# 七、检查更新
# ============================================================
class TestCheckUpdate:
    @staticmethod
    def _response(payload):
        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps(payload).encode("utf-8")

        return FakeResponse()

    def test_higher_same_and_timeout(self):
        payload = {
            "tag_name": "v2.2.0",
            "body": "更新亮点",
            "html_url": "https://github.com/example/release",
            "assets": [{"name": "setup.exe", "size": 100, "browser_download_url": "https://x/setup.exe"}],
        }
        result = update_checker.check_update(
            "2.1.0", urlopen=lambda req, timeout=None: self._response(payload)
        )
        assert result["status"] == "ok"
        assert result["has_update"] is True
        assert result["latest_version"] == "v2.2.0"
        assert result["assets"][0]["name"] == "setup.exe"

        same = update_checker.check_update(
            "2.2.0", urlopen=lambda req, timeout=None: self._response(payload)
        )
        assert same["has_update"] is False
        assert "最新" in same["message"]

        def boom(req, timeout=None):
            raise TimeoutError("timed out")

        failed = update_checker.check_update("2.1.0", urlopen=boom)
        assert failed["status"] == "unavailable"
        assert failed["has_update"] is False
        assert "超时" in failed["message"]

    def test_semver_comparison(self):
        assert update_checker.compare_versions("v2.10.0", "v2.9.9") > 0
        assert update_checker.compare_versions("2.1.0", "v2.1.0") == 0
        assert update_checker.parse_semver("Release v3.0.1 beta") == (3, 0, 1)

    def test_api_uses_mock(self, monkeypatch):
        monkeypatch.setattr(
            update_checker, "fetch_latest_release",
            lambda **kwargs: {
                "status": "ok",
                "data": {"tag_name": "v9.9.9", "body": "mock", "html_url": "https://x"},
            },
        )
        resp = TestClient(app).get("/api/desktop/check-update")
        assert resp.status_code == 200
        assert resp.json()["has_update"] is True

    def test_api_timeout_degrades_gracefully(self, monkeypatch):
        monkeypatch.setattr(
            update_checker, "fetch_latest_release",
            lambda **kwargs: {"status": "unavailable", "message": "检查更新超时，请稍后重试。"},
        )
        resp = TestClient(app).get("/api/desktop/check-update")
        assert resp.status_code == 200
        assert resp.json()["status"] == "unavailable"
        assert resp.json()["has_update"] is False


# ============================================================
# 八、版本同步 / 前端接线 / 回归
# ============================================================
class TestVersionAndWiring:
    def test_version_files_synced(self):
        assert config.VERSION == "3.2.0"
        assert config.APP_VERSION == "3.2.0"
        assert app.version == "3.2.0"
        installer = (ROOT / "build" / "installer.iss").read_text(encoding="utf-8")
        assert 'MyAppVersion "3.2.0"' in installer
        build_script = (ROOT / "scripts" / "build_desktop.py").read_text(encoding="utf-8")
        assert 'VERSION = "3.2.0"' in build_script
        releases = (ROOT / "docs" / "data" / "releases.js").read_text(encoding="utf-8")
        assert 'version: "3.2.0"' in releases
        assert releases.index('version: "3.2.0"') < releases.index('version: "3.1.0"') < releases.index('version: "3.0.0"')
        roadmap = (ROOT / "docs" / "data" / "roadmap.js").read_text(encoding="utf-8")
        assert "version: \"v2.1\"" in roadmap
        assert "version: \"v2.2\"" in roadmap
        done_part = roadmap.split('id: "doing"')[0]
        for token in ("局部选中段落快捷试听", "自定义读音词典", "BGM 混音与人声闪避", "场景预设与 .d2a 工程"):
            assert token in done_part

    def test_frontend_hooks_present(self):
        html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
        for token in (
            "previewSelectionBtn", "pronDictBtn", "pronEnabledToggle", "bgmToggle",
            "bgmTrackSelect", "bgmEnabledToggle", "exportFormatSelect", "scenePresetSelect",
            "saveProjectBtn", "openProjectBtn", "checkUpdateBtn", "draftBar",
        ):
            assert token in html, token
        for token in (
            "Ctrl+Shift+P", "toggleSelectionPreview", "collectBgmConfig", "buildProject",
            "restoreDraft", "doc2audio_autosave_v21", "api/pronunciation/export",
        ):
            assert token in js, token

    def test_health_lists_v21_features(self):
        body = TestClient(app).get("/api/health").json()
        features = body["features"]
        for key in ("selection_preview", "pronunciation_dict", "bgm_mixing", "scene_presets", "check_update"):
            assert features.get(key) is True
        assert set(features["export_formats"]) == set(config.EXPORT_FORMATS)

    def test_legacy_segment_still_works(self):
        seg = Segment(type="speech", text="旧版段落")
        assert seg.tts_text == ""
        assert seg.to_dict()["text"] == "旧版段落"
        assert extract_context_at_offset("", 0, config.DEFAULT_VOICE_ID, 1.0).rate == 1.0
