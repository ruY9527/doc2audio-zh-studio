"""CI 自检脚本：不联网、不落盘，只验证运行环境与前后端接线是否完好。

在 GitHub Actions 的每一步 pip install 之后、跑 pytest 之前执行，
把「装错了包 / ffmpeg 没绑上 / 前端资源丢了 / 路由挂了」这类问题
挡在测试之前，报错信息直指原因。

用法::

    python scripts/ci_check.py

全部通过时退出码为 0，任何一项失败退出码为 1。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_FAILED: list[str] = []
_PASSED = 0


def check(name: str, fn) -> None:
    """执行单项检查并打印结果。"""
    global _PASSED
    try:
        detail = fn()
    except Exception as exc:  # noqa: BLE001
        _FAILED.append(f"{name}: {type(exc).__name__}: {exc}")
        print(f"[FAIL] {name} -> {type(exc).__name__}: {exc}")
        return
    _PASSED += 1
    suffix = f" -> {detail}" if detail else ""
    print(f"[PASS] {name}{suffix}")


# ---------------------------------------------------------------------------
# 环境与依赖
# ---------------------------------------------------------------------------
def _modules() -> str:
    # 先绑定内建 ffmpeg，再导入 pydub，避免 pydub 在导入时打印
    # "Couldn't find ffmpeg or avconv" 的 RuntimeWarning。
    import backend.audio_merger as audio_merger

    audio_merger.ensure_ffmpeg()

    import edge_tts  # noqa: F401
    import fastapi  # noqa: F401
    import imageio_ffmpeg  # noqa: F401
    import pptx  # noqa: F401
    import pydub  # noqa: F401
    import pypdf  # noqa: F401
    from docx import Document  # noqa: F401
    from fastapi.testclient import TestClient  # noqa: F401
    from uvicorn import Config  # noqa: F401

    import backend.ai_rewriter  # noqa: F401
    import backend.video_exporter  # noqa: F401
    import backend.config  # noqa: F401
    import backend.doc_parser  # noqa: F401
    import backend.main  # noqa: F401
    import backend.pronunciation  # noqa: F401
    import backend.presets  # noqa: F401
    import backend.bgm  # noqa: F401
    import backend.update_checker  # noqa: F401
    import backend.subtitle_generator  # noqa: F401
    import backend.task_manager  # noqa: F401
    import backend.text_processor  # noqa: F401
    import backend.tts_engine  # noqa: F401

    return "backend 14 模块 + 全部第三方依赖导入成功"


def _audioop() -> str:
    """pydub 依赖 audioop；Python 3.13 起由 audioop-lts 兜底。"""
    import audioop  # noqa: F401

    return f"pydub 依赖可用（Python {sys.version_info.major}.{sys.version_info.minor}）"


def _ffmpeg() -> str:
    from backend.audio_merger import ensure_ffmpeg

    path = Path(ensure_ffmpeg())
    if not path.exists():
        raise FileNotFoundError(f"内绑 ffmpeg 路径不存在：{path}")
    result = subprocess.run(
        [str(path), "-version"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg 无法执行：{result.stderr.strip()[:200]}")
    banner = (result.stdout or "").splitlines()[0] if result.stdout else "ffmpeg"
    return f"{banner.strip()[:60]} | {path.name}"


def _voices() -> str:
    from backend import config

    names = [v["name"] for v in config.VOICES]
    female = [v for v in config.VOICES if v["gender"] == "female"]
    male = [v for v in config.VOICES if v["gender"] == "male"]
    if len(config.VOICES) != 8:
        raise AssertionError(f"应有 8 位播音员，实际 {len(config.VOICES)}")
    if len(female) != 4 or len(male) != 4:
        raise AssertionError(f"应为 4 女 4 男，实际 {len(female)}/{len(male)}")
    if config.DEFAULT_VOICE_ID not in config.VOICE_MAP:
        raise AssertionError("默认播音员不在音色表中")
    return f"8 位（4 女 4 男）：{'、'.join(names)}"


def _constants() -> str:
    from backend import config

    missing = [
        name
        for name in (
            "PAUSE_PRESETS",
            "PAUSE_LIMITS",
            "DEFAULT_PAUSE_PROFILE",
            "DEFAULT_TAG_PAUSE_MS",
            "TONE_PRESETS",
            "VOICE_ALIASES",
            "SUBTITLE_FORMATS",
            "PPTX_MODES",
        )
        if not getattr(config, name, None)
    ]
    if missing:
        raise AssertionError(f"缺少配置常量：{missing}")
    if set(config.SUBTITLE_FORMATS) != {"srt", "lrc", "vtt"}:
        raise AssertionError("字幕格式应为 srt/lrc/vtt")
    if set(config.PPTX_MODES) != {"smart", "notes_only", "slides_and_notes"}:
        raise AssertionError("PPTX 模式配置不正确")
    return f"版本 {config.VERSION} · 停顿预设 {len(config.PAUSE_PRESETS)} · 语气预设 {len(config.TONE_PRESETS)}"


# ---------------------------------------------------------------------------
# 核心算法（离线可验证部分）
# ---------------------------------------------------------------------------
SAMPLE = (
    "第一章 开场\n\n"
    "欢迎各位莅临今天的分享。[停顿 1秒]\n\n"
    "[声音:云健]各位好，我是云健，今天由我为大家介绍。\n\n"
    "[声音:晓晓][语气:沉稳]我是晓晓，很高兴和你搭档。\n\n"
    "[语速 0.85x][强调]请特别留意这一段重点内容。[/强调][恢复默认]\n\n"
    "第二章 收尾\n\n"
    "以上是全部内容，感谢聆听。"
)


def _segments() -> str:
    from backend.text_processor import build_segments

    segments = build_segments(SAMPLE)
    speech = [s for s in segments if s.type == "speech"]
    if not speech:
        raise AssertionError("未产出任何语音片段")

    joined = "".join(s.text for s in speech)
    for token in ("[声音", "[语气", "[语速", "[强调", "[/强调", "[恢复默认", "[停顿"):
        if token in joined:
            raise AssertionError(f"控制标签泄露进朗读文本：{token}")

    voices = {s.voice_id for s in speech if s.voice_id}
    if len(voices) < 2:
        raise AssertionError(f"多角色未生效，仅识别到 {voices}")

    if not any((s.rate or 1.0) < 0.9 for s in speech):
        actual = sorted({round(s.rate or 1.0, 3) for s in speech})
        raise AssertionError(f"局部语速未生效，实际 {actual}")
    if not any(s.volume != "+0%" or s.pitch != "+0Hz" for s in speech):
        raise AssertionError("语气预设（音量/音高）未生效")

    manual = [s for s in segments if s.type == "pause" and s.manual]
    if not any(s.duration_ms == 1000 for s in manual):
        raise AssertionError("手动停顿 [停顿 1秒] 未解析为 1000ms")

    # 同一自然段内直接切换角色时，必须插入 300ms 柔和换人停顿。
    inline = build_segments("第一句。[声音:云健]第二句。[声音:晓晓]第三句。")
    gaps = [
        s.duration_ms
        for s in inline
        if s.type == "pause" and not s.manual and s.duration_ms == 300
    ]
    if len(gaps) < 2:
        raise AssertionError(f"换人停顿未插入，实际停顿 {[(s.type, s.duration_ms) for s in inline]}")

    return f"{len(segments)} 段（语音 {len(speech)}）· 角色 {len(voices)} · 手动停顿 {len(manual)}"


def _no_comma_split() -> str:
    """防断续底线：200 字多逗号自然段必须整段合成。"""
    from backend.text_processor import build_segments

    body = "，".join(["这是一句用于验证防断续策略的中文内容"] * 10) + "。"
    segments = build_segments(body)
    speech = [s for s in segments if s.type == "speech"]
    if len(speech) != 1:
        raise AssertionError(f"多逗号自然段被切成 {len(speech)} 块（应整段合成）")
    return f"{len(body)} 字自然段保持 1 块"


def _subtitles() -> str:
    from backend import subtitle_generator as sg

    events = [
        {"start_ms": 0, "end_ms": 1800, "text": "第一章 开场"},
        {"start_ms": 2800, "end_ms": 5200, "text": "欢迎各位莅临今天的分享，今天我们聊聊文档转音频。"},
    ]
    lines = sg.normalize_lines(sg.build_lines(events))
    if not lines:
        raise AssertionError("未产出字幕行")
    for prev, cur in zip(lines, lines[1:]):
        if cur.start_ms < prev.end_ms:
            raise AssertionError("字幕时间轴出现重叠")
    srt, lrc, vtt = sg.to_srt(lines), sg.to_lrc(lines), sg.to_vtt(lines)
    if "-->" not in srt or "WEBVTT" not in vtt or not lrc.strip():
        raise AssertionError("字幕三种格式导出异常")
    if "[声音" in srt or "[停顿" in srt:
        raise AssertionError("字幕中残留控制标签")
    return f"{len(lines)} 行 · srt/lrc/vtt 均可导出"


def _doc_parser() -> str:
    from backend import config
    from backend.doc_parser import SUPPORTED_EXTENSIONS

    for ext in (".docx", ".doc", ".txt", ".md", ".pptx", ".pdf"):
        if ext not in SUPPORTED_EXTENSIONS:
            raise AssertionError(f"缺少后缀支持：{ext}")
    if set(config.FILE_TYPE_LABELS) < {"docx", "pptx", "pdf"}:
        raise AssertionError("文件类型徽标配置缺失")
    return f"{len(SUPPORTED_EXTENSIONS)} 种后缀"


# ---------------------------------------------------------------------------
# HTTP 接口（不联网、不落盘）
# ---------------------------------------------------------------------------
def _api() -> str:
    from fastapi.testclient import TestClient

    from backend.main import app

    client = TestClient(app)

    health = client.get("/api/health")
    if health.status_code != 200:
        raise AssertionError(f"/api/health 返回 {health.status_code}")
    body = health.json()
    if body.get("ffmpeg", {}).get("ok") is not True:
        raise AssertionError("health 报告 ffmpeg 不可用")
    if body.get("version") != "2.3.0":
        raise AssertionError(f"版本号异常：{body.get('version')}")
    for route in (
        "/api/pronunciation",
        "/api/bgm",
        "/api/presets",
        "/api/desktop/check-update",
        "/api/ai/settings",
        "/api/video/capabilities",
    ):
        resp = client.get(route)
        if resp.status_code != 200:
            raise AssertionError(f"{route} 返回 {resp.status_code}")

    voices = client.get("/api/voices")
    if voices.status_code != 200 or len(voices.json().get("voices", [])) != 8:
        raise AssertionError("/api/voices 播音员数量异常")

    stats = client.post("/api/stats", json={"text": SAMPLE})
    if stats.status_code != 200:
        raise AssertionError(f"/api/stats 返回 {stats.status_code}")
    stats_body = stats.json()
    if stats_body.get("voice_count", 0) < 2 or stats_body.get("chapter_count", 0) < 2:
        raise AssertionError(f"统计异常：voices={stats_body.get('voice_count')} chapters={stats_body.get('chapter_count')}")

    cleaned = client.post("/api/clean-text", json={"text": SAMPLE})
    if cleaned.status_code != 200 or not cleaned.json().get("text"):
        raise AssertionError("/api/clean-text 异常")

    marked = client.post("/api/mark-pauses", json={"text": "第一段。\n\n第二段。"})
    if marked.status_code != 200 or marked.json().get("pause_count", 0) < 1:
        raise AssertionError("/api/mark-pauses 异常")

    for path in ("/", "/styles.css", "/app.js"):
        resp = client.get(path)
        if resp.status_code != 200 or not resp.content:
            raise AssertionError(f"静态资源 {path} 返回 {resp.status_code}")

    missing = client.get("/api/audio/__not_exist__.mp3")
    if missing.status_code != 404:
        raise AssertionError(f"缺失音频应返回 404，实际 {missing.status_code}")

    return "health/voices/stats/clean-text/mark-pauses/静态资源 全通"


def _v23_hygiene() -> str:
    """V2.3 仓库卫生：视频目录占位文件 + AI 密钥不得入库。"""
    keep = ROOT / "data" / "videos" / ".gitkeep"
    if not keep.exists():
        raise FileNotFoundError("缺少 data/videos/.gitkeep（V2.3 讲解视频输出目录）")
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    if "ai_settings.json" not in gitignore:
        raise AssertionError(".gitignore 未忽略 data/ai_settings.json（API Key 可能入库）")
    return "data/videos/.gitkeep 存在 · ai_settings.json 已忽略"


def _frontend() -> str:
    html = ROOT / "frontend" / "index.html"
    css = ROOT / "frontend" / "styles.css"
    js = ROOT / "frontend" / "app.js"
    for path in (html, css, js):
        if not path.exists() or path.stat().st_size < 1024:
            raise FileNotFoundError(f"前端资源缺失或过小：{path}")
    html_text = html.read_text(encoding="utf-8")
    for needle in (
        "styles.css", "app.js", "modeSwitch", "batchView", "subtitleToggle",
        "previewSelectionBtn", "pronDictBtn", "bgmToggle", "exportFormatSelect",
        "scenePresetSelect", "saveProjectBtn", "checkUpdateBtn",
        "aiRewriteBtn", "aiModal", "exportVideoMode", "m4bOptions", "videoPlayer",
    ):
        if needle not in html_text:
            raise AssertionError(f"index.html 缺少 {needle}")
    js_text = js.read_text(encoding="utf-8")
    for needle in (
        "PAUSE_TOKEN_RE", "DIRECTIVE_RE", "stripControlTags", "batchUpload",
        "selectionInfo", "toggleSelectionPreview", "renderPronRules",
        "collectBgmConfig", "buildProject", "checkUpdateBtn",
        "startAiRewrite", "stagePptxForVideo", "onVideoComplete", "updateM4bOptions",
    ):
        if needle not in js_text:
            raise AssertionError(f"app.js 缺少 {needle}")
    return f"html {html.stat().st_size}B / css {css.stat().st_size}B / js {js.stat().st_size}B"


def main() -> int:
    print("=" * 66)
    print("  Doc2Audio CI 自检")
    print("=" * 66)

    check("模块导入", _modules)
    check("audioop 可用", _audioop)
    check("ffmpeg 内绑可用", _ffmpeg)
    check("播音员配置", _voices)
    check("配置常量", _constants)
    check("多角色/语气解析", _segments)
    check("防断续（不按逗号切分）", _no_comma_split)
    check("字幕生成", _subtitles)
    check("文档解析能力", _doc_parser)
    check("V2.3 仓库卫生", _v23_hygiene)
    check("HTTP 接口", _api)
    check("前端资源", _frontend)

    print("-" * 66)
    if _FAILED:
        print(f"自检失败：{len(_FAILED)} 项不通过（通过 {_PASSED} 项）")
        for item in _FAILED:
            print(f"  - {item}")
        return 1
    print(f"自检全部通过：{_PASSED} 项")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
