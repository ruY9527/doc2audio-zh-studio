"""V3.4.0 Headless CLI 命令行模式（无界面脚本/流水线集成）。

用法示例::

    python app.py convert article.docx -o out.mp3 --voice 晓晓 --rate 1.05 --subtitles
    python app.py convert ./docs/ --out-dir ./audio_out --mastering podcast_warm
    python app.py inspect draft.md --json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from . import config, doc_parser, pronunciation_inspector, task_manager, waveform_video


def _resolve_voice_arg(voice_arg: str) -> str:
    raw = (voice_arg or "").strip()
    if not raw:
        return config.DEFAULT_VOICE_ID
    resolved = config.resolve_voice_token(raw)
    return resolved or raw


def _collect_input_files(target: Path) -> List[Path]:
    allowed = {".docx", ".doc", ".pptx", ".pdf", ".txt", ".md", ".markdown"}
    if target.is_file():
        return [target]
    if target.is_dir():
        return sorted(p for p in target.iterdir() if p.is_file() and p.suffix.lower() in allowed)
    return []


async def _run_convert_file(
    src: Path,
    *,
    out_file: Optional[Path],
    out_dir: Optional[Path],
    voice_id: str,
    rate: float,
    export_format: str,
    subtitles: bool,
    mastering: str,
    waveform_aspect: str,
    waveform_theme: str,
) -> Dict[str, Any]:
    parsed = doc_parser.parse_file(src, src.name)
    text = parsed.text or ""
    if not text.strip():
        raise ValueError(f"文件 {src.name} 未提取到有效正文。")

    work_dir = config.TMP_DIR / f"cli_{src.stem}"
    record, _ = await task_manager.render_document(
        text=text,
        voice_id=voice_id,
        work_dir=work_dir,
        rate=rate,
        auto_pause=True,
        filename=out_file.stem if out_file else src.stem,
        source_name=src.name,
        generate_subtitles=subtitles,
        export_format=export_format,
        voice_mastering=mastering,
    )

    generated_audio = config.OUTPUT_DIR / record["audio_filename"]
    final_audio = generated_audio
    if out_file:
        out_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(generated_audio, out_file)
        final_audio = out_file
    elif out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)
        dest = out_dir / generated_audio.name
        shutil.copy2(generated_audio, dest)
        final_audio = dest
        for sub_name in (record.get("subtitles") or {}).values():
            sp = config.SUBTITLE_DIR / sub_name
            if sp.exists():
                shutil.copy2(sp, out_dir / sp.name)

    video_path_str = ""
    if waveform_aspect:
        target_mp4 = final_audio.with_suffix(".mp4")
        srt_name = (record.get("subtitles") or {}).get("srt")
        srt_path = (config.SUBTITLE_DIR / srt_name) if srt_name else None
        waveform_video.export_waveform_video(
            final_audio,
            target_mp4,
            title=src.stem,
            aspect=waveform_aspect,
            theme=waveform_theme or "tech_blue",
            srt_path=srt_path,
            burn_subtitles=bool(srt_path and srt_path.exists()),
        )
        video_path_str = str(target_mp4)

    return {
        "input": str(src),
        "output": str(final_audio),
        "video": video_path_str,
        "duration_label": record.get("duration_label", ""),
        "char_count": record.get("char_count", 0),
        "cache_hits": record.get("cache_hits", 0),
    }


def run_cli(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="doc2audio", description="中文语音工坊 · Headless CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_conv = sub.add_parser("convert", help="无界面静默转换单个文档或整个目录")
    p_conv.add_argument("input", help="输入文件或目录路径")
    p_conv.add_argument("-o", "--output", default="", help="输出音频文件路径（仅单文件模式有效）")
    p_conv.add_argument("--out-dir", default="", help="输出目录路径")
    p_conv.add_argument("--voice", default=config.DEFAULT_VOICE_ID, help="播音员名称或 Voice ID")
    p_conv.add_argument("--rate", type=float, default=1.0, help="语速（0.75 ~ 1.5）")
    p_conv.add_argument("--format", default="mp3_128", help="导出格式（mp3_128 / mp3_192 / mp3_320 / wav / m4a / m4b）")
    p_conv.add_argument("--subtitles", action="store_true", help="同步导出 SRT/LRC/VTT 字幕")
    p_conv.add_argument("--mastering", default="raw", help="人声母带预设（raw / podcast_warm / course_clear / radio_vintage）")
    p_conv.add_argument("--waveform-video", default="", help="可选同步渲染声波视频画幅（16:9 / 9:16 / 1:1）")
    p_conv.add_argument("--theme", default="tech_blue", help="声波视频视觉主题")
    p_conv.add_argument("--json", action="store_true", help="以 JSON 格式输出结果")

    p_ins = sub.add_parser("inspect", help="对文稿执行智能读音体检（多音字/缩写/符号）")
    p_ins.add_argument("input", help="输入文档路径")
    p_ins.add_argument("--json", action="store_true", help="以 JSON 格式输出结果")

    args = parser.parse_args(list(argv) if argv is not None else None)
    target = Path(args.input)
    if not target.exists():
        print(f"错误：找不到路径 {target}", file=sys.stderr)
        return 1

    if args.command == "inspect":
        parsed = doc_parser.parse_file(target, target.name)
        report = pronunciation_inspector.inspect_pronunciation(parsed.text or "")
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(f"读音体检完成：共 {report['total']} 项（待处理 {report['uncovered']}，已覆盖 {report['covered']}）")
            for it in report["items"][:30]:
                mark = "✓" if it["covered"] else "!"
                print(f"  [{mark}] {it['term']} ({it['category_label']} ×{it['count']}) -> 建议：{it['suggestion']}")
        return 0

    files = _collect_input_files(target)
    if not files:
        print("错误：未找到受支持的文档文件（.docx/.doc/.pptx/.pdf/.txt/.md）。", file=sys.stderr)
        return 1

    voice_id = _resolve_voice_arg(args.voice)
    out_file = Path(args.output) if args.output and len(files) == 1 else None
    out_dir = Path(args.out_dir) if args.out_dir else None

    async def _batch() -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        for f in files:
            res = await _run_convert_file(
                f,
                out_file=out_file,
                out_dir=out_dir,
                voice_id=voice_id,
                rate=args.rate,
                export_format=args.format,
                subtitles=args.subtitles,
                mastering=args.mastering,
                waveform_aspect=args.waveform_video,
                waveform_theme=args.theme,
            )
            results.append(res)
        return results

    try:
        items = asyncio.run(_batch())
    except Exception as exc:
        print(f"合成失败：{exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps({"ok": True, "items": items}, ensure_ascii=False, indent=2))
    else:
        for it in items:
            print(f"[OK] {it['input']} -> {it['output']} ({it['duration_label']}, 缓存命中 {it['cache_hits']} 段)")
    return 0
