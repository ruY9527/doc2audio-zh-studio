"""自定义读音词典：音字分离纠偏（V2.1）。

严格边界：本模块只生成「喂给 edge-tts 的读音文本」（``Segment.tts_text``），
绝不改写用户的原文 ``Segment.text``，更不会让同音替代字进入字幕文件。

特性：
- 长词优先（``ISO9001`` 先于 ``ISO`` 命中）；
- 纯英文缩写默认带词边界保护（不会把 ``SIMPLE`` 里的 ``MP`` 读出来）；
- JSON / CSV 导入导出、单条试听、启用总开关；
- 数据文件随绿色版 ``data/`` 或 ``%LOCALAPPDATA%`` 走，打包态同样可写。
"""
from __future__ import annotations

import csv
import io
import json
import re
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from . import config


@dataclass
class PronunciationRule:
    id: str
    source: str
    replacement: str
    category: str = "自定义"
    enabled: bool = True
    case_sensitive: bool = False
    note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "source": self.source,
            "replacement": self.replacement,
            "category": self.category,
            "enabled": bool(self.enabled),
            "case_sensitive": bool(self.case_sensitive),
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, raw: Any) -> Optional["PronunciationRule"]:
        if not isinstance(raw, dict):
            return None
        source = str(raw.get("source") or "").strip()
        replacement = str(raw.get("replacement") or "").strip()
        if not source or not replacement:
            return None
        return cls(
            id=str(raw.get("id") or "").strip() or new_rule_id(),
            source=source,
            replacement=replacement,
            category=str(raw.get("category") or "自定义").strip() or "自定义",
            enabled=raw.get("enabled", True) not in (False, 0, "0", "false", "False"),
            case_sensitive=raw.get("case_sensitive", False)
            in (True, 1, "1", "true", "True"),
            note=str(raw.get("note") or ""),
        )


def new_rule_id() -> str:
    return "rule_" + uuid.uuid4().hex[:8]


def default_rules() -> List[PronunciationRule]:
    """首次启动时写入的开箱词条；多音字默认关闭，仅供参考。"""
    items: List[tuple[str, str, str, bool, str]] = [
        ("GMP", "G M P", "英文缩写", True, "逐字母清晰朗读"),
        ("ISO", "I S O", "英文缩写", True, "逐字母清晰朗读"),
        ("OEM", "O E M", "英文缩写", True, "逐字母清晰朗读"),
        ("ODM", "O D M", "英文缩写", True, "逐字母清晰朗读"),
        ("SKU", "S K U", "英文缩写", True, "逐字母清晰朗读"),
        ("B2B", "B two B", "英文缩写", True, "商务模式常见读法"),
        ("SOP", "S O P", "英文缩写", True, "标准作业流程"),
        ("KPI", "K P I", "英文缩写", True, "绩效指标"),
        ("ROI", "R O I", "英文缩写", True, "投资回报率"),
        ("重塑", "虫塑", "多音字", False, "示例：按需开启，字幕仍显示「重塑」"),
        ("行长", "航长", "多音字", False, "示例：按需开启，字幕仍显示「行长」"),
        ("着重", "卓重", "多音字", False, "示例：按需开启，字幕仍显示「着重」"),
    ]
    return [
        PronunciationRule(
            id=f"builtin_{idx:03d}",
            source=src,
            replacement=rep,
            category=cat,
            enabled=enabled,
            note=note,
        )
        for idx, (src, rep, cat, enabled, note) in enumerate(items, start=1)
    ]


_ASCII_WORD_RE = re.compile(r"^[A-Za-z0-9+&.\-]+$")


def _rule_matches(rule: PronunciationRule, text: str) -> List["re.Match[str]"]:
    source = rule.source
    flags = 0 if rule.case_sensitive else re.IGNORECASE
    if _ASCII_WORD_RE.match(source):
        # 英文词边界保护：SIMPLE 里的 MP 不能被误伤；ISO9001 也不会被裸 ISO 截断。
        pattern = r"(?<![A-Za-z0-9])" + re.escape(source) + r"(?![A-Za-z0-9])"
    else:
        pattern = re.escape(source)
    return list(re.finditer(pattern, text, flags))


def apply_pronunciation_dict(
    text: str, rules: Sequence[PronunciationRule]
) -> str:
    """把词典规则应用到读音文本；原文 ``text`` 不会被修改。

    所有规则在同一遍里按位置替换，长词优先、互不重叠，避免先替换短词后
    长词再也匹配不到（以及替换结果被后续规则二次污染）。
    """
    body = text or ""
    enabled = [r for r in rules if getattr(r, "enabled", False)]
    if not body or not enabled:
        return body

    # 长词优先；同长度时保持规则列表顺序稳定
    ordered = sorted(enabled, key=lambda r: -len(r.source))
    hits: List[tuple[int, int, str]] = []
    for rule in ordered:
        for match in _rule_matches(rule, body):
            hits.append((match.start(), match.end(), rule.replacement))

    hits.sort(key=lambda h: (h[0], -(h[1] - h[0])))
    out: List[str] = []
    cursor = 0
    for start, end, replacement in hits:
        if start < cursor:
            continue  # 已被更长的规则覆盖
        out.append(body[cursor:start])
        out.append(replacement)
        cursor = end
    out.append(body[cursor:])
    return "".join(out)


