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

import browser_env
import runtime_paths as _rp
HERE = _rp.DATA_DIR
POST_API = "/aweme/v1/web/aweme/post/"


def profile_dir() -> str:
    """浏览器 profile 目录（按浏览器分目录；Edge 沿用旧目录保住老用户登录态）。"""
    return browser_env.profile_dir("_browser_profile")


def profile_ok() -> bool:
    # 真正检查该平台的登录 cookie（不只是文件存在）
    import creator_capture as cap
    return cap.profile_logged_in(profile_dir(), "douyin")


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

    profile = profile_dir()
    options = browser_env.make_options(profile=profile, args=["--start-maximized"])

    driver = None
    try:
        driver = browser_env.make_driver(options=options)
        cap.install_hook(driver, [POST_API, "/aweme/v1/web/aweme/post",
                                  "/aweme/v1/web/user/profile/other"])
        driver.get(url)
        deadline = time.time() + timeout
        while time.time() < deadline:
            for item in cap.drain_captured(driver):
                data = item.get("data") or {}
                # 主页信息接口：带 aweme_count（作品总数）
                u = data.get("user") or {}
                if isinstance(u, dict) and u.get("nickname"):
                    av = u.get("avatar_larger") or u.get("avatar_thumb") or {}
                    face = (av.get("url_list") or [""])[0]
                    if face.startswith("//"):
                        face = "https:" + face
                    return {
                        "name": u.get("nickname") or "",
                        "face": face,
                        "douyin_id": str(u.get("unique_id") or ""),
                        "sec_uid": sec_uid or str(u.get("sec_uid") or ""),
                        "fans": u.get("follower_count") or 0,
                        "sign": str(u.get("signature") or "")[:120],
                        "video_count": int(u.get("aweme_count") or 0),
                    }
                for aw in data.get("aweme_list") or []:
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
                        "video_count": int(a.get("aweme_count") or 0),
                    }
            time.sleep(1.5)
        # 没拿到作品也返回基于 sec_uid 的占位
        return {"name": "", "face": "", "sec_uid": sec_uid,
                "douyin_id": user_input, "fans": 0, "sign": "", "video_count": 0}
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


def fetch_user_videos(user_url: str, max_items: int = 0,
                      timeout: int = 0, batch_size: int = 20,
                      batch_pause: float = 4.0, progress=None) -> list:
    """用登录态浏览器滚动采集博主作品。

    max_items: 0/空 = 抓取全部（上限 2000）
    batch_size/batch_pause: 每抓满 batch_size 个暂停 batch_pause 秒，分批自动抓取降低风控
    progress: 可选回调 progress(done, phase, detail)
    """
    if not profile_ok():
        raise RuntimeError("未登录抖音。请先运行: python creator_login.py douyin")
    url = normalize_user_url(user_url)
    target = int(max_items or 0)
    if target <= 0:
        target = 2000
    if not timeout:
        timeout = 600 if max_items in (0, None) else max(90, int(target * 1.2 + 60))
    batch_size = max(1, int(batch_size or 20))
    batch_pause = max(0.0, float(batch_pause or 0.0))

    def _prog(done, phase="抓取中", detail=""):
        if progress:
            try:
                progress(done, phase, detail)
            except Exception:
                pass

    try:
        browser_env.require_browser("抖音博主采集")
    except browser_env.BrowserUnavailable as e:
        raise RuntimeError(str(e))

    import creator_capture as cap

    profile = profile_dir()
    options = browser_env.make_options(profile=profile)

    driver = None
    collected = {}
    try:
        driver = browser_env.make_driver(options=options)
        # 页面加载前注入 fetch/XHR 钩子（新版 Chromium 不支持 performance log）
        cap.install_hook(driver, [POST_API, "/aweme/v1/web/aweme/post"])
        driver.get(url)
        deadline = time.time() + timeout
        last_count = 0
        stall = 0
        next_batch = batch_size
        captcha_extended = False

        while time.time() < deadline and len(collected) < target:
            # 验证码检测：真的被拦住才提示；同一段验证码只额外延长一次等待，避免无限续命
            if cap.detect_captcha(driver):
                if not captcha_extended:
                    deadline += 20
                    captcha_extended = True
            elif captcha_extended:
                cap.clear_captcha()
                captcha_extended = False
            # 读取 JS 钩子捕获的响应
            for item in cap.drain_captured(driver):
                data = item.get("data") or {}
                for aw in (data.get("aweme_list") or []):
                    p = parse_aweme(aw)
                    if p:
                        collected[p["aweme_id"]] = p
            _prog(len(collected), "抓取中", f"已抓到 {len(collected)} 个作品…")

            # 滚动加载更多
            driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(1.8)
            if len(collected) == last_count:
                stall += 1
            else:
                stall = 0
                last_count = len(collected)
            # 分批：每抓满 batch_size 个暂停一会儿再继续
            if (batch_size and len(collected) >= next_batch
                    and len(collected) < target):
                _prog(len(collected), "批次休息",
                      f"已抓 {len(collected)} 个，暂停 {batch_pause:g} 秒后继续下一批…")
                time.sleep(batch_pause)
                next_batch = len(collected) + batch_size
                stall = 0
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
    _prog(len(out), "完成", f"共抓到 {len(out)} 个作品")
    return out[:target]


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("用法: python creator_douyin.py <抖音博主主页URL或sec_uid>")
        raise SystemExit(1)
    vids = fetch_user_videos(sys.argv[1])
    print(f"采集到 {len(vids)} 个作品")
    for v in vids[:10]:
        print(" ", v["aweme_id"], "|", v["title"][:30], "| 封面", bool(v["cover"]))
