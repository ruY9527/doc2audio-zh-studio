"""一键构建 Windows 桌面版。

流程::

    1) 生成应用图标 assets/app.ico + assets/app.png
    2) 检查打包依赖（pyinstaller / pywebview / pillow / certifi）
    3) 准备内置 ffmpeg → bin/ffmpeg.exe
    4) 清理旧产物 build/work、dist/Doc2AudioStudio
    5) 调用 PyInstaller（build/doc2audio.spec，--onedir --windowed）
    6) 校验产物结构
    7) 打绿色便携版 ZIP（附 使用说明.txt）
    8) 若本机装了 Inno Setup 的 ISCC.exe，则顺带编译 Setup.exe

用法::

    python scripts/build_desktop.py              # 全流程
    python scripts/build_desktop.py --skip-zip   # 只出目录，不打包
    python scripts/build_desktop.py --clean      # 构建前彻底清理
    python scripts/build_desktop.py --no-installer
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD_DIR = ROOT / "build"
WORK_DIR = BUILD_DIR / "work"
DIST_DIR = ROOT / "dist"
APP_DIR = DIST_DIR / "Doc2AudioStudio"
EXE_NAME = "中文语音工坊.exe"
SPEC_FILE = BUILD_DIR / "doc2audio.spec"
ISS_FILE = BUILD_DIR / "installer.iss"
BIN_DIR = ROOT / "bin"
ASSETS_DIR = ROOT / "assets"
VERSION = "2.1.0"

REQUIRED_MODULES = (
    ("PyInstaller", "pyinstaller", "打包器"),
    ("webview", "pywebview", "桌面窗口"),
    ("PIL", "pillow", "生成图标"),
    ("certifi", "certifi", "HTTPS 根证书"),
)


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
    if os.name != "nt":
        warn("当前不是 Windows，PyInstaller 会产出对应平台的可执行文件")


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
    if missing:
        fatal("请先安装：pip install " + " ".join(missing))


def ensure_icon() -> None:
    step("生成应用图标")
    ico = ASSETS_DIR / "app.ico"
    png = ASSETS_DIR / "app.png"
    if ico.exists() and png.exists():
        ok(f"图标已存在：{ico.name} {ico.stat().st_size} 字节 / {png.name} {png.stat().st_size} 字节")
        return
    code = (
        "import sys;sys.path.insert(0, r'%s');"
        "from scripts.generate_icon import build;"
        "ico, png = build();"
        "print('icon:', ico, ico.stat().st_size);"
        "print('png :', png, png.stat().st_size)"
    ) % str(ROOT)
    result = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), check=False)
    if result.returncode != 0 or not ico.exists():
        fatal("图标生成失败")
    ok(f"图标已生成：{ico.stat().st_size} 字节")


def ensure_ffmpeg() -> None:
    step("准备内置 ffmpeg")
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    target = BIN_DIR / "ffmpeg.exe"
    if target.exists() and target.stat().st_size > 1_000_000:
        ok(f"已存在 bin/ffmpeg.exe（{target.stat().st_size / 1048576:.1f} MB）")
        return
    try:
        import imageio_ffmpeg

        src = Path(imageio_ffmpeg.get_ffmpeg_exe())
    except Exception as exc:  # noqa: BLE001
        fatal(f"找不到 ffmpeg：{exc}。请先 pip install imageio-ffmpeg")
    if not src.exists():
        fatal(f"ffmpeg 源文件不存在：{src}")
    shutil.copy2(src, target)
    ok(f"已复制 ffmpeg → bin/ffmpeg.exe（{target.stat().st_size / 1048576:.1f} MB）")


def clean_old(deep: bool) -> None:
    step("清理旧产物")
    for path in (APP_DIR,):
        if path.exists():
            shutil.rmtree(path, ignore_errors=True)
            ok(f"已删除 {path.relative_to(ROOT)}")
    if deep:
        for path in (WORK_DIR, BUILD_DIR / "doc2audio"):
            if path.exists():
                shutil.rmtree(path, ignore_errors=True)
                ok(f"已删除 {path.relative_to(ROOT)}")
    DIST_DIR.mkdir(parents=True, exist_ok=True)


def run_pyinstaller() -> None:
    step("PyInstaller 打包（onedir + windowed）")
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


def verify_output() -> dict[str, Path]:
    step("校验产物结构")
    checks = {
        "主程序": APP_DIR / EXE_NAME,
        "前端页面": APP_DIR / "_internal" / "frontend" / "index.html",
        "前端脚本": APP_DIR / "_internal" / "frontend" / "app.js",
        "前端样式": APP_DIR / "_internal" / "frontend" / "styles.css",
        "应用图标": APP_DIR / "_internal" / "assets" / "app.ico",
        "内置 ffmpeg": APP_DIR / "_internal" / "bin" / "ffmpeg.exe",
        "根证书": APP_DIR / "_internal" / "certifi" / "cacert.pem",
    }
    missing = []
    for label, path in checks.items():
        if path.exists() and path.stat().st_size > 0:
            size = path.stat().st_size
            human = f"{size / 1048576:.1f} MB" if size > 1048576 else f"{size} 字节"
            ok(f"{label}：{path.relative_to(APP_DIR)}（{human}）")
        else:
            fail(f"{label} 缺失：{path}")
            missing.append(label)
    if missing:
        fatal("产物不完整：" + "、".join(missing))
    total = sum(p.stat().st_size for p in APP_DIR.rglob("*") if p.is_file())
    ok(f"总体积：{total / 1048576:.1f} MB，文件数：{sum(1 for p in APP_DIR.rglob('*') if p.is_file())}")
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
  outputs/    生成的 MP3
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


def make_zip() -> Path:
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
    parser = argparse.ArgumentParser(description="构建中文语音工坊 Windows 桌面版")
    parser.add_argument("--skip-zip", action="store_true", help="不生成绿色便携版 ZIP")
    parser.add_argument("--no-installer", action="store_true", help="不尝试编译 Inno Setup 安装包")
    parser.add_argument("--clean", action="store_true", help="构建前清理 PyInstaller 工作目录")
    parser.add_argument("--skip-checks", action="store_true", help="跳过依赖与产物体积校验（调试用）")
    parser.add_argument(
        "--zip-only",
        action="store_true",
        help="跳过图标/ffmpeg/PyInstaller，直接对现有 dist 打 ZIP 与安装包（改了代码想重新分发时用）",
    )
    parser.add_argument(
        "--pack-only",
        action="store_true",
        help="跳过 PyInstaller，仅重打 ZIP 与安装包（等价于 --zip-only）",
    )
    args = parser.parse_args(argv)

    started = time.time()
    print("=" * 62)
    print(f"  中文语音工坊 · Doc2Audio  v{VERSION}  Windows 桌面版构建")
    print(f"  项目根：{ROOT}")
    print("=" * 62)

    pack_only = args.zip_only or args.pack_only
    if pack_only:
        step("仅重打分发包（跳过编译）")
        if not (APP_DIR / EXE_NAME).exists():
            fatal(f"未找到已编译产物：{APP_DIR / EXE_NAME}。请先完整运行一次构建。")
        ok("复用现有 dist/Doc2AudioStudio")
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

    zip_path = None
    if not args.skip_zip:
        zip_path = make_zip()
    setup_path = None
    if not args.no_installer:
        setup_path = build_installer()

    elapsed = time.time() - started
    print("\n" + "=" * 62)
    print(f"  构建完成（{elapsed:.1f} 秒）")
    print("=" * 62)
    exe = APP_DIR / EXE_NAME
    if exe.exists():
        print(f"  可执行文件：{exe}")
        print(f"  目录：{APP_DIR}")
    if zip_path and zip_path.exists():
        print(f"  绿色便携版：{zip_path}（{zip_path.stat().st_size / 1048576:.1f} MB）")
    if setup_path and setup_path.exists():
        print(f"  安装包：{setup_path}（{setup_path.stat().st_size / 1048576:.1f} MB）")
    print("\n  分发方式：把 dist\\Doc2AudioStudio 整个文件夹或绿色便携版 ZIP 发给用户即可。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
