"""全局配置：路径、播音员清单、停顿节奏预设。"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List

# ----------------------------------------------------------------------------
# 路径
# ----------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
PREVIEW_DIR = DATA_DIR / "previews"
OUTPUT_DIR = DATA_DIR / "outputs"
TMP_DIR = DATA_DIR / "tmp"
HISTORY_FILE = DATA_DIR / "history.json"
FRONTEND_DIR = BASE_DIR / "frontend"

for _p in (DATA_DIR, PREVIEW_DIR, OUTPUT_DIR, TMP_DIR, HISTORY_FILE.parent):
    _p.mkdir(parents=True, exist_ok=True)

# ----------------------------------------------------------------------------
# 服务
# ----------------------------------------------------------------------------
HOST = os.environ.get("DOC2AUDIO_HOST", "127.0.0.1")
PORT = int(os.environ.get("DOC2AUDIO_PORT", "8000"))
MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20MB
HISTORY_LIMIT = 30

# ----------------------------------------------------------------------------
# 合成参数
# ----------------------------------------------------------------------------
MAX_SEGMENT_CHARS = 600          # 自然段整段合成的字符上限
SEGMENT_TARGET_MIN = 500         # 超长段安全切分的目标下界
SEGMENT_TARGET_MAX = 600         # 超长段安全切分的目标上界
SEGMENT_JOIN_GAP_MS = 120        # 超长段切分后的极小过渡
CONCURRENCY = 4                  # 受控并发
MAX_RETRY = 3                    # 单块重试次数
RETRY_BASE_DELAY = 1.2           # 指数退避基数（秒）
FADE_MS = 12                     # 微淡入淡出
TRIM_KEEP_HEAD_MS = 40           # 保留首部自然余韵
TRIM_KEEP_TAIL_MS = 45           # 保留尾部自然余韵
TRIM_THRESHOLD_DB = -48.0        # 静音判定阈值
MP3_BITRATE = "128k"
PREVIEW_TEXT = "各位好，这里是中文语音工坊的试听示例。晴天午后，风从窗边掠过，书页轻轻翻动，我们慢慢读一段文字。"
PREVIEW_TTL_SECONDS = 30 * 24 * 3600

# ----------------------------------------------------------------------------
# 播音员
# ----------------------------------------------------------------------------
VOICES: List[Dict[str, Any]] = [
    {
        "id": "zh-CN-XiaoxiaoNeural",
        "name": "晓晓",
        "gender": "female",
        "gender_label": "女声",
        "style": "温暖标准女播音，连贯耐听，适合长文档/有声书/专栏",
        "recommended": True,
        "badge": "女声默认",
    },
    {
        "id": "zh-CN-XiaoyiNeural",
        "name": "晓伊",
        "gender": "female",
        "gender_label": "女声",
        "style": "清亮干练女播音，吐字利落，适合汇报/新闻/说明文档",
        "recommended": False,
        "badge": "",
    },
    {
        "id": "zh-CN-XiaobeiNeural",
        "name": "晓北",
        "gender": "female",
        "gender_label": "女声",
        "style": "轻快爽利的女声，带东北官话韵味，适合故事/生活类短文",
        "recommended": False,
        "badge": "",
    },
    {
        "id": "zh-CN-XiaoniNeural",
        "name": "晓妮",
        "gender": "female",
        "gender_label": "女声",
        "style": "沉静持重的女声，带中原官话韵味，适合叙事/人文题材",
        "recommended": False,
        "badge": "",
    },
    {
        "id": "zh-CN-YunjianNeural",
        "name": "云健",
        "gender": "male",
        "gender_label": "男声",
        "style": "浑厚沉稳男播音，播音腔浓，适合正式报告/纪录片",
        "recommended": True,
        "badge": "男声推荐",
    },
    {
        "id": "zh-CN-YunxiNeural",
        "name": "云希",
        "gender": "male",
        "gender_label": "男声",
        "style": "阳光自然男声，语感生动，适合科普/故事/轻松文章",
        "recommended": False,
        "badge": "",
    },
    {
        "id": "zh-CN-YunyangNeural",
        "name": "云扬",
        "gender": "male",
        "gender_label": "男声",
        "style": "标准新闻男播音，清晰有力，适合新闻稿/专业演讲",
        "recommended": False,
        "badge": "",
    },
    {
        "id": "zh-CN-YunxiaNeural",
        "name": "云夏",
        "gender": "male",
        "gender_label": "男声",
        "style": "清朗少年男声，轻盈灵动，适合读物/科普/轻松叙事",
        "recommended": False,
        "badge": "",
    },
]

# 设计文档点名的 3 位播音员（晓涵 / 晓秋 / 云泽）已被微软语音服务下线，
# 直接调用会收到 close code 1007。这里保留映射表：若服务端后续重新上线，
# 只需把对应槽位换回原 ID，其余逻辑无需改动。
RETIRED_VOICE_IDS = {
    "zh-CN-XiaohanNeural": "zh-CN-XiaobeiNeural",
    "zh-CN-XiaoqiuNeural": "zh-CN-XiaoniNeural",
    "zh-CN-YunzeNeural": "zh-CN-YunxiaNeural",
}

VOICE_MAP: Dict[str, Dict[str, Any]] = {v["id"]: v for v in VOICES}
DEFAULT_VOICE_ID = "zh-CN-XiaoxiaoNeural"

# ----------------------------------------------------------------------------
# 停顿节奏预设（毫秒）
# ----------------------------------------------------------------------------
PAUSE_PRESETS: Dict[str, Dict[str, int]] = {
    "compact": {"heading": 700, "paragraph": 350, "list": 250},
    "standard": {"heading": 1000, "paragraph": 500, "list": 350},
    "relaxed": {"heading": 1400, "paragraph": 800, "list": 500},
}

PAUSE_LIMITS = {
    "heading": (200, 3000),
    "paragraph": (100, 2000),
    "list": (100, 1500),
}

DEFAULT_PAUSE_PROFILE = dict(PAUSE_PRESETS["standard"])

# ----------------------------------------------------------------------------
# 停顿标签默认时长（毫秒）
# 对应无参写法 [pause] / [break] / [short pause] / [long pause] / [silence]
# ----------------------------------------------------------------------------
DEFAULT_TAG_PAUSE_MS: Dict[str, int] = {
    "pause": 800,
    "break": 1000,
    "silence": 1000,
    "short": 400,
    "long": 1500,
    "zh": 800,
}


def clamp_pause(key: str, value: Any) -> int:
    """把用户传入的停顿值限制在合法区间。"""
    lo, hi = PAUSE_LIMITS.get(key, (100, 3000))
    try:
        val = int(round(float(value)))
    except (TypeError, ValueError):
        val = PAUSE_PRESETS["standard"][key]
    return max(lo, min(hi, val))


def resolve_pause_profile(
    preset: str | None,
    overrides: Dict[str, Any] | None = None,
) -> Dict[str, int]:
    """预设 + 精细覆盖 → 最终停顿参数。"""
    base = PAUSE_PRESETS.get((preset or "standard").lower())
    if base is None:
        base = PAUSE_PRESETS["standard"]
    profile = dict(base)
    for key in ("heading", "paragraph", "list"):
        if overrides and overrides.get(key) is not None:
            profile[key] = clamp_pause(key, overrides[key])
    return profile


def rate_to_percent(rate: float) -> str:
    """0.75 ~ 1.50 倍速 → edge-tts 的 +N% / -N% 字符串。"""
    try:
        value = float(rate)
    except (TypeError, ValueError):
        value = 1.0
    value = max(0.5, min(2.0, value))
    pct = int(round((value - 1.0) * 100))
    return f"{pct:+d}%"
