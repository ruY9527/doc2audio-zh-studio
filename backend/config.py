"""全局配置：路径、播音员清单、停顿节奏预设、指令标签参数（V2.2 全平台）。

路径分两层：

- ``RESOURCE_DIR``：只读资源目录（前端、图标、内置 ffmpeg）。打包态指向
  PyInstaller 解包目录 ``sys._MEIPASS``，源码态指向项目根。
- ``DATA_DIR``：可写用户数据目录（历史记录、成品音频、字幕、日志）。

``DATA_DIR`` 解析顺序（V2.2 起三端统一）：

1. 环境变量 ``DOC2AUDIO_DATA_DIR``（Docker 挂载 ``/app/data`` 时直接生效）；
2. Docker 容器内（未显式指定时）落 ``/app/data``；
3. 源码态：项目根下的 ``data/``；
4. 打包冻结态：
   - Windows：exe 同级可写 → 绿色便携 ``exe_dir/data``，否则
     ``%LOCALAPPDATA%\\Doc2AudioStudio\\data``；
   - macOS：``~/Library/Application Support/Doc2AudioStudio/data``
     （``.app`` 内部只读，用户数据绝不能写进去）；
   - Linux：``$XDG_DATA_HOME/doc2audio-zh-studio``，默认
     ``~/.local/share/doc2audio-zh-studio``（AppImage 是只读 SquashFS）。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

# ----------------------------------------------------------------------------
# 运行态标识
# ----------------------------------------------------------------------------
IS_FROZEN = bool(getattr(sys, "frozen", False))
VERSION = "3.5.0"
APP_VERSION = VERSION


def detect_platform_id(platform_name: Optional[str] = None) -> str:
    """把 ``sys.platform`` 归一到 ``windows`` / ``macos`` / ``linux``。

    显式传入 ``platform_name`` 便于测试里模拟三端；其余非 Windows / macOS
    的 POSIX 系统（FreeBSD 等）统一按 Linux 桌面处理。
    """
    raw = (platform_name if platform_name is not None else sys.platform) or ""
    raw = str(raw).lower()
    if raw.startswith("win") or raw == "nt":
        return "windows"
    if raw.startswith("darwin") or raw.startswith("mac"):
        return "macos"
    return "linux"


def detect_docker() -> bool:
    """是否运行在容器内：环境变量优先，其次探测 ``/.dockerenv``。"""
    flag = os.environ.get("DOC2AUDIO_DOCKER", "").strip().lower()
    if flag in ("1", "true", "yes", "on"):
        return True
    if flag in ("0", "false", "no", "off"):
        return False
    try:
        return Path("/.dockerenv").exists()
    except Exception:  # pragma: no cover - 极端环境下 stat 失败
        return False


PLATFORM_ID = detect_platform_id()
PLATFORM_LABELS: Dict[str, str] = {
    "windows": "Windows",
    "macos": "macOS",
    "linux": "Linux",
}
PLATFORM_LABEL = PLATFORM_LABELS.get(PLATFORM_ID, PLATFORM_ID)
IS_DOCKER = detect_docker()

# ----------------------------------------------------------------------------
# 只读资源目录
# ----------------------------------------------------------------------------
if IS_FROZEN:
    RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
else:
    RESOURCE_DIR = Path(__file__).resolve().parent.parent

BASE_DIR = RESOURCE_DIR
FRONTEND_DIR = RESOURCE_DIR / "frontend"
ASSETS_DIR = RESOURCE_DIR / "assets"
BIN_DIR = RESOURCE_DIR / "bin"

#: 内置 ffmpeg 的期望位置（打包脚本会把 imageio-ffmpeg 的二进制拷到这里）
BUNDLED_FFMPEG = BIN_DIR / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")

# ----------------------------------------------------------------------------
# 可写数据目录
# ----------------------------------------------------------------------------
def _dir_writable(path: Path) -> bool:
    """真实探测目录是否可写（安装到 Program Files 时会被 UAC 拦下）。"""
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".write_probe_{os.getpid()}"
        probe.write_bytes(b"ok")
        probe.unlink()
        return True
    except Exception:
        return False


def _resolve_data_dir() -> "tuple[Path, str]":
    """返回 ``(数据目录, 运行模式)``。

    运行模式取值：``portable`` / ``installed`` / ``dev`` / ``docker``。
    """
    override = os.environ.get("DOC2AUDIO_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve(), "portable"

    if detect_docker():
        return Path("/app/data"), "docker"

    if not IS_FROZEN:
        return BASE_DIR / "data", "dev"

    platform_id = detect_platform_id()
    if platform_id == "macos":
        # .app/Contents/MacOS 内不可写，也不该放用户数据，固定落到 Application Support
        return Path.home() / "Library" / "Application Support" / "Doc2AudioStudio" / "data", "installed"
    if platform_id == "linux":
        xdg = os.environ.get("XDG_DATA_HOME", "").strip()
        root = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "share"
        return root / "doc2audio-zh-studio", "installed"

    # Windows：保持 V2.0/V2.1 行为不变——先绿色便携，不可写再落 LOCALAPPDATA
    exe_dir = Path(sys.executable).resolve().parent
    if _dir_writable(exe_dir):
        return exe_dir / "data", "portable"

    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "Doc2AudioStudio" / "data", "installed"


DATA_DIR, RUN_MODE = _resolve_data_dir()

PREVIEW_DIR = DATA_DIR / "previews"
OUTPUT_DIR = DATA_DIR / "outputs"
TMP_DIR = DATA_DIR / "tmp"
SUBTITLE_DIR = DATA_DIR / "subtitles"
ARCHIVE_DIR = DATA_DIR / "archives"
LOGS_DIR = DATA_DIR / "logs"
HISTORY_FILE = DATA_DIR / "history.json"

# V2.3：AI 模型配置（API Key 仅存本机）与 PPT 讲解视频输出目录
AI_SETTINGS_FILE = DATA_DIR / "ai_settings.json"
VIDEO_DIR = DATA_DIR / "videos"

# V3.0：可插拔语音引擎配置与真人干声克隆库
ENGINE_SETTINGS_FILE = DATA_DIR / "engine_settings.json"
CLONED_VOICES_DIR = DATA_DIR / "cloned_voices"
CLONED_VOICES_INDEX_FILE = CLONED_VOICES_DIR / "index.json"
CLONED_VOICE_ALLOWED_EXTENSIONS = {".wav", ".mp3", ".m4a"}
CLONED_VOICE_MAX_BYTES = 15 * 1024 * 1024
DEFAULT_TTS_ENGINE = "edge"

# V2.1：读音词典、本地 BGM 曲库、场景预设
PRONUNCIATION_FILE = DATA_DIR / "pronunciation_dict.json"
BGM_DIR = DATA_DIR / "bgm"
BGM_INDEX_FILE = DATA_DIR / "bgm_index.json"
PRESETS_FILE = DATA_DIR / "presets.json"

for _p in (
    DATA_DIR,
    PREVIEW_DIR,
    OUTPUT_DIR,
    TMP_DIR,
    SUBTITLE_DIR,
    ARCHIVE_DIR,
    LOGS_DIR,
    BGM_DIR,
    VIDEO_DIR,
    CLONED_VOICES_DIR,
    HISTORY_FILE.parent,
):
    try:
        _p.mkdir(parents=True, exist_ok=True)
    except Exception:
        # 目录实在建不出来时不要 import 期直接崩掉，交给运行期报错
        pass

# ----------------------------------------------------------------------------
# 服务
# ----------------------------------------------------------------------------
HOST = os.environ.get("DOC2AUDIO_HOST", "127.0.0.1")
PORT = int(os.environ.get("DOC2AUDIO_PORT", "8000"))
#: Docker / 局域网部署的可选访问口令；留空表示免密（默认，适合本机与可信内网）
ACCESS_TOKEN = os.environ.get("DOC2AUDIO_ACCESS_TOKEN", "").strip()
MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20MB
HISTORY_LIMIT = 30

# ----------------------------------------------------------------------------
# 合成参数
# ----------------------------------------------------------------------------
MAX_SEGMENT_CHARS = 600          # 自然段整段合成的字符上限
SEGMENT_TARGET_MIN = 500         # 超长段安全切分的目标下界
SEGMENT_TARGET_MAX = 600         # 超长段安全切分的目标上界
SEGMENT_JOIN_GAP_MS = 120        # 超长段切分后的极小过渡
VOICE_SWITCH_GAP_MS = 300        # 角色切换处的柔和换人停顿
# 「不停顿 / 连读」跨块紧接：极限静音裁剪 + 短交叉淡化，消除接缝停顿与爆音
TIGHT_JOIN_KEEP_MS = 8           # 紧接时首尾最多保留的余韵（普通模式 40~45ms）
TIGHT_JOIN_CROSSFADE_MS = 8      # 紧接交叉淡化时长，不超过较短音频的一半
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
# V2.1：局部试听 / 导出格式 / BGM 后期
# ----------------------------------------------------------------------------
SELECTION_PREVIEW_MAX_CHARS = 800  # 单次选中试听的有效字数上限
BGM_MAX_BYTES = 30 * 1024 * 1024   # 单个 BGM 文件上限 30MB
BGM_ALLOWED_EXTENSIONS = (".mp3", ".wav", ".m4a")
BGM_DEFAULT_VOLUME = 0.15          # 15%（前端滑块 5%~50%）
BGM_DEFAULT_INTRO_MS = 1500
BGM_DEFAULT_OUTRO_MS = 2500
BGM_DEFAULT_DUCKING = True
BGM_DEFAULT_LOUDNORM = False
BGM_FADE_IN_SECONDS = 1.5

#: 导出格式 → (文件后缀, MP3 码率或 AAC 码率)。WAV 为 pcm_s16le 无损。
EXPORT_FORMATS: Dict[str, Dict[str, str]] = {
    "mp3_128": {"ext": ".mp3", "bitrate": "128k", "label": "MP3 标准 (128k)"},
    "mp3_192": {"ext": ".mp3", "bitrate": "192k", "label": "MP3 高清 (192k)"},
    "mp3_320": {"ext": ".mp3", "bitrate": "320k", "label": "MP3 极高 (320k)"},
    "wav": {"ext": ".wav", "bitrate": "", "label": "WAV 无损"},
    "m4a": {"ext": ".m4a", "bitrate": "192k", "label": "M4A (AAC 192k)"},
    # V2.3：带真实章节书签与封面流的标准有声书
    "m4b": {"ext": ".m4b", "bitrate": "192k", "label": "M4B 章节有声书（带书签与封面）"},
}
DEFAULT_EXPORT_FORMAT = "mp3_128"

# ----------------------------------------------------------------------------
# V2.3：AI 智能改写
# ----------------------------------------------------------------------------
AI_REWRITE_MODES: Dict[str, str] = {
    "oral_script": "书面转专业口播稿",
    "dual_podcast": "文档转双人播客",
    "summary_audio": "长文精华速听版",
    "rhythm_only": "无损自动标节奏",
    "audio_drama": "AI 导演广播剧剧本",
}
AI_PROVIDER_PRESETS: Dict[str, Dict[str, str]] = {
    "deepseek": {
        "name": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
    },
    "qwen": {
        "name": "通义千问 (DashScope)",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
    },
    "siliconflow": {
        "name": "硅基流动",
        "base_url": "https://api.siliconflow.cn/v1",
        "model": "Qwen/Qwen2.5-72B-Instruct",
    },
    "kimi": {
        "name": "月之暗面 (Kimi)",
        "base_url": "https://api.moonshot.cn/v1",
        "model": "moonshot-v1-8k",
    },
    "ollama": {
        "name": "本地 Ollama（离线免费）",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5:7b",
    },
}
AI_DEFAULT_PROVIDER = "deepseek"
AI_MAX_CHARS_PER_REQUEST = 4000
AI_SUMMARY_CHARS_PER_MINUTE = 260
AI_REQUEST_TIMEOUT_SECONDS = 120.0
AI_DEFAULT_HOST_A = "云健"
AI_DEFAULT_HOST_B = "晓晓"

# ----------------------------------------------------------------------------
# V2.3：PPT 讲解视频
# ----------------------------------------------------------------------------
VIDEO_EMPTY_SLIDE_MS = 2500
VIDEO_SLIDE_PAUSE_MS = 1000
VIDEO_RESOLUTIONS: Dict[str, str] = {
    "720p": "1280x720",
    "1080p": "1920x1080",
}
VIDEO_DEFAULT_RESOLUTION = "720p"
VIDEO_TRANSITIONS = ("none", "fade")
VIDEO_FADE_SECONDS = 0.4
VIDEO_SUBTITLE_MODES = ("burn", "external", "none")
VIDEO_DEFAULT_SUBTITLE_MODE = "burn"
# V2.5：视频字幕烧录样式预设
VIDEO_SUBTITLE_STYLES: Dict[str, str] = {
    "classic": "FontSize=22,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,Outline=2,BorderStyle=1,MarginV=32",
    "box": "FontSize=21,PrimaryColour=&H00FFFFFF,BackColour=&H99000000,Outline=0,BorderStyle=3,MarginV=30",
    "compact": "FontSize=18,PrimaryColour=&H00F8FAFC,OutlineColour=&H00111827,Outline=1.5,BorderStyle=1,MarginV=24",
}
VIDEO_DEFAULT_SUBTITLE_STYLE = "classic"
VIDEO_FPS = 25

#: GitHub Releases 检查更新
GITHUB_RELEASES_API = "https://api.github.com/repos/ruY9527/doc2audio-zh-studio/releases/latest"
GITHUB_RELEASES_PAGE = "https://github.com/ruY9527/doc2audio-zh-studio/releases"
UPDATE_CHECK_TIMEOUT_SECONDS = 6.0


def normalize_export_format(value: Any) -> str:
    """兼容旧请求的 ``mp3`` / ``128k`` 写法；未知值回退到默认格式。"""
    raw = str(value or "").strip().lower()
    if raw in EXPORT_FORMATS:
        return raw
    aliases = {
        "mp3": "mp3_128",
        "128k": "mp3_128",
        "192k": "mp3_192",
        "320k": "mp3_320",
        "aac": "m4a",
        "mp4": "m4a",
    }
    return aliases.get(raw, DEFAULT_EXPORT_FORMAT)


def export_extension(export_format: Any) -> str:
    return EXPORT_FORMATS[normalize_export_format(export_format)]["ext"]


def normalize_bgm_config(value: Any) -> Dict[str, Any]:
    """把任意来源的 BGM 配置补齐默认值（兼容缺少新字段的旧工程）。"""
    raw = value if isinstance(value, dict) else {}
    try:
        volume = float(raw.get("volume", BGM_DEFAULT_VOLUME))
    except (TypeError, ValueError):
        volume = BGM_DEFAULT_VOLUME
    # 前端滑块用 5~50 的百分数，配置内部统一用 0.05~0.5
    if volume > 1.0:
        volume = volume / 100.0
    volume = max(0.05, min(0.5, volume))

    def _ms(key: str, default: int) -> int:
        try:
            return max(0, min(5000, int(round(float(raw.get(key, default))))))
        except (TypeError, ValueError):
            return default

    return {
        "enabled": bool(raw.get("enabled", False)),
        "bgm_id": str(raw.get("bgm_id") or ""),
        "volume": round(volume, 3),
        "intro_ms": _ms("intro_ms", BGM_DEFAULT_INTRO_MS),
        "outro_ms": _ms("outro_ms", BGM_DEFAULT_OUTRO_MS),
        "ducking": bool(raw.get("ducking", BGM_DEFAULT_DUCKING)),
        "loudnorm": bool(raw.get("loudnorm", BGM_DEFAULT_LOUDNORM)),
    }

# ----------------------------------------------------------------------------
# 字幕
# ----------------------------------------------------------------------------
SUBTITLE_MIN_CHARS = 16          # 单条字幕优先下界
SUBTITLE_MAX_CHARS = 22          # 单条字幕优先上界
SUBTITLE_HARD_MAX = 26           # 绝不超出的硬上限
SUBTITLE_MIN_DURATION_MS = 320   # 单条字幕最短停留
SUBTITLE_FORMATS = ("srt", "lrc", "vtt")

# ----------------------------------------------------------------------------
# 批量队列
# ----------------------------------------------------------------------------
MAX_BATCH_FILES = 30
BATCH_CONCURRENCY = 2
BATCH_HISTORY_LIMIT = 40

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
DEFAULT_FEMALE_VOICE_ID = "zh-CN-XiaoxiaoNeural"
DEFAULT_MALE_VOICE_ID = "zh-CN-YunjianNeural"

#: 各文档格式在界面上显示的徽标
FILE_TYPE_LABELS: Dict[str, str] = {
    "doc": "DOC",
    "docx": "DOCX",
    "txt": "TXT",
    "md": "MD",
    "pptx": "PPTX",
    "pdf": "PDF",
    "text": "文本",
}

# 中文名 / 别名 / 完整 ID → 规范 voice_id
VOICE_ALIASES: Dict[str, str] = {}
for _v in VOICES:
    VOICE_ALIASES[_v["name"].lower()] = _v["id"]
    VOICE_ALIASES[_v["id"].lower()] = _v["id"]
VOICE_ALIASES.update(
    {
        # 已下线音色的别名重定向，避免老脚本报错
        "晓涵": "zh-CN-XiaobeiNeural",
        "晓秋": "zh-CN-XiaoniNeural",
        "云泽": "zh-CN-YunxiaNeural",
        "xiaoxiao": "zh-CN-XiaoxiaoNeural",
        "xiaoyi": "zh-CN-XiaoyiNeural",
        "xiaobei": "zh-CN-XiaobeiNeural",
        "xiaoni": "zh-CN-XiaoniNeural",
        "yunjian": "zh-CN-YunjianNeural",
        "yunxi": "zh-CN-YunxiNeural",
        "yunyang": "zh-CN-YunyangNeural",
        "yunxia": "zh-CN-YunxiaNeural",
    }
)

# 恢复默认时使用的占位关键字
VOICE_RESET_TOKENS = {
    "",
    "默认",
    "缺省",
    "default",
    "reset",
    "恢复默认",
    "默认声音",
    "默认音色",
}
GENDER_FEMALE_TOKENS = {"女声", "女", "女生", "female", "f", "woman"}
GENDER_MALE_TOKENS = {"男声", "男", "男生", "male", "m", "man"}


def resolve_voice_token(token: str) -> Optional[str]:
    """把中文名 / 别名 / 完整 ID 解析为规范 voice_id。

    返回 ``None`` 表示无法识别；返回空字符串 ``""`` 表示「恢复默认声音」。
    """
    raw = (token or "").strip()
    if not raw:
        return ""
    low = raw.lower()
    if low in VOICE_RESET_TOKENS or raw in VOICE_RESET_TOKENS:
        return ""
    if low in GENDER_FEMALE_TOKENS or raw in GENDER_FEMALE_TOKENS:
        return DEFAULT_FEMALE_VOICE_ID
    if low in GENDER_MALE_TOKENS or raw in GENDER_MALE_TOKENS:
        return DEFAULT_MALE_VOICE_ID
    hit = VOICE_ALIASES.get(low)
    if hit:
        return hit
    if raw in RETIRED_VOICE_IDS:
        return RETIRED_VOICE_IDS[raw]
    # V3.4：方言与多语种扩展音色
    extra_hit = EXTRA_VOICE_ALIASES.get(low)
    if extra_hit:
        return extra_hit
    # V3.1：支持按名称或 ID 解析本地克隆声音（[声音:王总讲解音]）
    try:
        from .voice_cloning import voice_cloning_manager

        cloned = voice_cloning_manager.resolve_by_name_or_id(raw)
        if cloned:
            return str(cloned.get("id") or "")
    except Exception:  # noqa: BLE001
        pass
    return None


def voice_display_name(voice_id: str) -> str:
    """把 voice_id 转成中文显示名；未知 ID 原样返回。"""
    raw = (voice_id or "").strip()
    if not raw:
        return ""
    meta = VOICE_MAP.get(raw) or EXTRA_VOICE_MAP.get(raw)
    if meta:
        return meta["name"]
    redirected = RETIRED_VOICE_IDS.get(raw)
    if redirected:
        meta = VOICE_MAP.get(redirected)
        if meta:
            return meta["name"]
    return raw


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

# ----------------------------------------------------------------------------
# 局部语速 / 音量 / 音高（模块五）
# ----------------------------------------------------------------------------
RATE_MIN = 0.6
RATE_MAX = 1.6
RATE_DEFAULT = 1.0
RATE_ALIASES = {"慢速": 0.85, "中速": 1.0, "快速": 1.15, "很慢": 0.7, "很快": 1.3}

VOLUME_MIN = -50
VOLUME_MAX = 50
VOLUME_DEFAULT = 0
VOLUME_ALIASES = {"轻声": -15, "小声": -15, "响亮": 15, "大声": 15}

PITCH_MIN = -15
PITCH_MAX = 15
PITCH_DEFAULT = 0

# 语义化语气预设 → (语速倍率, 音量偏移%, 音高偏移Hz)
# 说明：微软免费接口对 <mstts:express-as> 情绪标签不稳定，这里全部映射到
# rate / volume / pitch 三个全音色 100% 稳定支持的参数上。
TONE_PRESETS: Dict[str, Dict[str, float]] = {
    "热情": {"rate": 1.06, "volume": 10, "pitch": 3},
    "欢快": {"rate": 1.06, "volume": 10, "pitch": 3},
    "沉稳": {"rate": 0.92, "volume": 5, "pitch": -3},
    "严肃": {"rate": 0.92, "volume": 5, "pitch": -3},
    "温柔": {"rate": 0.90, "volume": -5, "pitch": 1},
    "舒缓": {"rate": 0.90, "volume": -5, "pitch": 1},
    "播报": {"rate": 1.03, "volume": 8, "pitch": 0},
    "新闻": {"rate": 1.03, "volume": 8, "pitch": 0},
    "默认": {"rate": 1.0, "volume": 0, "pitch": 0},
    "标准": {"rate": 1.0, "volume": 0, "pitch": 0},
}

# 包裹型标签的增量效果
EMPHASIS_EFFECT = {"rate": 0.92, "volume": 12, "pitch": 2}
SOFT_EFFECT = {"rate": 0.94, "volume": -15, "pitch": 0}

# ----------------------------------------------------------------------------
# PPT / PDF
# ----------------------------------------------------------------------------
PPTX_MODES = ("smart", "notes_only", "slides_and_notes")
DEFAULT_SLIDE_PAUSE_MS = 1500
SLIDE_PAUSE_LIMITS = (0, 5000)
PDF_HEADER_SCAN_MIN_PAGES = 3
PDF_HEADER_MAX_LEN = 40
PDF_HEADER_REPEAT_RATIO = 0.5


# ----------------------------------------------------------------------------
# 工具函数
# ----------------------------------------------------------------------------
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


def clamp_rate(value: Any, default: float = RATE_DEFAULT) -> float:
    try:
        val = float(value)
    except (TypeError, ValueError):
        return default
    return max(RATE_MIN, min(RATE_MAX, round(val, 3)))


def clamp_volume(value: Any) -> int:
    try:
        val = int(round(float(str(value).replace("%", "").strip())))
    except (TypeError, ValueError):
        return VOLUME_DEFAULT
    return max(VOLUME_MIN, min(VOLUME_MAX, val))


def clamp_pitch(value: Any) -> int:
    try:
        val = int(round(float(str(value).replace("hz", "").replace("Hz", "").strip())))
    except (TypeError, ValueError):
        return PITCH_DEFAULT
    return max(PITCH_MIN, min(PITCH_MAX, val))


def volume_to_str(pct: Any) -> str:
    return f"{clamp_volume(pct):+d}%"


def pitch_to_str(hz: Any) -> str:
    return f"{clamp_pitch(hz):+d}Hz"


def resolve_tone(name: str) -> Optional[Dict[str, float]]:
    raw = (name or "").strip()
    if not raw:
        return None
    return TONE_PRESETS.get(raw) or TONE_PRESETS.get(raw.lower())


def clamp_slide_pause(value: Any) -> int:
    lo, hi = SLIDE_PAUSE_LIMITS
    try:
        val = int(round(float(value)))
    except (TypeError, ValueError):
        val = DEFAULT_SLIDE_PAUSE_MS
    return max(lo, min(hi, val))


# ----------------------------------------------------------------------------
# 桌面版 / 运行模式
# ----------------------------------------------------------------------------
DESKTOP_MUTEX_NAME = "Local\\Doc2AudioZHStudio_SingleInstance_Mutex"
DESKTOP_LOCK_FILE = DATA_DIR / ".desktop.lock"
DESKTOP_WINDOW_TITLE = "中文语音工坊 · Doc2Audio"
DESKTOP_PORT_BASE = 18000
DESKTOP_PORT_TRIES = 100
DESKTOP_GRACEFUL_EXIT_SECONDS = 3.0

RUN_MODE_LABELS: Dict[str, str] = {
    "portable": "绿色便携版",
    "installed": "安装版",
    "dev": "开发模式",
    "docker": "Docker 容器部署",
}
RUN_MODE_LABEL = RUN_MODE_LABELS.get(RUN_MODE, RUN_MODE)

#: 能否真正在访客机器上打开本地资源管理器。
#: Docker / 远程部署时为 False，前端据此隐藏「打开输出目录」与「定位」按钮。
#: 运行期请用 :func:`can_open_local_folder` 获取（便于测试与热切换）。
CAN_OPEN_LOCAL_FOLDER = (not IS_DOCKER) and PLATFORM_ID in PLATFORM_LABELS


def can_open_local_folder() -> bool:
    """当前部署形态是否支持打开访客本机的资源管理器。"""
    return (not IS_DOCKER) and PLATFORM_ID in PLATFORM_LABELS


def desktop_info() -> Dict[str, Any]:
    """汇总桌面/托管信息，供 ``/api/health`` 与 ``/api/desktop/info`` 使用。"""
    return {
        "version": VERSION,
        "app_version": APP_VERSION,
        "frozen": IS_FROZEN,
        "run_mode": RUN_MODE,
        "run_mode_label": RUN_MODE_LABEL,
        "platform": PLATFORM_ID,
        "platform_label": PLATFORM_LABEL,
        "platform_id": PLATFORM_ID,
        "is_docker": IS_DOCKER,
        "can_open_local_folder": can_open_local_folder(),
        "resource_dir": str(RESOURCE_DIR),
        "data_dir": str(DATA_DIR),
        "output_dir": str(OUTPUT_DIR),
        "video_dir": str(VIDEO_DIR),
        "subtitle_dir": str(SUBTITLE_DIR),
        "archive_dir": str(ARCHIVE_DIR),
        "logs_dir": str(LOGS_DIR),
        "tmp_dir": str(TMP_DIR),
        "bgm_dir": str(BGM_DIR),
        "pronunciation_file": str(PRONUNCIATION_FILE),
        "presets_file": str(PRESETS_FILE),
        "history_file": str(HISTORY_FILE),
        "bundled_ffmpeg": str(BUNDLED_FFMPEG),
        "bundled_ffmpeg_exists": BUNDLED_FFMPEG.exists(),
    }


# ----------------------------------------------------------------------------
# V3.4.0：方言与多语种扩展播音员（保留原有 8 位普通话 VOICES 零破坏）
# ----------------------------------------------------------------------------
EXTRA_VOICES: List[Dict[str, Any]] = [
    {"id": "zh-HK-HiuGaaiNeural", "name": "晓佳(粤语)", "gender": "female", "gender_label": "女声", "group": "dialect", "lang": "zh-HK", "style": "自然流畅香港粤语女声", "aliases": ["晓佳", "粤语女声", "hiugaai"]},
    {"id": "zh-HK-WanLungNeural", "name": "云龙(粤语)", "gender": "male", "gender_label": "男声", "group": "dialect", "lang": "zh-HK", "style": "沉稳清晰香港粤语男声", "aliases": ["云龙", "粤语男声", "wanlung"]},
    {"id": "zh-TW-HsiaoChenNeural", "name": "晓臻(台湾)", "gender": "female", "gender_label": "女声", "group": "dialect", "lang": "zh-TW", "style": "柔和亲切台湾国语女声", "aliases": ["晓臻", "台湾女声", "hsiaochen"]},
    {"id": "zh-TW-YunJheNeural", "name": "云哲(台湾)", "gender": "male", "gender_label": "男声", "group": "dialect", "lang": "zh-TW", "style": "自然温和台湾国语男声", "aliases": ["云哲", "台湾男声", "yunjhe"]},
    {"id": "en-US-JennyNeural", "name": "Jenny (美式)", "gender": "female", "gender_label": "女声", "group": "foreign", "lang": "en-US", "style": "标准美式英语女声，适合双语精听", "aliases": ["jenny", "英语女声", "美式女声"]},
    {"id": "en-US-GuyNeural", "name": "Guy (美式)", "gender": "male", "gender_label": "男声", "group": "foreign", "lang": "en-US", "style": "自然美式英语播客男声", "aliases": ["guy", "英语男声", "美式男声"]},
    {"id": "en-GB-SoniaNeural", "name": "Sonia (英式)", "gender": "female", "gender_label": "女声", "group": "foreign", "lang": "en-GB", "style": "纯正英伦英语女声", "aliases": ["sonia", "英式女声"]},
    {"id": "en-GB-RyanNeural", "name": "Ryan (英式)", "gender": "male", "gender_label": "男声", "group": "foreign", "lang": "en-GB", "style": "醇厚英伦英语男声", "aliases": ["ryan", "英式男声"]},
    {"id": "ja-JP-NanamiNeural", "name": "Nanami (日语)", "gender": "female", "gender_label": "女声", "group": "foreign", "lang": "ja-JP", "style": "标准东京日语女声", "aliases": ["nanami", "日语女声"]},
    {"id": "ja-JP-KeitaNeural", "name": "Keita (日语)", "gender": "male", "gender_label": "男声", "group": "foreign", "lang": "ja-JP", "style": "自然清朗日语男声", "aliases": ["keita", "日语男声"]},
]

EXTRA_VOICE_MAP: Dict[str, Dict[str, Any]] = {v["id"]: v for v in EXTRA_VOICES}
EXTRA_VOICE_ALIASES: Dict[str, str] = {}
for _ev in EXTRA_VOICES:
    EXTRA_VOICE_ALIASES[_ev["id"].lower()] = _ev["id"]
    EXTRA_VOICE_ALIASES[_ev["name"].lower()] = _ev["id"]
    for _al in _ev.get("aliases") or []:
        EXTRA_VOICE_ALIASES[str(_al).lower()] = _ev["id"]
