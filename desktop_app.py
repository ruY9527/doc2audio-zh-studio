"""桌面端主入口（Windows / macOS / Linux）：单实例、无黑框、原生窗口、优雅退出。

设计要点：

1. **import uvicorn 之前**先修好 ``sys.stdout`` / ``sys.stderr``——PyInstaller
   的 ``--windowed`` 模式下它们是 ``None``，uvicorn 的日志格式化器会调
   ``stream.isatty()`` 从而直接 ``AttributeError`` 起不来。
2. 注入 ``certifi`` 的 CA 包，避免打包后 edge-tts 连微软 WebSocket 报
   ``SSLCertVerificationError``。
3. 单实例保护按平台分流：Windows 用命名互斥锁（``CreateMutexW``）并置顶已有
   窗口；macOS / Linux 用 ``fcntl.flock`` 对 ``DATA_DIR/.desktop.lock`` 加非阻塞
   排他锁，锁文件里记录 PID / 端口，第二次启动直接把浏览器指向已有实例。
4. 端口从 18000 起探测，绝不与已有服务抢 8000。
5. ``uvicorn.Config`` 直接接收 ``app`` 对象（不传 ``"backend.main:app"`` 字符串），
   冻结环境下不做动态 import。
6. 先显示内联启动过渡页，``/api/health`` 就绪后平滑切到工作台；macOS 走
  ``cocoa``（WKWebView），Linux 缺 WebKitGTK / Qt 时自动降级为默认浏览器。
7. 窗口关闭 → 取消任务 → 停 Uvicorn → 清 ``data/tmp`` → 释放锁。
"""
from __future__ import annotations

import ctypes
import json
import logging
import logging.handlers
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any, Dict, Optional

# ---------------------------------------------------------------------------
# 第 0 步：先确保标准流不是 None（必须在任何第三方日志配置之前）
# ---------------------------------------------------------------------------
_LOGGER_NAME = "doc2audio.desktop"


def _bootstrap_platform_id() -> str:
    """不依赖 backend.config 的平台判定（早期日志路径要用）。"""
    raw = (sys.platform or "").lower()
    if raw.startswith("win") or raw == "nt":
        return "windows"
    if raw.startswith("darwin") or raw.startswith("mac"):
        return "macos"
    return "linux"


