#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抖音博主作品采集（方案B：登录态浏览器 + 滚动拦截作品接口）

原理：复用 _browser_profile 的登录态，用 Selenium 打开博主主页，
通过 CDP Network 拦截 `/aweme/v1/web/aweme/post/` 的 JSON 响应，
滚动触发翻页，收集作品列表（aweme_id/标题/封面）。

注意：
- 需要先跑 `python creator_login.py douyin` 登录一次
- 采集依赖页面滚动加载，网络慢时较慢；失败会返回部分结果
- 只采集公开可见的作品，不绕过任何权限限制

对外接口：
  fetch_user_videos(user_url, max_items=60, timeout=90) -> list[dict]
    每项 {bvid, title, cover, duration, author, source}
    bvid 这里存抖音 aweme_id（下游下载走 link_parser 的抖音提取器）
"""
import json
import os
import re
import time

import runtime_paths as _rp
HERE = _rp.DATA_DIR
PROFILE = os.path.join(HERE, "_browser_profile")
POST_API = "/aweme/v1/web/aweme/post/"


def profile_ok() -> bool:
    # 真正检查该平台的登录 cookie（不只是文件存在）
    import creator_capture as cap
    return cap.profile_logged_in(PROFILE, "douyin")


def fetch_profile(user_input: str, timeout: int = 50) -> dict:
    """查作者信息（昵称/头像/抖音号），供「查作者」确认卡展示。

    支持抖音号/sec_uid/主页链接：抖音号先解析成 sec_uid，
    再打开主页从作品接口带出 author 对象。
    """
    if not profile_ok():
        raise RuntimeError("未登录抖音。请先运行: python creator_login.py douyin")
    url = normalize_user_url(user_input)
    sec_uid = ""
    m = re.search(r"/user/(MS4wLjABAAAA[^/?]+)", url)
    if m:
        sec_uid = m.group(1)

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
        cap.install_hook(driver, [POST_API, "/aweme/v1/web/aweme/post"])
        driver.get(url)
        deadline = time.time() + timeout
        while time.time() < deadline:
            for item in cap.drain_captured(driver):
                for aw in (item.get("data") or {}).get("aweme_list") or []:
                    a = aw.get("author") or {}
                    if not a.get("nickname"):
                        continue
                    av = a.get("avatar_larger") or a.get("avatar_thumb") or {}
                    face = (av.get("url_list") or [""])[0]
                    if face.startswith("//"):
                        face = "https:" + face
                    return {
                        "name": a.get("nickname") or "",
                        "face": face,
                        "douyin_id": str(a.get("unique_id") or ""),
                        "sec_uid": sec_uid or str(a.get("sec_uid") or ""),
                        "fans": a.get("follower_count") or 0,
                        "sign": str(a.get("signature") or "")[:120],
                    }
            time.sleep(1.5)
        # 没拿到作品也返回基于 sec_uid 的占位
        return {"name": "", "face": "", "sec_uid": sec_uid,
                "douyin_id": user_input, "fans": 0, "sign": ""}
    finally:
        if driver:
            try:
                driver.quit()
            except Exception:
                pass


def normalize_user_url(raw: str) -> str:
    """支持抖音号 / sec_uid 直链 / 完整主页 URL。

    抖音号会自动通过搜索联想接口解析成 sec_uid。
    """
    s = raw.strip()
    if s.startswith("MS4wLjABAAAA"):
        return f"https://www.douyin.com/user/{s}"
    m = re.search(r"https?://[^\s]+", s)
    if m:
        return m.group(0)
    # 纯数字/短抖音号：用登录态浏览器搜索联想接口解析成 sec_uid
    if re.match(r"^\d{6,20}$", s) or (len(s) < 28 and re.match(r"^[A-Za-z0-9_.]+$", s)):
        import douyin_resolve as dr
        sec = dr.resolve_douyin_id(s)
        if sec:
            return f"https://www.douyin.com/user/{sec}"
        raise RuntimeError(
            f"未能解析抖音号 '{s}'。请打开博主主页，从地址栏复制 "
            "MS4wLjABAAAA... 开头的 sec_uid，或直接粘贴主页链接。")
    return s


def parse_aweme(item: dict) -> dict | None:
    """从作品 JSON 提取标准化字段。"""
    aid = item.get("aweme_id") or item.get("awemeId")
    if not aid:
        return None
    video = item.get("video") or {}
    cover = ""
    for key in ("cover", "dynamic_cover", "origin_cover"):
        c = item.get(key) or video.get(key) or {}
        urls = c.get("url_list") or []
        if urls:
            cover = urls[0]
            break
        if isinstance(c.get("url"), str):
            cover = c["url"]
            break
    if cover.startswith("//"):
        cover = "https:" + cover
    author = ((item.get("author") or {}).get("nickname")) or ""
    return {
        "bvid": f"dy_{aid}",          # 下游据此识别为抖音作品
        "url": f"https://www.douyin.com/video/{aid}",
        "aweme_id": str(aid),
        "title": str(item.get("desc") or "")[:120] or f"抖音_{aid}",
        "cover": cover,
        "duration": round((video.get("duration") or 0) / 1000),
        "author": author,
        "source": "douyin",
        "image_post": bool(item.get("images")),  # 图文帖标记
    }


def fetch_user_videos(user_url: str, max_items: int = 60,
                      timeout: int = 90) -> list:
    """用登录态浏览器滚动采集博主作品。"""
    if not profile_ok():
        raise RuntimeError("未登录抖音。请先运行: python creator_login.py douyin")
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
        # 页面加载前注入 fetch/XHR 钩子（新版Edge不支持performance log）
        cap.install_hook(driver, [POST_API, "/aweme/v1/web/aweme/post"])
        driver.get(url)
        deadline = time.time() + timeout
        last_count = 0
        stall = 0

        while time.time() < deadline and len(collected) < max_items:
            # 验证码检测：出现则提示用户去浏览器处理，延长等待
            if cap.detect_captcha(driver):
                deadline += 20  # 给用户时间完成，循环继续
            # 读取 JS 钩子捕获的响应
            for item in cap.drain_captured(driver):
                data = item.get("data") or {}
                for aw in (data.get("aweme_list") or []):
                    p = parse_aweme(aw)
                    if p:
                        collected[p["aweme_id"]] = p

            # 滚动加载更多
            driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(1.8)
            if len(collected) == last_count:
                stall += 1
            else:
                stall = 0
                last_count = len(collected)
            if stall >= 6:   # 连续 6 次无新增，认为到底了
                break
    finally:
        if driver:
            try:
                driver.quit()
            except Exception:
                pass
        cap.clear_captcha()

    out = list(collected.values())
    return out[:max_items]


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("用法: python creator_douyin.py <抖音博主主页URL或sec_uid>")
        raise SystemExit(1)
    vids = fetch_user_videos(sys.argv[1])
    print(f"采集到 {len(vids)} 个作品")
    for v in vids[:10]:
        print(" ", v["aweme_id"], "|", v["title"][:30], "| 封面", bool(v["cover"]))
