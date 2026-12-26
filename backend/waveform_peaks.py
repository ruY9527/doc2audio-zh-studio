"""V3.4.0 轻量级音频波形峰值提取与分段清单管理。

使用内置 ``ffmpeg`` 解码 8kHz 单声道 16-bit PCM，在毫秒级计算出归一化峰值
数组（默认 240 根柱），供前端 ``<canvas>`` 绘制可点击跳转的可视化波形条。
"""
from __future__ import annotations

import array
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import audio_merger, config

MANIFEST_DIR: Path = config.DATA_DIR / "manifests"


def extract_waveform_peaks(audio_path: Path, bars: int = 240) -> Dict[str, Any]:
    """提取音频归一化振幅包络数组（0.0 ~ 1.0）与估算时长（毫秒）。"""
    path = Path(audio_path)
    if not path.exists():
        raise FileNotFoundError(f"找不到音频文件：{path}")

    bars = max(32, min(800, int(bars or 240)))
    exe = audio_merger.ensure_ffmpeg()
    sample_rate = 8000
    cmd = [
        exe,
        "-nostdin",
        "-hide_banner",
        "-loglevel", "error",
        "-i", str(path),
        "-f", "s16le",
        "-acodec", "pcm_s16le",
        "-ac", "1",
        "-ar", str(sample_rate),
        "pipe:1",
    ]
    proc = audio_merger.run_hidden(cmd, capture_output=True, check=False)
    if proc.returncode != 0 or not proc.stdout:
        return {"peaks": [0.1] * bars, "duration_ms": 0, "bars": bars}

    samples = array.array("h")
    # 保证偶数长度
    raw = proc.stdout if len(proc.stdout) % 2 == 0 else proc.stdout[:-1]
    samples.frombytes(raw)
    total_samples = len(samples)
    if total_samples == 0:
        return {"peaks": [0.1] * bars, "duration_ms": 0, "bars": bars}

    duration_ms = int(round(total_samples * 1000 / sample_rate))
    step = max(1, total_samples // bars)
    peaks: List[float] = []
    max_peak = 1
    raw_peaks: List[int] = []
    for i in range(bars):
        start = i * step
        end = total_samples if i == bars - 1 else min(total_samples, start + step)
        if start >= total_samples:
            raw_peaks.append(0)
            continue
        # 步长抽样加速长音频峰值统计
        stride = max(1, (end - start) // 64)
        local_max = 0
        for j in range(start, end, stride):
            v = abs(samples[j])
            if v > local_max:
                local_max = v
        raw_peaks.append(local_max)
        if local_max > max_peak:
            max_peak = local_max

    for p in raw_peaks:
        peaks.append(round(max(0.04, min(1.0, p / max_peak)), 3))

    return {
        "peaks": peaks,
        "duration_ms": duration_ms,
        "bars": len(peaks),
    }


def _manifest_dir() -> Path:
    return config.DATA_DIR / "manifests"


def save_manifest(task_id: str, manifest: Dict[str, Any]) -> Path:
    d = _manifest_dir()
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{task_id}.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_manifest(task_id: str) -> Optional[Dict[str, Any]]:
    safe = Path(task_id or "").name
    if not safe:
        return None
    path = _manifest_dir() / f"{safe}.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
