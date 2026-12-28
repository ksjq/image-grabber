# -*- coding: utf-8 -*-
"""Pixiv 按作品 PID 查询 / 下载（独立搜索口，仅源码版接入）。

接口来自 Pixiv 网页端 ajax（与开源项目 xuejianxianzun/PixivBatchDownloader 等的调用一致）：
  GET https://www.pixiv.net/ajax/illust/{pid}?lang=zh
  GET https://www.pixiv.net/ajax/illust/{pid}/pages?lang=zh
  GET https://www.pixiv.net/ajax/illust/{pid}/ugoira_meta?lang=zh
图片 CDN（i.pximg.net）必须带 Referer: https://www.pixiv.net/ 才能下载。

代理：Pixiv 在海外，国内直连不通时在 proxy.json / IMG_PROXY 配置代理（与 YouTube 相同）。
Cookie：R-18 / 仅登录可见作品需要 PHPSESSID；可在界面填，或写 api_keys.json 的 pixiv_cookie。
合规：仅用于个人素材整理，尊重版权与原作者权益。
"""
import json
import os
import re
import threading
import time
from urllib.parse import urlparse

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
BASE = "https://www.pixiv.net"
_ALLOWED_HOSTS = ("pximg.net", "pixiv.net", "pixiv.org")
_CACHE_TTL = 600
_API_CACHE = {}
_lock = threading.Lock()
_LOGIN_STATE = {"status": "idle", "detail": ""}
_login_lock = threading.Lock()


class PixivError(RuntimeError):
    pass


def _data_dir() -> str:
    try:
        import runtime_paths as rp
        return rp.DATA_DIR
    except Exception:
        return os.path.dirname(os.path.abspath(__file__))


def _keys_path() -> str:
    return os.path.join(_data_dir(), "api_keys.json")


def get_cookie() -> str:
    env = (os.environ.get("PIXIV_COOKIE") or "").strip()
    if env:
        return env
    try:
        with open(_keys_path(), "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
        return str(cfg.get("pixiv_cookie", "") or "").strip()
    except Exception:
        return ""


def set_cookie(cookie: str) -> dict:
    """保存/清除 Pixiv Cookie（写入 api_keys.json 的 pixiv_cookie，只存本机）。"""
    cookie = str(cookie or "").strip()
    if cookie and "=" not in cookie:
        cookie = "PHPSESSID=" + cookie
    try:
        path = _keys_path()
        cfg = {}
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    cfg = json.load(fh)
            except Exception:
                cfg = {}
        cfg["pixiv_cookie"] = cookie
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, ensure_ascii=False, indent=2)
        return {"ok": True, "has_cookie": bool(cookie)}
    except Exception as exc:
        return {"ok": False, "error": f"写入 api_keys.json 失败: {exc}"}


def status() -> dict:
    proxy = {}
    try:
        import image_scraper as s
        proxy = s.get_proxy_config() or {}
    except Exception:
        pass
    with _login_lock:
        login = dict(_LOGIN_STATE)
    return {"cookie": bool(get_cookie()), "proxy": bool(proxy),
            "proxy_value": proxy.get("https") or proxy.get("http") or "",
            "login": login}


def login_async() -> dict:
    """后台启动「登录自动获取 Cookie」：打开浏览器让用户登录 Pixiv，脚本自动提取 PHPSESSID。"""
    try:
        import browser_env
        browser = browser_env.require_browser("Pixiv 登录")
        bname = browser.get("name") or "浏览器"
    except Exception as e:
        return {"ok": False, "reason": str(e)[:300]}
    with _login_lock:
        if _LOGIN_STATE.get("status") == "running":
            return {"ok": False, "reason": "Pixiv 登录正在进行中，请在弹出的浏览器窗口里完成登录"}
        _LOGIN_STATE.update({"status": "running",
                             "detail": f"正在打开 {bname}，请在窗口中登录 Pixiv…"})

    def _worker():
        try:
            import login_pixiv as lp
            rc = lp.main([])
            err = getattr(lp, "LAST_ERROR", "")
            if rc == 2:
                st = {"status": "cancelled", "detail": err or "登录窗口已关闭，本次登录已取消"}
            elif rc == 3:
                st = {"status": "timeout", "detail": err or "等待超时，未检测到登录"}
            elif rc == 0:
                st = {"status": "done", "detail": "登录成功，Cookie 已保存"}
            else:
                st = {"status": "error", "detail": err or "登录失败（详情见日志）"}
        except Exception as e:
            st = {"status": "error", "detail": f"{type(e).__name__}: {str(e)[:200]}"}
        with _login_lock:
            _LOGIN_STATE.update(st)

    threading.Thread(target=_worker, daemon=True).start()
    return {"ok": True, "msg": f"已启动 Pixiv 登录，请在 {bname} 窗口中登录"}


