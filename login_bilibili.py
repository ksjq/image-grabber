#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B站登录 cookie 自动提取脚本（可选执行，不登录也能用本项目其它功能）

用法：
    双击 run_bili_login.bat  或  python login_bilibili.py

流程：
    1. 用本机 Chromium 系浏览器（Edge / Chrome / Chromium / Brave 任一）打开 B站登录页
    2. 用户在浏览器里手动登录（扫码 / 账号密码 / 手机验证码都行）
    3. 脚本每 2 秒检测一次 SESSDATA cookie，检测到即登录成功
    4. 自动提取完整 cookie 串，写入 api_keys.json 的 bilibili_cookie
    5. 关闭浏览器并提示完成

说明：
    - 不登录也能用本项目其它图源；本脚本只为提升 B站两源（bilibili / bili_dynamic）成功率
    - cookie 只保存在本地 api_keys.json，不会上传任何地方
    - 有 3 分钟超时；超时自动退出，不影响任何文件
    - 登录态过期后重新跑本脚本即可更新
"""
import json
import os
import sys
import time

# Windows 终端（cmd/GBK 代码页）下强制 UTF-8 输出，避免中文和 emoji 乱码/崩溃
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass

import browser_env
import runtime_paths as _rp
HERE = _rp.DATA_DIR
KEYS_PATH = _rp.data_path("api_keys.json")
TIMEOUT_SEC = 180  # 3 分钟

# 需要提取的 cookie 字段（B站 API 关键凭证）
WANTED = ("SESSDATA", "bili_jct", "buvid3", "buvid4", "DedeUserID", "sid")


def save_cookie(cookie_str: str) -> bool:
    """把 cookie 串写入 api_keys.json 的 bilibili_cookie 字段。"""
    try:
        with open(KEYS_PATH, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
    except (OSError, ValueError):
        cfg = {}
    cfg["bilibili_cookie"] = cookie_str
    with open(KEYS_PATH, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, ensure_ascii=False, indent=2)
    return True


def build_cookie_string(cookies: list) -> str:
    """从 selenium cookie 列表拼出 'k=v; k2=v2' 格式，只保留关键字段。"""
    wanted = {c["name"]: c["value"] for c in cookies if c["name"] in WANTED}
    return "; ".join(f"{k}={v}" for k, v in wanted.items())


LAST_ERROR = ""


def main() -> int:
    global LAST_ERROR
    LAST_ERROR = ""
    try:
        browser = browser_env.require_browser("B站辅助登录")
    except browser_env.BrowserUnavailable as e:
        LAST_ERROR = str(e)[:400]
        print(LAST_ERROR)
        return 1

    print("=" * 60)
    print("B站登录 Cookie 自动提取")
    print("=" * 60)
    print(f"即将打开 {browser.get('name') or '浏览器'}，请在页面中登录 B站（扫码/密码均可）。")
    print(f"脚本会自动检测登录状态，最长等待 {TIMEOUT_SEC // 60} 分钟。")
    print("-" * 60)

    # 不指定 profile，用临时 profile，避免影响日常浏览器数据
    options = browser_env.make_options(args=["--start-maximized"])

    driver = None
    try:
        driver = browser_env.make_driver(options=options)
        driver.get("https://www.bilibili.com/")
        print("浏览器已打开。请登录 B站...")
        print("（登录成功后脚本会自动检测并保存，无需手动操作）")

        deadline = time.time() + TIMEOUT_SEC
        last_tick = 0
        while time.time() < deadline:
            time.sleep(2)
            remaining = int(deadline - time.time())
            if remaining // 30 != last_tick:
                last_tick = remaining // 30
                print(f"  等待登录... 剩余约 {remaining // 60}分{remaining % 60}秒", flush=True)

            try:
                cookies = driver.get_cookies()
            except Exception as exc:
                if browser_env.is_browser_closed(exc):
                    # 用户把登录窗口关了 → 立刻结束，别空转到超时
                    LAST_ERROR = "登录窗口已关闭，本次登录已取消（可直接再点一次「辅助登录」）"
                    hints = browser_env.login_risk_hints()
                    if hints:
                        LAST_ERROR += "\n扫码没成功的话排查一下：" + "；".join(hints[:2])
                    print(LAST_ERROR)
                    return browser_env.LOGIN_CANCELLED
                continue  # 页面跳转中，稍后重试
            names = {c["name"] for c in cookies}
            if "SESSDATA" in names:
                cookie_str = build_cookie_string(cookies)
                if save_cookie(cookie_str):
                    print("-" * 60)
                    print("✅ 登录成功！Cookie 已保存到 api_keys.json")
                    print(f"   提取字段: {', '.join(c.split('=')[0] for c in cookie_str.split('; '))}")
                    print("   现在可以在任务表单勾选 B站 相关图源了。")
                    return 0
                else:
                    print("保存失败，请检查 api_keys.json 权限")
                    return 1
        else:
            print("-" * 60)
            print("⏰ 超时，未检测到登录。未修改任何文件。")
            print("提示：可在空闲时重新运行本脚本。")
            return browser_env.LOGIN_TIMEOUT
    except Exception as exc:
        LAST_ERROR = (f"{type(exc).__name__}: {str(exc)[:300]}"
                      if not isinstance(exc, browser_env.BrowserLaunchError)
                      else str(exc)[:500])
        print(f"浏览器启动/运行失败: {LAST_ERROR}")
        print("如果提示找不到 WebDriver，请确认浏览器已安装且为最新版本"
              "（Chrome / Edge / Chromium / Brave 任一即可）。")
        return 1
    finally:
        if driver:
            try:
                driver.quit()
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(main())
