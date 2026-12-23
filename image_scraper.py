#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批量图片抓取工具 (image_scraper.py)
=====================================================================
根据关键词批量抓取网络高清图片，支持分辨率筛选、去重、限速、并发下载。

【合规使用声明 — 使用前请务必阅读】
  1. 本工具仅为个人学习、研究、素材整理提供技术能力，禁止用于任何商业用途。
  2. 网络图片版权归原作者所有。抓取前请确认你有权使用这些内容；未经授权
     不得复制、传播、再发布或用于训练/商用。
  3. 请遵守目标网站的 robots.txt 与服务条款，控制抓取频率，避免对服务器
     造成压力。本脚本已内置随机延迟与并发上限，请勿调高到激进数值。
  4. 严禁抓取涉及隐私、未成年人、色情低俗或其他违法违规的内容。
  5. "指定作者"功能仅用于采集创作者公开发布的作品。请勿用于对特定个人的
     跟踪、骚扰、人肉搜索，勿抓取私密或非公开内容，勿冒充或骚扰创作者。
  6. 使用本工具产生的一切法律后果由使用者自行承担。

依赖安装:
    pip install requests beautifulsoup4 Pillow

用法示例:
    # 单关键词，抓取 3 页，只保留 1280x720 以上图片
    python image_scraper.py -k "cosplay 角色扮演" -p 3 --min-width 1280 --min-height 720 -o ./pics

    # 多关键词批量
    python image_scraper.py -k "cosplay 动漫" "古风 cos" -p 2 -o ./pics

    # 按作者抓取（作者名作为搜索词的一部分，结果标注作者并分目录保存）
    python image_scraper.py -a "某画师" "某摄影师" -p 3 --author-dir -o ./pics

    # 按作者 + 限定来源站点（如 pixiv / artstation / 微博）
    python image_scraper.py -a "作者名" --site "pixiv.net" -p 2 --author-dir -o ./pics

    # 从 URL 列表文件抓取（每行一个直链）
    python image_scraper.py -f urls.txt -o ./pics --workers 4
