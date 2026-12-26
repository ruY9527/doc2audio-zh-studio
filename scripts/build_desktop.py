"""一键构建桌面版 —— Windows / macOS / Linux 三端统一入口。

流程（自动识别当前操作系统）::

    1) 生成应用图标 assets/app.ico + app.png + app.icns
    2) 检查打包依赖（pyinstaller / pywebview / pillow / certifi）
    3) 准备内置 ffmpeg → bin/ffmpeg(.exe)（非 Windows 自动 chmod 755）
    4) 清理旧产物 build/work、dist/Doc2AudioStudio
    5) 调用 PyInstaller（按平台选择 spec，--onedir --windowed）
    6) 校验产物结构
    7) 按平台封装：
       - Windows：绿色便携 ZIP（附 使用说明.txt）+ Inno Setup Setup.exe
       - macOS  ：hdiutil 打出 Doc2AudioStudio_v{ver}_macOS_{arch}.dmg
       - Linux  ：Doc2AudioStudio_v{ver}_Linux_x86_64.tar.gz
                  （若本机有 appimagetool，再补一个 .AppImage）

用法::

    python scripts/build_desktop.py              # 全流程
    python scripts/build_desktop.py --skip-zip   # 只出目录，不打包
    python scripts/build_desktop.py --clean      # 构建前彻底清理
    python scripts/build_desktop.py --no-installer   # Windows 跳过 Inno Setup
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD_DIR = ROOT / "build"
WORK_DIR = BUILD_DIR / "work"
DIST_DIR = ROOT / "dist"
BIN_DIR = ROOT / "bin"
ASSETS_DIR = ROOT / "assets"

APP_NAME = "中文语音工坊"
VERSION = "3.4.0"

PLATFORM_ID = (
    "windows"
    if sys.platform.startswith("win")
    else "macos"
    if sys.platform.startswith("darwin")
    else "linux"
)

APP_DIR = DIST_DIR / "Doc2AudioStudio"
APP_BUNDLE = DIST_DIR / f"{APP_NAME}.app"
EXE_NAME = f"{APP_NAME}.exe" if PLATFORM_ID == "windows" else APP_NAME
FFMPEG_NAME = "ffmpeg.exe" if PLATFORM_ID == "windows" else "ffmpeg"

SPEC_FILES = {
    "windows": BUILD_DIR / "doc2audio.spec",
    "macos": BUILD_DIR / "doc2audio_macos.spec",
    "linux": BUILD_DIR / "doc2audio_linux.spec",
}
SPEC_FILE = SPEC_FILES[PLATFORM_ID]
ISS_FILE = BUILD_DIR / "installer.iss"

REQUIRED_MODULES = (
    ("PyInstaller", "pyinstaller", "打包器"),
    ("webview", "pywebview", "桌面窗口"),
    ("PIL", "pillow", "生成图标"),
    ("certifi", "certifi", "HTTPS 根证书"),
)


def arch_tag() -> str:
    """产物名里的架构标签：Windows 固定 Win64，macOS 随机器，Linux 固定 x86_64。"""
    machine = (platform.machine() or "").lower()
    if PLATFORM_ID == "windows":
        return "Win64"
    if PLATFORM_ID == "macos":
        return "arm64" if machine in ("arm64", "aarch64") else "x64"
    return "x86_64" if machine in ("x86_64", "amd64", "") else machine


# ---------------------------------------------------------------- 输出
def step(title: str) -> None:
    print(f"\n=== {title} ===")


def ok(msg: str) -> None:
    print(f"[PASS] {msg}")


def warn(msg: str) -> None:
    print(f"[WARN] {msg}")


def fail(msg: str) -> None:
    print(f"[FAIL] {msg}")


def fatal(msg: str) -> None:
    fail(msg)
    raise SystemExit(1)


# ---------------------------------------------------------------- 步骤
def check_python() -> None:
    step("检查 Python 环境")
    if sys.version_info < (3, 10):
        fatal(f"需要 Python 3.10 及以上，当前 {sys.version.split()[0]}")
    ok(f"Python {sys.version.split()[0]} @ {sys.executable}")
    ok(f"目标平台：{PLATFORM_ID}（{arch_tag()}）")
    if sys.version_info[:2] >= (3, 13) and PLATFORM_ID != "windows":
        warn("Python 3.13 在部分 Linux 发行版上需要 audioop-lts，requirements.txt 已按环境标记处理")


def check_deps() -> None:
    step("检查打包依赖")
    missing: list[str] = []
    for module, package, desc in REQUIRED_MODULES:
        try:
            __import__(module)
            ok(f"{package} 已安装（{desc}）")
        except Exception as exc:  # noqa: BLE001
            fail(f"{package} 缺失（{desc}）：{exc}")
            missing.append(package)
    if PLATFORM_ID == "linux":
        warn("Linux 上 pywebview 需要 WebKitGTK 或 Qt；缺失时运行期会自动降级到系统浏览器")
    if missing:
        fatal("请先安装：pip install " + " ".join(missing))


def ensure_icon() -> None:
    step("生成应用图标")
    ico = ASSETS_DIR / "app.ico"
    png = ASSETS_DIR / "app.png"
    icns = ASSETS_DIR / "app.icns"
    needed = [ico, png] + ([icns] if PLATFORM_ID == "macos" else [])
    if all(path.exists() and path.stat().st_size > 0 for path in needed):
        ok(
            "图标已存在："
            + " / ".join(f"{p.name} {p.stat().st_size} 字节" for p in needed)
        )
        return
    code = (
        "import sys;sys.path.insert(0, r'%s');"
        "from scripts.generate_icon import build;"
        "ico, png, icns = build();"
        "print('icon:', ico, ico.stat().st_size);"
        "print('png :', png, png.stat().st_size);"
        "print('icns:', icns, icns.stat().st_size)"
    ) % str(ROOT)
    result = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), check=False)
    if result.returncode != 0 or not ico.exists() or not png.exists():
        fatal("图标生成失败")
    if PLATFORM_ID == "macos" and not icns.exists():
        fatal("macOS 图标 app.icns 生成失败")
    ok(f"图标已生成（ico {ico.stat().st_size} 字节 / png {png.stat().st_size} 字节）")


def ensure_ffmpeg() -> None:
    step("准备内置 ffmpeg")
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    target = BIN_DIR / FFMPEG_NAME
    if target.exists() and target.stat().st_size > 1_000_000:
        if os.name != "nt":
            os.chmod(target, 0o755)
        ok(f"已存在 bin/{FFMPEG_NAME}（{target.stat().st_size / 1048576:.1f} MB）")
        return
    try:
        import imageio_ffmpeg

        src = Path(imageio_ffmpeg.get_ffmpeg_exe())
    except Exception as exc:  # noqa: BLE001
        fatal(f"找不到 ffmpeg：{exc}。请先 pip install imageio-ffmpeg")
    if not src.exists():
        fatal(f"ffmpeg 源文件不存在：{src}")
    shutil.copy2(src, target)
    if os.name != "nt":
        # AppImage / tar.gz 解压后必须保留可执行位，否则用户双击无反应
        os.chmod(target, 0o755)
    ok(f"已复制 ffmpeg → bin/{FFMPEG_NAME}（{target.stat().st_size / 1048576:.1f} MB）")


def clean_old(deep: bool) -> None:
    step("清理旧产物")
    for path in (APP_DIR, APP_BUNDLE):
        if path.exists():
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)
            ok(f"已删除 {path.relative_to(ROOT)}")
    if deep:
        for path in (WORK_DIR, BUILD_DIR / APP_NAME, BUILD_DIR / "doc2audio"):
            if path.exists():
                shutil.rmtree(path, ignore_errors=True)
                ok(f"已删除 {path.relative_to(ROOT)}")
    DIST_DIR.mkdir(parents=True, exist_ok=True)


def run_pyinstaller() -> None:
    step(f"PyInstaller 打包（onedir + windowed · {SPEC_FILE.name}）")
    if not SPEC_FILE.exists():
        fatal(f"缺少 spec 文件：{SPEC_FILE}")
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        str(SPEC_FILE),
        "--noconfirm",
        "--clean",
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(WORK_DIR),
    ]
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    started = time.time()
    print("$ " + " ".join(cmd))
    result = subprocess.run(cmd, cwd=str(ROOT), env=env, check=False)
    if result.returncode != 0:
        fatal(f"PyInstaller 失败，退出码 {result.returncode}")
    ok(f"PyInstaller 完成，用时 {time.time() - started:.1f} 秒")


def _bundle_root() -> Path:
    """返回真正的「程序根目录」：macOS 是 .app 包内，其余是 onedir。"""
    if PLATFORM_ID == "macos" and APP_BUNDLE.exists():
        return APP_BUNDLE
    return APP_DIR


def _internal_dir(base: Path) -> Path:
    """定位 PyInstaller 6 的资源根目录：
    - Windows / Linux onedir: ``<base>/_internal``
    - macOS .app bundle:      ``<base>/Contents/Frameworks``（或 ``Contents/Resources``）
    """
    for candidate in (
        base / "_internal",
        base / "Contents" / "Frameworks",
        base / "Contents" / "Resources",
    ):
        if (candidate / "frontend" / "index.html").exists():
            return candidate
    for candidate in base.rglob("frontend"):
        if candidate.is_dir() and (candidate / "index.html").exists():
            return candidate.parent
    if (base / "Contents" / "Frameworks").is_dir():
        return base / "Contents" / "Frameworks"
    return base / "_internal"


def verify_output() -> dict[str, Path]:
    step("校验产物结构")
    base = _bundle_root()
    if not base.exists():
        fatal(f"未找到构建产物：{base}")
    internal = _internal_dir(base)

    if PLATFORM_ID == "macos":
        exe_candidates = list((base / "Contents" / "MacOS").glob("*")) if (base / "Contents" / "MacOS").is_dir() else []
        main_exe = Path(exe_candidates[0]) if exe_candidates else base / EXE_NAME
    else:
        main_exe = base / EXE_NAME

    checks = {
        "主程序": main_exe,
        "前端页面": internal / "frontend" / "index.html",
        "前端脚本": internal / "frontend" / "app.js",
        "前端样式": internal / "frontend" / "styles.css",
        "应用图标": internal / "assets" / ("app.icns" if PLATFORM_ID == "macos" else "app.ico"),
        "内置 ffmpeg": internal / "bin" / FFMPEG_NAME,
        "根证书": internal / "certifi" / "cacert.pem",
    }
    missing = []
    for label, path in checks.items():
        if path.exists() and path.stat().st_size > 0:
            size = path.stat().st_size
            human = f"{size / 1048576:.1f} MB" if size > 1048576 else f"{size} 字节"
            ok(f"{label}：{path.relative_to(base)}（{human}）")
        else:
            fail(f"{label} 缺失：{path}")
            missing.append(label)
    if missing:
        fatal("产物不完整：" + "、".join(missing))
    total = sum(p.stat().st_size for p in base.rglob("*") if p.is_file())
    ok(f"总体积：{total / 1048576:.1f} MB，文件数：{sum(1 for p in base.rglob('*') if p.is_file())}")
    return checks


USAGE_TEXT = """中文语音工坊 · Doc2Audio  v{version}
=================================================

