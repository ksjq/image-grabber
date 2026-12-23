#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""博主批量采集 - 平台登录（抖音/快手）

方案B：用持久化浏览器 profile 保存登录态，采集器复用该 profile 打开博主主页，
滚动拦截官方作品接口拿视频列表。cookie 只存在本地 _browser_profile/。

浏览器不写死 Edge：自动探测 Edge / Chrome / Chromium / Brave 任一 Chromium 系
（见 browser_env.py），可用 IMG_BROWSER_PATH 手动指定。

用法：
    python creator_login.py douyin    # 打开浏览器登录抖音
    python creator_login.py kuaishou  # 打开浏览器登录快手

登录后 profile 会保留，采集器直接用；登录态过期后重跑本脚本即可。
"""
import os
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass

import browser_env
import runtime_paths as _rp
HERE = _rp.DATA_DIR
TIMEOUT_SEC = 300  # 5 分钟，够扫码/登录


def profile_dir() -> str:
    """浏览器 profile 目录（按浏览器分目录；Edge 沿用旧目录保住老用户登录态）。"""
    return browser_env.profile_dir("_browser_profile")

PLATFORMS = {
    "douyin": {"name": "抖音", "url": "https://www.douyin.com/",
               "check": "document.cookie.includes('sessionid') || document.cookie.includes('ttwid')"},
    "kuaishou": {"name": "快手", "url": "https://www.kuaishou.com/",
                 "check": "document.cookie.includes('userId') || document.cookie.includes('kuaishou.api_st')"},
}


def profile_ready(platform: str) -> bool:
    """检查该平台的 profile 是否已经登录过（有 Cookies 文件）。"""
    # 新版 Chromium 把 Cookies 放在 Default/Network/，兼容旧版 Default/
    for rel in (("Default", "Network", "Cookies"), ("Default", "Cookies")):
        ck = os.path.join(profile_dir(), *rel)
        if os.path.exists(ck) and os.path.getsize(ck) > 0:
            return True
    return False


LAST_ERROR = ""


def run_login(key: str) -> int:
    """执行登录流程（供命令行和封装版 API 共用）。"""
    global LAST_ERROR
    LAST_ERROR = ""
    key = str(key or "").lower()
    if key not in PLATFORMS:
        print(f"不支持的平台: {key}")
        return 1
    cfg = PLATFORMS[key]

    try:
        browser = browser_env.require_browser("辅助登录")
    except browser_env.BrowserUnavailable as e:
        LAST_ERROR = str(e)[:400]
        print(LAST_ERROR)
        return 1

    profile = profile_dir()
    os.makedirs(profile, exist_ok=True)
    options = browser_env.make_options(profile=profile, args=["--start-maximized"])

    print("=" * 60)
    print(f"{cfg['name']} 登录 - 博主批量采集")
    print("=" * 60)
    print(f"即将打开 {browser.get('name') or '浏览器'}，请在页面中登录{cfg['name']}（扫码/密码均可）。")
    print("登录成功后直接关掉浏览器窗口即可，profile 会自动保存。")
    print(f"最长等待 {TIMEOUT_SEC // 60} 分钟；超时不影响已保存的登录态。")
    print("-" * 60)

    driver = None
    cancelled = False
    logged_ok = False
    try:
        driver = browser_env.make_driver(options=options)
        driver.get(cfg["url"])
        deadline = time.time() + TIMEOUT_SEC
        last_tick = 0
        while time.time() < deadline:
            try:
                logged = driver.execute_script("return " + cfg["check"])
            except Exception as exc:
                if browser_env.is_browser_closed(exc):
                    # 用户把登录窗口关了 → 立刻结束，别空转到超时
                    cancelled = True
                    break
                logged = False
            tick = int(time.time() - deadline + TIMEOUT_SEC)
            if tick // 15 != last_tick // 15:
                print(f"  等待登录... 剩余约 {(deadline-time.time())/60:.1f} 分钟", flush=True)
                last_tick = tick
            if logged:
                print(f"✓ 检测到{cfg['name']}登录态，profile 已保存。", flush=True)
                # 给 cookie 持久化一点时间
                time.sleep(2)
                logged_ok = True
                break
            time.sleep(2)
        else:
            print("等待超时。如果已登录，登录态通常也已保存，可直接试采集。", flush=True)
    except Exception as exc:
        # 失败原因要留给上层展示（封装版没有 stdout，print 是看不见的）
        if browser_env.is_browser_closed(exc):
            cancelled = True
            LAST_ERROR = "登录窗口已关闭，本次登录已取消（可直接再点一次「辅助登录」）"
            print(LAST_ERROR)
        else:
            LAST_ERROR = (str(exc)[:500] if isinstance(exc, browser_env.BrowserLaunchError)
                          else f"{type(exc).__name__}: {str(exc)[:300]}")
            print(f"浏览器启动/运行失败: {LAST_ERROR}")
            raise
    finally:
        if driver:
            try:
                driver.quit()
            except Exception:
                pass
    if logged_ok:
        print(f"\n完成。采集器会复用 profile: {profile}")
        return browser_env.LOGIN_OK
    if cancelled:
        LAST_ERROR = "登录窗口已关闭，本次登录已取消（可直接再点一次「辅助登录」）"
    else:
        LAST_ERROR = "等待超时，未检测到登录（浏览器已关闭，可直接再点一次「辅助登录」）"
    hints = browser_env.login_risk_hints()
    if hints:
        LAST_ERROR += "\n扫码没成功的话排查一下：" + "；".join(hints[:2])
    print(LAST_ERROR)
    return browser_env.LOGIN_CANCELLED if cancelled else browser_env.LOGIN_TIMEOUT


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1].lower() not in PLATFORMS:
        print("用法: python creator_login.py douyin|kuaishou")
        return 1
    return run_login(sys.argv[1])


if __name__ == "__main__":
    raise SystemExit(main())
