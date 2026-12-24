# -*- coding: utf-8 -*-
"""版本信息与更新检查。

发布者注意：把 GITHUB_REPO 改成你自己的 用户名/仓库名， VERSION 与 Release tag 保持一致。
更新检查遵循安全实践：后台线程、2 秒超时、失败静默、只提示不自动执行。
"""
import threading
import time

VERSION = "1.4.4"
# 发布时改成你的仓库，例如 "yourname/image-grabber"
GITHUB_REPO = "ksjq/image-grabber"
RELEASES_URL = f"https://github.com/{GITHUB_REPO}/releases/latest"
API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"

# 检查结果缓存（避免频繁请求，GitHub 匿名 API 限流 60次/小时）
_check_cache = {"checked_at": 0, "latest": None, "url": RELEASES_URL, "error": ""}
_CACHE_TTL = 6 * 3600  # 6 小时


def _ver_tuple(v: str):
    """把 'v1.2.3' / '1.2.3' 转成可比较元组。"""
    import re
    nums = re.findall(r"\d+", str(v))
    return tuple(int(x) for x in nums[:3]) if nums else (0,)


def check_update_async(force: bool = False):
    """后台检查更新（不阻塞）。结果存 _check_cache。"""
    now = time.time()
    if not force and now - _check_cache["checked_at"] < _CACHE_TTL:
        return
    _check_cache["checked_at"] = now
    if GITHUB_REPO.startswith("YOUR_"):
        _check_cache["error"] = "未配置仓库地址"
        return

    def _worker():
        try:
            import requests
            r = requests.get(API_URL, timeout=2.0,
                             headers={"Accept": "application/vnd.github+json",
                                      "User-Agent": "image-grabber-updater"})
            if r.status_code == 200:
                d = r.json()
                latest = str(d.get("tag_name") or "")
                _check_cache["latest"] = latest
                _check_cache["url"] = d.get("html_url") or RELEASES_URL
                _check_cache["error"] = ""
            elif r.status_code == 403:
                _check_cache["error"] = "GitHub API 限流"
            else:
                _check_cache["error"] = f"HTTP {r.status_code}"
        except Exception as e:
            # 网络不可用/超时：静默失败，不影响使用
            _check_cache["error"] = type(e).__name__

    threading.Thread(target=_worker, daemon=True).start()


def update_info() -> dict:
    """返回给前端的版本信息。"""
    latest = _check_cache["latest"]
    has = bool(latest and _ver_tuple(latest) > _ver_tuple(VERSION))
    return {
        "version": VERSION,
        "latest": latest or "",
        "has_update": has,
        "url": _check_cache["url"],
        "checked": _check_cache["checked_at"] > 0,
    }