def _bootstrap_data_dir() -> Path:
    """不依赖 backend.config 先算出数据目录，用于最早期的错误记录。

    解析顺序与 ``backend.config._resolve_data_dir`` 保持一致，避免日志写进
    一个最终不会被使用的目录。
    """
    override = os.environ.get("DOC2AUDIO_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()

    flag = os.environ.get("DOC2AUDIO_DOCKER", "").strip().lower()
    if flag in ("1", "true", "yes", "on"):
        return Path("/app/data")
    try:
        if Path("/.dockerenv").exists():
            return Path("/app/data")
    except Exception:
        pass

    platform_id = _bootstrap_platform_id()
    if getattr(sys, "frozen", False):
        if platform_id == "macos":
            return Path.home() / "Library" / "Application Support" / "Doc2AudioStudio" / "data"
        if platform_id == "linux":
            xdg = os.environ.get("XDG_DATA_HOME", "").strip()
            root = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "share"
            return root / "doc2audio-zh-studio"
        exe_dir = Path(sys.executable).resolve().parent
        try:
            probe = exe_dir / f".probe_{os.getpid()}"
            probe.write_bytes(b"ok")
            probe.unlink()
            return exe_dir / "data"
        except Exception:
            local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
            return Path(local) / "Doc2AudioStudio" / "data"
    return Path(__file__).resolve().parent / "data"


def _bootstrap_log_dir() -> Path:
    return _bootstrap_data_dir() / "logs"


class _StreamToLogger:
    """把 ``print`` / 第三方库对 stdout 的写入转进滚动日志。"""

    def __init__(self, logger: logging.Logger, level: int) -> None:
        self._logger = logger
        self._level = level
        self._buffer = ""

    def write(self, message: str) -> int:
        if not message:
            return 0
        self._buffer += message
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            line = line.rstrip()
            if line:
                self._logger.log(self._level, line)
        return len(message)

    def flush(self) -> None:
        if self._buffer.strip():
            self._logger.log(self._level, self._buffer.rstrip())
        self._buffer = ""

    def isatty(self) -> bool:
        # uvicorn 的默认 formatter 会问这个；无控制台时必须明确回答 False
        return False

    def fileno(self) -> int:
        raise OSError("no console attached")

    @property
    def encoding(self) -> str:
        return "utf-8"

    @property
    def errors(self) -> str:
        return "replace"


def _setup_logging() -> logging.Logger:
    log_dir = _bootstrap_log_dir()
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        log_dir = Path(os.environ.get("TEMP") or ".") / "Doc2AudioStudio-logs"
        log_dir.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(_LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if not logger.handlers:
        handler = logging.handlers.RotatingFileHandler(
            log_dir / "app.log",
            maxBytes=2 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        )
        logger.addHandler(handler)

        # 有真实控制台时同时打到控制台，方便源码态调试
        if sys.__stdout__ is not None:
            console = logging.StreamHandler(sys.__stdout__)
            console.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
            logger.addHandler(console)
    return logger


LOG = _setup_logging()

# 把可能为 None 的标准流换成日志流（uvicorn / 第三方 print 都受益）
if sys.stdout is None:
    sys.stdout = _StreamToLogger(LOG, logging.INFO)  # type: ignore[assignment]
if sys.stderr is None:
    sys.stderr = _StreamToLogger(LOG, logging.ERROR)  # type: ignore[assignment]

# ---------------------------------------------------------------------------
# 第 1 步：SSL 证书（必须在 edge_tts / aiohttp 建连之前）
# ---------------------------------------------------------------------------
try:
    import certifi

    _CA_BUNDLE = certifi.where()
    os.environ.setdefault("SSL_CERT_FILE", _CA_BUNDLE)
    os.environ.setdefault("REQUESTS_CA_BUNDLE", _CA_BUNDLE)
    LOG.info("CA bundle: %s", _CA_BUNDLE)
except Exception as exc:  # pragma: no cover - certifi 一定会随包分发
    LOG.warning("certifi 不可用：%s", exc)

# ---------------------------------------------------------------------------
# 第 2 步：项目内模块（此时 config 已能算出冻结态路径）
# ---------------------------------------------------------------------------
from backend import config  # noqa: E402
from backend.main import app as fastapi_app  # noqa: E402
from backend.task_manager import batch_manager, task_manager  # noqa: E402

MUTEX_NAME = config.DESKTOP_MUTEX_NAME
WINDOW_TITLE = config.DESKTOP_WINDOW_TITLE

# ---------------------------------------------------------------------------
# 单实例锁：Windows 命名互斥锁 / macOS·Linux 文件排他锁
# ---------------------------------------------------------------------------
ERROR_ALREADY_EXISTS = 183

#: 当前平台是否用文件锁（Windows 走命名互斥锁）
USE_FILE_LOCK = os.name != "nt"


def _flock_try_exclusive(fd: int) -> Optional[bool]:
    """对 ``fd`` 加非阻塞排他锁。

    返回 ``True`` 加锁成功、``False`` 已被其它实例占用、``None`` 当前平台
    没有 ``fcntl``（Windows）。抽成独立函数是为了让测试可以模拟两种分支。
    """
    try:
        import fcntl
    except ImportError:  # pragma: no cover - Windows 没有 fcntl
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except (BlockingIOError, OSError):
        return False


def _flock_unlock(fd: int) -> None:
    """释放 ``fd`` 上的文件锁；没有 ``fcntl`` 时静默跳过。"""
    try:
        import fcntl
    except ImportError:  # pragma: no cover
        return
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    except Exception:
        pass


def read_lock_info(lock_path: Path) -> Dict[str, Any]:
    """读取锁文件里记录的运行信息（PID / 端口）；读不到就返回空字典。"""
    try:
        raw = Path(lock_path).read_text(encoding="utf-8").strip()
    except Exception:
        return {}
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


class SingleInstanceLock:
    """跨平台单实例锁。

    - Windows：``CreateMutexW`` 命名互斥锁（与 V2.0 完全一致）；
    - macOS / Linux：``fcntl.flock`` 非阻塞排他锁 + ``DATA_DIR/.desktop.lock``
      记录 PID / 端口，第二次启动可据此把浏览器指向正在运行的实例。
    """

    def __init__(
        self,
        name: str = MUTEX_NAME,
        lock_path: Optional[Path] = None,
        use_file_lock: Optional[bool] = None,
    ) -> None:
        self.name = name
        self.lock_path = Path(lock_path) if lock_path is not None else config.DESKTOP_LOCK_FILE
        self.use_file_lock = USE_FILE_LOCK if use_file_lock is None else bool(use_file_lock)
        self.handle: Optional[int] = None
        self.fd: Optional[int] = None
        self.already_running = False
        self.port: Optional[int] = None
        self._held = False

    # -- 获取 / 释放 -------------------------------------------------------
    def acquire(self) -> bool:
        if not self.use_file_lock:
            return self._acquire_mutex()
        return self._acquire_file_lock()

    def release(self) -> None:
        if self.use_file_lock:
            self._release_file_lock()
        else:
            self._release_mutex()

    # -- Windows 互斥锁 ----------------------------------------------------
    def _acquire_mutex(self) -> bool:
        if os.name != "nt":
            # 在非 Windows 上强制走互斥锁分支（测试用）：直接放行
            return True
        try:
            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            self.handle = kernel32.CreateMutexW(None, True, self.name)
            last_error = kernel32.GetLastError()
            if last_error == ERROR_ALREADY_EXISTS:
                self.already_running = True
                return False
            self._held = True
            return True
        except Exception as exc:
            LOG.warning("创建互斥锁失败，按单实例继续：%s", exc)
            return True

    def _release_mutex(self) -> None:
        if os.name != "nt" or not self.handle:
            self.handle = None
            return
        try:
            ctypes.windll.kernel32.CloseHandle(self.handle)  # type: ignore[attr-defined]
        except Exception:
            pass
        self.handle = None
        self._held = False

    # -- macOS / Linux 文件锁 --------------------------------------------
    def _acquire_file_lock(self) -> bool:
        try:
            self.lock_path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(self.lock_path), os.O_RDWR | os.O_CREAT, 0o644)
        except Exception as exc:
            LOG.warning("无法创建单实例锁文件 %s，按单实例继续：%s", self.lock_path, exc)
            return True

        locked = _flock_try_exclusive(fd)
        if locked is None:
            # 平台没有 fcntl（例如被误判成文件锁的 Windows）：只写运行信息
            LOG.debug("当前平台无 fcntl，单实例锁降级为仅记录运行信息")
            self.fd = fd
            self._write_lock_info()
            return True
        if not locked:
            self.already_running = True
            try:
                os.close(fd)
            except Exception:
                pass
            return False

        self.fd = fd
        self._held = True
        self._write_lock_info()
        LOG.info("已获取单实例文件锁：%s", self.lock_path)
        return True

    def _release_file_lock(self) -> None:
        if self.fd is not None:
            _flock_unlock(self.fd)
            try:
                os.close(self.fd)
            except Exception:
                pass
            self.fd = None
        self._held = False
        # 只清理自己创建的锁文件；已经被别的实例接手时不要误删
        try:
            if self.lock_path.exists() and read_lock_info(self.lock_path).get("pid") in (None, os.getpid()):
                self.lock_path.unlink()
        except Exception:
            pass

    # -- 运行信息 ---------------------------------------------------------
    def set_port(self, port: int) -> None:
        self.port = int(port)
        if self.fd is not None:
            self._write_lock_info()

    def _write_lock_info(self) -> None:
        if self.fd is None:
            return
        payload = {
            "pid": os.getpid(),
            "port": self.port,
            "platform": _bootstrap_platform_id(),
            "app": config.VERSION,
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            os.ftruncate(self.fd, 0)
            os.lseek(self.fd, 0, os.SEEK_SET)
            os.write(self.fd, data)
        except Exception as exc:
            LOG.debug("写入单实例锁信息失败：%s", exc)

    def existing_port(self) -> Optional[int]:
        """读取已有实例记录的端口（供二次启动时直接打开浏览器）。"""
        info = read_lock_info(self.lock_path)
        try:
            port = int(info.get("port") or 0)
        except (TypeError, ValueError):
            return None
        return port if 0 < port < 65536 else None


#: 兼容 V2.0 / V2.1 的旧类名与旧测试
SingleInstance = SingleInstanceLock


def focus_existing_window() -> None:
    """尝试把已运行的实例窗口拉到前台（仅 Windows 有窗口句柄可找）。"""
    if os.name != "nt":
        return
    try:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        hwnd = user32.FindWindowW(None, WINDOW_TITLE)
        if hwnd:
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
            LOG.info("已置顶运行中的窗口：%s", hwnd)
    except Exception as exc:
        LOG.warning("置顶已有窗口失败：%s", exc)


def notify(message: str, title: str = "中文语音工坊 · Doc2Audio") -> None:
    """无控制台时的最简提示（不依赖 pywebview）。"""
    LOG.info("提示：%s", message)
    platform_id = _bootstrap_platform_id()
    if platform_id == "macos":
        # 无控制台的 .app 里 print 看不到，用系统通知中心兜底
        try:
            import subprocess

            script = "display notification {} with title {}".format(
                json.dumps(message, ensure_ascii=False),
                json.dumps(title, ensure_ascii=False),
            )
            subprocess.run(["osascript", "-e", script], capture_output=True, timeout=5, check=False)
        except Exception:
            pass
        return
    if os.name != "nt":
        try:
            print(message)
        except Exception:
            pass
        return
    try:
        ctypes.windll.user32.MessageBoxW(None, message, title, 0x40)  # type: ignore[attr-defined]
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 端口与 Uvicorn
# ---------------------------------------------------------------------------
def find_free_port(
    base: int = config.DESKTOP_PORT_BASE,
    tries: int = config.DESKTOP_PORT_TRIES,
) -> int:
    """从 ``base`` 起探测首个空闲的 127.0.0.1 端口；全占则交给系统分配。"""
    for offset in range(tries):
        port = base + offset
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def start_server(port: int) -> "tuple[Any, threading.Thread]":
    """后台线程启动 uvicorn；直接传 app 对象，避免冻结态动态 import。"""
    import uvicorn

    server_config = uvicorn.Config(
        fastapi_app,
        host="127.0.0.1",
        port=port,
        log_config=None,
        log_level="info",
        access_log=False,
        use_colors=False,
        lifespan="on",
    )
    server = uvicorn.Server(server_config)
    thread = threading.Thread(target=server.run, name="uvicorn-desktop", daemon=True)
    thread.start()
    LOG.info("Uvicorn 已启动：127.0.0.1:%d（线程 %s）", port, thread.name)
    return server, thread


def wait_health(port: int, timeout: float = 20.0) -> bool:
    """轮询 /api/health，返回是否在超时内就绪。"""
    import urllib.error
    import urllib.request

    url = f"http://127.0.0.1:{port}/api/health"
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status == 200:
                    LOG.info("健康检查通过：%s", url)
                    return True
        except Exception:
            time.sleep(0.15)
    LOG.error("健康检查超时：%s", url)
    return False


def cleanup_tmp() -> None:
    """清理临时切片目录（保留目录本身）。"""
    import shutil

    try:
        for child in config.TMP_DIR.iterdir():
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                try:
                    child.unlink()
                except Exception:
                    pass
        LOG.info("已清理临时目录：%s", config.TMP_DIR)
    except Exception as exc:
        LOG.warning("清理临时目录失败：%s", exc)


def cancel_active_tasks() -> None:
    """取消所有进行中的单篇与批量任务。"""
    try:
        for state in list(getattr(task_manager, "_tasks", {}).values()):
            if state.status not in ("done", "failed", "cancelled"):
                task_manager.cancel(state.task_id)
        for batch in list(getattr(batch_manager, "_batches", {}).values()):
            if batch.status in ("pending", "running"):
                batch_manager.cancel(batch.batch_id)
        LOG.info("已请求取消进行中的任务")
    except Exception as exc:
        LOG.warning("取消任务失败：%s", exc)


# ---------------------------------------------------------------------------
# 启动过渡页
# ---------------------------------------------------------------------------
SPLASH_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>中文语音工坊 · Doc2Audio</title>
<style>
  :root { color-scheme: light; }
  * { box-sizing: border-box; }
  body {
    margin: 0; height: 100vh; display: flex; align-items: center; justify-content: center;
    background: #f5f7fa;
    font-family: "Microsoft YaHei", "PingFang SC", "Segoe UI", system-ui, sans-serif;
    color: #1f2937; user-select: none; overflow: hidden;
  }
  .card {
    width: 380px; padding: 40px 36px 32px; background: #fff; border-radius: 20px;
    box-shadow: 0 18px 48px rgba(37, 99, 235, .12), 0 2px 8px rgba(15, 23, 42, .06);
    text-align: center;
  }
  .logo {
    width: 76px; height: 76px; margin: 0 auto 20px; border-radius: 20px;
    background: linear-gradient(135deg, #2563eb, #4f8ef7);
    display: flex; align-items: center; justify-content: center;
    box-shadow: 0 10px 24px rgba(37, 99, 235, .28);
  }
  .logo svg { width: 44px; height: 44px; }
  h1 { margin: 0 0 6px; font-size: 19px; font-weight: 700; letter-spacing: .3px; }
  .sub { margin: 0 0 26px; font-size: 12.5px; color: #8a94a6; letter-spacing: .4px; }
  .spinner {
    width: 30px; height: 30px; margin: 0 auto 16px; border-radius: 50%;
    border: 3px solid #e3ecfd; border-top-color: #2563eb;
    animation: spin .85s linear infinite;
  }
  @keyframes spin { to { transform: rotate(360deg); } }
  #status { font-size: 13px; color: #56617a; min-height: 20px; transition: color .2s; }
  #status.error { color: #d9534f; }
  #hint { margin-top: 14px; font-size: 12px; color: #9aa4b6; line-height: 1.7; display: none; }
  #hint.show { display: block; }
  .dots::after { content: ''; animation: dots 1.4s steps(4, end) infinite; }
  @keyframes dots { 0% { content: ''; } 25% { content: '·'; } 50% { content: '··'; } 75% { content: '···'; } }
</style>
</head>
<body>
  <div class="card">
    <div class="logo">
      <svg viewBox="0 0 48 48" fill="none" xmlns="http://www.w3.org/2000/svg">
        <path d="M12 8h17l9 9v23a2 2 0 0 1-2 2H12a2 2 0 0 1-2-2V10a2 2 0 0 1 2-2z"
              fill="#fff" fill-opacity=".92"/>
        <path d="M29 8l9 9h-9V8z" fill="#dbeafe"/>
        <g stroke="#2563eb" stroke-width="2.4" stroke-linecap="round">
          <path d="M17 24v3"/><path d="M22 20v11"/><path d="M27 23v5"/>
        </g>
      </svg>
    </div>
    <h1>中文语音工坊 · Doc2Audio</h1>
    <p class="sub">把文档读成连贯自然的中文音频</p>
    <div class="spinner"></div>
    <div id="status">正在初始化语音引擎，请稍候<span class="dots"></span></div>
    <div id="hint"></div>
  </div>
</body>
</html>
"""


def splash_error_html(message: str) -> str:
    """启动失败时的兜底页面（替换过渡页内容）。"""
    safe = (
        message.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    )
    return SPLASH_HTML.replace(
        '<div class="spinner"></div>',
        '<div style="font-size:34px;line-height:1;margin-bottom:14px">⚠️</div>',
    ).replace(
        "正在初始化语音引擎，请稍候<span class=\"dots\"></span>",
        f'<span style="color:#d9534f">{safe}</span>',
    )


# ---------------------------------------------------------------------------
# JS Bridge：原生「另存为」
# ---------------------------------------------------------------------------
class DesktopApi:
    """暴露给前端的 ``window.pywebview.api``。"""

    def __init__(self) -> None:
        self._window: Any = None

    def attach(self, window: Any) -> None:
        self._window = window

    # -- 原生另存为 --------------------------------------------------------
    def save_file_dialog(self, default_name: str = "", source_rel_path: str = "") -> Dict[str, Any]:
        """把服务端文件另存到用户选定位置。

        ``source_rel_path`` 接受 ``/api/audio/x.mp3`` 这类相对 URL，也接受
        ``audio/x.mp3``；无论哪种都会先映射回 ``DATA_DIR`` 并校验未越界。
        """
        filename = (default_name or "").strip() or "中文语音工坊_导出"
        source = self._resolve_source(source_rel_path)
        if source is None:
            return {"saved": False, "error": "找不到要保存的文件。"}

        suffix = source.suffix or Path(filename).suffix
        if suffix and not filename.lower().endswith(suffix.lower()):
            filename += suffix

        target = self._ask_save_path(filename, suffix)
        if target is None:
            return {"saved": False, "cancelled": True}
        if isinstance(target, dict):  # 对话框本身报错
            return target

        try:
            import shutil

            shutil.copy2(source, target)
            LOG.info("另存为成功：%s -> %s", source, target)
            return {"saved": True, "path": target, "name": Path(target).name}
        except Exception as exc:
            LOG.warning("复制文件失败：%s", exc)
            return {"saved": False, "error": f"保存失败：{exc}"}

    def _ask_save_path(self, filename: str, suffix: str):
        """弹出「另存为」对话框。

        优先用 pywebview 的原生对话框（macOS WKWebView / Linux GTK 都支持，
        且不依赖 Tk）；拿不到时回退 tkinter；两者都不可用才报错。
        """
        if self._window is not None and hasattr(self._window, "create_file_dialog"):
            try:
                import webview

                picked = self._window.create_file_dialog(
                    webview.SAVE_DIALOG,
                    save_filename=filename,
                    file_types=(f"{suffix.lstrip('.') or '文件'} 文件 (*{suffix or '*'})", "所有文件 (*.*)"),
                )
                if not picked:
                    return None
                path = picked if isinstance(picked, str) else picked[0]
                if path and suffix and not str(path).lower().endswith(suffix.lower()):
                    path = f"{path}{suffix}"
                return str(path)
            except Exception as exc:
                LOG.warning("原生另存为对话框失败，回退 tkinter：%s", exc)

        try:
            import tkinter
            from tkinter import filedialog

            root = tkinter.Tk()
            root.withdraw()
            try:
                root.attributes("-topmost", True)
            except Exception:
                pass
            target = filedialog.asksaveasfilename(
                title="另存为",
                initialfile=filename,
                defaultextension=suffix,
                filetypes=[("音频/字幕文件", f"*{suffix}"), ("所有文件", "*.*")],
            )
            root.destroy()
        except Exception as exc:
            LOG.warning("另存为对话框失败：%s", exc)
            return {"saved": False, "error": f"无法打开保存对话框：{exc}"}

        return target or None

    @staticmethod
    def _resolve_source(rel: str) -> Optional[Path]:
        raw = (rel or "").strip()
        if not raw:
            return None
        raw = raw.split("?", 1)[0]
        for prefix in ("/api/audio/", "api/audio/", "/api/subtitles/", "api/subtitles/",
                       "/api/archives/", "api/archives/"):
            if raw.startswith(prefix):
                raw = raw[len(prefix):]
                break
        from urllib.parse import unquote

        name = Path(unquote(raw)).name
        if not name:
            return None
        for folder in (config.OUTPUT_DIR, config.SUBTITLE_DIR, config.ARCHIVE_DIR):
            candidate = (folder / name)
            try:
                resolved = candidate.resolve()
                resolved.relative_to(config.DATA_DIR.resolve())
            except Exception:
                continue
            if resolved.exists() and resolved.is_file():
                return resolved
        return None

    # -- 便捷信息 ----------------------------------------------------------
    def app_info(self) -> Dict[str, Any]:
        return config.desktop_info()


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def _open_in_browser(url: str) -> None:
    try:
        webbrowser.open(url)
        LOG.info("已在默认浏览器打开：%s", url)
    except Exception as exc:
        LOG.error("打开浏览器失败：%s", exc)


def _browser_fallback(port: int, server: Any) -> int:
    """降级路径：等服务就绪后再用系统默认浏览器打开。"""
    url = f"http://127.0.0.1:{port}/"
    if wait_health(port, timeout=20.0):
        _open_in_browser(url)
        try:
            print(f"[就绪] 已在默认浏览器打开：{url}")
        except Exception:
            pass
    else:
        notify("语音服务启动失败，请查看日志目录：\n" + str(config.LOGS_DIR))
    return _wait_forever(server)


def window_icon_path() -> Optional[Path]:
    """按平台挑窗口图标：Windows ``.ico`` / macOS ``.icns`` / Linux ``.png``。"""
    platform_id = _bootstrap_platform_id()
    names = {"windows": "app.ico", "macos": "app.icns", "linux": "app.png"}
    candidate = config.ASSETS_DIR / names.get(platform_id, "app.png")
    if candidate.exists():
        return candidate
    fallback = config.ASSETS_DIR / "app.png"
    return fallback if fallback.exists() else None


def webview_gui_hint() -> Optional[str]:
    """macOS 明确指定原生 ``cocoa``（WKWebView）；其它平台交给 pywebview 自选。"""
    return "cocoa" if _bootstrap_platform_id() == "macos" else None


def run_desktop(
    port: int,
    server: Any,
    instance: "SingleInstanceLock",
    thread: Optional[threading.Thread] = None,
) -> int:
    """创建 pywebview 窗口；失败则降级为浏览器模式。"""
    api = DesktopApi()
    try:
        import webview
    except Exception as exc:
        LOG.warning("pywebview 不可用（Linux 常见于缺少 WebKitGTK），降级为浏览器模式：%s", exc)
        return _browser_fallback(port, server)

    try:
        window = webview.create_window(
            WINDOW_TITLE,
            html=SPLASH_HTML,
            js_api=api,
            width=1360,
            height=880,
            min_size=(1080, 700),
            background_color="#f5f7fa",
            text_select=True,
        )
    except Exception as exc:
        LOG.warning("创建窗口失败，降级为浏览器模式：%s", exc)
        return _browser_fallback(port, server)

    api.attach(window)
    main_url = f"http://127.0.0.1:{port}/"
    closing_state = {"done": False}

    def _switch_to_main() -> None:
        ok = wait_health(port, timeout=20.0)
        try:
            if ok:
                window.load_url(main_url)
                LOG.info("已切换到主工作台：%s", main_url)
            else:
                window.load_html(
                    splash_error_html("语音引擎启动超时，请打开日志目录查看详情后重启应用。")
                )
        except Exception as exc:
            LOG.error("切换主界面失败：%s", exc)

    def _on_start() -> None:
        threading.Thread(target=_switch_to_main, name="health-watch", daemon=True).start()

    def _on_closing() -> None:
        if closing_state["done"]:
            return
        closing_state["done"] = True
        LOG.info("窗口关闭：开始优雅退出")
        cancel_active_tasks()
        try:
            server.should_exit = True
        except Exception:
            pass
        deadline = time.time() + config.DESKTOP_GRACEFUL_EXIT_SECONDS
        while time.time() < deadline and not getattr(server, "should_exit", True):
            time.sleep(0.1)
        cleanup_tmp()
        instance.release()
        LOG.info("已退出")

    try:
        window.events.closing += _on_closing
    except Exception as exc:
        LOG.warning("绑定关闭事件失败：%s", exc)

    try:
        icon = window_icon_path()
        start_kwargs: Dict[str, Any] = {"debug": False, "private_mode": False}
        gui = webview_gui_hint()
        if gui:
            start_kwargs["gui"] = gui
        if icon is not None:
            start_kwargs["icon"] = str(icon)
        try:
            webview.start(_on_start, **start_kwargs)
        except TypeError:
            # 老版本 pywebview 不接受 icon / gui 参数
            start_kwargs.pop("icon", None)
            start_kwargs.pop("gui", None)
            webview.start(_on_start, **start_kwargs)
    except Exception as exc:
        LOG.error("pywebview 启动失败，降级为浏览器模式：%s", exc)
        return _browser_fallback(port, server)

    # webview 主循环结束
    _on_closing()
    try:
        server.should_exit = True
    except Exception:
        pass
    return 0


def _wait_forever(server: Any) -> int:
    """浏览器降级模式下主线程驻留，直到 Ctrl+C 或服务退出。"""
    try:
        while not getattr(server, "should_exit", False):
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    return 0


def main(argv: Optional[list] = None) -> int:
    LOG.info("=== 中文语音工坊桌面版启动 ===")
    LOG.info(
        "版本 %s｜平台 %s｜运行模式 %s｜目录 %s",
        config.VERSION,
        config.PLATFORM_LABEL,
        config.RUN_MODE_LABEL,
        config.DATA_DIR,
    )
    LOG.info("资源目录 %s", config.RESOURCE_DIR)

    instance = SingleInstanceLock()
    if not instance.acquire():
        LOG.warning("检测到已有实例在运行")
        existing_port = instance.existing_port()
        if existing_port:
            _open_in_browser(f"http://127.0.0.1:{existing_port}/")
            notify("中文语音工坊已在运行中，已在浏览器打开正在使用的实例。")
            return 0
        focus_existing_window()
        notify("中文语音工坊已在运行中，请查看已打开的窗口。")
        return 0

    try:
        port = find_free_port()
        LOG.info("选定端口 %d", port)
        instance.set_port(port)
        server, thread = start_server(port)

        # 快速自检：服务起来了才开窗口，避免用户看到长时间白屏
        if not wait_health(port, timeout=20.0):
            notify(
                "语音服务启动失败，请查看日志目录：\n" + str(config.LOGS_DIR)
            )
            try:
                server.should_exit = True
            except Exception:
                pass
            cleanup_tmp()
            return 1

        return run_desktop(port, server, instance, thread)
    except Exception as exc:
        LOG.exception("桌面端启动异常：%s", exc)
        notify(f"启动失败：{exc}\n日志目录：{config.LOGS_DIR}")
        return 1
    finally:
        try:
            cleanup_tmp()
        except Exception:
            pass
        instance.release()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
