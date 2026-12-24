#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""分享链接 → 图片图库（可选工具）

粘贴一个分享链接（抖音图文/视频、快手、小红书、B站、微信视频号），
自动解析出里面的图片，写入本项目图库（gallery/ + manager.db），
复用现有人像过滤、构图分类、疑似标记、SHA256 去重。

提取器来自 GitHub 项目 MoyerZhang-Claude/link-downloader（★1130，2026-12 活跃）
的 app/extractors.py，本地存为 platform_extractors.py。它补齐了 yt-dlp 内置
不支持的抖音/快手/视频号，且抖音分享页解析免登录 cookie。

用法：
    python link_parser.py <分享链接>
    python link_parser.py <链接> --no-face        # 不要求人像
    python link_parser.py <链接> --video-frames 6 # 视频额外截 6 帧

也可双击「链接解析入库.bat」。

依赖：yt-dlp[default,curl-cffi]（pip install "yt-dlp[default,curl-cffi]"）
合规：仅用于个人素材整理，尊重版权与肖像权。
"""
import argparse
import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


# 国内平台域名：这些站直连即可（走代理反而更慢/可能被 CDN 拒绝）
_CN_HOSTS = ("bilibili.com", "b23.tv", "douyin.com", "iesdouyin.com",
             "kuaishou.com", "kuaishouapp.com", "xiaohongshu.com", "xhslink.com",
             "weixin.qq.com", "channels.weixin", "ixigua.com", "toutiao.com",
             "bytedance.com", "snssdk.com")


def _is_cn_url(url: str) -> bool:
    u = (url or "").lower()
    return any(d in u for d in _CN_HOSTS)


def parse_link(url: str) -> dict:
    """用 platform_extractors 的提取器解析链接，返回 yt-dlp info dict。

    海外平台（YouTube 等）解析阶段自动走用户配置的代理（proxy.json / IMG_PROXY）。
    """
    import yt_dlp
    import platform_extractors as px

    extractors = [
        px.DouyinShareIE, px.DouyinMixIE, px.KuaishouShareIE,
        px.XiaoHongShuNoteIE, px.WeixinChannelsIE,
    ]
    opts = {
        "quiet": True, "no_warnings": True, "skip_download": True,
        "socket_timeout": 12, "retries": 1, "extractor_retries": 1,
        "fragment_retries": 1,  # 错误链接快速失败，不空耗算力
    }
    # 海外平台解析阶段也要走代理，否则 YouTube 等会直接 ConnectionReset（墙）：
    # 之前只在下载阶段挂了代理，yt-dlp 解析时没传 proxy，配了 proxy.json 也没用。
    is_cn = _is_cn_url(url)
    proxy = ""
    if not is_cn:
        try:
            import image_scraper as _sc
            proxies = _sc.get_proxy_config()
            proxy = proxies.get("https") or proxies.get("http") or ""
        except Exception:
            proxy = ""
    if proxy:
        opts["proxy"] = proxy
    # 这些平台需项目自带的提取器（yt-dlp 内置要么不支持、要么要登录 cookie），
    # 直接用项目提取器，避免 yt-dlp 内置先报一通 ERROR 日志
    project_domains = ("douyin.com", "iesdouyin.com", "kuaishou.com",
                       "xiaohongshu.com", "xhslink.com", "weixin.qq.com", "channels.weixin")
    need_project = any(d in url for d in project_domains)

    with yt_dlp.YoutubeDL(opts) as ydl:
        last = None
        if not need_project:
            # B站/YouTube 等 yt-dlp 原生支持，先试内置
            try:
                return ydl.extract_info(url, download=False)
            except Exception as exc:
                last = exc
        for cls in extractors:
            ie = cls(ydl)
            if not ie.suitable(url):
                continue
            try:
                return ie.extract(url)
            except Exception as exc:
                last = exc
        msg = f"没有提取器能解析该链接: {last if last else '格式不支持'}"
        if not is_cn and not proxy:
            msg += ("\n提示：YouTube 等海外平台需要代理才能访问。请在本机 proxy.json 里填写 "
                    "{\"proxy\": \"http://127.0.0.1:端口\"}，或设置环境变量 IMG_PROXY（见 README「海外图源代理」）。")
        raise RuntimeError(msg)


def collect_image_urls(info: dict) -> list:
    """从解析结果里收集所有图片 URL。"""
    urls = []
    # 项目提取器的图文帖格式
    for img in (info.get("vd_gallery") or []):
        u = img.get("url") or ""
        if u.startswith("//"):
            u = "https:" + u
        if u.startswith(("http://", "https://")):
            urls.append(u)
    # 通用缩略图/封面
    for key in ("thumbnail",):
        u = info.get(key) or ""
        if u.startswith("//"):
            u = "https:" + u
        if u.startswith(("http://", "https://")) and u not in urls:
            urls.append(u)
    return urls


def download_images(urls: list, headers: dict, max_images: int = 30) -> list:
    """下载图片字节，返回 [(bytes, url), ...]。"""
    import image_scraper as s
    sess = s.make_session()
    out = []
    for u in urls[:max_images]:
        try:
            r = sess.get(u, headers=headers, timeout=(8, 20))
            r.raise_for_status()
            if "image" in r.headers.get("Content-Type", "") or u.lower().endswith(
                    (".jpg", ".jpeg", ".png", ".webp")):
                out.append((r.content, u))
        except Exception:
            continue
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="分享链接 → 图片图库")
    ap.add_argument("url", help="分享链接（抖音/快手/小红书/B站/视频号）")
    ap.add_argument("--no-face", action="store_true", help="不要求人像（默认只留人像图）")
    ap.add_argument("--max-images", type=int, default=30, help="最多存几张图（默认30）")
    ap.add_argument("--video-frames", type=int, default=0,
                    help="若为视频，额外截 N 帧（默认0，只取封面）")
    args = ap.parse_args()

    url = args.url.strip()
    print(f"解析链接: {url[:80]}")
    try:
        info = parse_link(url)
    except Exception as exc:
        print(f"解析失败: {type(exc).__name__}: {str(exc)[:200]}")
        return 1

    title = str(info.get("title") or info.get("description") or "分享链接")[:120]
    author = str(info.get("uploader") or info.get("channel") or "")
    print(f"  标题: {title[:60]}")
    print(f"  作者: {author or '未知'}")

    headers = {"Referer": url, "User-Agent":
               "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36"}
    # 图文帖的 http_headers 优先
    gallery = info.get("vd_gallery") or []
    if gallery and gallery[0].get("http_headers"):
        headers.update(gallery[0]["http_headers"])

    urls = collect_image_urls(info)
    print(f"发现 {len(urls)} 张图片，下载中...")
    pairs = download_images(urls, headers, args.max_images)
    if not pairs:
        print("没有可下载的图片")
        return 0

    # 人像过滤 + 入库（复用 video_frames 的 save_frames）
    import video_frames as vf
    from PIL import Image
    vf.ensure_db()
    import sqlite3
    conn = sqlite3.connect(vf.DB_PATH)
    known = {r[0] for r in conn.execute("SELECT sha256 FROM images WHERE sha256!=''")}
    conn.close()

    frames = []
    for data, u in pairs:
        try:
            img = Image.open(io.BytesIO(data))
            img.load()
        except Exception:
            continue
        if not args.no_face:
            try:
                import face_filter
                if not face_filter.is_portrait(data, title=title):
                    continue
            except Exception:
                pass
        frames.append((img.convert("RGB"), 0))

    if not frames:
        print("没有人像图片（可加 --no-face 保留全部）")
        return 0

    safe = re.sub(r"[^\w\u4e00-\u9fff]+", "_", title)[:30] or "link"
    folder = f"link_{safe}"
    saved = vf.save_frames(frames, folder, author, url, known)
    print(f"完成：保存 {saved}/{len(frames)} 张到图库（{folder}/）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
