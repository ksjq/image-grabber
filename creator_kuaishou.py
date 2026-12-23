#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""快手博主作品采集（方案B：登录态浏览器 + 滚动拦截作品接口）

复用 _browser_profile 登录态，打开快手博主主页，CDP 拦截作品列表接口
（/rest/n/feed/profile 等），滚动翻页收集作品。

需先运行: python creator_login.py kuaishou

对外接口：
  fetch_user_videos(user_url, max_items=60, timeout=90) -> list[dict]
"""
import json
import os
import re
import time

import runtime_paths as _rp
HERE = _rp.DATA_DIR
PROFILE = os.path.join(HERE, "_browser_profile")
# 快手作品接口特征（新版 /rest/v/ + 旧版兼容）
POST_API_KEYS = ("/rest/v/profile/feed", "/rest/v/profile/get",
                 "/rest/n/feed/profile", "/graphql", "feed/profile")


def profile_ok() -> bool:
    # 真正检查该平台的登录 cookie（不只是文件存在）
    import creator_capture as cap
    return cap.profile_logged_in(PROFILE, "kuaishou")


def fetch_profile(user_input: str, timeout: int = 50) -> dict:
    """查快手作者信息（昵称/头像），供确认卡展示。"""
    if not profile_ok():
        raise RuntimeError("未登录快手。请先运行: python creator_login.py kuaishou")
    url = normalize_user_url(user_input)
    import creator_capture as cap
    from selenium import webdriver
    from selenium.webdriver.edge.options import Options
    options = Options()
    options.add_argument(f"--user-data-dir={PROFILE}")
    options.add_argument("--start-maximized")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    driver = None
    try:
        driver = webdriver.Edge(options=options)
        cap.install_hook(driver, list(POST_API_KEYS))
        driver.get(url)
        deadline = time.time() + timeout
        while time.time() < deadline:
            for item in cap.drain_captured(driver):
                data = item.get("data") or {}
                uurl = item.get("url") or ""
                # 从作品列表的 author 拿作者——注意 /profile/get 无参数时返回的是
                # 登录用户自己（不是被访问的主页），所以不能用它当作者信息。
                for item2 in (data.get("feeds") or []):
                    u = item2.get("author") or {}
                    name = u.get("name") or u.get("userName") or ""
                    if not name:
                        continue
                    face = u.get("headerUrl") or u.get("avatar") or u.get("headUrl") or ""
                    if isinstance(face, dict):
                        face = face.get("url") or ""
                    if face.startswith("//"):
                        face = "https:" + face
                    return {"name": name, "face": face,
                            "kuaishou_id": str(u.get("id") or u.get("userId") or ""),
                            "fans": 0, "sign": ""}
                # 旧版结构兜底
                for photo in extract_items(data):
                    u = photo.get("user") or photo.get("author") or {}
                    if not (u.get("userName") or u.get("nickName")):
                        continue
                    cover = u.get("avatar") or u.get("headUrl") or ""
                    if isinstance(cover, dict):
                        cover = cover.get("url") or ""
                    if cover.startswith("//"):
                        cover = "https:" + cover
                    return {"name": u.get("userName") or u.get("nickName") or "",
                            "face": cover, "kuaishou_id": str(u.get("userId") or ""),
                            "fans": u.get("fanCount") or 0, "sign": ""}
            time.sleep(1.5)
        return {"name": "", "face": "", "kuaishou_id": user_input, "fans": 0, "sign": ""}
    finally:
        if driver:
            try:
                driver.quit()
            except Exception:
                pass


def normalize_user_url(raw: str) -> str:
    s = raw.strip()
    if re.match(r"^3[xX][A-Za-z0-9]{8,}$", s):  # 快手 userId 通常以 3x 开头
        return f"https://www.kuaishou.com/profile/{s}"
    m = re.search(r"https?://[^\s]+", s)
    return m.group(0) if m else s


def parse_photo(item: dict) -> dict | None:
    """从快手作品 JSON 提取字段（兼容 feed/profile 与 graphql 结构）。"""
    pid = item.get("photoId") or item.get("id") or item.get("photo_id")
    if not pid:
        return None
    cover = ""
    for key in ("coverUrl", "cover", "thumbnailUrl", "poster", "overrideCoverUrl"):
        c = item.get(key)
        if isinstance(c, str) and c.startswith("http"):
            cover = c
            break
        if isinstance(c, dict):
            cover = c.get("url") or c.get("src") or ""
            if cover:
                break
    if not cover:
        # 新版 photoUrls[].url 兜底
        for pu in (item.get("photoUrls") or []):
            if isinstance(pu, dict) and str(pu.get("url", "")).startswith("http"):
                cover = pu["url"]
                break
    if cover.startswith("//"):
        cover = "https:" + cover
    author = ""
    u = item.get("user") or item.get("author") or {}
    author = (u.get("userName") or u.get("nickName") or u.get("name") or "")
    duration = item.get("duration") or 0
    # 快手 duration 可能是毫秒
    if duration > 10000:
        duration = round(duration / 1000)
    return {
        "bvid": f"ks_{pid}",
        "url": f"https://www.kuaishou.com/short-video/{pid}",
        "photo_id": str(pid),
        "title": str(item.get("caption") or item.get("description") or "")[:120]
                 or f"快手_{pid}",
        "cover": cover,
        "duration": int(duration or 0),
        "author": author,
        "source": "kuaishou",
        "image_post": bool(item.get("images") or item.get("photoType") == 1
                           or item.get("_feed_type") == 2),
    }


def extract_items(data: dict) -> list:
    """从各种响应结构里挖出作品数组（新版 feeds[].photo + 旧版兼容）。"""
    candidates = []
    # 新版 /rest/v/profile/feed：feeds[].photo，把 author 挂到 photo 上
    for f in (data.get("feeds") or []):
        if not isinstance(f, dict):
            continue
        ph = f.get("photo")
        if isinstance(ph, dict):
            ph = dict(ph)
            ph["author"] = f.get("author") or {}
            ph["_feed_type"] = f.get("type")
            candidates.append(ph)
        else:
            candidates.append(f)
    # 旧版 graphql 结构
    feeds = ((data.get("data") or {}).get("visionProfilePhotoList") or {})
    candidates.extend(feeds.get("feeds") or [])
    # 旧版 feed/profile 结构
    candidates.extend((data.get("data") or {}).get("feeds") or [])
    return candidates


def fetch_user_videos(user_url: str, max_items: int = 60,
                      timeout: int = 90) -> list:
    if not profile_ok():
        raise RuntimeError("未登录快手。请先运行: python creator_login.py kuaishou")
    url = normalize_user_url(user_url)

    try:
        from selenium import webdriver
        from selenium.webdriver.edge.options import Options
    except ImportError:
        raise RuntimeError("缺少 selenium，请先运行: pip install selenium")

    import creator_capture as cap

    options = Options()
    options.add_argument(f"--user-data-dir={PROFILE}")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)

    driver = None
    collected = {}
    try:
        driver = webdriver.Edge(options=options)
        cap.install_hook(driver, list(POST_API_KEYS))
        driver.get(url)
        deadline = time.time() + timeout
        last_count, stall = 0, 0

        while time.time() < deadline and len(collected) < max_items:
            if cap.detect_captcha(driver):
                deadline += 20
            for item in cap.drain_captured(driver):
                for photo in extract_items(item.get("data") or {}):
                    p = parse_photo(photo)
                    if p:
                        collected[p["photo_id"]] = p

            driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(1.8)
            if len(collected) == last_count:
                stall += 1
            else:
                stall, last_count = 0, len(collected)
            if stall >= 6:
                break
    finally:
        if driver:
            try:
                driver.quit()
            except Exception:
                pass
        cap.clear_captcha()

    return list(collected.values())[:max_items]


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("用法: python creator_kuaishou.py <快手博主主页URL或userId>")
        raise SystemExit(1)
    vids = fetch_user_videos(sys.argv[1])
    print(f"采集到 {len(vids)} 个作品")
    for v in vids[:10]:
        print(" ", v["photo_id"], "|", v["title"][:30], "| 封面", bool(v["cover"]))
