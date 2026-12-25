"""GitHub Releases 检查更新：SemVer 对比 + 超时优雅降级（V2.1）。

只用标准库 ``urllib``，不新增依赖；``urlopen`` 可注入，便于离线 Mock 测试。
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable, Dict, Optional, Sequence, Tuple

from . import config

SemVer = Tuple[int, int, int]

_SEMVER_RE = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")


def parse_semver(value: Any) -> Optional[SemVer]:
    match = _SEMVER_RE.search(str(value or ""))
    if not match:
        return None
    return tuple(int(x) for x in match.groups())  # type: ignore[return-value]


def compare_versions(left: Any, right: Any) -> int:
    """返回 1 / 0 / -1：left 新于 / 等于 / 旧于 right。无法解析时按字符串比较。"""
    a, b = parse_semver(left), parse_semver(right)
    if a is not None and b is not None:
        return (a > b) - (a < b)
    sa, sb = str(left or ""), str(right or "")
    return (sa > sb) - (sa < sb)


def fetch_latest_release(
    urlopen: Optional[Callable[..., Any]] = None,
    timeout: float = config.UPDATE_CHECK_TIMEOUT_SECONDS,
) -> Dict[str, Any]:
    """请求 GitHub latest release；网络异常返回带 ``status`` 的友好结果。"""
    opener = urlopen
    if opener is None:
        import urllib.request

        opener = urllib.request.urlopen

    try:
        request = None
        try:
            from urllib.request import Request

            request = Request(
                config.GITHUB_RELEASES_API,
                headers={
                    "User-Agent": f"Doc2Audio-Studio/{config.VERSION} (check-update)",
                    "Accept": "application/vnd.github+json",
                },
            )
        except Exception:  # pragma: no cover - 标准库一定存在
            pass
        with opener(request or config.GITHUB_RELEASES_API, timeout=timeout) as response:
            raw = response.read()
        data = json.loads(raw.decode("utf-8", errors="replace"))
        if not isinstance(data, dict):
            raise ValueError("返回数据格式异常")
        return {"status": "ok", "data": data}
    except Exception as exc:  # noqa: BLE001 - 网络不可达不能抛 500
        name = type(exc).__name__
        if "Timeout" in name or "timeout" in str(exc).lower():
            message = "检查更新超时，请稍后重试。"
        elif "HTTPError" in name:
            message = f"GitHub 暂时不可用（{name}），请稍后重试。"
        else:
            message = "当前无法连接 GitHub，请检查网络后重试。"
        return {"status": "unavailable", "message": message, "error": str(exc)}


def check_update(
    current_version: Any = config.VERSION,
    *,
    urlopen: Optional[Callable[..., Any]] = None,
    timeout: float = config.UPDATE_CHECK_TIMEOUT_SECONDS,
) -> Dict[str, Any]:
    """返回结构固定的检查结果，任何异常都不会向调用方抛出。"""
    current = str(current_version or config.VERSION)
    fetched = fetch_latest_release(urlopen=urlopen, timeout=timeout)
    base: Dict[str, Any] = {
        "current_version": current,
        "latest_version": "",
        "has_update": False,
        "summary": "",
        "html_url": config.GITHUB_RELEASES_PAGE,
        "assets": [],
        "status": fetched.get("status", "unavailable"),
        "message": str(fetched.get("message") or ""),
        "checked_at": "",
    }
    if fetched.get("status") != "ok":
        return base

    from datetime import datetime, timezone

    base["checked_at"] = datetime.now(timezone.utc).isoformat()
    data = fetched.get("data") or {}
    latest = str(data.get("tag_name") or "").strip()
    base["latest_version"] = latest
    base["html_url"] = str(data.get("html_url") or config.GITHUB_RELEASES_PAGE)
    base["summary"] = str(data.get("body") or "").strip()
    assets: Sequence[Any] = data.get("assets") or []
    base["assets"] = [
        {
            "name": str(a.get("name") or ""),
            "size": int(a.get("size") or 0),
            "download_url": str(a.get("browser_download_url") or ""),
        }
        for a in assets
        if isinstance(a, dict)
    ]
    if latest and compare_versions(latest, current) > 0:
        base["has_update"] = True
        base["message"] = f"发现新版本 {latest}"
    else:
        base["message"] = f"当前已是最新版本 v{current}"
    return base
