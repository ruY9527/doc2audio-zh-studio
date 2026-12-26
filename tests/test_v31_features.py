"""V3.1.0 功能与回归测试：多引擎全链路分发、克隆音色解析、自定义 JSON 模板与试听 API。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import config, tts_engine, voice_cloning
from backend.engines import engine_registry, is_valid_voice, set_active_engine, update_engine_config
from backend.engines.local_http_engine import _build_local_payload
from backend.main import app

ROOT = Path(__file__).resolve().parent.parent
client = TestClient(app)


class TestV31DispatchAndCloning:
    @pytest.mark.asyncio
    async def test_synthesize_segments_dispatches_to_active_engine_with_cloned_ref(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(config, "ENGINE_SETTINGS_FILE", tmp_path / "engine_settings.json")
        clone_dir = tmp_path / "cloned_voices"
        clone_dir.mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(config, "CLONED_VOICES_DIR", clone_dir)
        monkeypatch.setattr(config, "CLONED_VOICES_INDEX_FILE", clone_dir / "index.json")

        sample_wav = clone_dir / "clone_abc.wav"
        sample_wav.write_bytes(b"RIFFfake")
        (clone_dir / "index.json").write_text(
            json.dumps(
                {
                    "schema_version": "3.0",
                    "voices": [
                        {
                            "id": "clone_abc",
                            "name": "王总讲解音",
                            "gender": "male",
                            "gender_label": "男声",
                            "prompt_text": "大家好",
                            "sample_file": "clone_abc.wav",
                            "cloned": True,
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        # 多角色解析与合法音色校验均应识别克隆声音
        assert config.resolve_voice_token("王总讲解音") == "clone_abc"
        assert is_valid_voice("clone_abc") is True

        captured = {}
        local_engine = engine_registry.get("local_http")

        async def fake_synth(
            text, voice_id, dest, *, rate=1.0, volume="+0%", pitch="+0Hz",
            reference_audio=None, reference_text=None, collect_timing=False, cfg=None
        ):
            captured["text"] = text
            captured["voice_id"] = voice_id
            captured["reference_audio"] = reference_audio
            captured["reference_text"] = reference_text
            Path(dest).write_bytes(b"fake-audio-data")
            return tts_engine.SynthesisResult(path=Path(dest), raw_duration_ms=1000, text=text)

        set_active_engine("local_http")
        monkeypatch.setattr(local_engine, "synthesize_segment", fake_synth)

        job = tts_engine.SegmentJob(idx=0, text="欢迎参观", voice_id="clone_abc", rate=1.0)
        res = await tts_engine.synthesize_segments([job], "clone_abc", tmp_path / "out", collect_timing=True)

        assert 0 in res
        assert captured["voice_id"] == "clone_abc"
        assert captured["reference_audio"] == sample_wav.resolve()
        assert captured["reference_text"] == "大家好"

    def test_voices_endpoint_includes_cloned_and_engine_meta(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config, "ENGINE_SETTINGS_FILE", tmp_path / "engine_settings.json")
        clone_dir = tmp_path / "cloned_voices"
        clone_dir.mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(config, "CLONED_VOICES_DIR", clone_dir)
        monkeypatch.setattr(config, "CLONED_VOICES_INDEX_FILE", clone_dir / "index.json")

        resp = client.get("/api/voices")
        assert resp.status_code == 200
        body = resp.json()
        assert "cloned_voices" in body
        assert body["active_engine"] == "edge"
        assert "engine_capabilities" in body

    def test_custom_json_body_template(self, tmp_path):
        tpl = json.dumps(
            {
                "input_text": "{text}",
                "speaker_id": "{voice}",
                "rate": "{speed}",
                "ref": "{reference_audio}",
                "ref_txt": "{reference_text}",
            }
        )
        payload = _build_local_payload(
            "custom",
            "测试文本",
            "my_voice",
            1.2,
            tmp_path / "ref.wav",
            "参考",
            body_template=tpl,
        )
        assert payload["input_text"] == "测试文本"
        assert payload["speaker_id"] == "my_voice"
        assert payload["rate"] == 1.2
        assert payload["ref_txt"] == "参考"

    def test_engine_preview_endpoint_and_settings_body_template(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config, "ENGINE_SETTINGS_FILE", tmp_path / "engine_settings.json")
        updated = update_engine_config(
            "local_http",
            {"preset": "custom", "body_template": '{"text":"{text}"}'},
        )
        assert updated["body_template"] == '{"text":"{text}"}'

        edge = engine_registry.get("edge")

        async def fake_synth(text, voice_id, dest, **kwargs):
            Path(dest).write_bytes(b"ID3fakedata" * 30)
            return tts_engine.SynthesisResult(path=Path(dest), raw_duration_ms=500, text=text)

        monkeypatch.setattr(edge, "synthesize_segment", fake_synth)
        resp = client.post("/api/engines/edge/preview", json={"text": "试听一句"})
        assert resp.status_code == 200
        assert resp.headers.get("cache-control") == "no-store"

    def test_v31_frontend_and_docs_synced(self):
        js = (ROOT / "frontend" / "engines.js").read_text(encoding="utf-8")
        app_js = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
        assert "enginePreviewBtn" in js
        assert "engBodyTemplate" in js
        assert "doc2audio:engine-changed" in js
        assert "doc2audio:engine-changed" in app_js
        assert config.VERSION == "3.5.0"
        assert app.version == "3.5.0"