【最简单的启动方式】
双击「中文语音工坊.exe」即可，不需要安装 Python，也不需要单独配置 ffmpeg。

【第一次打开时】
Windows 可能弹出「Windows 已保护你的电脑」提示，
请点击「更多信息」→「仍要运行」。这是因为程序未做商业代码签名。

【数据保存在哪里】
· 绿色便携版：exe 同级的 data 文件夹（整个文件夹可以拷到 U 盘）
· 安装版：如果安装目录不可写，会自动改用
  %LOCALAPPDATA%\\Doc2AudioStudio\\data
· 想换位置：启动前设置环境变量 DOC2AUDIO_DATA_DIR 指向任意目录

data 目录里的内容：
  outputs/    生成的音频（MP3 / WAV / M4A / M4B）
  videos/     PPT 讲解视频（MP4）
  subtitles/  SRT / LRC / VTT 字幕
  archives/   分章与批量任务打出的 ZIP
  previews/   播音员试听缓存
  logs/       运行日志（出问题时把这里的日志发出来）
  tmp/        合成过程的临时文件，退出时自动清理
  bgm/        本地背景音乐曲库（可上传复用）
  pronunciation_dict.json  自定义读音词典
  presets.json             自定义场景预设

【主要功能】
1. Word / TXT / Markdown / PPT / PDF 转中文语音
2. 多角色混读：[声音:云健] … [声音:晓晓]
3. 局部语速与语气：[语速 0.85x] [语气:沉稳] [强调]…[/强调]
4. 手动停顿：[停顿 2秒] [pause] [break=1s]
5. 同步生成 SRT / LRC / VTT 精准字幕（读音词典不改变字幕原文）
6. 按一级标题拆分多个音频，支持批量队列
7. 选中段落 Ctrl+Shift+P 快速试听，自动继承前文角色
8. BGM 循环 / 人声闪避 / -16 LUFS 响度均衡与 MP3/WAV/M4A 导出
9. 场景预设、.d2a 工程文件与每 3 秒自动草稿

