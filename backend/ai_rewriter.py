"""V2.3：AI 智能口播化改写与双人播客生成。

设计约束：
- 只复用项目现有的 ``httpx`` 异步客户端调用 OpenAI 兼容 ``/chat/completions``，
  不引入 ``openai`` SDK，桌面端安装包体积零膨胀；
- API Key 只落在本机 ``DATA_DIR/ai_settings.json``，对外一律脱敏；
- 四种模式共用一条可流式的请求管线，超过 4000 字按自然段安全分块；
- ``rhythm_only`` 严格保真：剥离合法控制标签后逐字比对原文。
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Dict, List, Optional, Tuple

from . import config

# ---------------------------------------------------------------------------
# 异常与默认配置
# ---------------------------------------------------------------------------


class AIError(Exception):
    """面向用户展示的 AI 配置 / 请求错误。"""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


DEFAULT_SETTINGS: Dict[str, Any] = {
    "provider": config.AI_DEFAULT_PROVIDER,
    "base_url": "",
    "model": "",
    "api_key": "",
    "temperature": 0.7,
}


def _settings_path() -> Path:
    return config.AI_SETTINGS_FILE


def _read_settings_file() -> Dict[str, Any]:
    path = _settings_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load_settings(*, include_key: bool = True) -> Dict[str, Any]:
    """读取本地配置；默认返回明文 Key（仅供服务端内部调用）。"""
    raw = _read_settings_file()
    settings = dict(DEFAULT_SETTINGS)
    for key in DEFAULT_SETTINGS:
        if key in raw and raw[key] is not None:
            settings[key] = raw[key]
    preset = config.AI_PROVIDER_PRESETS.get(str(settings["provider"]))
    if preset:
        settings["base_url"] = str(settings["base_url"] or preset["base_url"])
        settings["model"] = str(settings["model"] or preset["model"])
    if not include_key:
        settings.pop("api_key", None)
    return settings


def mask_api_key(key: Any) -> str:
    """永不返回明文 Key；掩码本身不会被识别为有效输入。"""
    raw = str(key or "")
    if not raw:
        return ""
    if "****" in raw:
        return raw
    if len(raw) <= 6:
        return "****"
    return f"{raw[:3]}****{raw[-4:]}"


def is_masked_key(value: Any) -> bool:
    raw = str(value or "")
    return (not raw) or ("*" in raw)


def save_settings(payload: Dict[str, Any]) -> Dict[str, Any]:
    """保存配置。传空值或掩码时保留原 Key，避免误清空。"""
    if not isinstance(payload, dict):
        raise AIError("配置格式不正确。", 400)
    current = load_settings()
    provider = str(payload.get("provider") or current["provider"]).strip() or config.AI_DEFAULT_PROVIDER
    preset = config.AI_PROVIDER_PRESETS.get(provider)
    base_url = str(payload.get("base_url") or "").strip() or (
        preset["base_url"] if preset else str(current.get("base_url") or "")
    )
    model = str(payload.get("model") or "").strip() or (
        preset["model"] if preset else str(current.get("model") or "")
    )
    api_key = str(current.get("api_key") or "")
    incoming_key = payload.get("api_key")
    if incoming_key is not None and not is_masked_key(incoming_key):
        api_key = str(incoming_key).strip()
    try:
        temperature = float(payload.get("temperature", current.get("temperature", 0.7)))
    except (TypeError, ValueError):
        temperature = 0.7
    settings = {
        "provider": provider,
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
        "temperature": max(0.0, min(2.0, temperature)),
    }
    path = _settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # 原子写入：避免桌面端崩溃留下半个 JSON。
    fd, tmp_name = tempfile.mkstemp(prefix="ai_settings_", suffix=".json", dir=str(path.parent))
    try:
        # Windows 下未关闭的 fd 会让 os.replace 报 WinError 32
        os.close(fd)
        with Path(tmp_name).open("w", encoding="utf-8") as fh:
            json.dump(settings, fh, ensure_ascii=False, indent=2)
        Path(tmp_name).replace(path)
    finally:
        try:
            Path(tmp_name).unlink()
        except OSError:
            pass
    return public_settings(settings)


def public_settings(settings: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """对外输出：绝不携带明文 ``api_key``。"""
    cfg = dict(settings or load_settings())
    key = cfg.pop("api_key", "")
    cfg["has_api_key"] = bool(key)
    cfg["api_key_masked"] = mask_api_key(key)
    cfg["presets"] = [
        {"id": pid, **preset} for pid, preset in config.AI_PROVIDER_PRESETS.items()
    ]
    cfg["modes"] = [
        {"id": mid, "name": name} for mid, name in config.AI_REWRITE_MODES.items()
    ]
    cfg["limits"] = {
        "max_chars_per_request": config.AI_MAX_CHARS_PER_REQUEST,
        "summary_chars_per_minute": config.AI_SUMMARY_CHARS_PER_MINUTE,
        "preview_chars": config.SELECTION_PREVIEW_MAX_CHARS,
    }
    return cfg


# ---------------------------------------------------------------------------
# 保真校验：剥离全部项目原生控制标签
# ---------------------------------------------------------------------------
CONTROL_TAG_PATTERNS: List[re.Pattern] = [
    re.compile(
        r"\[\s*(?:(?:short|long|短|长)[_\-\s]*)?(?:停顿|pause|break|silence)"
        r"(?:\s*[:=]?\s*[\d.]+\s*(?:秒|s|ms|毫秒)?)?\s*\]",
        re.IGNORECASE,
    ),
    re.compile(r"<\s*(?:break|pause)\b[^<>]*?/?\s*>", re.IGNORECASE),
    re.compile(r"\[\s*/?\s*(?:强调|轻柔|emphasis|soft)\s*\]", re.IGNORECASE),
    re.compile(
        r"\[\s*(?:语气|声音|语速|音量|音高|tone|voice|rate|volume|pitch)"
        r"\s*[:：][^\]]*\]",
        re.IGNORECASE,
    ),
    re.compile(r"\[\s*恢复默认\s*\]", re.IGNORECASE),
]


def strip_control_tags(text: str) -> str:
    """去掉全部项目原生指令标签（含 V2.4 不停顿/连读），复用 text_processor 单一真源。"""
    from .text_processor import strip_control_tags as _canonical_strip

    result = _canonical_strip(str(text or ""))
    # 兼容个别 LLM 误写的旧别名（如 [轻柔]）
    result = re.sub(r"\[\s*/?\s*(?:轻柔|emphasis|soft)\s*\]", "", result, flags=re.IGNORECASE)
    return result


def _fidelity_form(text: str) -> str:
    """保真比对形式：忽略所有空白差异（LLM 常擅自重排换行）。"""
    return re.sub(r"\s+", "", strip_control_tags(text))


def fidelity_ok(original: str, rewritten: str) -> bool:
    """``rhythm_only`` 模式专用：原文必须逐字不变。"""
    left, right = _fidelity_form(original), _fidelity_form(rewritten)
    return bool(left) and left == right


# ---------------------------------------------------------------------------
# Prompt 构造
# ---------------------------------------------------------------------------
_SYSTEM_HEAD = (
    "你是中文语音工坊的口播编排助手。只输出改写后的正文，不要输出解释、标题、"
    "Markdown 代码块或前后缀。所有指令必须使用本项目原生标签语法。"
)

_MODE_RULES: Dict[str, str] = {
    "oral_script": (
        "模式：书面转专业口播稿。拆解书面长定语与括号注释，把表格/数字转成听觉友好的口语；"
        "在转折与重点处插入 [停顿 1秒]、[强调]重点[/强调]、[语气:沉稳] 标签。"
        "不得捏造原文不存在的事实。"
    ),
    "dual_podcast": (
        "模式：双人播客对话。改写为一问一答、层层递进的深度对话，主持人 A 叫「{host_a}」，"
        "主持人 B 叫「{host_b}」。每一段以 [声音:{host_a}] 或 [声音:{host_b}] 开头，"
        "在追问与转折处插入 [停顿 X秒]，可穿插 [语气:沉稳] / [强调]...[/强调]。"
        "两人都要有实质发言，不要简单互答「对」。"
    ),
    "summary_audio": (
        "模式：精华速听版。目标时长约 {minutes} 分钟，按中文约 260 字/分钟控制字数预算"
        "（约 {budget} 字）。提炼核心结论与结构化要点，保留关键数字和专有名词，"
        "用 [停顿 X秒] 分段，不添加原文没有的观点。"
    ),
    "rhythm_only": (
        "模式：无损自动标节奏。严格禁止增删改原文任何有效文字——不得改写、不得增删句子、"
        "不得调整顺序、不得补充内容。只允许在合适位置插入 [停顿 X秒]、"
        "[强调]原文词句[/强调]、[语气:沉稳]。必须完整输出原文全文。"
    ),
    "audio_drama": (
        "模式：AI 导演多角色广播剧剧本。把原文改编为沉浸式情景有声剧本："
        "用 [声音:{host_a}] 作为旁白/主讲，[声音:{host_b}] 作为对话角色，按场景自然穿插 "
        "[语气:热情]/[语气:沉稳]/[语气:温柔]、[停顿 1秒] 与恰当的 [音效:翻页]/[音效:转场]/[音效:叮咚]，"
        "每行一句角色台词，便于直接进入剧本分镜视图编辑与合成。"
    ),
}


def build_messages(
    text: str,
    mode: str,
    options: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, str]]:
    """构造 OpenAI 兼容的 messages；单测可直接断言 prompt 内容。"""
    if mode not in config.AI_REWRITE_MODES:
        raise AIError(f"不支持的改写模式：{mode}", 400)
    opts = options or {}
    host_a = str(opts.get("host_a") or config.AI_DEFAULT_HOST_A).strip() or config.AI_DEFAULT_HOST_A
    host_b = str(opts.get("host_b") or config.AI_DEFAULT_HOST_B).strip() or config.AI_DEFAULT_HOST_B
    try:
        minutes = int(opts.get("target_minutes") or 3)
    except (TypeError, ValueError):
        minutes = 3
    minutes = minutes if minutes in (1, 3, 5) else 3
    rule = _MODE_RULES[mode].format(
        host_a=host_a,
        host_b=host_b,
        minutes=minutes,
        budget=minutes * config.AI_SUMMARY_CHARS_PER_MINUTE,
    )
    system = _SYSTEM_HEAD + "\n" + rule
    if mode == "rhythm_only":
        system += (
            "\n最终自检：把你输出的 [停顿]/[强调]/[语气] 标签全部删掉后，"
            "必须与用户提供的原文逐字一致（忽略空白）。"
        )
    user = (
        "【原文开始】\n" + (text or "") + "\n【原文结束】\n"
        "请严格按上述模式输出正文。"
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def split_text_chunks(text: str, max_chars: Optional[int] = None) -> List[str]:
    """按自然段边界分块；单段过长时退化为按中文句末标点切分。"""
    limit = int(max_chars or config.AI_MAX_CHARS_PER_REQUEST)
    source = str(text or "")
    if len(source) <= limit:
        return [source] if source else []

    def split_paragraphs(body: str) -> List[str]:
        return [p for p in re.split(r"(?:\n\s*\n|(?<=\。)(?=\n))", body) if p.strip()]

    def split_sentences(body: str) -> List[str]:
        parts = re.split(r"(?<=[。！？!?；;])", body)
        return [p for p in parts if p.strip()]

    chunks: List[str] = []
    buffer = ""
    for paragraph in split_paragraphs(source):
        pieces = [paragraph] if len(paragraph) <= limit else split_sentences(paragraph)
        for piece in pieces:
            if len(piece) > limit:
                # 极端长句：硬切，保证不超上下文窗口
                sub = [piece[i : i + limit] for i in range(0, len(piece), limit)]
            else:
                sub = [piece]
            for item in sub:
                if buffer and len(buffer) + len(item) + 1 > limit:
                    chunks.append(buffer)
                    buffer = ""
                buffer = f"{buffer}\n{item}" if buffer else item
    if buffer:
        chunks.append(buffer)
    return chunks


# ---------------------------------------------------------------------------
# 异步 HTTP 传输（唯一可 monkeypatch 的网络边界）
# ---------------------------------------------------------------------------
async def chat_completion(
    messages: List[Dict[str, str]],
    settings: Optional[Dict[str, Any]] = None,
    *,
    on_chunk: Optional[Callable[[str], None]] = None,
) -> str:
    """调用 OpenAI 兼容接口。``on_chunk`` 存在时按 SSE 流式读取并逐块回调。"""
    import httpx  # 项目既有依赖；桌面端无需 openai SDK

    cfg = dict(settings or load_settings())
    base_url = str(cfg.get("base_url") or "").strip().rstrip("/")
    if not base_url:
        raise AIError("尚未配置模型接口地址，请先打开「模型接口设置」。", 400)
    model = str(cfg.get("model") or "").strip()
    if not model:
        raise AIError("尚未填写模型名称，请先打开「模型接口设置」。", 400)
    url = base_url + "/chat/completions"
    headers = {"Content-Type": "application/json"}
    api_key = str(cfg.get("api_key") or "")
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        temperature = float(cfg.get("temperature", 0.7))
    except (TypeError, ValueError):
        temperature = 0.7
    payload: Dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "stream": bool(on_chunk),
    }

    def extract(data: Dict[str, Any]) -> str:
        try:
            return str(data["choices"][0]["delta" if on_chunk else "message"]["content"] or "")
        except (KeyError, IndexError, TypeError):
            return ""

    try:
        async with httpx.AsyncClient(
            timeout=config.AI_REQUEST_TIMEOUT_SECONDS,
            headers=headers,
        ) as client:
            if on_chunk is None:
                response = await client.post(url, json=payload)
                if response.status_code >= 400:
                    raise AIError(f"模型接口返回 {response.status_code}：{response.text[:180]}")
                data = response.json()
                if not isinstance(data, dict):
                    raise AIError("模型接口返回格式异常。")
                return extract(data) or str(data.get("content") or "")

            async with client.stream("POST", url, json=payload) as response:
                if response.status_code >= 400:
                    body = await response.aread()
                    raise AIError(
                        f"模型接口返回 {response.status_code}："
                        f"{body.decode('utf-8', errors='replace')[:180]}"
                    )
                pieces: List[str] = []
                async for line in response.aiter_lines():
                    raw = line.strip()
                    if not raw.startswith("data:"):
                        continue
                    data_text = raw[5:].strip()
                    if data_text == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_text)
                    except ValueError:
                        continue
                    if not isinstance(chunk, dict):
                        continue
                    delta = extract(chunk) or str(chunk.get("content") or "")
                    if delta:
                        pieces.append(delta)
                        on_chunk(delta)
                return "".join(pieces)
    except AIError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise AIError(f"连接模型接口失败：{exc}") from exc


# ---------------------------------------------------------------------------
# 业务入口
# ---------------------------------------------------------------------------
async def test_connection(settings: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    started = time.monotonic()
    reply = await chat_completion(
        [
            {"role": "system", "content": "请只回复 OK 两个字母。"},
            {"role": "user", "content": "连通性测试"},
        ],
        settings,
    )
    return {
        "ok": True,
        "model": str((settings or load_settings()).get("model") or ""),
        "latency_ms": int((time.monotonic() - started) * 1000),
        "reply": (reply or "").strip()[:120],
    }


async def rewrite_text(
    text: str,
    mode: str,
    options: Optional[Dict[str, Any]] = None,
    *,
    settings: Optional[Dict[str, Any]] = None,
    on_chunk: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """执行改写。流式时通过 ``on_chunk`` 逐块推送，返回值仍为完整结果。"""
    source = str(text or "")
    if not source.strip():
        raise AIError("正文为空，请先输入或上传文档。", 400)
    cfg = settings or load_settings()
    chunks = split_text_chunks(source)
    started = time.monotonic()
    outputs: List[str] = []
    for index, chunk in enumerate(chunks):
        messages = build_messages(chunk, mode, options)
        # 多块流式时给每块之间补一个自然换行，前端打字机不会突然粘连。
        if index and on_chunk:
            on_chunk("\n")
        result = await chat_completion(messages, cfg, on_chunk=on_chunk)
        outputs.append(result)
    rewritten = "\n".join(outputs)
    if not rewritten.strip():
        raise AIError("模型没有返回任何内容，请更换模型或检查接口日志。")

    result: Dict[str, Any] = {
        "text": rewritten,
        "original": source,
        "mode": mode,
        "provider": str(cfg.get("provider") or ""),
        "model": str(cfg.get("model") or ""),
        "chunks": len(chunks),
        "elapsed_ms": int((time.monotonic() - started) * 1000),
    }
    if mode == "rhythm_only":
        result["fidelity_ok"] = fidelity_ok(source, rewritten)
    return result


async def iter_rewrite_events(
    text: str,
    mode: str,
    options: Optional[Dict[str, Any]] = None,
    *,
    settings: Optional[Dict[str, Any]] = None,
) -> AsyncIterator[Tuple[str, Dict[str, Any]]]:
    """把流式改写包装成 SSE 事件流：若干 ``delta`` + 一条 ``done``/``error``。"""
    import asyncio

    queue: asyncio.Queue[Tuple[str, Dict[str, Any]]] = asyncio.Queue()

    def on_chunk(delta: str) -> None:
        queue.put_nowait(("delta", {"text": delta}))

    async def worker() -> None:
        try:
            result = await rewrite_text(
                text, mode, options, settings=settings, on_chunk=on_chunk
            )
            queue.put_nowait(("done", result))
        except AIError as exc:
            queue.put_nowait(("error", {"detail": exc.message}))
        except Exception as exc:  # noqa: BLE001
            queue.put_nowait(("error", {"detail": f"改写失败：{exc}"}))

    task = asyncio.create_task(worker())
    try:
        while True:
            event = await queue.get()
            yield event
            if event[0] in ("done", "error"):
                break
    finally:
        if not task.done():
            task.cancel()
