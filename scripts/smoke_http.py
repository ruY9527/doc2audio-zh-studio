"""本地服务冒烟脚本：真实走一遍 HTTP 接口（含中文编码、合成、Range 播放、历史）。"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:8000"
ROOT = Path(__file__).resolve().parent.parent

TITLE = "第一章 项目背景"
LONG = (
    "本项目需要把中文文档转换成连贯自然的语音，不能被逗号切碎，"
    "因为一旦按逗号切分，拼接处就会出现明显的断续感，听众会立刻察觉不自然，"
    "所以自然段内部必须整段送进语音引擎，让它自己处理气息与停顿，"
    "只有在超过六百字的长段落里，才允许在句号、问号、感叹号这类安全位置切开，"
    "切开之后还要在块与块之间插入极短的过渡静音，保证听感上依然是一口气读完。"
)
SECOND = "第二段内容，用来验证手动停顿标记能否被正确识别并落到成品音频里。"

ok_all = True


def show(name: str, ok: bool, detail: str = "") -> None:
    global ok_all
    ok_all = ok_all and ok
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" -> {detail}" if detail else ""))


with httpx.Client(base_url=BASE, timeout=60.0) as c:
    # 1. health
    r = c.get("/api/health")
    h = r.json()
    show("GET /api/health", r.status_code == 200 and h["status"] == "ok",
         f"ffmpeg={h['ffmpeg']['source']} doc={h['doc_parser']['doc_engine']}")

    # 2. 静态前端
    for path in ("/", "/styles.css", "/app.js"):
        r = c.get(path)
        show(f"GET {path}", r.status_code == 200, f"{len(r.content)} bytes")

    # 3. voices
    r = c.get("/api/voices")
    voices = r.json()
    fem = [v for v in voices["voices"] if v["gender"] == "female"]
    male = [v for v in voices["voices"] if v["gender"] == "male"]
    show("GET /api/voices 4女4男", len(fem) == 4 and len(male) == 4,
         f"female={len(fem)} male={len(male)}")

    # 4. preview（真实合成 + 缓存）
    vid = "zh-CN-XiaoxiaoNeural"
    r = c.get(f"/api/voices/{vid}/preview")
    show(f"GET /api/voices/{vid}/preview", r.status_code == 200 and len(r.content) > 4096,
         f"{len(r.content)} bytes {r.headers.get('content-type')}")
    cached = list((ROOT / "data" / "previews").glob(f"{vid}_*.mp3"))
    show("试听缓存落盘", bool(cached), str(cached[0].name) if cached else "无")
    t0 = time.time()
    c.get(f"/api/voices/{vid}/preview")
    show("试听二次命中缓存", (time.time() - t0) < 1.5, f"{(time.time() - t0) * 1000:.0f} ms")

    # 5. clean-text（中文结构必须正确识别）
    raw = f"{TITLE}\n{LONG}\n[停顿 2秒]\n{SECOND}"
    r = c.post("/api/clean-text", json={"text": raw})
    cleaned = r.json()
    show("POST /api/clean-text 标题识别", cleaned["structure"]["heading_count"] >= 1,
         f"heading={cleaned['structure']['heading_count']} "
         f"first={cleaned['structure']['first_heading']}")

    # 6. mark-pauses
    r = c.post("/api/mark-pauses", json={"text": raw, "auto_pause": True})
    marked = r.json()
    show("POST /api/mark-pauses 自动标停顿",
         r.status_code == 200 and "停顿" in marked["text"],
         f"插入 {marked.get('pause_count', '?')} 处")

    # 7. parse-file（.docx）
    import docx

    docx_path = ROOT / "data" / "tmp" / "_smoke.docx"
    docx_path.parent.mkdir(parents=True, exist_ok=True)
    document = docx.Document()
    document.add_heading(TITLE, level=1)
    document.add_paragraph(LONG)
    document.add_paragraph("[停顿 2秒]")
    document.add_paragraph(SECOND)
    document.save(str(docx_path))
    with docx_path.open("rb") as fp:
        r = c.post("/api/parse-file", files={"file": ("_smoke.docx", fp,
                   "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
    parsed = r.json()
    show("POST /api/parse-file .docx", r.status_code == 200 and len(parsed["text"]) > 100,
         f"{parsed['file_type']} / {len(parsed['text'])} 字")

    # 8. parse-file（.doc 无环境时的友好提示）
    r = c.post("/api/parse-file", files={"file": ("legacy.doc", b"\xd0\xcf\x11\xe0fake",
                                                  "application/msword")})
    if h["doc_parser"]["doc"]:
        show("POST /api/parse-file .doc（本机有 Word 引擎）", r.status_code != 500,
             f"status={r.status_code}")
    else:
        show("POST /api/parse-file .doc 友好提示",
             r.status_code == 400 and "Word" in r.text or "LibreOffice" in r.text,
             f"status={r.status_code}")

    # 9. synthesize → 轮询 → 完成
    payload = {
        "text": raw,
        "voice_id": vid,
        "rate": 1.0,
        "auto_pause": True,
        "pause_preset": "standard",
        "filename": "冒烟测试_带停顿",
    }
    r = c.post("/api/synthesize", json=payload)
    task = r.json()
    tid = task["task_id"]
    show("POST /api/synthesize 受理", r.status_code == 200, f"task={tid}")

    final = None
    progresses = []
    for _ in range(400):
        time.sleep(0.2)
        r = c.get(f"/api/tasks/{tid}")
        st = r.json()
        progresses.append(st["progress"])
        if st["status"] in ("done", "failed", "cancelled"):
            final = st
            break
    show("GET /api/tasks 进度推进", len(set(progresses)) >= 3 and final is not None,
         f"采样 {len(progresses)} 次，进度点 {sorted(set(progresses))[:8]}")
    show("合成完成", final is not None and final["status"] == "done",
         json.dumps(final, ensure_ascii=False)[:160] if final else "超时")

    # 10. 音频 Range + 下载
    if final and final["status"] == "done":
        result = final["result"] or {}
        fname = result["audio_filename"]
        r = c.get(f"/api/audio/{fname}", headers={"Range": "bytes=0-1023"})
        show("GET /api/audio Range 206",
             r.status_code == 206 and len(r.content) == 1024
             and r.headers.get("content-range", "").startswith("bytes 0-1023/"),
             r.headers.get("content-range", ""))
        r = c.get(f"/api/audio/{fname}?download=1")
        cd = r.headers.get("content-disposition", "")
        show("GET /api/audio?download=1", r.status_code == 200 and "attachment" in cd,
             cd[:90])
        show("成品时长合理（含 2 秒手动停顿）",
             result["duration_ms"] > 8000,
             f"{result['duration_label']} / {result['char_count']} 字")

        # 11. 历史记录
        r = c.get("/api/history")
        hist = r.json()
        show("GET /api/history 写入", len(hist["records"]) >= 1,
             f"{len(hist['records'])} 条，最新={hist['records'][0]['filename'] if hist['records'] else '-'}")
        if hist["records"]:
            rid = hist["records"][0]["id"]
            r = c.delete(f"/api/history/{rid}")
            show("DELETE /api/history/{id}", r.status_code == 200, f"status={r.status_code}")

print()
print("全部通过" if ok_all else "存在失败项")
sys.exit(0 if ok_all else 1)