【仍然想用浏览器】
在本目录执行 python app.py，然后访问 http://127.0.0.1:8000
"""

UNIX_USAGE_TEXT = """中文语音工坊 · Doc2Audio  v{version}（{platform}）
=================================================

【启动方式】
· macOS：双击「中文语音工坊.app」，或把它拖进「应用程序」文件夹。
  首次打开若被系统拦下，请到「系统设置 → 隐私与安全性」点「仍要打开」。
· Linux：双击可执行文件「中文语音工坊」，或终端执行 ./中文语音工坊。
  若提示缺少 WebKitGTK，程序会自动改用系统默认浏览器打开。

【数据保存在哪里】
· macOS：~/Library/Application Support/Doc2AudioStudio/data
· Linux：$XDG_DATA_HOME/doc2audio-zh-studio（默认 ~/.local/share/doc2audio-zh-studio）
· 想换位置：启动前设置环境变量 DOC2AUDIO_DATA_DIR 指向任意目录

【主要功能】
1. Word / TXT / Markdown / PPT / PDF 转中文语音
2. 多角色混读、局部语速语气、手动停顿标签
3. 同步生成 SRT / LRC / VTT 精准字幕
4. 按一级标题拆分、批量队列、BGM 混音与多格式导出
5. 场景预设与 .d2a 工程文件、每 3 秒自动草稿

