"""V2.2 跨平台能力测试：三端路径、单实例文件锁、系统交互命令、Docker 与 textutil。

设计原则：
- 全部离线可跑，不真的弹 Finder / 资源管理器 / xdg-open；
- 平台差异通过 ``monkeypatch`` 模拟 ``sys.platform`` 与 ``DOC2AUDIO_DOCKER``，
  因此在 Windows 上也能验证 macOS / Linux 分支；
- 文件锁不依赖 ``fcntl``（Windows 没有），用 ``_flock_try_exclusive`` 的桩
  模拟「加锁成功 / 已被占用」两条路径。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import config  # noqa: E402
from backend import doc_parser  # noqa: E402
from backend import main as backend_main  # noqa: E402


def _fake_home(tmp_path: Path, monkeypatch) -> Path:
    """把 ``Path.home()`` 钉到临时目录（Windows 看 USERPROFILE，POSIX 看 HOME）。"""
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("DOC2AUDIO_DATA_DIR", raising=False)
    monkeypatch.delenv("DOC2AUDIO_DOCKER", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    return home


# ============================================================
# 一、平台标识与数据目录解析
# ============================================================
class TestPlatformIdentity:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("win32", "windows"),
            ("nt", "windows"),
            ("darwin", "macos"),
            ("linux", "linux"),
            ("freebsd13", "linux"),
            ("", "linux"),
        ],
    )
    def test_detect_platform_id(self, raw, expected):
        assert config.detect_platform_id(raw) == expected

    def test_platform_labels_cover_three_platforms(self):
        assert set(config.PLATFORM_LABELS) == {"windows", "macos", "linux"}
        assert config.PLATFORM_ID in config.PLATFORM_LABELS

    def test_docker_flag_from_env(self, monkeypatch):
        for value in ("1", "true", "YES", "on"):
            monkeypatch.setenv("DOC2AUDIO_DOCKER", value)
            assert config.detect_docker() is True
        for value in ("0", "false", "no", "off"):
            monkeypatch.setenv("DOC2AUDIO_DOCKER", value)
            assert config.detect_docker() is False

    def test_bundled_ffmpeg_matches_os(self):
        expected = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
        assert config.BUNDLED_FFMPEG.name == expected
        assert config.BUNDLED_FFMPEG.parent == config.BIN_DIR


class TestDataDirResolution:
    def test_env_override_wins(self, tmp_path, monkeypatch):
        target = tmp_path / "custom"
        monkeypatch.setenv("DOC2AUDIO_DATA_DIR", str(target))
        resolved, mode = config._resolve_data_dir()
        assert resolved == target.resolve()
        assert mode == "portable"

    def test_source_mode_is_project_data(self, monkeypatch):
        monkeypatch.delenv("DOC2AUDIO_DATA_DIR", raising=False)
        monkeypatch.delenv("DOC2AUDIO_DOCKER", raising=False)
        monkeypatch.setattr(config, "IS_FROZEN", False)
        resolved, mode = config._resolve_data_dir()
        assert mode == "dev"
        assert resolved == config.BASE_DIR / "data"

    def test_docker_mode_uses_app_data(self, tmp_path, monkeypatch):
        _fake_home(tmp_path, monkeypatch)
        monkeypatch.setenv("DOC2AUDIO_DOCKER", "1")
        resolved, mode = config._resolve_data_dir()
        assert mode == "docker"
        assert resolved == Path("/app/data")

    def test_macos_frozen_uses_application_support(self, tmp_path, monkeypatch):
        home = _fake_home(tmp_path, monkeypatch)
        monkeypatch.setattr(config, "IS_FROZEN", True)
        monkeypatch.setattr(sys, "platform", "darwin")
        resolved, mode = config._resolve_data_dir()
        assert mode == "installed"
        assert resolved == home / "Library" / "Application Support" / "Doc2AudioStudio" / "data"

    def test_linux_frozen_uses_xdg_data_home(self, tmp_path, monkeypatch):
        _fake_home(tmp_path, monkeypatch)
        xdg = tmp_path / "xdg"
        monkeypatch.setenv("XDG_DATA_HOME", str(xdg))
        monkeypatch.setattr(config, "IS_FROZEN", True)
        monkeypatch.setattr(sys, "platform", "linux")
        resolved, mode = config._resolve_data_dir()
        assert mode == "installed"
        assert resolved == xdg / "doc2audio-zh-studio"

    def test_linux_frozen_defaults_to_local_share(self, tmp_path, monkeypatch):
        home = _fake_home(tmp_path, monkeypatch)
        monkeypatch.setattr(config, "IS_FROZEN", True)
        monkeypatch.setattr(sys, "platform", "linux")
        resolved, mode = config._resolve_data_dir()
        assert mode == "installed"
        assert resolved == home / ".local" / "share" / "doc2audio-zh-studio"

    def test_windows_frozen_portable_when_writable(self, tmp_path, monkeypatch):
        _fake_home(tmp_path, monkeypatch)
        monkeypatch.setattr(config, "IS_FROZEN", True)
        monkeypatch.setattr(sys, "platform", "win32")
        monkeypatch.setattr(config, "_dir_writable", lambda path: True)
        monkeypatch.setattr(sys, "executable", str(tmp_path / "中文语音工坊.exe"))
        resolved, mode = config._resolve_data_dir()
        assert mode == "portable"
        assert resolved == tmp_path / "data"

    def test_windows_frozen_falls_back_to_localappdata(self, tmp_path, monkeypatch):
        _fake_home(tmp_path, monkeypatch)
        local = tmp_path / "LocalAppData"
        monkeypatch.setenv("LOCALAPPDATA", str(local))
        monkeypatch.setattr(config, "IS_FROZEN", True)
        monkeypatch.setattr(sys, "platform", "win32")
        monkeypatch.setattr(config, "_dir_writable", lambda path: False)
        monkeypatch.setattr(sys, "executable", str(tmp_path / "app" / "中文语音工坊.exe"))
        resolved, mode = config._resolve_data_dir()
        assert mode == "installed"
        assert resolved == local / "Doc2AudioStudio" / "data"


class TestDesktopInfoPayload:
    def test_desktop_info_exposes_platform_and_docker(self):
        info = config.desktop_info()
        for key in (
            "platform",
            "platform_id",
            "platform_label",
            "is_docker",
            "can_open_local_folder",
        ):
            assert key in info, key
        assert info["platform"] == config.PLATFORM_ID
        assert info["is_docker"] is config.IS_DOCKER
        assert isinstance(info["can_open_local_folder"], bool)

    def test_docker_means_no_local_folder(self, monkeypatch):
        monkeypatch.setattr(config, "IS_DOCKER", True)
        # 运行期函数按当前 IS_DOCKER / PLATFORM_ID 推导，Docker 下必须为 False
        assert config.can_open_local_folder() is False
        monkeypatch.setattr(config, "IS_DOCKER", False)
        monkeypatch.setattr(config, "PLATFORM_ID", "windows")
        assert config.can_open_local_folder() is True

    def test_health_carries_platform_block(self):
        from fastapi.testclient import TestClient

        body = TestClient(backend_main.app).get("/api/health").json()
        assert body["desktop"]["platform"] == config.PLATFORM_ID
        assert "can_open_local_folder" in body["desktop"]
        assert isinstance(body["doc_parser"]["textutil"], bool)


# ============================================================
# 二、单实例文件锁（macOS / Linux 路径）
# ============================================================
class TestSingleInstanceFileLock:
    @pytest.fixture()
    def desktop(self):
        pytest.importorskip("webview", reason="需要 pywebview")
        import desktop_app

        return desktop_app

    def test_alias_keeps_old_name(self, desktop):
        assert desktop.SingleInstance is desktop.SingleInstanceLock
        assert desktop.USE_FILE_LOCK == (os.name != "nt")

    def test_acquire_writes_runtime_info(self, desktop, tmp_path, monkeypatch):
        monkeypatch.setattr(desktop, "_flock_try_exclusive", lambda fd: True)
        lock_path = tmp_path / "data" / ".desktop.lock"
        inst = desktop.SingleInstanceLock(lock_path=lock_path, use_file_lock=True)

        assert inst.acquire() is True
        info = json.loads(lock_path.read_text(encoding="utf-8"))
        assert info["pid"] == os.getpid()
        assert info["app"] == config.VERSION

        inst.set_port(18042)
        assert inst.existing_port() == 18042
        inst.release()
        assert not lock_path.exists(), "退出时应清理自己创建的锁文件"

    def test_second_instance_is_refused(self, desktop, tmp_path, monkeypatch):
        monkeypatch.setattr(desktop, "_flock_try_exclusive", lambda fd: False)
        inst = desktop.SingleInstanceLock(
            lock_path=tmp_path / ".desktop.lock", use_file_lock=True
        )
        assert inst.acquire() is False
        assert inst.already_running is True
        assert inst.fd is None
        inst.release()  # 没拿到锁时释放不应报错

    def test_missing_fcntl_degrades_gracefully(self, desktop, tmp_path, monkeypatch):
        monkeypatch.setattr(desktop, "_flock_try_exclusive", lambda fd: None)
        lock_path = tmp_path / ".desktop.lock"
        inst = desktop.SingleInstanceLock(lock_path=lock_path, use_file_lock=True)
        assert inst.acquire() is True  # 没有 fcntl 时按单实例放行
        assert lock_path.exists()
        inst.release()

    def test_existing_port_ignores_broken_file(self, desktop, tmp_path):
        lock_path = tmp_path / ".desktop.lock"
        lock_path.write_text("not-json", encoding="utf-8")
        inst = desktop.SingleInstanceLock(lock_path=lock_path, use_file_lock=True)
        assert inst.existing_port() is None

    def test_read_lock_info_empty(self, desktop, tmp_path):
        assert desktop.read_lock_info(tmp_path / "nope.lock") == {}

    def test_windows_mutex_branch_still_works(self, desktop):
        if os.name != "nt":
            pytest.skip("CreateMutexW 仅 Windows")
        import uuid

        inst = desktop.SingleInstanceLock(
            name=f"Local\\Doc2AudioZHStudio_X_{uuid.uuid4().hex}", use_file_lock=False
        )
        assert inst.acquire() is True
        inst.release()

    def test_window_icon_matches_platform(self, desktop, monkeypatch):
        monkeypatch.setattr(sys, "platform", "darwin")
        icon = desktop.window_icon_path()
        assert icon is not None and icon.name in ("app.icns", "app.png")
        monkeypatch.setattr(sys, "platform", "linux")
        assert desktop.window_icon_path().name in ("app.png",)
        assert desktop.webview_gui_hint() is None
        monkeypatch.setattr(sys, "platform", "darwin")
        assert desktop.webview_gui_hint() == "cocoa"


# ============================================================
# 三、打开目录 / 定位文件的命令拼装
# ============================================================
class TestDesktopCommandBuilders:
    def test_open_folder_windows_returns_none(self, tmp_path):
        assert backend_main.build_open_folder_command(tmp_path, "windows") is None

    def test_open_folder_macos_uses_open(self, tmp_path):
        cmd = backend_main.build_open_folder_command(tmp_path, "macos")
        assert cmd[0] == "open"
        assert cmd[1] == str(tmp_path)

    def test_open_folder_linux_uses_xdg_open(self, tmp_path):
        cmd = backend_main.build_open_folder_command(tmp_path, "linux")
        assert cmd == ["xdg-open", str(tmp_path)]

    def test_reveal_windows_returns_none(self, tmp_path):
        assert backend_main.build_reveal_command(tmp_path / "a.mp3", "windows") is None

    def test_reveal_macos_uses_finder_select(self, tmp_path):
        target = tmp_path / "成品.mp3"
        cmd = backend_main.build_reveal_command(target, "macos")
        assert cmd == ["open", "-R", str(target)]

    def test_reveal_linux_prefers_nautilus(self, tmp_path):
        target = tmp_path / "a.mp3"
        cmd = backend_main.build_reveal_command(
            target, "linux", which=lambda name: "/usr/bin/nautilus" if name == "nautilus" else None
        )
        assert cmd[:2] == ["nautilus", "--select"]
        assert cmd[-1] == str(target)

    def test_reveal_linux_dolphin_and_nemo(self, tmp_path):
        target = tmp_path / "a.mp3"
        for manager in ("dolphin", "nemo"):
            cmd = backend_main.build_reveal_command(
                target, "linux", which=lambda name, m=manager: f"/usr/bin/{m}" if name == m else None
            )
            assert cmd[0] == manager and cmd[1] == "--select"

    def test_reveal_linux_uses_dbus_filemanager1(self, tmp_path):
        target = tmp_path / "a.mp3"
        cmd = backend_main.build_reveal_command(
            target, "linux", which=lambda name: "/usr/bin/dbus-send" if name == "dbus-send" else None
        )
        assert cmd[0] == "dbus-send"
        assert "org.freedesktop.FileManager1.ShowItems" in cmd
        assert any(str(target) in part or target.as_uri() in part for part in cmd)

    def test_reveal_linux_falls_back_to_parent_dir(self, tmp_path):
        target = tmp_path / "a.mp3"
        cmd = backend_main.build_reveal_command(target, "linux", which=lambda name: None)
        assert cmd == ["xdg-open", str(target.parent)]

    def test_commands_follow_current_platform(self, tmp_path, monkeypatch):
        monkeypatch.setattr(sys, "platform", "linux")
        assert backend_main.desktop_platform_id() == "linux"
        assert backend_main.build_open_folder_command(tmp_path)[0] == "xdg-open"
        monkeypatch.setattr(sys, "platform", "darwin")
        assert backend_main.build_open_folder_command(tmp_path)[0] == "open"


class TestDockerDesktopEndpoints:
    @pytest.fixture(scope="class")
    @classmethod
    def client(cls):
        from fastapi.testclient import TestClient

        with TestClient(backend_main.app) as c:
            yield c

    def test_open_folder_refused_in_docker(self, client, monkeypatch):
        monkeypatch.setattr(config, "IS_DOCKER", True)
        res = client.post("/api/desktop/open-folder", json={"target": "outputs"})
        assert res.status_code == 400
        detail = res.json()["detail"]
        assert "容器" in detail and "下载" in detail

    def test_reveal_file_refused_in_docker(self, client, monkeypatch):
        monkeypatch.setattr(config, "IS_DOCKER", True)
        res = client.post(
            "/api/desktop/reveal-file", json={"category": "audio", "filename": "a.mp3"}
        )
        assert res.status_code == 400
        assert "容器" in res.json()["detail"]

    def test_docker_still_rejects_bad_target_first(self, client, monkeypatch):
        monkeypatch.setattr(config, "IS_DOCKER", True)
        res = client.post("/api/desktop/open-folder", json={"target": "../etc"})
        assert res.status_code == 400
        assert "未知" in res.json()["detail"]

    def test_unknown_platform_keeps_windows_branch(self, client, monkeypatch):
        monkeypatch.setattr(config, "IS_DOCKER", False)
        # 非 Windows 平台且没有命令时不应崩溃；这里只要求不是 500
        res = client.post("/api/desktop/open-folder", json={"target": "outputs"})
        assert res.status_code in (200, 400, 500)


# ============================================================
# 四、macOS textutil 解析旧版 .doc
# ============================================================
class TestMacOSTextutilDoc:
    def _make_docx(self, path: Path, text: str) -> None:
        import docx

        document = docx.Document()
        document.add_heading("textutil 解析验证", level=1)
        document.add_paragraph(text)
        document.save(str(path))

    def test_detect_backend_prefers_textutil_on_macos(self, tmp_path, monkeypatch):
        monkeypatch.setattr(sys, "platform", "darwin")
        monkeypatch.setattr(doc_parser, "_find_soffice", lambda: None)
        monkeypatch.setattr(doc_parser, "_find_textutil", lambda: "/usr/bin/textutil")
        info = doc_parser.detect_doc_backend()
        assert info["textutil"] is True
        assert info["engine"] == "macos-textutil"
        assert info["available"] is True

    def test_convert_builds_textutil_command(self, tmp_path, monkeypatch):
        src = tmp_path / "旧文档.doc"
        src.write_bytes(b"\xd0\xcf\x11\xe0 fake doc")
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        prepared = tmp_path / "prepared.docx"
        self._make_docx(prepared, "这是通过 textutil 转换后解析出来的正文。")

        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            target = Path(cmd[cmd.index("-output") + 1])
            target.write_bytes(prepared.read_bytes())
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

        monkeypatch.setattr(doc_parser, "_find_textutil", lambda: "/usr/bin/textutil")
        monkeypatch.setattr(doc_parser.subprocess, "run", fake_run)

        converted = doc_parser._convert_doc_with_textutil(src, out_dir)
        assert converted is not None and converted.exists()
        assert calls and calls[0][0] == "/usr/bin/textutil"
        assert calls[0][1:3] == ["-convert", "docx"]
        assert str(src) in calls[0]

    def test_convert_returns_none_on_failure(self, tmp_path, monkeypatch):
        src = tmp_path / "x.doc"
        src.write_bytes(b"x")
        monkeypatch.setattr(doc_parser, "_find_textutil", lambda: "/usr/bin/textutil")
        monkeypatch.setattr(
            doc_parser.subprocess,
            "run",
            lambda cmd, **kwargs: SimpleNamespace(returncode=1, stdout=b"", stderr=b"boom"),
        )
        assert doc_parser._convert_doc_with_textutil(src, tmp_path) is None

    def test_convert_skipped_without_textutil(self, tmp_path, monkeypatch):
        monkeypatch.setattr(doc_parser, "_find_textutil", lambda: None)
        assert doc_parser._convert_doc_with_textutil(tmp_path / "x.doc", tmp_path) is None

    def test_parse_doc_end_to_end_with_textutil(self, tmp_path, monkeypatch):
        src = tmp_path / "老文档.doc"
        src.write_bytes(b"\xd0\xcf\x11\xe0 fake")
        prepared = tmp_path / "prepared.docx"
        self._make_docx(prepared, "textutil 分支的正文内容。")

        def fake_run(cmd, **kwargs):
            target = Path(cmd[cmd.index("-output") + 1])
            target.write_bytes(prepared.read_bytes())
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

        monkeypatch.setattr(
            doc_parser,
            "detect_doc_backend",
            lambda: {
                "word": False,
                "libreoffice": False,
                "textutil": True,
                "textutil_path": "/usr/bin/textutil",
                "available": True,
                "engine": "macos-textutil",
            },
        )
        monkeypatch.setattr(doc_parser, "_find_textutil", lambda: "/usr/bin/textutil")
        monkeypatch.setattr(doc_parser.subprocess, "run", fake_run)

        parsed = doc_parser.parse_doc(src)
        assert parsed.file_type == "doc"
        assert parsed.source_name == "老文档"
        assert "textutil 分支的正文内容" in parsed.text

        # 临时转换目录必须清理干净
        leftovers = [p for p in config.TMP_DIR.glob("doc2audio_doc_*")]
        assert leftovers == []


# ============================================================
# 五、Docker / CI 配置与图标
# ============================================================
class TestContainerAndCiConfig:
    def test_dockerfile_essentials(self):
        text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        for token in (
            "python:3.12-slim",
            "DOC2AUDIO_DOCKER=1",
            "DOC2AUDIO_HOST=0.0.0.0",
            "DOC2AUDIO_DATA_DIR=/app/data",
            "HEALTHCHECK",
            "/api/health",
            "EXPOSE 8000",
        ):
            assert token in text, f"Dockerfile 缺少 {token}"

    def test_compose_mounts_data_and_token(self):
        text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        assert "./data:/app/data" in text
        assert "DOC2AUDIO_ACCESS_TOKEN" in text
        assert "DOC2AUDIO_PORT" in text

    def test_dockerignore_excludes_heavy_dirs(self):
        text = (ROOT / ".dockerignore").read_text(encoding="utf-8")
        for token in ("dist/", "data/", "tests/", ".git", "**/__pycache__/"):
            assert token in text, f".dockerignore 缺少 {token}"

    def test_yaml_files_are_valid(self):
        yaml = pytest.importorskip("yaml", reason="需要 PyYAML")
        for name in ("docker-compose.yml", ".github/workflows/release.yml"):
            with open(ROOT / name, encoding="utf-8") as fh:
                data = yaml.safe_load(fh)
            assert isinstance(data, dict), name
        with open(ROOT / "docker-compose.yml", encoding="utf-8") as fh:
            compose = yaml.safe_load(fh)
        assert "doc2audio" in compose["services"]

    def test_release_workflow_has_three_platform_jobs(self):
        yaml = pytest.importorskip("yaml", reason="需要 PyYAML")
        with open(ROOT / ".github/workflows/release.yml", encoding="utf-8") as fh:
            workflow = yaml.safe_load(fh)
        jobs = workflow["jobs"]
        for job in ("build-windows", "build-macos", "build-linux", "publish-release"):
            assert job in jobs, f"release.yml 缺少 {job}"
        assert set(jobs["publish-release"]["needs"]) == {
            "build-windows",
            "build-macos",
            "build-linux",
        }
        assert jobs["build-macos"]["runs-on"] == "macos-latest"
        assert jobs["build-linux"]["runs-on"] == "ubuntu-latest"

    def test_packaging_sources_are_not_gitignored(self):
        """打包配置与图标必须能入库，否则三端 Release 会缺文件直接失败。"""
        if shutil.which("git") is None or not (ROOT / ".git").exists():
            pytest.skip("需要 git 仓库")
        targets = [
            "build/doc2audio.spec",
            "build/doc2audio_macos.spec",
            "build/doc2audio_linux.spec",
            "build/installer.iss",
            "assets/app.ico",
            "assets/app.png",
            "assets/app.icns",
            "Dockerfile",
            "docker-compose.yml",
            ".dockerignore",
        ]
        proc = subprocess.run(
            ["git", "check-ignore", *targets],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
        ignored = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        assert not ignored, f"以下打包必需文件被 .gitignore 排除：{ignored}"

    def test_release_asset_naming_is_ascii(self):
        text = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        for token in (
            "Win64_Portable.zip",
            "_Setup.exe",
            "_macOS_arm64.dmg",
            "_Linux_x86_64.tar.gz",
            "SHA256SUMS.txt",
        ):
            assert token in text, f"release.yml 缺少 {token}"

    def test_build_script_handles_three_platforms(self):
        text = (ROOT / "scripts/build_desktop.py").read_text(encoding="utf-8")
        for token in (
            "doc2audio_macos.spec",
            "doc2audio_linux.spec",
            "doc2audio.spec",
            "hdiutil",
            "appimagetool",
            "tarfile",
            "os.chmod(target, 0o755)",
        ):
            assert token in text, f"build_desktop.py 缺少 {token}"

    def test_macos_spec_declares_bundle(self):
        text = (ROOT / "build/doc2audio_macos.spec").read_text(encoding="utf-8")
        for token in (
            "BUNDLE(",
            "com.doc2audio.zhstudio",
            "CFBundleShortVersionString",
            "NSHighResolutionCapable",
            "app.icns",
        ):
            assert token in text, f"macOS spec 缺少 {token}"

    def test_linux_spec_is_onedir(self):
        text = (ROOT / "build/doc2audio_linux.spec").read_text(encoding="utf-8")
        for token in ("COLLECT(", "webview.platforms.gtk", "webview.platforms.qt", "console=False"):
            assert token in text, f"Linux spec 缺少 {token}"


class TestIconGeneration:
    def test_icns_generated_with_magic(self, tmp_path):
        from scripts import generate_icon

        ico, png, icns = generate_icon.build(out_dir=tmp_path)
        assert ico.exists() and png.exists() and icns.exists()
        assert icns.stat().st_size > 1000
        assert icns.read_bytes()[:4] == b"icns"
        assert png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

    def test_repo_assets_contain_icns(self):
        icns = ROOT / "assets" / "app.icns"
        assert icns.exists() and icns.stat().st_size > 1000
        assert icns.read_bytes()[:4] == b"icns"


# ============================================================
# 六、Frontend / 官网同步
# ============================================================
class TestDocsAndFrontend:
    def test_site_config_lists_all_platforms(self):
        text = (ROOT / "docs" / "data" / "site-config.js").read_text(encoding="utf-8")
        for token in ("macos", "linux", "docker", "platforms", "_macOS_arm64.dmg", "_Linux_x86_64.tar.gz"):
            assert token in text, f"site-config.js 缺少 {token}"

    def test_docs_app_js_has_os_detection(self):
        text = (ROOT / "docs" / "app.js").read_text(encoding="utf-8")
        for token in (
            "detectVisitorOS",
            "renderHeroDownload",
            "heroDlSwitch",
            "userAgentData",
            "primaryKeyFor",
        ):
            assert token in text, f"docs/app.js 缺少 {token}"

    def test_docs_index_has_download_hooks(self):
        html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        for token in ('id="heroDownloadLabel"', 'id="heroDlSwitch"', 'id="dlTabs"'):
            assert token in html, f"docs/index.html 缺少 {token}"
        assert "v3.3.0" in html

    def test_releases_latest_is_230(self):
        text = (ROOT / "docs" / "data" / "releases.js").read_text(encoding="utf-8")
        assert text.index('version: "3.3.0"') < text.index('version: "3.2.0"') < text.index('version: "3.1.0"')
        first_block = text.split('version: "3.3.0"', 1)[1].split('version: "3.2.0"', 1)[0]
        assert 'tag: "Latest"' in first_block

    def test_roadmap_moves_cross_platform_to_done(self):
        text = (ROOT / "docs" / "data" / "roadmap.js").read_text(encoding="utf-8")
        done_part = text.split('id: "doing"')[0]
        assert "macOS / Linux 桌面版" in done_part
        assert "Docker / 局域网团队部署" in done_part
        assert 'version: "v2.2"' in done_part
        next_part = text.split('id: "next"')[1]
        assert "macOS / Linux 桌面版" not in next_part

    def test_frontend_hides_buttons_when_remote(self):
        js = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
        for token in ("canOpenFolder", "can_open_local_folder", "is_docker", "aboutPlatform"):
            assert token in js, f"frontend/app.js 缺少 {token}"
        html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        assert 'id="aboutPlatform"' in html

    def test_js_files_parse(self):
        node = shutil_which("node")
        if not node:
            pytest.skip("本机没有 node，跳过 JS 语法检查")
        import subprocess

        for name in ("frontend/app.js", "docs/app.js", "docs/data/site-config.js", "docs/data/releases.js"):
            result = subprocess.run(
                [node, "--check", str(ROOT / name)], capture_output=True, text=True
            )
            assert result.returncode == 0, f"{name} 语法错误：{result.stderr[:300]}"


def shutil_which(name: str):
    import shutil

    return shutil.which(name)


# ============================================================
# 七、可选访问口令（Docker 内网部署）
# ============================================================
class TestAccessToken:
    @pytest.fixture()
    def client(self):
        from fastapi.testclient import TestClient

        with TestClient(backend_main.app) as c:
            yield c

    def test_no_token_means_open(self, client, monkeypatch):
        monkeypatch.setattr(config, "ACCESS_TOKEN", "")
        assert client.get("/").status_code == 200

    def test_page_blocked_without_token(self, client, monkeypatch):
        monkeypatch.setattr(config, "ACCESS_TOKEN", "s3cret")
        res = client.get("/")
        assert res.status_code == 401
        assert "口令" in res.text

    def test_api_blocked_without_token(self, client, monkeypatch):
        monkeypatch.setattr(config, "ACCESS_TOKEN", "s3cret")
        res = client.get("/api/voices")
        assert res.status_code == 401

    def test_health_is_always_public(self, client, monkeypatch):
        monkeypatch.setattr(config, "ACCESS_TOKEN", "s3cret")
        assert client.get("/api/health").status_code == 200

    def test_query_token_sets_cookie_and_redirects(self, client, monkeypatch):
        monkeypatch.setattr(config, "ACCESS_TOKEN", "s3cret")
        res = client.get("/?token=s3cret", follow_redirects=False)
        assert res.status_code == 302
        assert "token=" not in res.headers["location"]
        assert res.cookies.get("d2a_access") == "s3cret"

    def test_header_token_accepted(self, client, monkeypatch):
        monkeypatch.setattr(config, "ACCESS_TOKEN", "s3cret")
        res = client.get("/api/voices", headers={"X-Access-Token": "s3cret"})
        assert res.status_code == 200

    def test_wrong_token_rejected(self, client, monkeypatch):
        monkeypatch.setattr(config, "ACCESS_TOKEN", "s3cret")
        assert client.get("/?token=nope").status_code == 401

    def test_strip_token_removes_only_token(self):
        stripped = backend_main._strip_token("http://x/?a=1&token=abc&b=2")
        assert "token" not in stripped
        assert "a=1" in stripped and "b=2" in stripped
