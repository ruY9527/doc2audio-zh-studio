"""验证打包产物的结构与可启动性。

不启动 GUI 窗口：直接以 ``python desktop_app.py --self-test`` 的方式跑一次
健康检查；如果 exe 存在，则用子进程启动它并轮询 18000+ 端口。

用法：
    python scripts/verify_build.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "dist" / "Doc2AudioStudio"
EXE = APP_DIR / "中文语音工坊.exe"

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    mark = "[PASS]" if ok else "[FAIL]"
    print(f"{mark} {name}" + (f" -> {detail}" if detail else ""))
    if not ok:
        failures.append(name)


def probe_health(port: int, timeout: float = 2.0) -> dict | None:
    url = f"http://127.0.0.1:{port}/api/health"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def wait_any_port(timeout: float = 90.0) -> tuple[int, dict] | None:
    from backend import config

    deadline = time.time() + timeout
    ports = [config.DESKTOP_PORT_BASE + i for i in range(config.DESKTOP_PORT_TRIES)]
    while time.time() < deadline:
        for port in ports:
            info = probe_health(port, timeout=0.4)
            if info:
                return port, info
        time.sleep(0.6)
    return None


def main() -> int:
    print("=" * 62)
    print("  打包产物验证")
    print("=" * 62)

    check("产物目录存在", APP_DIR.exists(), str(APP_DIR))
    check("主程序存在", EXE.exists(), f"{EXE.stat().st_size / 1048576:.1f} MB" if EXE.exists() else "缺失")

    layout = {
        "_internal/frontend/index.html": "前端页面",
        "_internal/frontend/app.js": "前端脚本",
        "_internal/frontend/styles.css": "前端样式",
        "_internal/assets/app.ico": "应用图标",
        "_internal/assets/app.png": "图标预览",
        "_internal/bin/ffmpeg.exe": "内置 ffmpeg",
        "_internal/certifi/cacert.pem": "根证书",
    }
    for rel, label in layout.items():
        path = APP_DIR / rel
        size = path.stat().st_size if path.exists() else 0
        human = f"{size / 1048576:.1f} MB" if size > 1048576 else f"{size} 字节"
        check(f"{label}（{rel}）", path.exists() and size > 0, human if size else "缺失")

    # python 里的 EGG / site-packages 结构不应残留测试依赖
    leaked = [
        p.name
        for p in (APP_DIR / "_internal").glob("pytest*")
    ]
    check("未打包 pytest", not leaked, ",".join(leaked) or "OK")

    # 源码态的桌面模块能 import
    try:
        import desktop_app  # noqa: F401

        check("desktop_app 可导入", True, "源码态")
    except Exception as exc:  # noqa: BLE001
        check("desktop_app 可导入", False, str(exc))

    # 真实启动 exe 并等 health
    if not EXE.exists():
        print("\n跳过启动测试：主程序缺失")
        return 1 if failures else 0

    print("\n=== 真实启动 exe（最多等 90 秒）===")
    proc = subprocess.Popen(
        [str(EXE)],
        cwd=str(APP_DIR),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        hit = wait_any_port(90.0)
        if hit:
            port, info = hit
            check("exe 启动成功", True, f"端口 {port}")
            check("health.status", info.get("status") == "ok", str(info.get("status")))
            check("health.version", info.get("version") == "2.1.0", str(info.get("version")))
            check("voice_count == 8", info.get("tts", {}).get("voice_count") == 8, str(info.get("tts", {}).get("voice_count")))
            ff = info.get("ffmpeg", {})
            check("ffmpeg 可用", bool(ff.get("ok")), f"source={ff.get('source')}")
            check("ffmpeg 来源为 bundled", ff.get("source") == "bundled", str(ff.get("source")))
            desktop = info.get("desktop", {})
            check("冻结态识别", desktop.get("frozen") is True, str(desktop.get("frozen")))
            check("运行模式", desktop.get("run_mode") in ("portable", "installed"), str(desktop.get("run_mode")))
            print(f"\n  数据目录：{desktop.get('data_dir')}")
            print(f"  资源目录：{desktop.get('resource_dir')}")
        else:
            check("exe 启动成功", False, "90 秒内未响应 /api/health")
    finally:
        try:
            proc.terminate()
        except Exception:
            pass
        try:
            proc.wait(timeout=10)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    print("\n" + "=" * 62)
    if failures:
        print(f"  存在 {len(failures)} 项失败：" + "、".join(failures))
        return 1
    print("  全部通过")
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    raise SystemExit(main())