【仍然想用浏览器】
在本目录执行 python app.py，然后访问 http://127.0.0.1:8000
"""


def make_zip() -> Path:
    """Windows 绿色便携版 ZIP（保持 V2.0 / V2.1 的中文产物名不变）。"""
    step("打包绿色便携版 ZIP")
    zip_path = DIST_DIR / f"中文语音工坊_v{VERSION}_Win64绿色便携版.zip"
    if zip_path.exists():
        zip_path.unlink()

    usage = APP_DIR / "使用说明.txt"
    usage.write_text(USAGE_TEXT.format(version=VERSION), encoding="utf-8")

    files = 0
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path in sorted(APP_DIR.rglob("*")):
            if not path.is_file():
                continue
            arcname = Path("Doc2AudioStudio") / path.relative_to(APP_DIR)
            zf.write(path, arcname.as_posix())
            files += 1
    ok(f"已生成 {zip_path.name}（{zip_path.stat().st_size / 1048576:.1f} MB，{files} 个文件）")
    return zip_path


def make_dmg() -> Path | None:
    """macOS 磁盘映像：带 /Applications 拖拽替身，用户双击即可安装。"""
    step("封装 macOS .dmg")
    if PLATFORM_ID != "macos":
        warn("非 macOS 环境，跳过 .dmg")
        return None
    if not APP_BUNDLE.exists():
        warn(f"未找到 {APP_BUNDLE.name}，跳过 .dmg")
        return None
    hdiutil = shutil.which("hdiutil") or "/usr/bin/hdiutil"
    if not Path(hdiutil).exists():
        warn("本机没有 hdiutil，跳过 .dmg")
        return None

    staging = DIST_DIR / "dmg-staging"
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    shutil.copytree(APP_BUNDLE, staging / APP_BUNDLE.name, symlinks=True)
    (staging / "使用说明.txt").write_text(
        UNIX_USAGE_TEXT.format(version=VERSION, platform="macOS"), encoding="utf-8"
    )
    try:
        os.symlink("/Applications", staging / "Applications")
    except Exception as exc:  # noqa: BLE001
        warn(f"创建 /Applications 快捷方式失败：{exc}")

    dmg_path = DIST_DIR / f"Doc2AudioStudio_v{VERSION}_macOS_{arch_tag()}.dmg"
    if dmg_path.exists():
        dmg_path.unlink()
    cmd = [
        str(hdiutil),
        "create",
        "-volname",
        APP_NAME,
        "-srcfolder",
        str(staging),
        "-ov",
        "-format",
        "UDZO",
        str(dmg_path),
    ]
    result = subprocess.run(cmd, cwd=str(ROOT), check=False)
    shutil.rmtree(staging, ignore_errors=True)
    if result.returncode != 0 or not dmg_path.exists():
        warn(f"hdiutil 打包失败（退出码 {result.returncode}），已跳过 .dmg")
        return None
    ok(f"已生成 {dmg_path.name}（{dmg_path.stat().st_size / 1048576:.1f} MB）")
    return dmg_path


def _linux_desktop_entry() -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=中文语音工坊\n"
        "Name[en]=Doc2Audio Studio\n"
        "Comment=把中文文档读成连贯自然的中文音频\n"
        "Exec=中文语音工坊\n"
        "Icon=doc2audio\n"
        "Terminal=false\n"
        "Categories=AudioVideo;Audio;Office;\n"
    )


def make_tarball() -> Path | None:
    """Linux 目录版 .tar.gz（解压即用）。"""
    step("打包 Linux .tar.gz")
    if PLATFORM_ID != "linux":
        warn("非 Linux 环境，跳过 .tar.gz")
        return None
    if not APP_DIR.exists():
        warn(f"未找到 {APP_DIR}，跳过 .tar.gz")
        return None

    # 保留可执行位：主程序、内置 ffmpeg 都要 755
    for name in (EXE_NAME, f"_internal/bin/{FFMPEG_NAME}"):
        candidate = APP_DIR / name
        if candidate.exists():
            os.chmod(candidate, 0o755)
    (APP_DIR / "使用说明.txt").write_text(
        UNIX_USAGE_TEXT.format(version=VERSION, platform="Linux"), encoding="utf-8"
    )
    (APP_DIR / "doc2audio.desktop").write_text(_linux_desktop_entry(), encoding="utf-8")

    tar_path = DIST_DIR / f"Doc2AudioStudio_v{VERSION}_Linux_{arch_tag()}.tar.gz"
    if tar_path.exists():
        tar_path.unlink()
    with tarfile.open(tar_path, "w:gz") as tf:
        tf.add(APP_DIR, arcname="Doc2AudioStudio")
    ok(f"已生成 {tar_path.name}（{tar_path.stat().st_size / 1048576:.1f} MB）")
    return tar_path


def make_appimage() -> Path | None:
    """若本机有 appimagetool，进一步封装单文件 .AppImage。"""
    step("封装 Linux .AppImage（可选）")
    if PLATFORM_ID != "linux":
        return None
    tool = shutil.which("appimagetool")
    if not tool:
        warn("未检测到 appimagetool，跳过 .AppImage（.tar.gz 已可用）")
        return None

    appdir = DIST_DIR / "Doc2AudioStudio.AppDir"
    if appdir.exists():
        shutil.rmtree(appdir, ignore_errors=True)
    usr_bin = appdir / "usr" / "bin"
    usr_bin.mkdir(parents=True)
    shutil.copytree(APP_DIR, usr_bin / "Doc2AudioStudio", symlinks=True)

    (appdir / "AppRun").write_text(
        "#!/bin/sh\nHERE=$(dirname \"$(readlink -f \"$0\")\")\n"
        "exec \"$HERE/usr/bin/Doc2AudioStudio/中文语音工坊\" \"$@\"\n",
        encoding="utf-8",
    )
    os.chmod(appdir / "AppRun", 0o755)
    (appdir / "doc2audio.desktop").write_text(_linux_desktop_entry(), encoding="utf-8")
    icon = ASSETS_DIR / "app.png"
    if icon.exists():
        shutil.copy2(icon, appdir / "doc2audio.png")

    out = DIST_DIR / f"Doc2AudioStudio_v{VERSION}_Linux_{arch_tag()}.AppImage"
    if out.exists():
        out.unlink()
    env = dict(os.environ)
    env["ARCH"] = "x86_64"
    env.setdefault("APPIMAGE_EXTRACT_AND_RUN", "1")
    result = subprocess.run([tool, str(appdir), str(out)], cwd=str(ROOT), env=env, check=False)
    shutil.rmtree(appdir, ignore_errors=True)
    if result.returncode != 0 or not out.exists():
        warn("appimagetool 执行失败，已跳过 .AppImage")
        return None
    os.chmod(out, 0o755)
    ok(f"已生成 {out.name}（{out.stat().st_size / 1048576:.1f} MB）")
    return out


def find_iscc() -> Path | None:
    """定位 Inno Setup 的命令行编译器 ISCC.exe。

    覆盖三种安装方式：系统级安装（Program Files / Program Files (x86)）、
    winget / 用户级安装（%LOCALAPPDATA%\\Programs）、以及已在 PATH 里的情况。
    """
    local_appdata = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Inno Setup 6" / "ISCC.exe",
    ]
    if local_appdata:
        candidates.append(Path(local_appdata) / "Programs" / "Inno Setup 6" / "ISCC.exe")
    for path in candidates:
        if path.exists():
            return path
    found = shutil.which("ISCC") or shutil.which("iscc")
    return Path(found) if found else None


def build_installer() -> Path | None:
    step("编译 Inno Setup 安装包")
    if PLATFORM_ID != "windows":
        warn("非 Windows 环境，跳过 Inno Setup")
        return None
    if not ISS_FILE.exists():
        warn(f"缺少 {ISS_FILE.name}，跳过")
        return None
    iscc = find_iscc()
    if not iscc:
        warn("未检测到 ISCC.exe（Inno Setup 6）。绿色便携版已可用；如需安装包请安装 Inno Setup 后重跑。")
        return None
    result = subprocess.run([str(iscc), str(ISS_FILE)], cwd=str(ROOT), check=False)
    setup = DIST_DIR / f"中文语音工坊_v{VERSION}_Setup.exe"
    if result.returncode != 0 or not setup.exists():
        warn(f"ISCC 编译失败（退出码 {result.returncode}），已跳过安装包")
        return None
    ok(f"已生成 {setup.name}（{setup.stat().st_size / 1048576:.1f} MB）")
    return setup


# ---------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="构建中文语音工坊桌面版（Windows / macOS / Linux）")
    parser.add_argument("--skip-zip", action="store_true", help="不生成平台分发包（ZIP / DMG / tar.gz）")
    parser.add_argument("--no-installer", action="store_true", help="不尝试编译 Inno Setup 安装包")
    parser.add_argument("--clean", action="store_true", help="构建前清理 PyInstaller 工作目录")
    parser.add_argument("--skip-checks", action="store_true", help="跳过依赖与产物体积校验（调试用）")
    parser.add_argument(
        "--zip-only",
        action="store_true",
        help="跳过图标/ffmpeg/PyInstaller，直接对现有 dist 重新打包（改了代码想重新分发时用）",
    )
    parser.add_argument(
        "--pack-only",
        action="store_true",
        help="跳过 PyInstaller，仅重打平台分发包（等价于 --zip-only）",
    )
    args = parser.parse_args(argv)

    started = time.time()
    print("=" * 62)
    print(f"  中文语音工坊 · Doc2Audio  v{VERSION}  {PLATFORM_ID} 桌面版构建")
    print(f"  项目根：{ROOT}")
    print(f"  打包配置：{SPEC_FILE.name}")
    print("=" * 62)

    pack_only = args.zip_only or args.pack_only
    if pack_only:
        step("仅重打分发包（跳过编译）")
        compiled = (APP_BUNDLE if PLATFORM_ID == "macos" else APP_DIR / EXE_NAME)
        if not compiled.exists():
            fatal(f"未找到已编译产物：{compiled}。请先完整运行一次构建。")
        ok("复用现有 dist 产物")
        if not args.skip_checks:
            verify_output()
    else:
        check_python()
        if not args.skip_checks:
            check_deps()
        ensure_icon()
        ensure_ffmpeg()
        clean_old(args.clean)
        run_pyinstaller()
        if not args.skip_checks:
            verify_output()
        else:
            step("跳过产物校验")

    artifacts: list[Path] = []
    if not args.skip_zip:
        if PLATFORM_ID == "windows":
            artifacts.append(make_zip())
        elif PLATFORM_ID == "macos":
            dmg = make_dmg()
            if dmg:
                artifacts.append(dmg)
        else:
            tarball = make_tarball()
            if tarball:
                artifacts.append(tarball)
            appimage = make_appimage()
            if appimage:
                artifacts.append(appimage)

    if PLATFORM_ID == "windows" and not args.no_installer:
        setup = build_installer()
        if setup:
            artifacts.append(setup)

    elapsed = time.time() - started
    print("\n" + "=" * 62)
    print(f"  构建完成（{elapsed:.1f} 秒）")
    print("=" * 62)
    if PLATFORM_ID == "macos" and APP_BUNDLE.exists():
        print(f"  应用包：{APP_BUNDLE}")
    elif (APP_DIR / EXE_NAME).exists():
        print(f"  可执行文件：{APP_DIR / EXE_NAME}")
        print(f"  目录：{APP_DIR}")
    for item in artifacts:
        if item and item.exists():
            print(f"  产物：{item}（{item.stat().st_size / 1048576:.1f} MB）")
    print("\n  分发方式：把上面列出的产物直接发给用户即可。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
