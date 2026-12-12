# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置 —— macOS 版（中文语音工坊.app）

用法（一般不用手动执行，交给 scripts/build_desktop.py）::

    pyinstaller build/doc2audio_macos.spec --noconfirm --clean

产物：
    dist/中文语音工坊.app
      Contents/MacOS/中文语音工坊                 ← 主程序（console=False，不弹终端）
      Contents/Frameworks/_internal/{frontend,assets,bin,certifi,...}
    dist/Doc2AudioStudio/                          ← onedir 中间目录（打包 .dmg 后可直接忽略）

设计要点：
1. ``BUNDLE`` 负责生成标准 .app，``CFBundleIdentifier`` 固定为
   ``com.doc2audio.zhstudio``，``NSHighResolutionCapable`` 保证 Retina 下不糊；
2. 用户数据一律不进 .app（只读），由 ``backend/config.py`` 落到
   ``~/Library/Application Support/Doc2AudioStudio/data``；
3. 图标用 ``assets/app.icns``（由 scripts/generate_icon.py 生成）；
4. ``console=False`` 与 Windows 一致：双击不弹终端，日志走 ``data/logs/app.log``。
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
ICON = str(ROOT / "assets" / "app.icns")


def _collect_datas() -> list[tuple[str, str]]:
    """收集运行期需要按原样落盘的资源。"""
    datas: list[tuple[str, str]] = [
        (str(ROOT / "frontend"), "frontend"),
        (str(ROOT / "assets"), "assets"),
    ]

    # 内置 ffmpeg：macOS 上二进制没有 .exe 后缀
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

    # certifi 根证书（edge-tts 在冻结环境下靠它校验 HTTPS）
    try:
        import certifi

        ca = certifi.where()
        if ca and Path(ca).exists():
            datas.append((ca, "certifi"))
    except Exception:  # noqa: BLE001
        pass

    return datas


HIDDEN_IMPORTS = [
    # uvicorn 运行时按字符串动态导入，静态分析看不到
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
    # 语音与文档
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
    # 桌面壳：macOS 走原生 cocoa（WKWebView）
    "webview",
    "webview.platforms.cocoa",
    # 其他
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
    "PyQt5",
    "PySide2",
    "PySide6",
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

app = BUNDLE(  # noqa: F821
    coll,
    name=f"{APP_NAME}.app",
    icon=ICON if Path(ICON).exists() else None,
    bundle_identifier="com.doc2audio.zhstudio",
    version=VERSION,
    info_plist={
        "CFBundleName": APP_NAME,
        "CFBundleDisplayName": APP_NAME,
        "CFBundleExecutable": APP_NAME,
        "CFBundleIdentifier": "com.doc2audio.zhstudio",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "CFBundlePackageType": "APPL",
        "CFBundleSignature": "????",
        "NSHighResolutionCapable": True,
        "NSRequiresAquaSystemAppearance": False,
        "LSMinimumSystemVersion": "10.15",
        "LSApplicationCategoryType": "public.app-category.productivity",
        "NSHumanReadableCopyright": "MIT License · ruY9527",
    },
)