def extract_pids(text: str) -> list:
    """从输入里提取 Pixiv 作品 PID（纯数字 / artworks/xxx / /i/xxx / illust_id=xxx 均可）。"""
    out, seen = [], set()
    s = str(text or "")
    for m in re.finditer(r"(?:artworks/|/i/|illust_id=|/illust/)(\d{5,12})", s):
        pid = m.group(1)
        if pid not in seen:
            seen.add(pid)
            out.append(pid)
    for m in re.finditer(r"(?<![\d])(\d{5,12})(?![\d])", s):
        pid = m.group(1)
        if pid not in seen:
            seen.add(pid)
            out.append(pid)
    return out


def _session() -> requests.Session:
    s = requests.Session()
    s.trust_env = False  # 不跟随系统代理，统一用项目 proxy.json / IMG_PROXY
    try:
        import image_scraper as sc
        px = sc.get_proxy_config() or {}
    except Exception:
        px = {}
    if px:
        s.proxies.update(px)
    return s


def _headers(accept_json: bool = True, referer: str = None) -> dict:
    h = {"User-Agent": UA, "Referer": referer or (BASE + "/"),
         "Accept-Language": "zh-CN,zh;q=0.9,ja;q=0.8"}
    if accept_json:
        h["Accept"] = "application/json, text/plain, */*"
    ck = get_cookie()
    if ck:
        h["Cookie"] = ck
    return h


def _friendly_net_error(exc) -> PixivError:
    low = f"{type(exc).__name__} {exc}".lower()
    if any(k in low for k in ("proxy", "timeout", "connection", "ssl", "max retries", "refused")):
        return PixivError("连接 Pixiv 失败：请确认代理已开启并在 proxy.json / IMG_PROXY 中配置"
                          "（Pixiv 在海外，国内需走代理，例如 http://127.0.0.1:7890）")
    return PixivError(f"连接 Pixiv 失败：{type(exc).__name__}: {str(exc)[:120]}")


def _get_json(path_or_url: str):
    url = path_or_url if path_or_url.startswith("http") else BASE + path_or_url
    sep = "&" if "?" in url else "?"
    url = f"{url}{sep}lang=zh&time={int(time.time() * 1000)}"
    try:
        r = _session().get(url, headers=_headers(True), timeout=(10, 25))
    except Exception as exc:
        raise _friendly_net_error(exc)
    if r.status_code == 403:
        raise PixivError("Pixiv 返回 403：该作品可能是 R-18 / 仅登录可见，请在「Pixiv Cookie」填入 PHPSESSID；也可能是风控限流，稍后再试")
    if r.status_code == 404:
        raise PixivError("Pixiv 返回 404：作品不存在或已被删除")
    if r.status_code != 200:
        raise PixivError(f"Pixiv 返回 HTTP {r.status_code}")
    try:
        data = r.json()
    except Exception:
        raise PixivError("Pixiv 返回了非 JSON（可能被风控或代理返回错误页）")
    if isinstance(data, dict) and data.get("error"):
        raise PixivError(f"Pixiv 错误：{data.get('message') or '未知错误'}")
    return data


def _cache_get(pid: str):
    with _lock:
        v = _API_CACHE.get(pid)
        if v and time.time() - v[0] < _CACHE_TTL:
            return v[1]
    return None


def _cache_put(pid: str, info: dict):
    with _lock:
        _API_CACHE[pid] = (time.time(), info)