def apply_to_segments(segments: Iterable[Any], rules: Sequence[PronunciationRule]) -> int:
    """把词典写入语音块的 ``tts_text``，返回发生替换的块数。"""
    changed = 0
    for seg in segments:
        if getattr(seg, "type", "") != "speech":
            continue
        # V2.4：`tts_text` 可能已被「不停顿 / 连读」清洗过，词典必须在其上叠加，
        # 绝不能用原文覆盖回去，否则句中标点又会念出停顿。
        base = getattr(seg, "tts_text", "") or seg.text or ""
        tts = apply_pronunciation_dict(base, rules)
        if tts != base:
            changed += 1
        seg.tts_text = tts if tts != seg.text else ("" if base == seg.text else base)
    return changed


class PronunciationManager:
    """读音词典持久化与 CRUD。数据文件路径从 config 读取，便于测试隔离。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._cache: Optional[List[PronunciationRule]] = None
        self._cache_path: Optional[Path] = None

    @property
    def path(self) -> Path:
        return Path(config.PRONUNCIATION_FILE)

    def _read(self) -> List[PronunciationRule]:
        path = self.path
        if not path.exists():
            rules = default_rules()
            self._write(rules)
            return rules
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return default_rules()
        raw_rules = data.get("rules") if isinstance(data, dict) else data
        if not isinstance(raw_rules, list):
            return default_rules()
        rules = [r for r in (PronunciationRule.from_dict(x) for x in raw_rules) if r]
        return rules

    def _write(self, rules: Sequence[PronunciationRule]) -> None:
        path = self.path
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": "2.1",
            "rules": [r.to_dict() for r in rules],
        }
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    def list(self, *, force: bool = False) -> List[PronunciationRule]:
        with self._lock:
            path = self.path
            if force or self._cache is None or self._cache_path != path:
                self._cache = self._read()
                self._cache_path = path
            return [r for r in self._cache]

    def list_dicts(self) -> List[Dict[str, Any]]:
        return [r.to_dict() for r in self.list()]

    def enabled(self) -> List[PronunciationRule]:
        return [r for r in self.list() if r.enabled]

    def upsert(self, raw: Dict[str, Any]) -> PronunciationRule:
        rule = PronunciationRule.from_dict(raw)
        if rule is None:
            raise ValueError("原词与替换读法都不能为空。")
        with self._lock:
            rules = self._read()
            rule.id = str(raw.get("id") or "").strip() or new_rule_id()
            for idx, old in enumerate(rules):
                if old.id == rule.id:
                    rules[idx] = rule
                    break
            else:
                rules.append(rule)
            self._write(rules)
            self._cache = None
        return rule

    def delete(self, rule_id: str) -> bool:
        with self._lock:
            rules = self._read()
            kept = [r for r in rules if r.id != rule_id]
            if len(kept) == len(rules):
                return False
            self._write(kept)
            self._cache = None
            return True

    def import_rules(self, payload: str, *, fmt: str = "json") -> int:
        """合并导入 JSON / CSV，按「原词 + 大小写敏感」去重，返回新增条目数。"""
        fmt = (fmt or "json").lower()
        if fmt not in ("json", "csv"):
            raise ValueError("仅支持 json / csv 词典文件。")
        incoming: List[PronunciationRule] = []
        if fmt == "csv":
            reader = csv.DictReader(io.StringIO(payload))
            for row in reader:
                rule = PronunciationRule.from_dict(row)
                if rule:
                    incoming.append(rule)
        else:
            try:
                data = json.loads(payload)
            except json.JSONDecodeError as exc:
                raise ValueError(f"JSON 解析失败：{exc}") from exc
            raw_rules = data.get("rules") if isinstance(data, dict) else data
            if not isinstance(raw_rules, list):
                raise ValueError("JSON 词典应为规则数组或含 rules 字段的对象。")
            incoming = [r for r in (PronunciationRule.from_dict(x) for x in raw_rules) if r]
        if not incoming:
            raise ValueError("没有识别到可导入的词典规则。")

        with self._lock:
            rules = self._read()
            seen = {
                (r.source if r.case_sensitive else r.source.lower(), r.case_sensitive)
                for r in rules
            }
            added = 0
            for rule in incoming:
                key = (rule.source if rule.case_sensitive else rule.source.lower(), rule.case_sensitive)
                if key in seen:
                    continue
                rule.id = new_rule_id()
                rules.append(rule)
                seen.add(key)
                added += 1
            self._write(rules)
            self._cache = None
        return added

    def export(self, *, fmt: str = "json") -> str:
        rules = self.list()
        if fmt == "csv":
            buf = io.StringIO()
            writer = csv.DictWriter(
                buf,
                fieldnames=[
                    "source", "replacement", "category", "enabled",
                    "case_sensitive", "note",
                ],
            )
            writer.writeheader()
            for rule in rules:
                row = rule.to_dict()
                writer.writerow({k: row[k] for k in writer.fieldnames})
            return buf.getvalue()
        return json.dumps(
            {"schema_version": "2.1", "rules": [r.to_dict() for r in rules]},
            ensure_ascii=False,
            indent=2,
        )


pronunciation_manager = PronunciationManager()
