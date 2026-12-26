"""V3.0.0 功能与回归测试：可插拔语音引擎、配置脱敏、OpenAI/本地HTTP适配、声音克隆库与前端接入。"""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend import config, voice_cloning
from backend.engines import (
    engine_registry,
    load_engine_settings,
    set_active_engine,
    update_engine_config,
)
from backend.engines.local_http_engine import _build_local_payload
from backend.main import app

ROOT = Path(__file__).resolve().parent.parent
client = TestClient(app)


class TestEngineRegistryAndSettings:
    def test_default_engines_registered(self):
        assert engine_registry.get("edge") is not None
        assert engine_registry.get("openai_compat") is not None
        assert engine_registry.get("local_http") is not None
        listed = engine_registry.list_public()
        ids = {e["id"] for e in listed["engines"]}
        assert {"edge", "openai_compat", "local_http"}.issubset(ids)

    def test_api_key_masked_and_preserved(self, tmp_path, monkeypatch):
        settings_file = tmp_path / "engine_settings.json"
        monkeypatch.setattr(config, "ENGINE_SETTINGS_FILE", settings_file)

        updated = update_engine_config(
            "openai_compat",
            {"api_key": "sk-test-secret-1234", "base_url": "http://127.0.0.1:8880/v1", "concurrency": 3},
        )
        assert updated["has_api_key"] is True
        assert "sk-test-secret-1234" not in updated["api_key_masked"]
        assert "****" in updated["api_key_masked"]

        # 传掩码或空字符串不得清空原 Key
        update_engine_config("openai_compat", {"api_key": updated["api_key_masked"]})
        raw = load_engine_settings()
        assert raw["engines"]["openai_compat"]["api_key"] == "sk-test-secret-1234"

        set_active_engine("local_http")
        assert load_engine_settings()["active_engine"] == "local_http"

    def test_engines_api_endpoints(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config, "ENGINE_SETTINGS_FILE", tmp_path / "engine_settings.json")

        r_list = client.get("/api/engines")
        assert r_list.status_code == 200
        assert r_list.json()["active_engine"] == "edge"

        r_bad = client.post("/api/engines/active", json={"engine_id": "missing"})
        assert r_bad.status_code == 400

        r_set = client.post("/api/engines/active", json={"engine_id": "openai_compat"})
        assert r_set.status_code == 200
        assert r_set.json()["active_engine"] == "openai_compat"

        r_cfg = client.post(
            "/api/engines/openai_compat/config",
            json={"base_url": "http://127.0.0.1:9999/v1", "api_key": "sk-abc-9999"},
        )
        assert r_cfg.status_code == 200
        assert "api_key" not in r_cfg.json()["config"]
        assert r_cfg.json()["config"]["has_api_key"] is True

        r_health_404 = client.post("/api/engines/nonexistent/health")
        assert r_health_404.status_code == 404


class TestLocalEnginePayload:
    def test_payload_presets(self, tmp_path):
        ref = tmp_path / "ref.wav"
        p_idx = _build_local_payload("indextts", "你好", "v1", 1.1, ref, "参考文本")
        assert p_idx["text"] == "你好"
        assert p_idx["reference_audio"] == str(ref)
        assert p_idx["reference_text"] == "参考文本"

        p_cosy = _build_local_payload("cosyvoice", "你好", "v1", 1.0, ref, "参考文本")
        assert p_cosy["tts_text"] == "你好"
        assert p_cosy["prompt_wav"] == str(ref)
        assert p_cosy["prompt_text"] == "参考文本"


class TestVoiceCloningManagerAndApi:
    def test_create_list_delete_cloned_voice(self, tmp_path, monkeypatch):
        clone_dir = tmp_path / "cloned_voices"
        monkeypatch.setattr(config, "CLONED_VOICES_DIR", clone_dir)
        monkeypatch.setattr(config, "CLONED_VOICES_INDEX_FILE", clone_dir / "index.json")

        def fake_preprocess(src: Path, dest: Path) -> Path:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"RIFFfakewav")
            return dest

        monkeypatch.setattr(voice_cloning, "preprocess_reference_audio", fake_preprocess)
        monkeypatch.setattr(voice_cloning, "probe_duration_ms", lambda p: 8200)

        resp = client.post(
            "/api/cloned-voices",
            data={"name": "王总讲解音", "gender": "male", "prompt_text": "大家好"},
            files={"file": ("sample.wav", b"dummy-audio", "audio/wav")},
        )
        assert resp.status_code == 200
        voice = resp.json()["voice"]
        assert voice["name"] == "王总讲解音"
        assert voice["duration_ms"] == 8200
        assert voice["cloned"] is True

        lst = client.get("/api/cloned-voices").json()
        assert lst["total"] == 1
        assert lst["voices"][0]["id"] == voice["id"]

        sample_resp = client.get(f"/api/cloned-voices/{voice['id']}/sample")
        assert sample_resp.status_code == 200

        del_resp = client.delete(f"/api/cloned-voices/{voice['id']}")
        assert del_resp.status_code == 200
        assert client.get("/api/cloned-voices").json()["total"] == 0

    def test_reject_invalid_extension_and_empty_name(self, tmp_path, monkeypatch):
        clone_dir = tmp_path / "cloned_voices"
        monkeypatch.setattr(config, "CLONED_VOICES_DIR", clone_dir)
        monkeypatch.setattr(config, "CLONED_VOICES_INDEX_FILE", clone_dir / "index.json")

        r_ext = client.post(
            "/api/cloned-voices",
            data={"name": "bad"},
            files={"file": ("bad.txt", b"hello", "text/plain")},
        )
        assert r_ext.status_code == 400


class TestV30FrontendAndReleaseWiring:
    def test_frontend_and_docs_synced_300(self):
        html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        css = (ROOT / "frontend" / "styles.css").read_text(encoding="utf-8")
        js = (ROOT / "frontend" / "engines.js").read_text(encoding="utf-8")

        for hook in (
            'id="enginePillBtn"',
            'id="engineModal"',
            'id="cloneUploadForm"',
            'src="/engines.js?v=3.1.0"',
            'src="/app.js?v=3.1.0"',
        ):
            assert hook in html, f"frontend/index.html 缺少 {hook}"

        assert ".engine-modal" in css
        assert ".clone-form" in css
        assert "/api/engines/active" in js
        assert "/api/cloned-voices" in js
        assert config.VERSION == "3.1.0"
        assert app.version == "3.1.0"
        assert client.get("/engines.js").status_code == 200