=====================================================================
"""

import argparse
import hashlib
import json
import os
import random
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from io import BytesIO
from urllib.parse import quote, urlparse

try:
    import requests
    from bs4 import BeautifulSoup
    from PIL import Image
except ImportError as exc:
    sys.exit(
        f"缺少依赖: {exc}\n请先运行: pip install requests beautifulsoup4 Pillow"
    )


USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
]

IMAGE_EXT_BY_FORMAT = {
    "JPEG": ".jpg",
    "PNG": ".png",
    "WEBP": ".webp",
    "GIF": ".gif",
    "BMP": ".bmp",
}


def _config_path(fname: str) -> str:
    """配置文件路径：优先 exe 同级数据目录（可写），回退资源目录（随包模板）。"""
    try:
        import runtime_paths as _rp
        data = _rp.data_path(fname)
        if os.path.exists(data):
            return data
        res = _rp.res_path(fname)
        if os.path.exists(res):
            return res
        return data
    except Exception:
        return os.path.join(os.path.dirname(os.path.abspath(__file__)), fname)


def get_proxy_config() -> dict:
    """读取用户自定义代理（梯子）配置，用于解锁海外图源。

    优先级：环境变量 IMG_PROXY > 工作目录 proxy.json。
    返回 {"http": "...", "https": "..."} 或空字典（未配置）。

    - 环境变量 IMG_PROXY：单个 URL，如 http://127.0.0.1:7890 或 socks5://127.0.0.1:1080
    - proxy.json：{"proxy": "socks5://127.0.0.1:1080"} 或
                  {"http": "...", "https": "..."} 分别指定
    SOCKS5 需要 pip install requests[socks]（PySocks）。
    """
    env_proxy = os.environ.get("IMG_PROXY", "").strip()
    if env_proxy:
        return {"http": env_proxy, "https": env_proxy}
    try:
        config_path = _config_path("proxy.json")
        if os.path.exists(config_path):
            with open(config_path, "r", encoding="utf-8") as fh:
                cfg = json.load(fh)
            single = str(cfg.get("proxy", "") or "").strip()
            if single:
                return {"http": single, "https": single}
            http = str(cfg.get("http", "") or "").strip()
            https = str(cfg.get("https", "") or "").strip()
            result = {}
            if http:
                result["http"] = http
            if https:
                result["https"] = https
            return result
    except (OSError, ValueError):
        pass
    return {}


def has_proxy() -> bool:
    """是否已配置用户代理（梯子）。海外图源以此判断是否启用。"""
    return bool(get_proxy_config())


def make_session(use_proxy: bool = True) -> requests.Session:
    """创建带通用请求头的会话；配置代理时自动挂载梯子。

    use_proxy=False 可强制直连（用于国内源，避免代理绕路）。
    """
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": random.choice(USER_AGENTS),
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/*,*/*;q=0.8",
        }
    )
    if use_proxy:
        proxies = get_proxy_config()
        if proxies:
            session.proxies.update(proxies)
            # 关闭 trust_env：避免系统环境变量里的代理覆盖我们配置的代理，
            # 导致 proxy.json 的梯子配置不生效。
            session.trust_env = False
    return session


def check_proxy(target: str = "https://www.google.com", timeout: float = 12) -> dict:
    """自检代理连通性：返回 {ok, proxy, status, error}。供 CLI 与前端调用。"""
    proxies = get_proxy_config()
    result = {"ok": False, "proxy": proxies.get("https") or proxies.get("http", ""), "status": 0, "error": ""}
    if not proxies:
        result["error"] = "未配置代理，请设置 IMG_PROXY 或 proxy.json"
        return result
    try:
        resp = requests.get(target, proxies=proxies, timeout=timeout,
                            headers={"User-Agent": USER_AGENTS[0]})
        result["status"] = resp.status_code
        result["ok"] = resp.status_code < 500
    except Exception as exc:  # noqa: BLE001
        result["error"] = f"{type(exc).__name__}: {str(exc)[:120]}"
    return result


def polite_sleep(min_sec: float, max_sec: float) -> None:
    """礼貌性随机延迟，避免高频请求。"""
    time.sleep(random.uniform(min_sec, max_sec))


def safe_filename(name: str, max_len: int = 80) -> str:
    """把任意字符串清洗成安全的文件名片段。"""
    name = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", name).strip("_")
    return (name[:max_len] or "image")


def fetch_bing_page(
    session: requests.Session,
    keyword: str,
    first: int,
    count: int,
    size_filter: str,
) -> list:
    """抓取 Bing 图片搜索的一页结果，返回图片信息列表。

    Bing 图片结果里每张图对应 <a class="iusc" m='{json}'>，其中 m 属性
    含 murl(原图)、turl(缩略图)、purl(来源页) 等字段。注意新版 Bing 不再
    返回 mw/mh 尺寸字段，因此"高清"筛选以下载后用 Pillow 校验真实分辨率为硬保障；
    元数据尺寸仅作为可选预筛（有值时生效，无值则跳过预筛直接下载校验）。
    """
    url = "https://www.bing.com/images/search"
    qft = f"+filterui:imagesize-{size_filter}" if size_filter else ""
    params = {
        "q": keyword,
        "first": first,
        "count": count,
        "form": "HDRSC2",
        "qft": qft,
    }
    resp = session.get(url, params=params, timeout=20)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    results = []
    for a in soup.select("a.iusc"):
        raw = a.get("m", "")
        if not raw:
            continue
        try:
            meta = json.loads(raw)
        except json.JSONDecodeError:
            continue
        murl = meta.get("murl")
        if not murl or not murl.startswith(("http://", "https://")):
            continue
        results.append(
            {
                "url": murl,
                "thumb": meta.get("turl", ""),
                "width": int(meta.get("mw") or 0),
                "height": int(meta.get("mh") or 0),
                "title": meta.get("t", ""),
                "source": meta.get("purl", ""),
            }
        )
    return results


def fetch_360_page(
    session: requests.Session,
    keyword: str,
    first: int,
    count: int,
    size_filter: str,
) -> list:
    """360 图片搜索：image.so.com/j 返回 JSON，list[] 直接含原图 img 与宽高。"""
    params = {"q": keyword, "sn": first - 1, "pn": count}
    resp = session.get(
        "https://image.so.com/j",
        params=params,
        headers={"X-Requested-With": "XMLHttpRequest", "Referer": "https://image.so.com/"},
        timeout=20,
    )
    resp.raise_for_status()
    data = resp.json()
    results = []
    for row in data.get("list", []):
        url = row.get("img") or ""
        if not url.startswith(("http://", "https://")):
            url = row.get("thumb") or ""
        if not url.startswith(("http://", "https://")):
            continue
        results.append(
            {
                "url": url,
                "thumb": row.get("thumb") or "",
                "width": int(row.get("width") or 0),
                "height": int(row.get("height") or 0),
                "title": row.get("title", ""),
                "source": row.get("link", ""),
                "engine": "360",
            }
        )
    return results


def fetch_duitang_page(
    session: requests.Session,
    keyword: str,
    first: int,
    count: int,
    size_filter: str,
) -> list:
    """堆糖图片搜索：napi/blog/list/by_search 返回 JSON，photo.path 为直链。

    堆糖以 UGC 真人图为主，返回条数通常少于 count，用 next_start 翻页。
    """
    params = {"kw": keyword, "start": first - 1, "limit": count}
    resp = session.get(
        "https://www.duitang.com/napi/blog/list/by_search/",
        params=params,
        headers={"Referer": "https://www.duitang.com/"},
        timeout=20,
    )
    resp.raise_for_status()
    data = resp.json().get("data", {})
    results = []
    for row in data.get("object_list", []):
        photo = row.get("photo") or {}
        url = photo.get("path") or ""
        if not url.startswith(("http://", "https://")):
            continue
        results.append(
            {
                "url": url,
                "thumb": "",
                "width": int(photo.get("width") or 0),
                "height": int(photo.get("height") or 0),
                "title": row.get("msg", "") or keyword,
                "source": "https://www.duitang.com/",
                "engine": "duitang",
            }
        )
    return results


def _extract_initial_state(html: str) -> dict | None:
    """从搜狗网页 HTML 中截取 window.__INITIAL_STATE__ 的 JSON 对象。"""
    idx = html.find("__INITIAL_STATE__=")
    if idx < 0:
        return None
    brace = html.find("{", idx)
    if brace < 0:
        return None
    depth = 0
    in_str = False
    escaped = False
    for k in range(brace, len(html)):
        ch = html[k]
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if in_str:
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(html[brace : k + 1])
                except json.JSONDecodeError:
                    return None
    return None


def fetch_sogou_page(
    session: requests.Session,
    keyword: str,
    first: int,
    count: int,
    size_filter: str,
) -> list:
    """搜狗图片搜索：napi 接口已封，改为网页版解析内嵌 __INITIAL_STATE__。

    每页固定 48 条，first 按 1/49/97 递增；字段 oriPicUrl 为原图直链。
    """
    params = {"query": keyword, "start": first - 1}
    resp = session.get(
        "https://pic.sogou.com/pics",
        params=params,
        timeout=20,
    )
    resp.raise_for_status()
    state = _extract_initial_state(resp.text) or {}
    search = state.get("searchList") or {}
    items = search.get("searchList") or []
    results = []
    for row in items:
        url = row.get("oriPicUrl") or ""
        if not url.startswith(("http://", "https://")):
            url = row.get("thumbUrl") or ""
        if not url.startswith(("http://", "https://")):
            continue
        results.append(
            {
                "url": url,
                "thumb": row.get("thumbUrl", ""),
                "width": int(row.get("width") or 0),
                "height": int(row.get("height") or 0),
                "title": row.get("title", ""),
                "source": row.get("url", "") or "https://pic.sogou.com/",
                "engine": "sogou",
            }
        )
    return results


def fetch_baidu_page(
    session: requests.Session,
    keyword: str,
    first: int,
    count: int,
    size_filter: str,
) -> list:
    """百度图片搜索：acjson 接口，data[].replaceUrl[].ObjURL 为原图直链。

    百度把原图地址加密放在 objURL 里，但 replaceUrl[].ObjURL 通常是可直链的
    原图（实测多为 1600px 以上）；middleURL/thumbURL 是 800px 缩略图，作为
    fallback_url 在主链接下载失败时由 download_one 自动降级使用。
    """
    params = {
        "tn": "resultjson_com",
        "word": keyword,
        "pn": first - 1,
        "rn": count,
    }
    # 百度偶发返回空 data（限流波动），最多重试 3 次
    rows = []
    for attempt in range(3):
        resp = session.get(
            "https://image.baidu.com/search/acjson",
            params=params,
            headers={"Referer": "https://image.baidu.com/"},
            timeout=20,
        )
        resp.raise_for_status()
        rows = resp.json().get("data", [])
        if rows:
            break
        polite_sleep(0.6, 1.2)
    results = []
    for row in rows:
        thumb = row.get("thumbURL") or row.get("middleURL") or ""
        url = ""
        replace = row.get("replaceUrl") or []
        if replace and isinstance(replace[0], dict):
            url = replace[0].get("ObjURL") or replace[0].get("ObjUrl") or ""
        if not url.startswith(("http://", "https://")):
            url = row.get("middleURL") or thumb
        if not url.startswith(("http://", "https://")):
            continue
        source_page = ""
        if replace and isinstance(replace[0], dict):
            source_page = replace[0].get("FromURL") or replace[0].get("FromUrl") or ""
        results.append(
            {
                "url": url,
                "fallback_url": thumb if thumb.startswith(("http://", "https://")) else "",
                "thumb": thumb,
                "width": int(row.get("width") or 0),
                "height": int(row.get("height") or 0),
                "title": row.get("fromPageTitleEnc") or row.get("fromPageTitle") or keyword,
                "source": source_page or "https://image.baidu.com/",
                "engine": "baidu",
            }
        )
    return results


def fetch_toutiao_page(
    session: requests.Session,
    keyword: str,
    first: int,
    count: int,
    size_filter: str,
) -> list:
    """头条图片搜索：pd=image 页面内嵌 JSON 含 large_image_url 高清直链。

    头条没有公开 JSON API，改为从搜索页 HTML 正则提取 large_image_url
    （实测 3840x2160 / 1916x1078 等高清链接），标题取附近 JSON 块的 title。
    """
    resp = session.get(
        "https://so.toutiao.com/search",
        params={"keyword": keyword, "pd": "image"},
        timeout=20,
    )
    resp.raise_for_status()
    html = resp.text
    url_pat = re.compile(r'"large_image_url"\s*:\s*"(https?://[^"]+)"')
    title_pat = re.compile(r'"title"\s*:\s*"((?:[^"\\]|\\.)*)"')
    results = []
    # 头条 pd=image 每页约 9 条高清图，忽略 first/count 参数（站点不支持翻页参数）
    for match in url_pat.finditer(html):
        url = match.group(1).replace("\\u002F", "/").replace("&amp;", "&")
        if not url.startswith(("http://", "https://")):
            continue
        window = html[max(0, match.start() - 2500) : match.end() + 2500]
        tm = title_pat.search(window)
        title = keyword
        if tm:
            try:
                title = json.loads(f'"{tm.group(1)}"')
            except json.JSONDecodeError:
                title = tm.group(1)
        title = re.sub(r"</?em>", "", title).strip()
        results.append(
            {
                "url": url,
                "thumb": "",
                "width": 0,
                "height": 0,
                "title": title[:120],
                "source": "https://so.toutiao.com/",
                "engine": "toutiao",
            }
        )
        if len(results) >= count:
            break
    return results


def fetch_safebooru_page(
    session: requests.Session,
    keyword: str,
    first: int,
    count: int,
    size_filter: str,
) -> list:
    """Safebooru（Gelbooru DAPI 0.1）：免 key JSON 接口，file_url 为原图直链。

    Safebooru 以 SFW 标签图为主，真人 cos 内容较少；适合作为补充池，
    配合人像过滤使用。pid 按每页 100 条换算。
    """
    limit = min(count, 100)
    resp = session.get(
        "https://safebooru.org/index.php",
        params={
            "page": "dapi",
            "s": "post",
            "q": "index",
            "json": 1,
            "tags": keyword,
            "limit": limit,
            "pid": (first - 1) // limit,
        },
        timeout=20,
    )
    resp.raise_for_status()
    # Safebooru 对不支持的标签/异常请求会返回 HTML 错误页，需容错
    try:
        data = resp.json()
    except ValueError:
        return []
    if isinstance(data, dict):
        data = data.get("posts") or []
    results = []
    for row in data:
        url = row.get("file_url") or ""
        if url.startswith("//"):
            url = "https:" + url
        if not url.startswith(("http://", "https://")):
            continue
        results.append(
            {
                "url": url,
                "thumb": row.get("preview_url") or "",
                "width": int(row.get("width") or 0),
                "height": int(row.get("height") or 0),
                "title": row.get("tags") or keyword,
                "source": "https://safebooru.org/",
                "engine": "safebooru",
            }
        )
    return results


def get_api_key(name: str) -> str:
    """读取可选图源的 API key。

    优先级：环境变量 > 工作目录 api_keys.json。
    api_keys.json 格式：{"pixabay": "你的key", "unsplash": "你的key"}
    未配置返回空字符串，对应 fetch 函数会安静返回空列表，不影响其他图源。
    """
    # 同时支持 IMG_<NAME>_KEY 与 IMG_<NAME>（cookie 等非 key 凭证用后者更直观）
    for env_name in (f"IMG_{name.upper()}_KEY", f"IMG_{name.upper()}"):
        key = os.environ.get(env_name, "").strip()
        if key:
            return key
    try:
        config_path = _config_path("api_keys.json")
        if os.path.exists(config_path):
            with open(config_path, "r", encoding="utf-8") as fh:
                return str(json.load(fh).get(name, "") or "").strip()
    except (OSError, ValueError):
        pass
    return ""


def fetch_pixabay_page(
    session: requests.Session,
    keyword: str,
    first: int,
    count: int,
    size_filter: str,
) -> list:
    """Pixabay 图片搜索（需免费 API key）：API 与 CDN 在国内网络可达。

    key 获取：https://pixabay.com/api/docs/ 注册后即可免费获取，
    配置到环境变量 IMG_PIXABAY_KEY 或 api_keys.json 的 pixabay 字段。
    未配置 key 时安静返回空列表。返回 largeImageURL 为原图直链。
    """
    key = get_api_key("pixabay")
    if not key:
        return []
    page = (first - 1) // max(count, 1) + 1
    try:
        resp = session.get(
            "https://pixabay.com/api/",
            params={
                "key": key,
                "q": keyword,
                "image_type": "photo",  # 只要照片，排除插画/矢量图
                "per_page": min(count, 200),
                "page": page,
            },
            timeout=20,
        )
        resp.raise_for_status()
        data = resp.json()
    except (requests.RequestException, ValueError):
        return []
    results = []
    for row in data.get("hits", []):
        url = row.get("largeImageURL") or row.get("webformatURL") or ""
        if not url.startswith(("http://", "https://")):
            continue
        results.append(
            {
                "url": url,
                "thumb": row.get("previewURL", ""),
                "width": int(row.get("imageWidth") or 0),
                "height": int(row.get("imageHeight") or 0),
                "title": row.get("tags") or keyword,
                "source": row.get("pageURL", "https://pixabay.com/"),
                "engine": "pixabay",
            }
        )
    return results


def fetch_unsplash_page(
    session: requests.Session,
    keyword: str,
    first: int,
    count: int,
    size_filter: str,
) -> list:
    """Unsplash 官方 API（需免费 Access Key）：端点可达，CDN 时通时不通。

    key 获取：https://unsplash.com/developers 注册应用获取 Access Key，
    配置到环境变量 IMG_UNSPLASH_KEY 或 api_keys.json 的 unsplash 字段。
    gallery-dl 走的是网页 napi（被 Anubis PoW 挑战拦截），本函数改用官方 API。
    """
    key = get_api_key("unsplash")
    if not key:
        return []
    page = (first - 1) // max(count, 1) + 1
    try:
        resp = session.get(
            "https://api.unsplash.com/search/photos",
            params={"query": keyword, "per_page": min(count, 30), "page": page},
            headers={"Authorization": f"Client-ID {key}", "Accept-Version": "v1"},
            timeout=20,
        )
        resp.raise_for_status()
        data = resp.json()
    except (requests.RequestException, ValueError):
        return []
    results = []
    for row in data.get("results", []):
        urls = row.get("urls") or {}
        url = urls.get("raw") or urls.get("full") or urls.get("regular") or ""
        if not url.startswith(("http://", "https://")):
            continue
        results.append(
            {
                "url": url,
                "thumb": urls.get("small", ""),
                "width": int(row.get("width") or 0),
                "height": int(row.get("height") or 0),
                "title": row.get("description") or row.get("alt_description") or keyword,
                "source": row.get("links", {}).get("html", "https://unsplash.com/"),
                "engine": "unsplash",
            }
        )
    return results


def _overseas_ready() -> bool:
    """海外图源统一开关：必须配置了用户代理才启用。

    未配置代理时海外站通常无法访问且会拖慢抓取，因此这些源在
    has_proxy()=False 时直接跳过。
    """
    return has_proxy()


def fetch_danbooru_page(
    session: requests.Session,
    keyword: str,
    first: int,
    count: int,
    size_filter: str,
) -> list:
    """Danbooru（代理解锁）：Danbooru 系 JSON API，标签体系最规范。

    强制加 rating:safe 只取安全内容；cos 真人可用 cosplay_photo 标签。
    端点与字段参考 _refs/grabber/src/sites/Danbooru/model.ts。
    未配置代理时跳过。
    """
    if not _overseas_ready():
        return []
    page = (first - 1) // max(count, 1) + 1
    tags = f"{keyword} rating:safe"
    try:
        resp = session.get(
            "https://danbooru.donmai.us/posts.json",
            params={"tags": tags, "limit": min(count, 200), "page": page},
            # Danbooru 要求真实项目 UA，浏览器 UA 会被 403（官方文档明确）
            headers={"User-Agent": "WorkBuddyImageScraper/1.0 (personal use)"},
            timeout=25,
        )
        resp.raise_for_status()
        data = resp.json()
    except (requests.RequestException, ValueError):
        return []
    results = []
    for row in data:
        url = row.get("file_url") or ""
        if url.startswith("//"):
            url = "https:" + url
        if not url.startswith(("http://", "https://")):
            continue
        results.append(
            {
                "url": url,
                "thumb": row.get("preview_file_url", ""),
                "width": int(row.get("image_width") or 0),
                "height": int(row.get("image_height") or 0),
                "title": row.get("tag_string") or keyword,
                "source": "https://danbooru.donmai.us/",
                "engine": "danbooru",
                # cdn.donmai.us 用浏览器 UA 会 403，必须用项目标识 UA
                "headers": {"User-Agent": "WorkBuddyImageScraper/1.0 (personal; contact: local)"},
            }
        )
    return results


def fetch_gelbooru_page(
    session: requests.Session,
    keyword: str,
    first: int,
    count: int,
    size_filter: str,
) -> list:
    """Gelbooru 0.2 DAPI（代理解锁）：cosplay 标签量大，真人 cos 丰富。

    强制 rating:safe；Gelbooru 偶尔要求 api_key，未配置时也能匿名取安全内容。
    端点参考 _refs/grabber/src/sites/Gelbooru (0.2)/model.ts。
    """
    if not _overseas_ready():
        return []
    pid = (first - 1) // max(count, 1)
    limit = min(count, 100)
    params = {
        "page": "dapi", "s": "post", "q": "index", "json": 1,
        "tags": f"{keyword} rating:safe", "limit": limit, "pid": pid,
    }
    key = get_api_key("gelbooru")
    if key:
        params["api_key"] = key
    try:
        resp = session.get("https://gelbooru.com/index.php", params=params, timeout=25)
        resp.raise_for_status()
        data = resp.json()
    except (requests.RequestException, ValueError):
        return []
    if isinstance(data, dict):
        data = data.get("post") or data.get("posts") or []
    results = []
    for row in data:
        url = row.get("file_url") or ""
        if url.startswith("//"):
            url = "https:" + url
        if not url.startswith(("http://", "https://")):
            continue
        results.append(
            {
                "url": url,
                "thumb": row.get("preview_url", ""),
                "width": int(row.get("width") or 0),
                "height": int(row.get("height") or 0),
                "title": row.get("tags") or keyword,
                "source": "https://gelbooru.com/",
                "engine": "gelbooru",
            }
        )
    return results


def fetch_wallhaven_page(
    session: requests.Session,
    keyword: str,
    first: int,
    count: int,
    size_filter: str,
) -> list:
    """Wallhaven（代理解锁）：高质量壁纸站，category=people 可出人像。

    purity=100 只取 SFW；无 key 时每 30 次请求限一次，够个人使用。
    端点参考 _refs/grabber/src/sites/WallHaven/model.ts。
    """
    if not _overseas_ready():
        return []
    params = {
        "q": keyword, "purity": "100", "categories": "100",
        "page": (first - 1) // max(count, 1) + 1,
        "sorting": "relevance", "order": "desc",
    }
    key = get_api_key("wallhaven")
    if key:
        params["apikey"] = key
    try:
        resp = session.get("https://wallhaven.cc/api/v1/search", params=params, timeout=25)
        resp.raise_for_status()
        data = resp.json()
    except (requests.RequestException, ValueError):
        return []
    results = []
    for row in data.get("data", []):
        url = row.get("path") or ""
        if not url.startswith(("http://", "https://")):
            continue
        thumbs = row.get("thumbs") or {}
        results.append(
            {
                "url": url,
                "thumb": thumbs.get("large") or thumbs.get("medium") or "",
                "width": int(row.get("dimension_x") or 0),
                "height": int(row.get("dimension_y") or 0),
                "title": f"wallhaven {row.get('id', '')}",
                "source": row.get("url", "https://wallhaven.cc/"),
                "engine": "wallhaven",
            }
        )
    return results


def fetch_artstation_page(
    session: requests.Session,
    keyword: str,
    first: int,
    count: int,
    size_filter: str,
) -> list:
    """ArtStation（代理解锁）：画师/摄影师作品站，真人 cos 写真质量高。

    限制说明：
    - 搜索 API 需 CSRF token（首页被 Cloudflare 挡，拿不到），改用 explore/latest
      端点（可匿名访问）+ 本地关键词过滤标题/作者，非服务端精确搜索。
    - explore 端点有速率限制，偶发返回 {"message","code"}，已内置重试。
    - 封面字段是 smaller_square_cover_url，通过路径变换 /small_square/ → /large/
      拿大图（参考 _refs/grabber 的 cover 处理）。
    过滤 hide_as_adult 内容，只保留公开安全作品。
    """
    if not _overseas_ready():
        return []
    page = (first - 1) // max(count, 1) + 1
    data = None
    # explore 端点限流时返回 message/code，重试最多 3 次
    for attempt in range(3):
        try:
            resp = session.get(
                "https://www.artstation.com/api/v2/community/explore/projects/latest.json",
                params={"page": page, "per_page": max(count, 24)},
                timeout=25,
            )
            resp.raise_for_status()
            parsed = resp.json()
            if isinstance(parsed, dict) and parsed.get("data"):
                data = parsed
                break
        except (requests.RequestException, ValueError):
            pass
        if attempt < 2:
            polite_sleep(1.0, 2.0)
    if not data:
        return []
    results = []
    kw = keyword.lower().strip('"')
    kw_tokens = [t for t in kw.split() if len(t) >= 2]
    for raw in data.get("data", []):
        if raw.get("hide_as_adult"):
            continue
        title = raw.get("title") or ""
        user = raw.get("user") or {}
        # explore 数据无 tags 字段，按标题/作者做宽松匹配（任一关键词命中即可）
        haystack = f"{title} {user.get('username', '')}".lower()
        if kw_tokens and not any(tok in haystack for tok in kw_tokens):
            continue
        cover = (
            raw.get("smaller_square_cover_url") or raw.get("small_square_cover_url") or ""
        )
        if not cover.startswith(("http://", "https://")):
            continue
        # 路径变换拿大图：/small_square/ 或 /smaller_square/ -> /large/
        large_url = re.sub(r"/(?:smaller_square|small_square)/", "/large/", cover)
        url = large_url or cover
        results.append(
            {
                "url": url,
                "thumb": cover,
                "width": 0,
                "height": 0,
                "title": title or keyword,
                "source": raw.get("url") or f"https://www.artstation.com/artwork/{raw.get('hash_id', '')}",
                "engine": "artstation",
            }
        )
    return results


def _bili_init_cookies(session: requests.Session) -> None:
    """为 B站 API 初始化 cookies，避免 412/-352 风控。

    优先用登录 cookie（配置 IMG_BILIBILI_COOKIE 或 api_keys.json 的 bilibili_cookie，
    形如 "SESSDATA=xxx; bili_jct=xxx; buvid3=xxx"），可显著提升动态/搜索成功率
    （实测匿名仅 2/5，登录接近 100%）。未配置时退回匿名 cookies（buvid3/b_nut），
    方法来自 GitHub 项目 1327976509/multi-platform-downloader（原名 bilibili-downloader）：访问首页+nav+fingerprint。
    惰性执行，每个 session 只做一次（用属性标记）。
    """
    if getattr(session, "_bili_cookies_ready", False):
        return
    headers = {"Referer": "https://www.bilibili.com/", "User-Agent": USER_AGENTS[0]}
    cookie_str = get_api_key("bilibili_cookie").strip()
    if cookie_str:
        # 解析 "k=v; k2=v2" 形式注入会话
        for part in cookie_str.split(";"):
            if "=" in part:
                k, v = part.strip().split("=", 1)
                if k:
                    session.cookies.set(k, v, domain=".bilibili.com")
    else:
        for url in (
            "https://www.bilibili.com",
            "https://api.bilibili.com/x/web-interface/nav",
            "https://api.bilibili.com/x/frontend/finger/spi",
        ):
            try:
                session.get(url, headers=headers, timeout=12)
                polite_sleep(0.3, 0.5)
            except requests.RequestException:
                pass
    session._bili_cookies_ready = True


def fetch_bilibili_page(
    session: requests.Session,
    keyword: str,
    first: int,
    count: int,
    size_filter: str,
) -> list:
    """B站视频封面图（代理解锁）：wbi 搜索 API，可返回 cos 相关视频封面。

    说明：B站动态/评论里的图集需登录态+WBI 签名，无公开接口；本源取视频封面
    （很多 coser 用高质量正片做封面），配合人像过滤可用。标题含 <em> 高亮标签需清洗。
    本环境直连 search 接口返回 412，走梯子可用，故归入需代理源。
    """
    if not _overseas_ready():
        return []
    _bili_init_cookies(session)
    page = (first - 1) // max(count, 1) + 1
    try:
        resp = session.get(
            "https://api.bilibili.com/x/web-interface/wbi/search/type",
            params={"search_type": "video", "keyword": keyword, "page": page},
            headers={"Referer": "https://www.bilibili.com/"},
            timeout=25,
        )
        resp.raise_for_status()
        data = resp.json()
    except (requests.RequestException, ValueError):
        return []
    if data.get("code") != 0:
        return []
    rows = (data.get("data") or {}).get("result") or []
    results = []
    for row in rows:
        url = row.get("pic") or ""
        if url.startswith("//"):
            url = "https:" + url
        if not url.startswith(("http://", "https://")):
            continue
        title = re.sub(r"<[^>]+>", "", row.get("title") or keyword).replace("&quot;", '"')
        results.append(
            {
                "url": url,
                "thumb": url,
                "width": 0,
                "height": 0,
                "title": title[:120],
                "source": row.get("arcurl", "https://www.bilibili.com/"),
                "engine": "bilibili",
            }
        )
    return results


def fetch_bilibili_dynamic_page(
    session: requests.Session,
    keyword: str,
    first: int,
    count: int,
    size_filter: str,
) -> list:
    """B站用户动态图集（代理解锁）：按 UID 抓动态里的图文照片。

    keyword 为 B站用户 UID（纯数字，可从空间页 URL /space/<uid> 获取）。
    方法参考 GitHub 1327976509/multi-platform-downloader（原名 bilibili-downloader）：
    先初始化匿名 cookies，再调 feed/space 列动态，提取 MAJOR_TYPE_DRAW 的
    draw.items[].src；也顺带取 MAJOR_TYPE_ARCHIVE 的视频封面。
    """
    if not _overseas_ready():
        return []
    uid = re.sub(r"\D", "", keyword)
    if not uid:
        return []
    _bili_init_cookies(session)
    # B站有随机风控（-352），重试最多 3 次
    data = None
    for attempt in range(3):
        try:
            resp = session.get(
                "https://api.bilibili.com/x/polymer/web-dynamic/v1/feed/space",
                params={"host_mid": uid},
                headers={"Referer": "https://www.bilibili.com/"},
                timeout=25,
            )
            resp.raise_for_status()
            parsed = resp.json()
            if parsed.get("code") == 0:
                data = parsed
                break
        except (requests.RequestException, ValueError):
            pass
        if attempt < 2:
            polite_sleep(1.0, 2.0)
    if not data:
        return []
    items = (data.get("data") or {}).get("items") or []
    results = []
    for it in items:
        modules = it.get("modules") or {}
        md = modules.get("module_dynamic") or {}
        major = md.get("major") or {}
        desc = str((md.get("desc") or {}).get("text", ""))[:120]
        # 图文动态：draw.items[].src
        if major.get("type") == "MAJOR_TYPE_DRAW":
            for img in ((major.get("draw") or {}).get("items") or []):
                url = img.get("src", "")
                if url.startswith("//"):
                    url = "https:" + url
                if not url.startswith(("http://", "https://")):
                    continue
                results.append({
                    "url": url, "thumb": url, "width": 0, "height": 0,
                    "title": desc or f"bili动态 {it.get('id_str','')}",
                    "source": f"https://t.bilibili.com/{it.get('id_str','')}",
                    "engine": "bili_dynamic",
                })
        # 视频动态：取封面
        elif major.get("type") == "MAJOR_TYPE_ARCHIVE":
            arc = major.get("archive") or {}
            url = arc.get("cover", "")
            if url.startswith("//"):
                url = "https:" + url
            if url.startswith(("http://", "https://")):
                title = str(arc.get("title", ""))[:120]
                results.append({
                    "url": url, "thumb": url, "width": 0, "height": 0,
                    "title": title or desc or keyword,
                    "source": arc.get("jump_url", "https://www.bilibili.com/"),
                    "engine": "bili_dynamic",
                })
        if len(results) >= count:
            break
    return results


# 图源注册表：名称 -> 抓取函数
ENGINE_FETCHERS = {
    "bing": fetch_bing_page,
    "360": fetch_360_page,
    "duitang": fetch_duitang_page,
    "sogou": fetch_sogou_page,
    "baidu": fetch_baidu_page,
    "toutiao": fetch_toutiao_page,
    "safebooru": fetch_safebooru_page,
    "pixabay": fetch_pixabay_page,
    "unsplash": fetch_unsplash_page,
    # 以下四源需配置代理（梯子）才可启用，未配置自动跳过
    "danbooru": fetch_danbooru_page,
    "gelbooru": fetch_gelbooru_page,
    "wallhaven": fetch_wallhaven_page,
    "artstation": fetch_artstation_page,
    "bilibili": fetch_bilibili_page,
    "bili_dynamic": fetch_bilibili_dynamic_page,
}


def build_search_tasks(keywords: list, authors: list, site: str) -> list:
    """构造搜索任务列表，每项为 (查询串, 作者标签)。

    - 有 authors：每个作者单独构造查询，可叠加 site: 限定来源站点；
      作者名作为查询词的一部分（Bing 图片搜索按相关性匹配作者/标题/来源）。
    - 无 authors：退化为普通关键词搜索，作者标签为空。
    示例：author="某画师", site="pixiv.net" -> 查询 "某画师 site:pixiv.net"
    """
    site_part = f"site:{site}" if site else ""
    tasks = []
    if authors:
        for author in authors:
            # 作者名加引号强制精确匹配，避免"害羞7"被拆成"害羞"匹配到表情包
            exact = f'"{author}"' if author and " " not in author else author
            query = " ".join(p for p in (exact, site_part) if p).strip()
            tasks.append((query, author))
    else:
        for keyword in keywords:
            query = " ".join(p for p in (keyword, site_part) if p).strip()
            tasks.append((query, ""))
    return tasks


def collect_urls(
    session: requests.Session,
    tasks: list,
    pages: int,
    per_page: int,
    size_filter: str,
    delay: float,
    engines: list | None = None,
) -> list:
    """按搜索任务、页数、图源收集所有候选图片（按 URL 去重），附加作者与图源标签。

    engines 为图源名称列表（bing/360/duitang/sogou），为空时默认 [\"bing\"]。
    任一图源失败不影响其他图源；图源之间错峰延迟，降低被限流概率。
    """
    engines = engines or ["bing"]
    engines = [e for e in engines if e in ENGINE_FETCHERS] or ["bing"]
    collected = []
    seen_urls = set()
    for query, author in tasks:
        for engine in engines:
            fetcher = ENGINE_FETCHERS[engine]
            for page in range(pages):
                first = page * per_page + 1
                label = f"作者「{author}」" if author else f"关键词「{query}」"
                print(f"[搜索] {label} / {engine} 第 {page + 1}/{pages} 页 ...")
                try:
                    items = fetcher(session, query, first, per_page, size_filter)
                except Exception as exc:  # noqa: BLE001 - 单源失败不影响整体
                    print(f"  ! {engine} 搜索失败: {type(exc).__name__} {str(exc)[:60]}")
                    continue
                new = 0
                for item in items:
                    if item["url"] in seen_urls:
                        continue
                    seen_urls.add(item["url"])
                    item["author"] = author
                    item.setdefault("engine", engine)
                    collected.append(item)
                    new += 1
                print(f"  + 新增 {new} 条，累计 {len(collected)} 条")
                polite_sleep(delay, delay + 0.8)
    return collected


def load_urls_from_file(path: str) -> list:
    """从文本文件读取直链列表（每行一个 URL）。"""
    items = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            url = line.strip()
            if url.startswith(("http://", "https://")):
                items.append(
                    {
                        "url": url,
                        "thumb": "",
                        "width": 0,
                        "height": 0,
                        "title": os.path.basename(urlparse(url).path),
                        "source": url,
                    }
                )
    return items


def download_one(
    item: dict,
    index: int,
    total: int,
    save_dir: str,
    min_width: int,
    min_height: int,
    max_bytes: int,
    seen_hashes: set,
    hash_lock: threading.Lock,
    session: requests.Session,
    delay: float,
    author_dir: bool,
    on_success=None,
    portrait_only: bool = False,
) -> str | None:
    """下载单张图片：尺寸预筛 -> 下载 -> 内容校验 -> [人像检测] -> 去重 -> 保存。

    author_dir=True 时按作者名分子目录保存（作者为空则归入 _others）。
    on_success: 可选回调，保存成功后以 dict 传入该图的元信息，供 Web 后端入库。
    portrait_only=True 时仅保留检出入脸的图片（过滤表情包/素材/动物图）。
    """
    # 用搜索元数据做尺寸预筛，减少无效下载
    if item["width"] and item["width"] < min_width:
        return None
    if item["height"] and item["height"] < min_height:
        return None

    polite_sleep(delay, delay + 0.6)

    headers = {"Referer": item.get("source") or "https://www.bing.com/"}
    # 图源可指定专属请求头（如 Danbooru CDN 要求项目 UA，浏览器 UA 会 403）
    if item.get("headers"):
        headers.update(item["headers"])
    # 候选链接：主原图 + 可选兜底链接（如百度 replaceUrl 失效时降级到缩略图）。
    # 每张候选链接最多重试 2 次；全部失败才放弃这张图。
    candidate_urls = [item["url"]]
    fallback = item.get("fallback_url") or ""
    if fallback and fallback not in candidate_urls:
        candidate_urls.append(fallback)

    for current_url in candidate_urls:
        for attempt in range(2):
            try:
                resp = session.get(current_url, headers=headers, timeout=(8, 20), stream=True)
                resp.raise_for_status()

                content_type = resp.headers.get("Content-Type", "")
                if "image" not in content_type and not current_url.lower().endswith(
                    (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp")
                ):
                    break  # 非图片内容，换下一个候选链接

                chunks = []
                size = 0
                for chunk in resp.iter_content(8192):
                    size += len(chunk)
                    if size > max_bytes:
                        return None
                    chunks.append(chunk)
                data = b"".join(chunks)

                image = Image.open(BytesIO(data))
                if image.width < min_width or image.height < min_height:
                    # 缩略图兜底分辨率不足属正常，换下一个候选链接
                    if current_url != item["url"]:
                        break
                    return None

                # 人像模式：非真人面部图（表情包/素材/动物）直接丢弃
                if portrait_only:
                    try:
                        import face_filter
                        # 把标题与来源页一起传入，供黑名单过滤短剧/推文/素材图
                        check_title = f"{item.get('title', '')} {item.get('source', '')}"
                        if not face_filter.is_portrait(data, title=check_title):
                            return None
                    except Exception:
                        pass  # 检测组件异常时降级为放行，不阻断抓取

                digest = hashlib.sha256(data).hexdigest()
                with hash_lock:
                    if digest in seen_hashes:
                        return None
                    seen_hashes.add(digest)

                ext = IMAGE_EXT_BY_FORMAT.get(image.format, ".img")
                base = safe_filename(item.get("title") or f"img_{index:04d}")
                fname = f"{index:04d}_{base}{ext}"

                # 按作者分目录时，把本张图放进对应作者子目录
                author = item.get("author") or ""
                sub_dir = save_dir
                if author_dir:
                    sub_dir = os.path.join(save_dir, safe_filename(author) or "_others")
                    os.makedirs(sub_dir, exist_ok=True)
                path = os.path.join(sub_dir, fname)
                with open(path, "wb") as fh:
                    fh.write(data)

                # 保存来源信息，方便追溯版权归属（作者字段随记录一并写入）
                # 若使用了兜底链接，image_url 记录实际成功的地址
                actual_url = current_url
                meta_path = os.path.join(save_dir, "sources.jsonl")
                with hash_lock, open(meta_path, "a", encoding="utf-8") as mf:
                    mf.write(
                        json.dumps(
                            {
                                "file": os.path.relpath(path, save_dir).replace("\\", "/"),
                                "author": author,
                                "image_url": actual_url,
                                "source_page": item.get("source", ""),
                                "size": [image.width, image.height],
                                "sha256": digest,
                            },
                            ensure_ascii=False,
                        )
                        + "\n"
                    )

                if on_success:
                    on_success(
                        {
                            "file": os.path.relpath(path, save_dir).replace("\\", "/"),
                            "author": author,
                            "image_url": actual_url,
                            "source_page": item.get("source", ""),
                            "size": [image.width, image.height],
                            "sha256": digest,
                            "bytes": len(data),
                        }
                    )

                print(f"  [{index}/{total}] 保存 {fname} ({image.width}x{image.height})")
                return path
            except Exception:  # noqa: BLE001 - 单张失败不影响整体
                if attempt == 1:
                    break  # 该候选链接两次都失败，换下一个候选
                polite_sleep(0.8, 1.6)
    return None


def main() -> None:
    parser = argparse.ArgumentParser(
        description="批量抓取网络高清图片（请合规使用，详见脚本头部声明）"
    )
    parser.add_argument("-k", "--keywords", nargs="+", help="搜索关键词，可多个")
    parser.add_argument("-a", "--authors", nargs="+", help="按作者抓取：作者名列表，逐个作为搜索词")
    parser.add_argument("--site", help="限定来源站点，如 pixiv.net / artstation.com / weibo.com")
    parser.add_argument(
        "--engines", nargs="+", default=["bing"],
        choices=list(ENGINE_FETCHERS.keys()),
        help="图片搜索源，可多选（默认 bing）",
    )
    parser.add_argument("--author-dir", action="store_true", help="按作者名分目录保存")
    parser.add_argument("-f", "--url-file", help="URL 列表文件（每行一个直链）")
    parser.add_argument("-o", "--output", default="./images", help="输出目录")
    parser.add_argument("-p", "--pages", type=int, default=2, help="每关键词抓取页数")
    parser.add_argument("--per-page", type=int, default=35, help="每页期望结果数")
    parser.add_argument("--size-filter", default="large", choices=["", "large", "medium", "wallpaper"],
                        help="Bing 尺寸过滤（large 约 1024x768 以上）")
    parser.add_argument("--min-width", type=int, default=1280, help="最小宽度")
    parser.add_argument("--min-height", type=int, default=720, help="最小高度")
    parser.add_argument("--max-mb", type=float, default=12.0, help="单图最大 MB，防止异常大文件")
    parser.add_argument("--workers", type=int, default=4, help="并发下载线程数（请勿过高）")
    parser.add_argument("--delay", type=float, default=0.5, help="每次请求基础延迟秒数")
    parser.add_argument("--check-proxy", action="store_true",
                        help="自检代理连通性并测试海外图源，不执行抓取")
    args = parser.parse_args()

    if args.check_proxy:
        print("=" * 60)
        print("代理自检")
        print("=" * 60)
        print(f"代理配置: {get_proxy_config() or '未配置（海外源将跳过）'}")
        result = check_proxy("https://www.google.com")
        print(f"Google 连通性: {'OK' if result['ok'] else 'FAIL'} "
              f"(HTTP {result['status']}) {result['error']}")
        if result["ok"]:
            sess = make_session()
            for engine in ("danbooru", "gelbooru", "wallhaven", "artstation", "bilibili"):
                try:
                    items = ENGINE_FETCHERS[engine](sess, "cosplay", 1, 10, "large")
                    print(f"  {engine}: {len(items)} 条候选")
                except Exception as exc:  # noqa: BLE001
                    print(f"  {engine}: 失败 {type(exc).__name__}")
        return

    if not args.keywords and not args.authors and not args.url_file:
        parser.error("请提供 -k 关键词、-a 作者或 -f URL 列表文件")

    os.makedirs(args.output, exist_ok=True)
    session = make_session()

    if args.url_file:
        items = load_urls_from_file(args.url_file)
        print(f"从文件加载 {len(items)} 个 URL")
    else:
        tasks = build_search_tasks(args.keywords, args.authors, args.site)
        items = collect_urls(
            session, tasks, args.pages, args.per_page, args.size_filter, args.delay, args.engines
        )
        print(f"共收集 {len(items)} 个候选图片")

    if not items:
        print("没有可下载的图片，退出。")
        return

    seen_hashes: set = set()
    hash_lock = threading.Lock()
    success = 0

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {
            pool.submit(
                download_one,
                item,
                idx,
                len(items),
                args.output,
                args.min_width,
                args.min_height,
                int(args.max_mb * 1024 * 1024),
                seen_hashes,
                hash_lock,
                session,
                args.delay,
                args.author_dir,
            ): idx
            for idx, item in enumerate(items, 1)
        }
        for future in as_completed(futures):
            if future.result():
                success += 1

    print(f"\n完成：成功保存 {success}/{len(items)} 张到 {args.output}")
    print("来源信息已记录于 sources.jsonl，请按需核对版权并合规使用。")


if __name__ == "__main__":
    main()
