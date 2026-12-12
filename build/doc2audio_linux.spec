# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置 —— Linux 版（onedir，可进一步封装 .tar.gz / .AppImage）

用法（一般不用手动执行，交给 scripts/build_desktop.py）::

    pyinstaller build/doc2audio_linux.spec --noconfirm --clean

产物：
    dist/Doc2AudioStudio/中文语音工坊          ← 可执行主程序（console=False）
    dist/Doc2AudioStudio/_internal/{frontend,assets,bin,certifi,...}

设计要点：
1. ``--onedir``：启动快，也方便打成 ``.tar.gz`` 由用户解压即用；
2. 若目标机器缺少 WebKitGTK / Qt，``desktop_app.py`` 会自动降级为默认浏览器，
   因此打包时同时收集 gtk 与 qt 两套 pywebview 后端（有哪个用哪个）；
3. 用户数据落到 ``$XDG_DATA_HOME/doc2audio-zh-studio``，不写安装目录；
4. 图标 ``assets/app.png`` 供窗口与 .desktop 文件使用。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent  # noqa: F821  (SPECPATH 由 PyInstaller 注入)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

APP_NAME = "中文语音工坊"
VERSION = "2.3.0"
ENTRY = str(ROOT / "desktop_app.py")
ICON = str(ROOT / "assets" / "app.png")


def _collect_datas() -> list[tuple[str, str]]:
    """收集运行期需要按原样落盘的资源。"""
    datas: list[tuple[str, str]] = [
        (str(ROOT / "frontend"), "frontend"),
        (str(ROOT / "assets"), "assets"),
    ]

    bundled = ROOT / "bin" / "ffmpeg"
    if bundled.exists():
        datas.append((str(bundled), "bin"))
    else:
        try:
            import imageio_ffmpeg

            exe = imageio_ffmpeg.get_ffmpeg_exe()
            if exe and Path(exe).exists():
                datas.append((exe, "bin"))
        except Exception:  # noqa: BLE001
            pass

    try:
        import certifi

        ca = certifi.where()
        if ca and Path(ca).exists():
            datas.append((ca, "certifi"))
    except Exception:  # noqa: BLE001
        pass

    return datas


HIDDEN_IMPORTS = [
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    "edge_tts",
    "aiohttp",
    "pydub",
    "docx",
    "pptx",
    "pypdf",
    "httpx",
    "PIL.Image",
    "PIL.ImageDraw",
    "PIL.ImageFont",
    "PIL.ImageOps",
    # 桌面壳：Linux 上 pywebview 需要 GTK（WebKitGTK）或 Qt 后端
    "webview",
    "webview.platforms.gtk",
    "webview.platforms.qt",
    "multipart",
    "python_multipart",
    "certifi",
]

EXCLUDES = [
    "pytest",
    "matplotlib",
    "numpy",
    "scipy",
    "pandas",
    "IPython",
    "notebook",
    "tkinter",
    "PIL.ImageQt",
    "test",
    "tests",
]


a = Analysis(  # noqa: F821
    [ENTRY],
    pathex=[str(ROOT)],
    binaries=[],
    datas=_collect_datas(),
    hiddenimports=HIDDEN_IMPORTS,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=ICON if Path(ICON).exists() else None,
)

coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Doc2AudioStudio",
)
