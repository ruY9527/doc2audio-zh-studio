"""V3.3.0 网页链接正文直采器（Web Clipper，内置严格 SSRF 防护）。

- 仅允许 http / https 协议；
- 解析目标主机所有 IP 并强制拦截内网/回环/链路本地/保留地址；
- 纯标准库实现 HTML 正文抽取（剔除 script/style/nav/header/footer/aside），
  自动提取标题与干净自然段并接入 ``text_processor.clean_text()``。
"""
from __future__ import annotations

import ipaddress
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional

from . import text_processor

MAX_HTML_BYTES = 5 * 1024 * 1024
FETCH_TIMEOUT = 10


class WebClipperError(ValueError):
    """网页抓取或安全校验失败。"""


def is_web_clipper_enabled() -> bool:
    flag = os.environ.get("DOC2AUDIO_DISABLE_WEB_CLIPPER", "").strip().lower()
    return flag not in ("1", "true", "yes", "on")


def validate_public_url(url: str) -> str:
    """校验 URL 合法性并拦截一切内网 / 回环 / 链路本地地址（防 SSRF）。"""
    raw = (url or "").strip()
    if not raw:
        raise WebClipperError("请输入要导入的网页链接。")
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme not in ("http", "https"):
        raise WebClipperError("仅支持 http:// 或 https:// 网页链接。")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise WebClipperError("链接缺少有效域名。")
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        raise WebClipperError("安全策略已拦截本地或内网地址。")

    # 若直接为 IP 字面量，先做判定
    try:
        ip_obj = ipaddress.ip_address(host)
        if _is_forbidden_ip(ip_obj):
            raise WebClipperError("安全策略已拦截内网或保留 IP 地址。")
        return raw
    except ValueError:
        pass

    # 域名解析并检查全部返回 IP
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except OSError as exc:
        raise WebClipperError(f"无法解析目标域名：{exc}") from exc

    if not infos:
        raise WebClipperError("无法解析目标域名。")
    for _, _, _, _, sockaddr in infos:
        addr = sockaddr[0]
        try:
            ip_obj = ipaddress.ip_address(addr)
        except ValueError:
            continue
        if _is_forbidden_ip(ip_obj):
            raise WebClipperError("安全策略已拦截指向内网或回环地址的域名。")
    return raw


def _is_forbidden_ip(ip_obj) -> bool:
    return bool(
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


class _ArticleExtractor(HTMLParser):
    SKIP_TAGS = {"script", "style", "noscript", "nav", "header", "footer", "aside", "svg", "form", "iframe"}
    BLOCK_TAGS = {"p", "h1", "h2", "h3", "h4", "li", "blockquote", "div", "section", "article", "br"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_chunks: List[str] = []
        self.in_title = False
        self.skip_depth = 0
        self.article_depth = 0
        self.article_blocks: List[str] = []
        self.all_blocks: List[str] = []
        self._buf: List[str] = []

    def _flush(self) -> None:
        txt = re.sub(r"\s+", " ", "".join(self._buf)).strip()
        self._buf = []
        if len(txt) < 2:
            return
        self.all_blocks.append(txt)
        if self.article_depth > 0:
            self.article_blocks.append(txt)

    def handle_starttag(self, tag: str, attrs) -> None:
        t = tag.lower()
        if t == "title":
            self.in_title = True
            return
        if t in self.SKIP_TAGS:
            self.skip_depth += 1
            return
        if t in ("article", "main"):
            self.article_depth += 1
        if t in self.BLOCK_TAGS and self.skip_depth == 0:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self.in_title = False
            return
        if t in self.SKIP_TAGS and self.skip_depth > 0:
            self.skip_depth -= 1
            return
        if t in ("article", "main") and self.article_depth > 0:
            self._flush()
            self.article_depth -= 1
            return
        if t in self.BLOCK_TAGS and self.skip_depth == 0:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_chunks.append(data)
            return
        if self.skip_depth > 0:
            return
        self._buf.append(data)

    def result(self) -> Dict[str, Any]:
        self._flush()
        title = re.sub(r"\s+", " ", "".join(self.title_chunks)).strip()
        blocks = self.article_blocks if sum(len(b) for b in self.article_blocks) >= 80 else self.all_blocks
        # 过滤常见导航碎词，保留有信息量的段落
        filtered = [b for b in blocks if len(b) >= 6]
        raw_text = "\n\n".join(filtered)
        cleaned = text_processor.clean_text(raw_text)
        return {"title": title[:60], "text": cleaned}


def extract_article_from_html(html: str) -> Dict[str, Any]:
    """从 HTML 字符串抽取干净标题与正文文本。"""
    parser = _ArticleExtractor()
    parser.feed(html or "")
    parser.close()
    res = parser.result()
    if not res["text"].strip():
        raise WebClipperError("未能从该页面提取到有效正文内容（可能为纯前端渲染或需登录页面）。")
    return res


def fetch_and_extract_url(url: str) -> Dict[str, Any]:
    """安全抓取目标网页并提取干净正文。"""
    if not is_web_clipper_enabled():
        raise WebClipperError("当前部署已通过环境变量禁用网页链接抓取功能。")
    safe_url = validate_public_url(url)
    req = urllib.request.Request(
        safe_url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Doc2AudioWebClipper/3.3",
            "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT) as resp:
            final_url = resp.geturl()
            if final_url and final_url != safe_url:
                validate_public_url(final_url)
            raw = resp.read(MAX_HTML_BYTES + 1)
            if len(raw) > MAX_HTML_BYTES:
                raise WebClipperError("目标网页体积超过 5MB 限制。")
            charset = resp.headers.get_content_charset() or "utf-8"
            try:
                html = raw.decode(charset, errors="replace")
            except LookupError:
                html = raw.decode("utf-8", errors="replace")
    except WebClipperError:
        raise
    except urllib.error.HTTPError as exc:
        raise WebClipperError(f"网页请求失败（HTTP {exc.code}）。") from exc
    except Exception as exc:
        raise WebClipperError(f"网页抓取失败：{exc}") from exc

    extracted = extract_article_from_html(html)
    text = extracted["text"]
    title = extracted["title"] or urllib.parse.urlparse(safe_url).netloc
    stats = text_processor.text_stats(text)
    return {
        "url": safe_url,
        "title": title,
        "suggested_name": re.sub(r'[\\/:*?"<>|]+', "_", title)[:24] or "网页文章",
        "text": text,
        "char_count": stats.get("char_count", len(text)),
        "structure": stats.get("structure", {}),
    }
