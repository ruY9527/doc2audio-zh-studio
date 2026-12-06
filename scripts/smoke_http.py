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

    # ==================================================================
    # V2.0 新增能力
    # ==================================================================
    print()
    print("=== V2.0 新增能力 ===")

    # 12. /api/stats 多角色统计
    v2_text = (
        "第一章 联调\n\n"
        "欢迎各位莅临今天的分享。[停顿 2秒]\n\n"
        "[声音:云健]各位好，我是云健，今天由我为大家介绍。\n\n"
        "[声音:晓晓]我是晓晓，很高兴和你搭档。\n\n"
        "[语速 0.85x][语气:沉稳]这一段用于验证局部语速与语气标签是否生效。\n\n"
        "[强调]请特别留意这一段重点内容。[/强调]\n\n"
        "[恢复默认]后面恢复常态继续讲述。\n\n"
        "第二章 收尾\n\n"
        "以上是全部内容，感谢聆听。"
    )
    r = c.post("/api/stats", json={"text": v2_text})
    st = r.json()
    show("POST /api/stats 多角色统计",
         r.status_code == 200 and st["voice_count"] >= 2 and st["chapter_count"] >= 2,
         f"voices={st['voice_count']} chapters={st['chapter_count']} chars={st['char_count']}")

    # 13. 清洗后保留用户指令标签（编辑态可见），但合成产物必须零泄露
    r = c.post("/api/clean-text", json={"text": v2_text})
    cleaned_v2 = r.json()["text"]
    show("清洗保留用户指令标签（便于继续编辑）",
         "[声音:云健]" in cleaned_v2 and "停顿" in cleaned_v2,
         f"{len(cleaned_v2)} 字")

    # 14. 多角色 + 字幕合成
    payload_v2 = {
        "text": v2_text,
        "voice_id": vid,
        "rate": 1.0,
        "auto_pause": True,
        "pause_preset": "standard",
        "filename": "冒烟V2_多角色字幕",
        "generate_subtitles": True,
        "split_by_chapter": False,
    }
    r = c.post("/api/synthesize", json=payload_v2)
    tid2 = r.json()["task_id"]
    final2 = None
    for _ in range(600):
        time.sleep(0.2)
        st2 = c.get(f"/api/tasks/{tid2}").json()
        if st2["status"] in ("done", "failed", "cancelled"):
            final2 = st2
            break
    show("多角色+字幕合成完成", final2 is not None and final2["status"] == "done",
         (final2 or {}).get("error") or (final2 or {}).get("result", {}).get("duration_label", "-"))

    if final2 and final2["status"] == "done":
        res2 = final2["result"]
        show("返回字幕文件名", set(res2.get("subtitles", {})) == {"srt", "lrc", "vtt"},
             str(res2.get("subtitles")))
        show("多角色识别", res2.get("voice_count", 0) >= 2,
             f"voice_count={res2.get('voice_count')} names={res2.get('voice_names')}")

        # 15. 字幕三格式下载 + 时间轴校验
        srt_name = (res2.get("subtitles") or {}).get("srt")
        if srt_name:
            r = c.get(f"/api/subtitles/{srt_name}")
            srt_text = r.text
            show("GET /api/subtitles/{srt}",
                 r.status_code == 200 and "-->" in srt_text,
                 f"{len(srt_text)} 字符 {r.headers.get('content-type')}")
            import re as _re

            def _ms(clock: str) -> int:
                m = _re.match(r"(\d+):(\d+):(\d+)[,.](\d+)", clock.strip())
                return ((int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))) * 1000
                        + int(m.group(4)))

            stamps = _re.findall(r"(\d+:\d+:\d+[,.]\d+) --> (\d+:\d+:\d+[,.]\d+)", srt_text)
            pairs = [(_ms(a), _ms(b)) for a, b in stamps]
            monotonic = all(pairs[i][0] >= pairs[i - 1][1] for i in range(1, len(pairs)))
            tail_ok = bool(pairs) and abs(pairs[-1][1] - res2["duration_ms"]) <= 1500
            show("SRT 时间轴单调无重叠", monotonic and len(pairs) >= 5, f"{len(pairs)} 条")
            show("SRT 末条对齐 MP3 总时长", tail_ok,
                 f"末条={pairs[-1][1] if pairs else '-'}ms / mp3={res2['duration_ms']}ms")
            gap_ok = any(1500 <= (pairs[i][0] - pairs[i - 1][1]) <= 2600 for i in range(1, len(pairs)))
            show("2 秒手动停顿体现在时间轴", gap_ok, "存在 1.5~2.6s 空档")
            # 只检查「方括号标签」是否残留；正文里出现「语速」「语气」这类词是正常内容
            leaked = _re.findall(r"[\[［【][^\]］】]{0,20}[\]］】]", srt_text)
            show("字幕正文零标签泄露", not leaked, f"残留={leaked[:5] if leaked else '无'}")

        for fmt in ("lrc", "vtt"):
            name = (res2.get("subtitles") or {}).get(fmt)
            if not name:
                continue
            r = c.get(f"/api/subtitles/{name}")
            ok = r.status_code == 200 and (("[00:" in r.text) if fmt == "lrc" else r.text.startswith("WEBVTT"))
            show(f"GET /api/subtitles/{{{fmt}}}", ok, f"{len(r.text)} 字符")

    # 16. 分章拆分 + zip
    payload_ch = dict(payload_v2)
    payload_ch.update({"split_by_chapter": True, "filename": "冒烟V2_分章"})
    r = c.post("/api/synthesize", json=payload_ch)
    tid3 = r.json()["task_id"]
    final3 = None
    for _ in range(900):
        time.sleep(0.2)
        st3 = c.get(f"/api/tasks/{tid3}").json()
        if st3["status"] in ("done", "failed", "cancelled"):
            final3 = st3
            break
    show("分章拆分完成", final3 is not None and final3["status"] == "done",
         (final3 or {}).get("error") or "ok")
    if final3 and final3["status"] == "done":
        res3 = final3["result"]
        chapters = res3.get("chapters") or []
        show("分章数量", len(chapters) >= 2, f"{len(chapters)} 章")
        show("分章带字幕", all(ch.get("subtitles") for ch in chapters), str(
            [ch["filename"] for ch in chapters]))
        zname = res3.get("zip_filename")
        if zname:
            r = c.get(f"/api/archives/{zname}?download=1")
            show("GET /api/archives/{zip}", r.status_code == 200 and r.content[:2] == b"PK",
                 f"{len(r.content)} bytes {zname}")

    # 17. 批量上传 + 启动 + 打包
    files = []
    for i in range(2):
        p = ROOT / "data" / "tmp" / f"_smoke_batch_{i}.txt"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"第{'一' if i == 0 else '二'}份批量文档。\n\n这是第 {i + 1} 个文件的正文内容，用于验证批量队列。",
                     encoding="utf-8")
        files.append(("files", (p.name, p.open("rb"), "text/plain")))
    try:
        r = c.post("/api/batch/upload", files=files)
    finally:
        for _, (_, fp, _) in files:
            fp.close()
    up = r.json()
    show("POST /api/batch/upload", r.status_code == 200 and up["ready"] == 2,
         f"total={up['total']} ready={up['ready']} failed={up['failed']}")
    ids = [it["item_id"] for it in up["items"] if it["item_id"]]

    r = c.post("/api/batch/start", json={
        "item_ids": ids, "voice_id": vid, "rate": 1.0, "auto_pause": True,
        "pause_preset": "standard", "generate_subtitles": True,
    })
    bid = r.json()["batch_id"]
    show("POST /api/batch/start", r.status_code == 200, f"batch={bid}")

    batch_final = None
    for _ in range(1200):
        time.sleep(0.25)
        bt = c.get(f"/api/batch/{bid}").json()
        if bt["status"] in ("done", "failed", "cancelled"):
            batch_final = bt
            break
    show("批量队列跑完", batch_final is not None and batch_final["status"] == "done",
         (batch_final or {}).get("message") or "-")
    if batch_final:
        done_items = [it for it in batch_final["items"] if it["status"] == "done"]
        show("批量每项完成", len(done_items) == 2, f"done={len(done_items)}/2")
        if batch_final.get("zip_url"):
            zname = batch_final["zip_url"].rsplit("/", 1)[-1]
            r = c.get(f"/api/archives/{zname}?download=1")
            show("批量 zip 可下载", r.status_code == 200 and r.content[:2] == b"PK",
                 f"{len(r.content)} bytes")

    # 18. pptx / pdf 解析（动态生成）
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    blank = prs.slide_layouts[6]
    s1 = prs.slides.add_slide(blank)
    s1.shapes.add_textbox(Inches(1), Inches(1), Inches(6), Inches(1)).text_frame.text = "封面"
    s1.notes_slide.notes_text_frame.text = "这一页用备注来朗读，备注里写了完整介绍。"
    s2 = prs.slides.add_slide(blank)
    s2.shapes.add_textbox(Inches(1), Inches(1), Inches(6), Inches(1)).text_frame.text = "使用流程"
    s2.shapes.add_textbox(Inches(1), Inches(2), Inches(6), Inches(2)).text_frame.text = "第一步上传文档。第二步选择播音员。"
    pptx_path = ROOT / "data" / "tmp" / "_smoke.pptx"
    prs.save(str(pptx_path))
    with pptx_path.open("rb") as fp:
        r = c.post("/api/parse-file",
                   files={"file": ("_smoke.pptx", fp, "application/vnd.openxmlformats-officedocument.presentationml.presentation")},
                   data={"pptx_mode": "smart", "slide_pause_ms": "1200"})
    pp = r.json()
    show("POST /api/parse-file .pptx（智能取备注）",
         r.status_code == 200 and "备注里写了完整介绍" in pp["text"] and "[停顿 1.2秒]" in pp["text"],
         f"{pp.get('file_type')} / {len(pp['text'])} 字")

    try:
        import pymupdf as _fitz
    except ImportError:
        _fitz = None
    if _fitz is not None:
        doc = _fitz.open()
        for page_no in range(1, 4):
            page = doc.new_page()
            page.insert_text((50, 60), "公司内部资料 严禁外传", fontname="china-s", fontsize=12)
            y = 100
            for line in ("第一段正文在这里，句子被硬换行打断，", "需要合并成一句话。",
                         "第二段正文补足内容，", "让有效字符足够多。"):
                page.insert_text((50, y), line, fontname="china-s", fontsize=12)
                y += 22
            page.insert_text((280, 780), f"- {page_no} -", fontname="china-s", fontsize=10)
        pdf_path = ROOT / "data" / "tmp" / "_smoke.pdf"
        doc.save(str(pdf_path))
        doc.close()
        with pdf_path.open("rb") as fp:
            r = c.post("/api/parse-file", files={"file": ("_smoke.pdf", fp, "application/pdf")})
        pd = r.json()
        text_pdf = pd.get("text", "")
        show("POST /api/parse-file .pdf（页眉/页码剔除 + 断行合并）",
             r.status_code == 200 and "公司内部资料" not in text_pdf
             and "第一段正文在这里，句子被硬换行打断，需要合并成一句话。" in text_pdf,
             f"{len(text_pdf)} 字")

    # 19. 清理历史
    r = c.get("/api/history")
    records = r.json()["records"]
    if records:
        rid = records[0]["id"]
        r = c.delete(f"/api/history/{rid}")
        show("DELETE /api/history/{id}", r.status_code == 200, f"status={r.status_code}")
    for rec in records[1:]:
        c.delete(f"/api/history/{rec['id']}")
    r = c.get("/api/history")
    show("历史清理", len(r.json()["records"]) == 0, f"{len(r.json()['records'])} 条")

print()
print("全部通过" if ok_all else "存在失败项")
sys.exit(0 if ok_all else 1)
