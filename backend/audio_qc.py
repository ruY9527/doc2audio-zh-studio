"""V3.5.0 广播级音频质检中心（Audio QC & Loudness Meter）。

纯内置 ``ffmpeg`` 实现（零重型外部依赖）：
- ``ebur128=peak=true`` 测量综合响度（Integrated LUFS）与真峰值（True Peak dBTP）；
- ``silencedetect=noise=-45dB:d=2.8`` 检出异常超长静音区间；
- 提供一键 ``-16 LUFS`` 广播级响度修复，保障每期节目发布级一致性。
"""
from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import audio_merger

_LUFS_RE = re.compile(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS")
_PEAK_RE = re.compile(r"Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS")
_SILENCE_START_RE = re.compile(r"silence_start:\s*(\d+(?:\.\d+)?)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*(\d+(?:\.\d+)?)\s*\|\s*silence_duration:\s*(\d+(?:\.\d+)?)")


def analyze_audio_qc(audio_path: Path, *, long_silence_sec: float = 2.8) -> Dict[str, Any]:
    """执行广播级响度、真峰值与异常超长静音检测。"""
    path = Path(audio_path)
    if not path.exists():
        raise FileNotFoundError(f"找不到音频文件：{path}")

    exe = audio_merger.ensure_ffmpeg()
    # 1. 测量 LUFS 与 True Peak
    cmd_lufs = [
        exe,
        "-nostdin",
        "-hide_banner",
        "-i", str(path),
        "-af", "ebur128=peak=true",
        "-f", "null",
        "-",
    ]
    proc1 = audio_merger.run_hidden(cmd_lufs, capture_output=True, check=False)
    stderr1 = proc1.stderr.decode("utf-8", errors="replace")

    lufs_matches = _LUFS_RE.findall(stderr1)
    peak_matches = _PEAK_RE.findall(stderr1)
    integrated_lufs: Optional[float] = float(lufs_matches[-1]) if lufs_matches else None
    true_peak_db: Optional[float] = float(peak_matches[-1]) if peak_matches else None

    # 2. 检出异常超长静音段
    cmd_sil = [
        exe,
        "-nostdin",
        "-hide_banner",
        "-i", str(path),
        "-af", f"silencedetect=noise=-45dB:d={float(long_silence_sec):.1f}",
        "-f", "null",
        "-",
    ]
    proc2 = audio_merger.run_hidden(cmd_sil, capture_output=True, check=False)
    stderr2 = proc2.stderr.decode("utf-8", errors="replace")

    long_silences: List[Dict[str, Any]] = []
    pending_start: Optional[float] = None
    for line in stderr2.splitlines():
        ms = _SILENCE_START_RE.search(line)
        if ms:
            pending_start = float(ms.group(1))
            continue
        me = _SILENCE_END_RE.search(line)
        if me:
            end_s = float(me.group(1))
            dur_s = float(me.group(2))
            start_s = pending_start if pending_start is not None else max(0.0, end_s - dur_s)
            long_silences.append(
                {
                    "start_ms": int(round(start_s * 1000)),
                    "end_ms": int(round(end_s * 1000)),
                    "duration_ms": int(round(dur_s * 1000)),
                }
            )
            pending_start = None

    issues: List[str] = []
    loudness_status = "ok"
    if integrated_lufs is not None:
        if integrated_lufs < -20.0:
            loudness_status = "low"
            issues.append(f"综合响度偏轻（{integrated_lufs:.1f} LUFS），建议修复至播客标准 -16 LUFS")
        elif integrated_lufs > -12.5:
            loudness_status = "high"
            issues.append(f"综合响度偏响（{integrated_lufs:.1f} LUFS），建议修复至 -16 LUFS 防疲劳")

    peak_clipping = bool(true_peak_db is not None and true_peak_db > -0.8)
    if peak_clipping:
        issues.append(f"真峰值偏高（{true_peak_db:.1f} dBTP），存在轻微削波失真风险")

    if long_silences:
        issues.append(f"检测到 {len(long_silences)} 处超过 {long_silence_sec:.1f} 秒的较长静音区间")

    return {
        "status": "warn" if issues else "pass",
        "integrated_lufs": round(integrated_lufs, 1) if integrated_lufs is not None else None,
        "true_peak_db": round(true_peak_db, 1) if true_peak_db is not None else None,
        "loudness_status": loudness_status,
        "peak_clipping": peak_clipping,
        "long_silences": long_silences,
        "issues": issues,
        "summary": "全部指标达标（符合播客发布标准）" if not issues else "；".join(issues),
    }


def fix_audio_loudness(audio_path: Path, *, target_lufs: float = -16.0) -> Dict[str, Any]:
    """一键将成品音频响度与真峰值修复至广播级标准（-16 LUFS / -1.5 dBTP）。"""
    path = Path(audio_path)
    if not path.exists():
        raise FileNotFoundError(f"找不到音频文件：{path}")

    exe = audio_merger.ensure_ffmpeg()
    ext = path.suffix.lower() or ".mp3"
    with tempfile.TemporaryDirectory(prefix="d2a_qcfix_") as tmp:
        tmp_out = Path(tmp) / f"fixed{ext}"
        cmd = [
            exe,
            "-nostdin",
            "-hide_banner",
            "-loglevel", "error",
            "-y",
            "-i", str(path),
            "-af", f"loudnorm=I={target_lufs:.1f}:TP=-1.5:LRA=11",
        ]
        if ext == ".mp3":
            cmd += ["-c:a", "libmp3lame", "-b:a", "192k"]
        elif ext in (".m4a", ".m4b"):
            cmd += ["-c:a", "aac", "-b:a", "192k"]
        cmd.append(str(tmp_out))

        proc = audio_merger.run_hidden(cmd, capture_output=True, check=False)
        if proc.returncode != 0 or not tmp_out.exists() or tmp_out.stat().st_size < 256:
            detail = proc.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"响度修复失败：{detail or 'ffmpeg 返回异常'}")
        shutil.move(str(tmp_out), str(path))

    return analyze_audio_qc(path)
