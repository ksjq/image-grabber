# -*- coding: utf-8 -*-
"""登录凭证管理：辅助登录（打开浏览器扫码）+ 手动填入 + 状态 + 清除。

封装版没有 Python 命令行，用户无法自己跑 creator_login.py / login_bilibili.py，
所以把这些能力做成后端 API，前端一键调用。

安全：凭证只存本地（api_keys.json 的 bilibili_cookie / _browser_profile），
不上传任何服务器。风险由用户自行承担（见免责声明）。
"""
import json
import os
import threading
import time

import runtime_paths as _rp

LOGIN_STATE = {}   # platform -> {"status":..., "detail":...}
_state_lock = threading.Lock()


def _config_path():
    return _rp.data_path("api_keys.json")


def status() -> dict:
    """三平台凭证状态。"""
    out = {}
    # B站：api_keys.json 里的 bilibili_cookie
    bili = False
    try:
        cfg = json.load(open(_config_path(), encoding="utf-8"))
        bili = bool(str(cfg.get("bilibili_cookie", "")).strip())
    except Exception:
        pass
    out["bilibili"] = bili

    # 抖音/快手：看 profile 里的关键 cookie 名
    try:
        import browser_env
        import creator_capture as cap
        dirs = browser_env.profile_dirs("_browser_profile")
        out["douyin"] = cap.profile_logged_in_any(dirs, "douyin")
        out["kuaishou"] = cap.profile_logged_in_any(dirs, "kuaishou")
    except Exception:
        out["douyin"] = out["kuaishou"] = False

    with _state_lock:
        for k, v in LOGIN_STATE.items():
            out[k + "_login"] = dict(v)
    return out


def set_cookie(platform: str, cookie: str) -> dict:
    """手动填入 cookie。B站写 api_keys.json；抖音/快手提示需用辅助登录（profile 机制）。"""
    platform = platform.lower()
    cookie = str(cookie or "").strip()
    if not cookie:
        return {"ok": False, "reason": "cookie 为空"}
    if platform == "bilibili":
        try:
            p = _config_path()
            try:
                cfg = json.load(open(p, encoding="utf-8"))
            except Exception:
                cfg = {}
            cfg["bilibili_cookie"] = cookie
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(cfg, fh, ensure_ascii=False, indent=2)
            return {"ok": True, "msg": "B站 Cookie 已保存到本地配置"}
        except Exception as e:
            return {"ok": False, "reason": str(e)[:100]}
    # 抖音/快手：手动 cookie 无法直接塞进浏览器 profile，引导用辅助登录
    return {"ok": False,
            "reason": "抖音/快手需浏览器登录态，请使用「辅助登录」在浏览器中扫码"}


def clear_cookie(platform: str) -> dict:
    """清除凭证。B站清配置字段；抖音/快手清 profile 的 Cookies 文件。"""
    platform = platform.lower()
    if platform == "bilibili":
        try:
            p = _config_path()
            cfg = json.load(open(p, encoding="utf-8"))
            cfg["bilibili_cookie"] = ""
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(cfg, fh, ensure_ascii=False, indent=2)
            return {"ok": True, "msg": "B站 Cookie 已清除"}
        except Exception as e:
            return {"ok": False, "reason": str(e)[:100]}
    if platform in ("douyin", "kuaishou"):
        import browser_env
        removed = 0
        for profile in browser_env.profile_dirs("_browser_profile"):
            for sub in (("Default", "Network", "Cookies"), ("Default", "Cookies")):
                p = os.path.join(profile, *sub)
                if os.path.exists(p):
                    try:
                        os.remove(p)
                        removed += 1
                    except Exception:
                        pass
        return {"ok": True, "msg": f"已清除浏览器登录态（{removed} 个文件），请重新登录"}
    return {"ok": False, "reason": "不支持的平台"}


def login_async(platform: str) -> dict:
    """后台启动辅助登录（打开浏览器让用户扫码）。"""
    platform = platform.lower()
    if platform not in ("bilibili", "douyin", "kuaishou"):
        return {"ok": False, "reason": "不支持的平台"}
    # 没有 Chromium 系浏览器时提前给出可操作提示，不开线程
    try:
        import browser_env
        browser = browser_env.require_browser("辅助登录")
        bname = browser.get("name") or "浏览器"
    except Exception as e:
        return {"ok": False, "reason": str(e)[:300]}
    with _state_lock:
        cur = LOGIN_STATE.get(platform, {})
        if cur.get("status") == "running":
            return {"ok": False,
                    "reason": "该平台登录已在进行中（登录浏览器还开着，"
                              "先把它关掉或等本次结束后再试）"}
        detail = f"正在打开 {bname}，请扫码登录…"
        try:
            import browser_env as _be
            if _be.system_proxy_info().get("enabled"):
                detail += "　⚠ 检测到系统代理已开启，扫码登录建议临时关闭代理（手机需与电脑同一 WiFi）"
        except Exception:
            pass
        LOGIN_STATE[platform] = {"status": "running", "detail": detail}

    def _worker():
        try:
            rc = 0
            detail = ""
            if platform == "bilibili":
                import login_bilibili as lb
                rc = lb.main()
                detail = getattr(lb, "LAST_ERROR", "")
            else:
                import creator_login as cl
                # 直接调内部逻辑，不依赖 sys.argv
                rc = cl.run_login(platform)
                detail = getattr(cl, "LAST_ERROR", "")
            if rc == 2:
                # 用户关掉了登录窗口 → 如实报「已取消」，界面可以马上再点一次
                with _state_lock:
                    LOGIN_STATE[platform] = {
                        "status": "cancelled",
                        "detail": detail or "登录窗口已关闭，本次登录已取消"}
                return
            if rc == 3:
                # 等待超时（窗口可能还开着）→ 与「用户取消」区分开
                with _state_lock:
                    LOGIN_STATE[platform] = {
                        "status": "timeout",
                        "detail": detail or "等待超时，未检测到登录"}
                return
            if rc != 0:
                # 之前失败也报「登录完成」，等于骗用户；这里如实报错
                with _state_lock:
                    LOGIN_STATE[platform] = {
                        "status": "error",
                        "detail": detail or "浏览器启动失败（详情见日志）"}
                return
            with _state_lock:
                LOGIN_STATE[platform] = {"status": "done", "detail": "登录完成"}
        except Exception as e:
            with _state_lock:
                LOGIN_STATE[platform] = {"status": "error", "detail": f"{type(e).__name__}: {str(e)[:300]}"}

    threading.Thread(target=_worker, daemon=True).start()
    return {"ok": True, "msg": f"已启动辅助登录，请在 {bname} 窗口中完成扫码"}