def illust_info(pid: str, force: bool = False) -> dict:
    """查询作品信息与每页图片地址（PID 必须为数字）。"""
    pid = str(pid or "").strip()
    if not pid.isdigit():
        raise PixivError("PID 必须是数字")
    if not force:
        cached = _cache_get(pid)
        if cached:
            return cached

    data = _get_json(f"/ajax/illust/{pid}")
    b = data.get("body") or {}
    if not b:
        raise PixivError("作品信息为空（可能已删除）")

    urls = b.get("urls") or {}
    raw_tags = ((b.get("tags") or {}).get("tags") or [])
    tags = [str(t.get("tag")) for t in raw_tags if isinstance(t, dict) and t.get("tag")]
    try:
        illust_type = int(b.get("illustType") or 0)
    except (TypeError, ValueError):
        illust_type = 0
    try:
        page_count = int(b.get("pageCount") or 1)
    except (TypeError, ValueError):
        page_count = 1

    pages = []
    if illust_type == 2:
        # 动图（ugoira）：/pages 给不出常规分页，按 PID 保存时只保存封面帧
        cover = urls.get("original") or urls.get("regular") or urls.get("small") or ""
        if cover:
            pages.append({"index": 0, "original": urls.get("original") or cover,
                          "regular": urls.get("regular") or cover,
                          "small": urls.get("small") or cover,
                          "width": b.get("width") or 0, "height": b.get("height") or 0})
    else:
        try:
            pdata = _get_json(f"/ajax/illust/{pid}/pages")
            body = pdata.get("body")
            for i, p in enumerate(body if isinstance(body, list) else []):
                if not isinstance(p, dict):
                    continue
                pu = p.get("urls") or {}
                if not (pu.get("original") or pu.get("regular")):
                    continue
                pages.append({"index": i,
                              "original": pu.get("original") or "",
                              "regular": pu.get("regular") or "",
                              "small": pu.get("small") or "",
                              "width": p.get("width") or 0,
                              "height": p.get("height") or 0})
        except PixivError:
            pages = []
        if not pages:
            cover = urls.get("original") or urls.get("regular") or ""
            if cover:
                pages.append({"index": 0, "original": urls.get("original") or cover,
                              "regular": urls.get("regular") or cover,
                              "small": urls.get("small") or cover,
                              "width": b.get("width") or 0,
                              "height": b.get("height") or 0})

    info = {
        "pid": pid,
        "title": str(b.get("illustTitle") or b.get("title") or ""),
        "author": str(b.get("userName") or ""),
        "author_id": str(b.get("userId") or ""),
        "illust_type": illust_type,
        "type_name": {0: "插画", 1: "漫画", 2: "动图"}.get(illust_type, "插画"),
        "page_count": page_count,
        "x_restrict": int(b.get("xRestrict") or 0),
        "tags": tags[:20],
        "width": b.get("width") or 0,
        "height": b.get("height") or 0,
        "create_date": b.get("createDate") or "",
        "description": str(b.get("description") or "")[:200],
        "cover": urls.get("small") or urls.get("regular") or "",
        "page_url": f"{BASE}/artworks/{pid}",
        "pages": pages,
        "ugoira": illust_type == 2,
        "ugoira_note": "动图（ugoira）按 PID 保存时仅保存封面帧" if illust_type == 2 else "",
    }
    _cache_put(pid, info)
    return info


def fetch_bytes(url: str, referer: str = None) -> bytes:
    """下载 Pixiv 图片字节（只允许 Pixiv 相关域名，避免成为通用代理）。"""
    if not url:
        raise PixivError("图片地址为空")
    host = (urlparse(url).hostname or "").lower()
    if not any(host == d or host.endswith("." + d) for d in _ALLOWED_HOSTS):
        raise PixivError(f"不支持的图片域名: {host or '未知'}")
    headers = _headers(False, referer or (BASE + "/"))
    try:
        r = _session().get(url, headers=headers, timeout=(10, 60), stream=True)
    except Exception as exc:
        raise _friendly_net_error(exc)
    if r.status_code == 403:
        raise PixivError("图片下载 403：缺少登录态或 Referer 被拒（R-18 作品请填 Pixiv Cookie）")
    if r.status_code == 404:
        raise PixivError("图片下载 404：原图不存在")
    if r.status_code != 200:
        raise PixivError(f"图片下载失败 HTTP {r.status_code}")
    data = r.content
    if not data:
        raise PixivError("图片内容为空")
    return data


def preview_bytes(pid: str, page: int = 0):
    """取某页预览图（regular/small），返回 (bytes, content_type)。"""
    info = illust_info(pid)
    pages = info.get("pages") or []
    if page < 0 or page >= len(pages):
        raise PixivError("页码超出范围")
    p = pages[page]
    url = p.get("regular") or p.get("small") or p.get("original")
    raw = fetch_bytes(url)
    ctype = "image/jpeg"
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        ctype = "image/png"
    elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        ctype = "image/webp"
    return raw, ctype


def page_image_url(pid: str, page: int, quality: str = "original") -> str:
    """返回某页要保存的图片 URL。"""
    info = illust_info(pid)
    pages = info.get("pages") or []
    if page < 0 or page >= len(pages):
        raise PixivError("页码超出范围")
    p = pages[page]
    if quality == "regular":
        return p.get("regular") or p.get("original") or ""
    return p.get("original") or p.get("regular") or ""
