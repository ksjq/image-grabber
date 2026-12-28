#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pixiv 登录 Cookie 自动获取脚本（源码版「P站搜索」用）。

用法：
    python login_pixiv.py
    python login_pixiv.py --proxy http://127.0.0.1:7890   # 强制给登录浏览器指定代理
    python login_pixiv.py --timeout 300                   # 自定义等待秒数（默认 240）

流程：
    1. 用本机 Chromium 系浏览器（Edge / Chrome / Chromium / Brave 任一）打开临时配置窗口
       （不影响你日常浏览器里的书签/密码/登录态）
    2. 你在窗口里正常登录 Pixiv（账号密码 / 第三方登录 / 人机验证都可以）
    3. 脚本每 2 秒检查 pixiv.net 的 PHPSESSID（登录后的格式为「数字_随机串」），
       并用同源接口 /ajax/my_profile 校验登录态
    4. 成功后把 PHPSESSID 写入 api_keys.json 的 pixiv_cookie，并关闭浏览器
    5. 「P站搜索」立即生效；R-18 / 仅登录可见作品也能搜索和保存

说明：
    - Cookie 只保存在本机 api_keys.json，不上传任何地方；它等同于账号凭证，请勿公开或截图
    - 登录窗口被关掉 → 取消（退出码 2）；等待超时 → 超时（退出码 3）
    - 需要能访问 Pixiv：请先开梯子（系统代理），或加 --proxy 指定代理
    - 登录过期后重新运行本脚本即可更新
