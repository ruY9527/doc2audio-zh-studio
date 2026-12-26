"""一键启动入口：启动 Uvicorn 并自动打开浏览器。"""
from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))


def _port_available(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
        except OSError:
            return False
    return True


def _pick_port(host: str, preferred: int) -> int:
    if _port_available(host, preferred):
        return preferred
    for port in range(preferred + 1, preferred + 20):
        if _port_available(host, port):
            print(f"[提示] 端口 {preferred} 已被占用，改用 {port}")
            return port
    return preferred


def _open_browser_later(url: str, delay: float = 1.6) -> None:
    def worker() -> None:
        time.sleep(delay)
        try:
            webbrowser.open(url)
        except Exception:
            pass

    threading.Thread(target=worker, daemon=True).start()


def main() -> None:
    if len(sys.argv) >= 2 and sys.argv[1] in ("convert", "inspect"):
        from backend.cli import run_cli

        raise SystemExit(run_cli(sys.argv[1:]))

    parser = argparse.ArgumentParser(description="中文语音工坊 · Doc2Audio")
    parser.add_argument("--host", default=os.environ.get("DOC2AUDIO_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("DOC2AUDIO_PORT", "8000")))
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    parser.add_argument("--reload", action="store_true", help="开发模式热重载")
    args = parser.parse_args()

    try:
        from backend.audio_merger import ensure_ffmpeg

        ffmpeg_path = ensure_ffmpeg()
        print(f"[就绪] ffmpeg: {ffmpeg_path}")
    except Exception as exc:  # noqa: BLE001
        print(f"[警告] ffmpeg 初始化失败：{exc}")

    if args.reload:
        import uvicorn

        url = f"http://{args.host}:{args.port}"
        print(f"[启动] 开发模式 {url}")
        if not args.no_browser:
            _open_browser_later(url)
        uvicorn.run(
            "backend.main:app",
            host=args.host,
            port=args.port,
            reload=True,
            log_level="info",
        )
        return

    port = _pick_port(args.host, args.port)
    url = f"http://{args.host}:{port}"
    print("=" * 58)
    print("  中文语音工坊 · Doc2Audio")
    print(f"  访问地址: {url}")
    print("  按 Ctrl+C 停止服务")
    print("=" * 58)

    if not args.no_browser:
        _open_browser_later(url)

    import uvicorn

    uvicorn.run(
        "backend.main:app",
        host=args.host,
        port=port,
        reload=False,
        log_level="info",
    )


if __name__ == "__main__":
    main()
