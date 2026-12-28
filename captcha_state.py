# -*- coding: utf-8 -*-
"""验证码状态：采集器检测到验证码时置位，前端轮询后提示用户去浏览器完成。

线程安全（采集在后台线程，查询在 Web 线程）。验证码解决后由采集器清除。
"""
import threading
import time

_lock = threading.Lock()
_state = {
    "needed": False,        # 是否需要用户处理验证码
    "platform": "",         # douyin / kuaishou
    "reason": "",           # 提示文案
    "since": 0,             # 开始时间戳
}


def raise_captcha(platform: str, reason: str = ""):
    """采集器调用：报告需要验证码。

    已经处于「需要验证码」状态时保留最初的起始时间（不重置），这样前端
    「已等待 N 秒」才会真实递增；只更新原因/平台。
    """
    with _lock:
        if not _state["needed"]:
            _state["since"] = time.time()
        _state["needed"] = True
        _state["platform"] = platform
        _state["reason"] = reason or "请在打开的浏览器中完成滑块/短信验证码，完成后程序会自动继续。"


def clear_captcha():
    """采集器调用：验证码已通过，清除状态。"""
    with _lock:
        _state["needed"] = False
        _state["platform"] = ""
        _state["reason"] = ""
        _state["since"] = 0


def get_state() -> dict:
    """前端轮询调用。"""
    with _lock:
        d = dict(_state)
    d["waiting_sec"] = int(time.time() - d["since"]) if d["since"] else 0
    return d
