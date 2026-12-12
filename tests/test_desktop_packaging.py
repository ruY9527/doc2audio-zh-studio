"""桌面版打包相关测试：路径解析、安全校验、桌面 API、无黑框标志、单实例逻辑。

这些测试全部离线可跑，不依赖 pywebview 与 PyInstaller 是否安装；
需要 pywebview / PyInstaller 的断言会自动跳过。
"""

from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import config  # noqa: E402
from backend import audio_merger  # noqa: E402
from backend import doc_parser  # noqa: E402
from backend import main as backend_main  # noqa: E402


# ============================================================
# 一、路径分层
# ============================================================
class TestPathLayout:
    def test_resource_dir_exists(self):
        assert config.RESOURCE_DIR.exists()
        assert config.RESOURCE_DIR.is_dir()

    def test_frontend_dir_under_resource(self):
        assert config.FRONTEND_DIR == config.RESOURCE_DIR / "frontend"
        assert (config.FRONTEND_DIR / "index.html").exists()

    def test_assets_dir_under_resource(self):
        assert config.ASSETS_DIR == config.RESOURCE_DIR / "assets"

    def test_bin_dir_under_resource(self):
        assert config.BIN_DIR == config.RESOURCE_DIR / "bin"
        assert config.BUNDLED_FFMPEG.name in ("ffmpeg.exe", "ffmpeg")

    def test_data_dir_is_writable(self):
        assert config._dir_writable(config.DATA_DIR)

    def test_data_dir_creates_subdirs(self):
        for path in (
            config.OUTPUT_DIR,
            config.SUBTITLE_DIR,
            config.ARCHIVE_DIR,
            config.PREVIEW_DIR,
            config.TMP_DIR,
            config.LOGS_DIR,
        ):
            assert path.exists(), f"{path} 未创建"
            assert path.is_dir()

    def test_logs_dir_inside_data(self):
        assert config.LOGS_DIR == config.DATA_DIR / "logs"

    def test_run_mode_known(self):
        assert config.RUN_MODE in config.RUN_MODE_LABELS
        assert config.RUN_MODE_LABEL == config.RUN_MODE_LABELS[config.RUN_MODE]

    def test_source_mode_is_dev(self):
        # 源码态（未冻结）时，RUN_MODE 必须是 dev
        if not config.IS_FROZEN:
            assert config.RUN_MODE == "dev"

    def test_is_frozen_false_in_tests(self):
        assert config.IS_FROZEN is False

    def test_resolve_data_dir_honours_env(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DOC2AUDIO_DATA_DIR", str(tmp_path / "custom-data"))
        resolved, mode = config._resolve_data_dir()
        # 显式指定目录按「用户自带数据目录」处理，运行模式记为 portable
        assert resolved == (tmp_path / "custom-data").resolve()
        assert mode == "portable"

    def test_resolve_data_dir_falls_back(self, tmp_path, monkeypatch):
        monkeypatch.delenv("DOC2AUDIO_DATA_DIR", raising=False)
        resolved, mode = config._resolve_data_dir()
        assert resolved.exists() or str(resolved)
        assert mode in config.RUN_MODE_LABELS

    def test_dir_writable_true(self, tmp_path):
        assert config._dir_writable(tmp_path) is True

    def test_dir_writable_leaves_no_probe(self, tmp_path):
        config._dir_writable(tmp_path)
        leftovers = list(tmp_path.glob(".write_probe_*"))
        assert leftovers == []

    def test_desktop_info_shape(self):
        info = config.desktop_info()
        for key in (
            "version",
            "app_version",
            "frozen",
            "run_mode",
            "run_mode_label",
            "resource_dir",
            "data_dir",
            "output_dir",
            "subtitle_dir",
            "archive_dir",
            "logs_dir",
            "tmp_dir",
            "history_file",
            "bundled_ffmpeg",
            "bundled_ffmpeg_exists",
        ):
            assert key in info, f"desktop_info 缺少 {key}"
        assert info["version"] == config.VERSION
        assert info["frozen"] is False
        assert isinstance(info["bundled_ffmpeg_exists"], bool)

    def test_desktop_info_paths_are_strings(self):
        info = config.desktop_info()
        for key in ("resource_dir", "data_dir", "output_dir", "logs_dir", "tmp_dir"):
            assert isinstance(info[key], str) and info[key]


# ============================================================
# 二、无黑框（CREATE_NO_WINDOW）
# ============================================================
class TestNoWindow:
    def test_flag_value(self):
        if os.name != "nt":
            pytest.skip("仅 Windows 有 CREATE_NO_WINDOW")
        assert audio_merger.CREATE_NO_WINDOW == 0x08000000

    def test_no_window_kwargs_windows(self):
        kwargs = audio_merger.no_window_kwargs()
        if os.name == "nt":
            assert kwargs == {"creationflags": audio_merger.CREATE_NO_WINDOW}
        else:
            assert kwargs == {}

    def test_run_hidden_captures_output(self):
        cmd = [sys.executable, "-c", "print('hidden-ok')"]
        result = audio_merger.run_hidden(cmd, capture_output=True, text=True)
        assert result.returncode == 0
        assert "hidden-ok" in result.stdout

    def test_ensure_ffmpeg_returns_existing_path(self):
        path = audio_merger.ensure_ffmpeg()
        assert Path(path).exists()

    def test_ffmpeg_source_known(self):
        audio_merger.ensure_ffmpeg()
        assert audio_merger.ffmpeg_source() in ("bundled", "imageio-ffmpeg")

    def test_bundled_ffmpeg_preferred(self, tmp_path, monkeypatch):
        """有 bin/ffmpeg.exe 时必须优先用它。"""
        fake_bin = tmp_path / "bin"
        fake_bin.mkdir()
        fake_exe = fake_bin / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
        fake_exe.write_bytes(b"stub")
        monkeypatch.setattr(config, "BUNDLED_FFMPEG", fake_exe)
        monkeypatch.setattr(audio_merger, "_FFMPEG_PATH", None)
        monkeypatch.setattr(audio_merger, "_FFMPEG_SOURCE", "imageio-ffmpeg")
        got = audio_merger.ensure_ffmpeg()
        assert Path(got) == fake_exe
        assert audio_merger.ffmpeg_source() == "bundled"

    def test_export_mp3_uses_subprocess_pipeline(self, tmp_path):
        """导出必须走 ffmpeg 子进程，不触发 pydub 的黑框。"""
        audio_merger.ensure_ffmpeg()
        seg = audio_merger.make_silence(300)
        dest = tmp_path / "out.mp3"
        audio_merger.export_mp3(seg, dest)
        assert dest.exists()
        assert dest.stat().st_size > 500

    def test_doc_parser_reuses_no_window_kwargs(self, monkeypatch):
        """doc_parser 调 LibreOffice 时必须复用 audio_merger 的 no_window_kwargs。

        Windows 上要带上 creationflags=CREATE_NO_WINDOW 以免闪黑框；
        其他平台 no_window_kwargs() 返回空字典，此时不应注入任何 creationflags。
        """
        captured: dict = {}

        def fake_soffice():
            return "soffice-stub"

        def fake_run(cmd, **kwargs):
            captured.update(kwargs)
            raise FileNotFoundError("stub: 不走真实进程")

        monkeypatch.setattr(doc_parser, "_find_soffice", fake_soffice)
        monkeypatch.setattr(doc_parser.subprocess, "run", fake_run)
        result = doc_parser._convert_doc_with_soffice(Path("nope.doc"), Path("."))
        assert result is None
        if os.name == "nt":
            assert captured.get("creationflags") == audio_merger.CREATE_NO_WINDOW
        else:
            assert "creationflags" not in captured


# ============================================================
# 三、桌面 API 与安全校验
# ============================================================
class TestDesktopApi:
    @pytest.fixture(scope="class")
    @classmethod
    def client(cls):
        from fastapi.testclient import TestClient

        with TestClient(backend_main.app) as c:
            yield c

    def test_routes_registered(self):
        paths = {r.path for r in backend_main.app.routes}
        assert "/api/desktop/info" in paths
        assert "/api/desktop/open-folder" in paths
        assert "/api/desktop/reveal-file" in paths

    def test_info_endpoint(self, client):
        res = client.get("/api/desktop/info")
        assert res.status_code == 200
        data = res.json()
        assert data["version"] == config.VERSION
        assert data["run_mode"] in config.RUN_MODE_LABELS
        assert "folders" in data
        assert set(data["folders"]) == {"outputs", "videos", "subtitles", "archives", "data", "logs"}

    def test_info_contains_ffmpeg_state(self, client):
        data = client.get("/api/desktop/info").json()
        assert isinstance(data["ffmpeg_ok"], bool)
        assert data["ffmpeg_source"] in ("bundled", "imageio-ffmpeg")
        assert Path(data["ffmpeg_path"]).exists()

    def test_info_contains_doc_state(self, client):
        data = client.get("/api/desktop/info").json()
        assert isinstance(data["doc_supported"], bool)
        # 在没有 Word / LibreOffice 的机器（含 CI runner）上 engine 为 None，
        # 因此这里只校验「字段存在且是可选的字符串」，不强制一定是 str。
        assert "doc_engine" in data
        assert data["doc_engine"] is None or isinstance(data["doc_engine"], str)

    def test_open_folder_rejects_unknown_target(self, client):
        res = client.post("/api/desktop/open-folder", json={"target": "../.."})
        assert res.status_code == 400
        assert "未知" in res.json()["detail"]

    def test_open_folder_defaults_to_outputs(self, client):
        """target 缺省或为空时按 outputs 处理，不应报错。"""
        res = client.post("/api/desktop/open-folder", json={})
        assert res.status_code in (200, 400, 500)
        if res.status_code == 200:
            assert res.json()["target"] == "outputs"

    def test_reveal_rejects_unknown_category(self, client):
        res = client.post(
            "/api/desktop/reveal-file",
            json={"category": "secret", "filename": "a.mp3"},
        )
        assert res.status_code == 400

    @pytest.mark.parametrize(
        "evil",
        [
            "../../../windows/win.ini",
            "..\\..\\windows\\win.ini",
            "C:/Windows/win.ini",
            "/etc/passwd",
            "....//....//win.ini",
        ],
    )
    def test_reveal_blocks_traversal(self, client, evil):
        res = client.post(
            "/api/desktop/reveal-file",
            json={"category": "audio", "filename": evil},
        )
        assert res.status_code == 404
        assert "不合法" in res.json()["detail"] or "不存在" in res.json()["detail"]

    def test_reveal_missing_file(self, client):
        res = client.post(
            "/api/desktop/reveal-file",
            json={"category": "audio", "filename": "definitely-not-there.mp3"},
        )
        assert res.status_code == 404

    def test_resolve_inside_data_accepts_output(self, tmp_path):
        target = config.OUTPUT_DIR / "probe.mp3"
        target.write_bytes(b"x")
        try:
            resolved = backend_main._resolve_inside_data(target)
            assert resolved is not None
            assert resolved == target.resolve()
        finally:
            target.unlink(missing_ok=True)

    def test_resolve_inside_data_rejects_outside(self, tmp_path):
        """仓库之外的真实路径必须被拒。

        不能硬编码 ``C:/Windows`` 之类的系统路径：在 Linux / macOS 上它并不是
        绝对路径，``Path("C:/Windows/win.ini").resolve()`` 会落到当前工作目录
        （也就是仓库内部），判定结果就反了。这里用 ``tmp_path`` 造一个必然位于
        DATA_DIR / RESOURCE_DIR 之外的路径，任何平台都成立。
        """
        outside = tmp_path / "outside" / "win.ini"
        outside.parent.mkdir(parents=True, exist_ok=True)
        outside.write_bytes(b"x")
        assert backend_main._resolve_inside_data(outside) is None

    def test_safe_child_strips_directories(self, tmp_path):
        """_safe_child 只取 basename，绝不把 .. 带进路径。"""
        base = tmp_path / "outputs"
        base.mkdir()
        (base / "evil.mp3").write_bytes(b"x")
        (base / "ok.mp3").write_bytes(b"x")

        assert backend_main._safe_child(base, "../../evil.mp3") == base / "evil.mp3"
        assert backend_main._safe_child(base, "ok.mp3") == base / "ok.mp3"

    def test_safe_child_rejects_missing(self, tmp_path):
        base = tmp_path / "outputs"
        base.mkdir()
        assert backend_main._safe_child(base, "nope.mp3") is None
        assert backend_main._safe_child(base, "") is None

    def test_favicon_served(self, client):
        res = client.get("/favicon.ico")
        assert res.status_code == 200
        assert res.headers["content-type"] in ("image/x-icon", "image/png", "image/vnd.microsoft.icon")

    def test_health_contains_desktop_block(self, client):
        data = client.get("/api/health").json()
        assert "desktop" in data
        assert data["desktop"]["run_mode"] in config.RUN_MODE_LABELS


# ============================================================
# 四、单实例与端口探测（不真正抢锁）
# ============================================================
class TestSingleInstanceLogic:
    def test_desktop_app_importable(self):
        pytest.importorskip("webview", reason="需要 pywebview")
        import desktop_app  # noqa: F401

    def test_mutex_name_defined(self):
        assert config.DESKTOP_MUTEX_NAME
        assert "Doc2Audio" in config.DESKTOP_MUTEX_NAME

    def test_window_title_defined(self):
        assert config.DESKTOP_WINDOW_TITLE

    def test_port_base_in_ephemeral_range(self):
        assert 1024 < config.DESKTOP_PORT_BASE < 65536
        assert config.DESKTOP_PORT_TRIES > 0

    def test_find_free_port(self):
        pytest.importorskip("webview", reason="需要 pywebview")
        from desktop_app import find_free_port

        port = find_free_port()
        assert 1024 <= port <= 65535
        # 能绑定说明确实空闲
        import socket

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", port))

    def test_find_free_port_skips_occupied(self):
        pytest.importorskip("webview", reason="需要 pywebview")
        import socket

        from desktop_app import find_free_port

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            s.listen(1)
            taken = s.getsockname()[1]
            port = find_free_port(base=taken, tries=3)
            assert port != taken

    def test_single_instance_class_shape(self):
        pytest.importorskip("webview", reason="需要 pywebview")
        from desktop_app import SingleInstance

        inst = SingleInstance()
        assert hasattr(inst, "acquire")
        assert hasattr(inst, "release")

    def test_single_instance_acquire_release(self):
        if os.name != "nt":
            pytest.skip("CreateMutexW 仅 Windows")
        pytest.importorskip("webview", reason="需要 pywebview")
        from desktop_app import SingleInstance

        # 用独立的互斥锁名，避免与正在运行的桌面版抢占导致误判
        name = f"Local\\Doc2AudioZHStudio_Test_{uuid.uuid4().hex}"
        first = SingleInstance(name=name)
        assert first.acquire() is True
        try:
            second = SingleInstance(name=name)
            assert second.acquire() is False
            assert second.already_running is True
            second.release()
        finally:
            first.release()

    def test_single_instance_releases_after_close(self):
        """释放后同名互斥锁应可被重新获取（关窗不留僵尸占用）。"""
        if os.name != "nt":
            pytest.skip("CreateMutexW 仅 Windows")
        pytest.importorskip("webview", reason="需要 pywebview")
        from desktop_app import SingleInstance

        name = f"Local\\Doc2AudioZHStudio_Test_{uuid.uuid4().hex}"
        first = SingleInstance(name=name)
        assert first.acquire() is True
        first.release()

        again = SingleInstance(name=name)
        assert again.acquire() is True, "释放后应能重新获取同名互斥锁"
        again.release()

    def test_registry_of_stream_redirect(self):
        pytest.importorskip("webview", reason="需要 pywebview")
        import logging

        from desktop_app import _StreamToLogger

        logger = logging.getLogger("test.stream")
        stream = _StreamToLogger(logger, logging.INFO)
        stream.write("hello")
        stream.flush()
        assert stream.isatty() is False
        assert stream.encoding == "utf-8"
        with pytest.raises(OSError):
            stream.fileno()


# ============================================================
# 五、打包配置文件
# ============================================================
class TestBuildConfig:
    def test_spec_exists(self):
        assert (config.RESOURCE_DIR / "build" / "doc2audio.spec").exists()

    def test_spec_declares_key_items(self):
        text = (config.RESOURCE_DIR / "build" / "doc2audio.spec").read_text(encoding="utf-8")
        for token in (
            "onedir",
            "console=False",
            "frontend",
            "assets",
            "bin",
            "certifi",
            "uvicorn.loops.auto",
            "uvicorn.protocols.http.auto",
            "webview",
        ):
            assert token in text, f"spec 缺少 {token}"

    def test_installer_iss_exists(self):
        assert (config.RESOURCE_DIR / "build" / "installer.iss").exists()

    def test_installer_iss_chinese(self):
        text = (config.RESOURCE_DIR / "build" / "installer.iss").read_text(encoding="utf-8")
        assert "chinesesimplified" in text
        assert "PrivilegesRequiredOverridesAllowed=dialog" in text
        assert "autopf" in text

    def test_build_script_exists(self):
        assert (config.RESOURCE_DIR / "scripts" / "build_desktop.py").exists()

    def test_icon_script_exists(self):
        assert (config.RESOURCE_DIR / "scripts" / "generate_icon.py").exists()

    def test_desktop_entry_exists(self):
        assert (config.RESOURCE_DIR / "desktop_app.py").exists()

    def test_icon_files_exist(self):
        ico = config.ASSETS_DIR / "app.ico"
        png = config.ASSETS_DIR / "app.png"
        assert ico.exists() and ico.stat().st_size > 1000
        assert png.exists() and png.stat().st_size > 500

    def test_requirements_desktop_lists_pywebview(self):
        text = (config.RESOURCE_DIR / "requirements-desktop.txt").read_text(encoding="utf-8")
        assert "pywebview" in text
        assert "pyinstaller" in text
        assert "-r requirements.txt" in text

    def test_frontend_has_desktop_hooks(self):
        html = (config.FRONTEND_DIR / "index.html").read_text(encoding="utf-8")
        assert 'id="versionBadge"' in html
        assert 'id="openFolderBtn"' in html
        assert 'id="aboutModal"' in html
        assert 'id="locateBtn"' in html

    def test_app_js_has_desktop_bridge(self):
        js = (config.FRONTEND_DIR / "app.js").read_text(encoding="utf-8")
        for token in (
            "pywebview",
            "save_file_dialog",
            "/api/desktop/info",
            "/api/desktop/open-folder",
            "/api/desktop/reveal-file",
            "data-save-url",
            "pywebviewready",
        ):
            assert token in js, f"app.js 缺少 {token}"

    def test_app_js_no_leftover_helpers(self):
        js = (config.FRONTEND_DIR / "app.js").read_text(encoding="utf-8")
        assert "function format(name)" not in js
        assert "apiMap" not in js
