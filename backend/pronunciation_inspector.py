"""V3.3.0 智能读音体检与多音字/缩写/数字纠偏扫描器。

纯本地毫秒级静态扫描，在真正合成音频前找出 4 类高危易错读音：
1. 中文高频多音字词组（银行/行走、会计/会议、校对/校园、下载/记载、角色/角落 等）
2. 英文全大写缩写与驼峰专有名词（KPI / ROI / LLM / SaaS / API / GitHub 等）
3. 数字、日期、分数、区间与特殊单位（2026-12-26、10%~20%、1/3、100㎡、36.5℃、v3.3.0）
4. 已命中当前读音词典的规则（可视化确认生效）
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from . import pronunciation, text_processor

# (词条, 易错提醒, 建议替代写法/注音参考)
POLYPHONE_WATCHLIST: List[Tuple[str, str, str]] = [
    ("银行", "「行」应读 háng，避免读成 xíng", "银航"),
    ("行业", "「行」应读 háng", "航业"),
    ("同行", "「同行」作同业读 háng，一起走读 xíng", "同航"),
    ("会计", "「会」应读 kuài，避免读成 huì", "快计"),
    ("校对", "「校」应读 jiào，避免读成 xiào", "较对"),
    ("校准", "「校」应读 jiào", "较准"),
    ("校正", "「校」应读 jiào", "较正"),
    ("下载", "「载」应读 zài，避免读成 zǎi", "下在"),
    ("转载", "「载」应读 zǎi", "转宰"),
    ("记载", "「载」应读 zǎi", "记宰"),
    ("角色", "「角」播音标准读 jué，避免读成 jiǎo", "决色"),
    ("主角", "「角」应读 jué", "主决"),
    ("处理", "「处」动词读 chǔ，避免读成 chù", "楚理"),
    ("处分", "「处」应读 chǔ", "楚分"),
    ("重磅", "「重」应读 zhòng", "众磅"),
    ("重启", "「重」应读 chóng", "虫启"),
    ("重复", "「重」应读 chóng", "虫复"),
    ("重组", "「重」应读 chóng", "虫组"),
    ("效率", "「率」应读 lǜ", "效绿"),
    ("概率", "「率」应读 lǜ", "概绿"),
    ("率领", "「率」应读 shuài", "帅领"),
    ("率先", "「率」应读 shuài", "帅先"),
    ("参与", "「参」读 cān，「与」读 yù", "参玉"),
    ("参差", "「参差」读 cēn cī", "岑茨"),
    ("调节", "「调」应读 tiáo", "条节"),
    ("调试", "「调」应读 tiáo", "条试"),
    ("调研", "「调」应读 diào", "吊研"),
    ("调度", "「调」应读 diào", "吊度"),
    ("成长", "「长」应读 zhǎng", "掌"),
    ("长远", "「长」应读 cháng", "常远"),
    ("藏族", "「藏」应读 zàng", "脏族"),
    ("宝藏", "「藏」应读 zàng", "宝葬"),
    ("说服", "「说」规范读 shuō（常误读 shuì）", "说服"),
    ("游说", "「说」应读 shuì", "游睡"),
    ("差旅", "「差」应读 chāi", "拆旅"),
    ("出差", "「差」应读 chāi", "出拆"),
    ("差距", "「差」应读 chā", "叉距"),
    ("提供", "「供」应读 gōng，避免读成 gòng", "提公"),
    ("供应", "「供」应读 gōng", "公应"),
    ("供奉", "「供」应读 gòng", "共奉"),
    ("给予", "「给」书面规范读 jǐ，口语读 gěi", "己与"),
    ("供给", "「给」应读 jǐ", "公己"),
    ("模范", "「模」应读 mó", "磨范"),
    ("模样", "「模」应读 mú", "母样"),
    ("模具", "「模」应读 mú", "母具"),
    ("便宜", "「便」读 pián（价格低）或 biàn（方便）", "偏宜"),
    ("血泊", "「泊」应读 pō", "血坡"),
    ("停泊", "「泊」应读 bó", "停博"),
    ("落差", "「落」应读 luò", "洛差"),
    ("丢三落四", "「落」应读 là", "丢三辣四"),
    ("着陆", "「着」应读 zhuó", "卓陆"),
    ("着力", "「着」应读 zhuó", "卓力"),
    ("着手", "「着」应读 zhuó", "卓手"),
    ("强迫", "「强」应读 qiǎng", "抢迫"),
    ("勉强", "「强」应读 qiǎng", "勉抢"),
    ("倔强", "「强」应读 jiàng", "倔匠"),
    ("奇数", "「奇」应读 jī", "基数"),
    ("偶数", "注意与奇数区分", "偶数"),
    ("标识", "「识」规范读 zhì，口语常读 shí", "标智"),
    ("博闻强识", "「识」应读 zhì", "博闻强智"),
    ("发酵", "「酵」应读 jiào，避免读成 xiào", "发叫"),
    ("纤维", "「纤」应读 xiān，避免读成 qiān", "先维"),
    ("框架", "「框」应读 kuàng，避免读成 kuāng", "矿架"),
    ("氛围", "「氛」应读 fēn，避免读成 fèn", "分围"),
    ("符合", "「符」应读 fú", "扶合"),
    ("档次", "「档」应读 dàng", "荡次"),
    ("档案", "「档」应读 dàng", "荡案"),
]

ACRONYM_SUGGESTIONS: Dict[str, str] = {
    "AI": "A I",
    "API": "A P I",
    "KPI": "K P I",
    "OKR": "O K R",
    "ROI": "R O I",
    "LLM": "L L M",
    "RAG": "R A G",
    "TTS": "T T S",
    "ASR": "A S R",
    "SQL": "S Q L",
    "GPU": "G P U",
    "CPU": "C P U",
    "PPT": "P P T",
    "PDF": "P D F",
    "MP3": "M P 3",
    "MP4": "M P 4",
    "SRT": "S R T",
    "BGM": "B G M",
    "B2B": "B 2 B",
    "B2C": "B 2 C",
    "C2C": "C 2 C",
    "SaaS": "萨斯",
    "PaaS": "帕斯",
    "IaaS": "艾亚斯",
    "SOP": "S O P",
    "GMP": "G M P",
    "CEO": "C E O",
    "CTO": "C T O",
    "CFO": "C F O",
    "HR": "H R",
    "PR": "P R",
    "UI": "U I",
    "UX": "U X",
    "APP": "A P P",
    "URL": "U R L",
    "HTTP": "H T T P",
    "HTTPS": "H T T P S",
    "JSON": "杰森",
    "YAML": "雅默",
}

_ACRONYM_RE = re.compile(r"\b([A-Z]{2,6}|[A-Z][a-z]+[A-Z][A-Za-z]*|[A-Z]\d[A-Z])\b")
_DATE_RE = re.compile(r"\b(\d{4})[-/](\d{1,2})[-/](\d{1,2})\b")
_RANGE_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%\s*[~～\-—]\s*(\d+(?:\.\d+)?)\s*%")
_UNIT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(㎡|m²|℃|℉|km/h|m/s|μm|µm)")
_VERSION_RE = re.compile(r"\b[vV](\d+\.\d+(?:\.\d+)?)\b")


def _context_snippet(text: str, start: int, end: int, radius: int = 14) -> str:
    s = max(0, start - radius)
    e = min(len(text), end + radius)
    prefix = "…" if s > 0 else ""
    suffix = "…" if e < len(text) else ""
    return prefix + text[s:e].replace("\n", " ") + suffix


def _unit_suggestion(num: str, unit: str) -> str:
    unit_map = {
        "㎡": "平方米",
        "m²": "平方米",
        "℃": "摄氏度",
        "℉": "华氏度",
        "km/h": "公里每小时",
        "m/s": "米每秒",
        "μm": "微米",
        "µm": "微米",
    }
    return f"{num}{unit_map.get(unit, unit)}"


def inspect_pronunciation(
    text: str,
    *,
    use_pronunciation_dict: bool = True,
) -> Dict[str, Any]:
    """扫描正文中的易错多音字、英文缩写、数字单位与已命中读音词典项。"""
    raw = text or ""
    # 剥离指令标签后再扫描，避免把 [pause] / [voice:xxx] 当作英文缩写误报
    plain = text_processor.strip_control_tags(raw)
    rules = pronunciation.pronunciation_manager.enabled() if use_pronunciation_dict else []
    covered_sources: Dict[str, str] = {}
    for r in rules:
        src = (r.get("source") if isinstance(r, dict) else getattr(r, "source", "")) or ""
        rep = (r.get("replacement") if isinstance(r, dict) else getattr(r, "replacement", "")) or ""
        if str(src).strip():
            covered_sources[str(src).strip()] = str(rep)

    items: List[Dict[str, Any]] = []
    seen_terms: set[str] = set()

    # 1. 多音字扫描
    for word, reason, suggestion in POLYPHONE_WATCHLIST:
        matches = list(re.finditer(re.escape(word), plain))
        if not matches:
            continue
        first = matches[0]
        covered = word in covered_sources
        items.append(
            {
                "term": word,
                "category": "polyphone",
                "category_label": "多音字",
                "count": len(matches),
                "reason": reason,
                "suggestion": covered_sources[word] if covered else suggestion,
                "context": _context_snippet(plain, first.start(), first.end()),
                "covered": covered,
                "current_replacement": covered_sources.get(word, ""),
            }
        )
        seen_terms.add(word)

    # 2. 英文缩写与混合词
    acronym_counts: Dict[str, List[re.Match]] = {}
    for m in _ACRONYM_RE.finditer(plain):
        tok = m.group(1)
        if tok in seen_terms:
            continue
        acronym_counts.setdefault(tok, []).append(m)

    for tok, matches in sorted(acronym_counts.items(), key=lambda kv: -len(kv[1])):
        first = matches[0]
        covered = tok in covered_sources
        if tok in ACRONYM_SUGGESTIONS:
            sug = ACRONYM_SUGGESTIONS[tok]
        elif tok.isupper() and 2 <= len(tok) <= 5:
            sug = " ".join(list(tok))
        else:
            sug = tok
        items.append(
            {
                "term": tok,
                "category": "acronym",
                "category_label": "英文缩写",
                "count": len(matches),
                "reason": "中文语音引擎直读英文缩写容易吞音或拼读连糊",
                "suggestion": covered_sources[tok] if covered else sug,
                "context": _context_snippet(plain, first.start(), first.end()),
                "covered": covered,
                "current_replacement": covered_sources.get(tok, ""),
            }
        )
        seen_terms.add(tok)

    # 3. 数字、日期、百分比区间、单位、版本号
    for m in _DATE_RE.finditer(plain):
        tok = m.group(0)
        if tok in seen_terms:
            continue
        seen_terms.add(tok)
        y, mo, d = m.group(1), int(m.group(2)), int(m.group(3))
        sug = f"{y}年{mo}月{d}日"
        covered = tok in covered_sources
        items.append(
            {
                "term": tok,
                "category": "symbol",
                "category_label": "日期/符号",
                "count": plain.count(tok),
                "reason": "连字符日期可能被读成减号或逐位数字",
                "suggestion": covered_sources[tok] if covered else sug,
                "context": _context_snippet(plain, m.start(), m.end()),
                "covered": covered,
                "current_replacement": covered_sources.get(tok, ""),
            }
        )

    for m in _RANGE_PCT_RE.finditer(plain):
        tok = m.group(0)
        if tok in seen_terms:
            continue
        seen_terms.add(tok)
        sug = f"百分之{m.group(1)}到百分之{m.group(2)}"
        covered = tok in covered_sources
        items.append(
            {
                "term": tok,
                "category": "symbol",
                "category_label": "日期/符号",
                "count": plain.count(tok),
                "reason": "波浪号百分比区间建议口语化表达",
                "suggestion": covered_sources[tok] if covered else sug,
                "context": _context_snippet(plain, m.start(), m.end()),
                "covered": covered,
                "current_replacement": covered_sources.get(tok, ""),
            }
        )

    for m in _UNIT_RE.finditer(plain):
        tok = m.group(0)
        if tok in seen_terms:
            continue
        seen_terms.add(tok)
        sug = _unit_suggestion(m.group(1), m.group(2))
        covered = tok in covered_sources
        items.append(
            {
                "term": tok,
                "category": "symbol",
                "category_label": "日期/符号",
                "count": plain.count(tok),
                "reason": "特殊计量符号在不同引擎下可能漏读",
                "suggestion": covered_sources[tok] if covered else sug,
                "context": _context_snippet(plain, m.start(), m.end()),
                "covered": covered,
                "current_replacement": covered_sources.get(tok, ""),
            }
        )

    for m in _VERSION_RE.finditer(plain):
        tok = m.group(0)
        if tok in seen_terms:
            continue
        seen_terms.add(tok)
        sug = f"V {m.group(1).replace('.', '点')}"
        covered = tok in covered_sources
        items.append(
            {
                "term": tok,
                "category": "symbol",
                "category_label": "日期/符号",
                "count": plain.count(tok),
                "reason": "版本号中的小数点常被跳过或读成英文点",
                "suggestion": covered_sources[tok] if covered else sug,
                "context": _context_snippet(plain, m.start(), m.end()),
                "covered": covered,
                "current_replacement": covered_sources.get(tok, ""),
            }
        )

    # 4. 已命中但未在上述列表中出现的自定义词典项
    for src, rep in covered_sources.items():
        if not src or src in seen_terms:
            continue
        pos = plain.find(src)
        if pos < 0:
            continue
        items.append(
            {
                "term": src,
                "category": "dict_hit",
                "category_label": "词典已生效",
                "count": plain.count(src),
                "reason": f"已由自定义读音词典自动替换为「{rep}」",
                "suggestion": rep,
                "context": _context_snippet(plain, pos, pos + len(src)),
                "covered": True,
                "current_replacement": rep,
            }
        )
        seen_terms.add(src)

    # 未覆盖风险项排前面
    items.sort(key=lambda x: (1 if x["covered"] else 0, -int(x["count"])))
    uncovered = sum(1 for x in items if not x["covered"])
    return {
        "total": len(items),
        "uncovered": uncovered,
        "covered": len(items) - uncovered,
        "items": items[:120],
    }
