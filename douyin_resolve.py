#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抖音号（短ID）→ sec_uid 解析器

抖音号是 App/主页上显示的短 ID（如 abc123），不是 sec_uid。
本模块用已登录浏览器打开抖音搜索页，JS 钩子捕获用户搜索结果，
从返回的 JSON 里找出匹配的 sec_uid。

对外接口：
  resolve_douyin_id(douyin_id: str, timeout: int = 45) -> str | None
    返回 sec_uid（MS4wLjABAAAA...）或 None
"""
import json
import os
import re
import time

import browser_env
import runtime_paths as _rp
HERE = _rp.DATA_DIR
SEARCH_KEYS = ("/aweme/v1/web/search/sug/", "/aweme/v1/web/general/search/single/",
               "/aweme/v1/web/search/item/", "/aweme/v1/web/discover/search/")


def profile_dir() -> str:
    """浏览器 profile 目录（按浏览器分目录；Edge 沿用旧目录保住老用户登录态）。"""
    return browser_env.profile_dir("_browser_profile")


def profile_ok() -> bool:
    for rel in (("Default", "Network", "Cookies"), ("Default", "Cookies")):
        ck = os.path.join(profile_dir(), *rel)
        if os.path.exists(ck) and os.path.getsize(ck) > 0:
            return True
    return False


def find_sec_uid(data, target: str) -> str | None:
    """在搜索结果 JSON 里找抖音号匹配的 sec_uid。"""
    target = target.strip().lower().lstrip("@")
    found = []

    def walk(o):
        if isinstance(o, dict):
            # 搜索联想接口(sug)用 rich_sug_sec_uid，普通接口用 sec_uid
            uid = (o.get("sec_uid") or o.get("secUid") or o.get("rich_sug_sec_uid"))
            # 抖音号字段：只认真正的账号ID字段，不能用 nickname/JSON包含
            # （sug 响应会回显搜索词，用 target in blob 会把所有候选都当命中）
            short_ids = (o.get("rich_sug_short_id"), o.get("unique_id"),
                         o.get("short_id"), o.get("sug_short_id"))
            if uid and isinstance(uid, str) and uid.startswith("MS4wLjABAAAA"):
                if any(s and str(s).strip().lstrip("@") == target for s in short_ids):
                    found.insert(0, uid)  # 抖音号严格相等才算命中
                # 不再收集模糊候选：宁可返回None，也不能抓错人
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o[:50]:
                walk(v)

    walk(data)
    return found[0] if found else None


def resolve_douyin_id(douyin_id: str, timeout: int = 45) -> str | None:
    """用登录态浏览器搜索抖音号，返回 sec_uid。"""
    if not profile_ok():
        raise RuntimeError("未登录抖音。请先运行: python creator_login.py douyin")
    did = douyin_id.strip().lstrip("@")
    if not did:
        return None

    try:
        import creator_capture as cap
    except ImportError:
        raise RuntimeError("缺少 creator_capture 组件")

    try:
        browser_env.require_browser("抖音号解析")
    except browser_env.BrowserUnavailable as e:
        raise RuntimeError(str(e))

    profile = profile_dir()
    options = browser_env.make_options(profile=profile, args=["--start-maximized"])

    driver = None
    try:
        driver = browser_env.make_driver(options=options)
        cap.install_hook(driver, list(SEARCH_KEYS))
        from selenium.webdriver.common.by import By
        # 打开首页，在搜索框逐字输入抖音号——sug（搜索联想）在输入时触发
        driver.get("https://www.douyin.com/")
        time.sleep(3)
        inp = None
        for sel in ('input[placeholder*="搜索"]', 'input[type="text"]', 'input'):
            try:
                cand = driver.find_elements(By.CSS_SELECTOR, sel)
                if cand:
                    inp = cand[0]
                    break
            except Exception:
                pass
        if inp:
            try:
                inp.click()
                # 逐字输入触发 sug 联想接口
                for ch in did:
                    inp.send_keys(ch)
                    time.sleep(0.12)
            except Exception:
                # 元素不可交互时，用 JS 模拟原生输入事件触发 sug
                driver.execute_script("""
                    var input = arguments[0], val = arguments[1];
                    var setter = Object.getOwnPropertyDescriptor(
                        window.HTMLInputElement.prototype, 'value').set;
                    setter.call(input, '');
                    input.dispatchEvent(new Event('input', {bubbles: true}));
                    for (var i=1; i<=val.length; i++) {
                        setter.call(input, val.slice(0, i));
                        input.dispatchEvent(new Event('input', {bubbles: true}));
                    }
                    input.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', bubbles:true}));
                """, inp, did)
        deadline = time.time() + timeout
        best = None
        captcha_extended = False
        while time.time() < deadline:
            # 验证码检测：提示用户去浏览器完成；同一段验证码只延长一次等待
            if cap.detect_captcha(driver):
                if not captcha_extended:
                    deadline += 30
                    captcha_extended = True
            elif captcha_extended:
                cap.clear_captcha()
                captcha_extended = False
            for item in cap.drain_captured(driver):
                url = item.get("url", "")
                if "search/sug" not in url:
                    continue  # 短抖音号只认 sug 联想接口
                uid = find_sec_uid(item.get("data") or {}, did)
                if uid:
                    best = uid
                    if found_exact(item.get("data") or {}, did):
                        return uid
            if best:
                time.sleep(1.0)
                continue
            time.sleep(1.0)
        return best
    finally:
        if driver:
            try:
                driver.quit()
            except Exception:
                pass
        cap.clear_captcha()


def found_exact(data, target: str) -> bool:
    """判断是否找到抖音号精确匹配。"""
    target = target.strip().lower().lstrip("@")

    def walk(o):
        if isinstance(o, dict):
            # 只认账号ID字段，不把昵称当抖音号
            for key in ("rich_sug_short_id", "unique_id", "short_id", "sug_short_id"):
                v = o.get(key)
                if v and str(v).strip().lstrip("@").lower() == target:
                    return True
            for v in o.values():
                if walk(v):
                    return True
        elif isinstance(o, list):
            for v in o[:50]:
                if walk(v):
                    return True
        return False

    return walk(data)


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("用法: python douyin_resolve.py <抖音号>")
        raise SystemExit(1)
    uid = resolve_douyin_id(sys.argv[1])
    print("sec_uid:", uid or "未找到")
