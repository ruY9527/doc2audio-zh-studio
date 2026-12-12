# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置 —— 中文语音工坊 · Doc2Audio 桌面版

用法（一般不用手动执行，交给 scripts/build_desktop.py）::

    pyinstaller build/doc2audio.spec --noconfirm --clean

产物：
    dist/Doc2AudioStudio/中文语音工坊.exe
    dist/Doc2AudioStudio/_internal/{frontend,assets,bin,certifi,...}

设计要点：
1. ``--onedir``：启动快、便于替换前端资源，也方便绿色分发；
2. ``console=False``：配合 desktop_app.py 的 stdout/stderr 重定向，双击不弹黑框；
3. 显式带上 ``frontend/``、``assets/``、``bin/ffmpeg.exe``、``certifi/cacert.pem``，
   冻结后 ``config.RESOURCE_DIR`` 指向 ``sys._MEIPASS``，四者缺一不可；
4. hiddenimports 补齐 uvicorn 的动态导入与各文档库的子模块。
"""

from __future__ import annotations

import sys
from pathlib import Path

# spec 文件位于 build/ 下，项目根在上一级
ROOT = Path(SPECPATH).resolve().parent  # noqa: F821  (SPECPATH 由 PyInstaller 注入)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

APP_NAME = "中文语音工坊"
ENTRY = str(ROOT / "desktop_app.py")
ICON = str(ROOT / "assets" / "app.ico")


def _collect_datas() -> list[tuple[str, str]]:
    """收集运行期需要按原样落盘的资源。"""
    datas: list[tuple[str, str]] = [
        (str(ROOT / "frontend"), "frontend"),
        (str(ROOT / "assets"), "assets"),
    ]

    # 内置 ffmpeg：优先用项目 bin/ 下的副本，否则从 imageio-ffmpeg 取
    bundled = ROOT / "bin" / "ffmpeg.exe"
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
    # V2.3：AI 接口 / 视频渲染
    "httpx",
    "PIL.Image",
    "PIL.ImageDraw",
    "PIL.ImageFont",
    "PIL.ImageOps",
    "win32com.client",
    "pythoncom",
    # 桌面壳
    "webview",
    "webview.platforms.winforms",
    "clr",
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
