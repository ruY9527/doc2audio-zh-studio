"""V3.4.0 智能双语切声与外语精听跟读编排（Bilingual & Study Mode）。

- 自动识别正文中的英文/日文整句，插入对应外语播音员切换标签并在句尾恢复默认声音；
- 支持「外语精听跟读模式」：将每句外语自动重复 ``repeat_count``（1~3）遍，
  并在每遍后自动插入 ``study_pause_sec`` 秒跟读留白停顿。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

_LATIN_RE = re.compile(r"[A-Za-z]")
_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def detect_line_language(line: str) -> str:
    """粗判单行/单句主导语种：``en`` / ``ja`` / ``zh``。"""
    s = (line or "").strip()
    if not s:
        return "zh"
    kana = len(_KANA_RE.findall(s))
    if kana >= 2:
        return "ja"
    latin = len(_LATIN_RE.findall(s))
    cjk = len(_CJK_RE.findall(s))
    if latin >= 4 and latin > cjk * 2:
        return "en"
    return "zh"


def apply_bilingual_and_study_mode(
    text: str,
    *,
    auto_bilingual: bool = False,
    en_voice: str = "en-US-JennyNeural",
    ja_voice: str = "ja-JP-NanamiNeural",
    study_repeat: int = 1,
    study_pause_sec: float = 0.0,
) -> str:
    """对正文应用双语自动切声与外语精听跟读编排（不破坏已有指令标签）。"""
    raw = text or ""
    repeat = max(1, min(3, int(study_repeat or 1)))
    pause_sec = max(0.0, min(8.0, float(study_pause_sec or 0.0)))
    if not auto_bilingual and repeat <= 1 and pause_sec <= 0:
        return raw

    out_lines: List[str] = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("["):
            out_lines.append(line)
            continue

        lang = detect_line_language(stripped)
        if lang in ("en", "ja"):
            target_voice = en_voice if lang == "en" else ja_voice
            pieces: List[str] = []
            for r in range(repeat):
                pieces.append(stripped)
                if pause_sec > 0:
                    pieces.append(f"[停顿 {pause_sec:g}秒]")
            body = " ".join(pieces)
            if auto_bilingual:
                out_lines.append(f"[voice:{target_voice}] {body} [默认声音]")
            else:
                out_lines.append(body)
        else:
            out_lines.append(line)

    return "\n".join(out_lines)