"""
import argparse
import os
import re
import sys
import time

# Windows 终端（GBK 代码页）下强制 UTF-8 输出，避免中文乱码/崩溃
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import browser_env
import pixiv_api

TIMEOUT_SEC = 240
LAST_ERROR = ""
# 登录后的 PHPSESSID 形如 12345678_AbCdEf...（数字_随机串）；未登录的匿名 Cookie 没有「数字_」前缀
PHPSESSID_RE = re.compile(r"^\d+_[A-Za-z0-9_-]+$")


def looks_logged_in(value: str) -> bool:
    """登录后的 PHPSESSID 以「数字_」开头；用格式先过滤掉匿名 Cookie。"""
    return bool(PHPSESSID_RE.match(str(value or "").strip()))


def find_phpsessid(cookies: list) -> str:
    """从 selenium cookie 列表里取 pixiv 域下的 PHPSESSID。"""
    for c in cookies or []:
        if c.get("name") == "PHPSESSID" and c.get("value"):
            dom = str(c.get("domain") or "")
            if "pixiv" in dom or not dom:
                return str(c["value"])
    return ""


def verify_login_in_page(driver):
    """在已打开的 Pixiv 页面里用同源请求 /ajax/my_profile 校验登录态。

    返回 True=已登录，False=未登录，None=无法判断（页面不在 www.pixiv.net 或请求失败）。
    """
    js = """
    const done = arguments[arguments.length - 1];
    fetch('/ajax/my_profile', {credentials: 'include', headers: {'Accept': 'application/json'}})
      .then(r => r.json()).then(j => done({ok: true, error: !!j.error}))
      .catch(e => done({ok: false, err: String(e)}));
    """
    try:
        res = driver.execute_async_script(js)
    except Exception:
        return None
    if not isinstance(res, dict) or not res.get("ok"):
        return None
    return not res.get("error")


def save_cookie(phpsessid: str) -> bool:
    r = pixiv_api.set_cookie(phpsessid)
    return bool(r.get("ok"))


def main(argv=None) -> int:
    global LAST_ERROR
    LAST_ERROR = ""
    ap = argparse.ArgumentParser(description="Pixiv 登录 Cookie 自动获取（PHPSESSID → api_keys.json）")
    ap.add_argument("--proxy", default="", help="给登录浏览器指定代理，如 http://127.0.0.1:7890（默认用系统代理）")
    ap.add_argument("--timeout", type=int, default=TIMEOUT_SEC, help="等待登录秒数（默认 240）")
    ap.add_argument("--url", default="https://www.pixiv.net/", help="打开的页面（默认 Pixiv 首页）")
    args = ap.parse_args(argv)

    try:
        browser = browser_env.require_browser("Pixiv 登录")
    except browser_env.BrowserUnavailable as e:
        LAST_ERROR = str(e)[:400]
        print(LAST_ERROR)
        return browser_env.LOGIN_FAILED

    print("=" * 60)
    print("Pixiv 登录 Cookie 自动获取（PHPSESSID）")
    print("=" * 60)
    print(f"即将打开 {browser.get('name') or '浏览器'} 临时窗口，请在页面里登录 Pixiv（账号密码 / 第三方 / 验证码均可）。")
    print(f"脚本会自动检测登录状态，最长等待 {args.timeout} 秒；登录成功后自动保存并关闭窗口。")
    if args.proxy:
        print(f"浏览器代理：{args.proxy}")
    else:
        try:
            if not browser_env.system_proxy_info().get("enabled"):
                print("提示：未检测到系统代理；如果打不开 Pixiv，请先开梯子（系统代理）或加 --proxy http://127.0.0.1:端口")
        except Exception:
            pass
    print("-" * 60)

    extra_args = ["--start-maximized"]
    if args.proxy:
        extra_args.append(f"--proxy-server={args.proxy}")
    options = browser_env.make_options(args=extra_args)

    driver = None
    try:
        driver = browser_env.make_driver(options=options)
        driver.get(args.url)
        print("浏览器已打开，请在窗口中登录 Pixiv…")
        print("（登录成功后脚本会自动检测并保存，无需手动操作）")

        deadline = time.time() + max(30, int(args.timeout))
        last_tick = -1
        last_check = 0.0
        verify_fails = 0
        while time.time() < deadline:
            time.sleep(2)
            remaining = int(deadline - time.time())
            if remaining // 30 != last_tick:
                last_tick = remaining // 30
                print(f"  等待登录… 剩余约 {remaining // 60} 分 {remaining % 60} 秒", flush=True)
            try:
                cookies = driver.get_cookies()
            except Exception as exc:
                if browser_env.is_browser_closed(exc):
                    LAST_ERROR = "登录窗口已关闭，本次登录已取消（可重新运行本脚本或点「自动登录获取 Cookie」）"
                    print(LAST_ERROR)
                    return browser_env.LOGIN_CANCELLED
                continue  # 页面跳转中，稍后重试
            sid = find_phpsessid(cookies)
            if not sid or not looks_logged_in(sid):
                verify_fails = 0
                continue
            # 格式符合登录后特征：再做一次同源接口校验（最多每 4 秒一次，避免频繁请求）
            now = time.time()
            if now - last_check >= 4:
                last_check = now
                verified = verify_login_in_page(driver)
                if verified is False:
                    verify_fails += 1
                    if verify_fails < 3:
                        continue  # 刚登录还没完全落态，继续等
                else:
                    verify_fails = 0
            if not save_cookie(sid):
                LAST_ERROR = "保存失败：请检查 api_keys.json 是否可写"
                print(LAST_ERROR)
                return browser_env.LOGIN_FAILED
            uid = sid.split("_", 1)[0]
            print("-" * 60)
            print("✅ 登录成功！PHPSESSID 已保存到 api_keys.json（pixiv_cookie）")
            print(f"   账号 UID：{uid}（Cookie 只保存在本机，请勿公开或截图）")
            print("   现在回到「P站搜索」直接搜 PID 即可，R-18 / 仅登录可见作品也能查。")
            return browser_env.LOGIN_OK
        LAST_ERROR = "等待超时，未检测到 Pixiv 登录（未修改任何文件）"
        print("-" * 60)
        print("⏰ " + LAST_ERROR)
        return browser_env.LOGIN_TIMEOUT
    except Exception as exc:
        LAST_ERROR = (str(exc)[:500] if isinstance(exc, browser_env.BrowserLaunchError)
                      else f"{type(exc).__name__}: {str(exc)[:300]}")
        print(f"浏览器启动/运行失败: {LAST_ERROR}")
        print("如果提示找不到 WebDriver，请确认浏览器已安装且为最新版本（Chrome / Edge / Chromium / Brave 任一即可）。")
        return browser_env.LOGIN_FAILED
    finally:
        if driver:
            try:
                driver.quit()
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(main())
