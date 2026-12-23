# -*- coding: utf-8 -*-
"""桌面独立窗口模式：后台起 Web 服务 + Chromium 系浏览器应用模式窗口。

- 单实例：同一时间只允许一个程序实例，重复双击只聚焦已有窗口，不开第二个
- 浏览器不写死 Edge：自动探测 Edge / Chrome / Chromium / Brave 任一（见 browser_env.py）
  - 一个 Chromium 系都没装 → 不报错退出，改用系统默认浏览器打开界面，服务保持运行
- 关窗退出：用 CDP 检测窗口是否真关闭（Chromium 常把 URL 交给已有实例导致 Popen 早退，
  不能只靠 poll() 判断，否则会误杀服务）
- 保留现有 HTML/JS 前端，无需重写成 Qt
"""
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request

import browser_env

_browser_proc = None
_server = None
_LOCK_FILE = None


def _prepare_profile(profile: str):
    try:
        os.makedirs(os.path.join(profile, "Default"), exist_ok=True)
        prefs = {
            "sync": {"requested": False, "initial_sync_feature_flags": 0},
            "signin": {"allowed": False, "allowed_on_next_startup": False},
            "profile": {"signin": {"allowed": False}},
            "browser": {"show_home_button": False},
        }
        pfile = os.path.join(profile, "Default", "Preferences")
        if not os.path.exists(pfile):
            with open(pfile, "w", encoding="utf-8") as fh:
                json.dump(prefs, fh)
        fr = os.path.join(profile, "First Run")
        if not os.path.exists(fr):
            with open(fr, "wb") as fh:
                fh.write(b"")
    except Exception as e:
        print(f"[桌面模式] profile 预处理跳过: {e}")


def _no_chromium_notice():
    """没有检测到 Chromium 系浏览器时的提示（不退出程序）。"""
    msg = browser_env.NO_CHROMIUM_HINT
    print("[桌面模式] 提示: " + msg.replace("\n", " "))
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk(); root.withdraw()
        messagebox.showwarning("未检测到 Chromium 系浏览器", msg)
        root.destroy()
    except Exception:
        pass


def _port_open(port: int, host: str = "127.0.0.1") -> bool:
    """端口是否已被监听（判断是否有实例在跑）。"""
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except Exception:
        return False


def _acquire_lock(data_dir: str, port: int = 0) -> bool:
    """单实例锁：拿到返回 True；已有实例返回 False。端口另存 .app.port（不锁定，可读）。

    Windows 用 msvcrt 文件锁，POSIX 用 fcntl.flock（进程退出自动释放）。
    """
    global _LOCK_FILE
    lock = os.path.join(data_dir, ".app.lock")
    try:
        if os.name == "nt":
            import msvcrt  # Windows 文件锁
            fh = open(lock, "a+")
            fh.seek(0)
            try:
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                _LOCK_FILE = fh
                _write_port(data_dir, port)
                return True
            except OSError:
                fh.close()
                return False
        else:
            import fcntl  # POSIX 文件锁
            fh = open(lock, "a+")
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                _LOCK_FILE = fh
                _write_port(data_dir, port)
                return True
            except OSError:
                fh.close()
                return False
    except Exception:
        return True


def _write_port(data_dir: str, port: int):
    """写实际端口到独立文件（不锁定）。"""
    try:
        with open(os.path.join(data_dir, ".app.port"), "w", encoding="utf-8") as fh:
            fh.write(str(port))
    except Exception:
        pass


def _read_lock_port(data_dir: str) -> int:
    """读取已运行实例的实际端口。"""
    try:
        return int(open(os.path.join(data_dir, ".app.port"), encoding="utf-8").read().strip())
    except Exception:
        return 0


def _release_lock(data_dir: str = ""):
    """释放单实例锁，并清掉端口文件（进程退出时调用）。"""
    global _LOCK_FILE
    try:
        if _LOCK_FILE:
            if os.name == "nt":
                import msvcrt
                _LOCK_FILE.seek(0)
                try:
                    msvcrt.locking(_LOCK_FILE.fileno(), msvcrt.LK_UNLCK, 1)
                except Exception:
                    pass
            else:
                import fcntl
                try:
                    fcntl.flock(_LOCK_FILE.fileno(), fcntl.LOCK_UN)
                except Exception:
                    pass
            try:
                _LOCK_FILE.close()
            except Exception:
                pass
            _LOCK_FILE = None
    except Exception:
        pass
    if data_dir:
        try:
            p = os.path.join(data_dir, ".app.port")
            if os.path.exists(p):
                os.remove(p)
        except Exception:
            pass


def _free_port() -> int:
    """找一个空闲的本地端口（CDP 调试端口，避免固定端口被占导致关窗检测失效）。"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            return int(s.getsockname()[1])
    except Exception:
        return 19222


def _window_profile() -> str:
    """独立窗口的浏览器 profile 目录（按浏览器分目录，避免互相重置）。"""
    return browser_env.profile_dir("_app_window_profile")


def _focus_existing(port: int):
    """已有实例：再打开一次同一 URL（会聚焦已有窗口），然后退出。"""
    url = f"http://127.0.0.1:{port}/"
    proc, b = browser_env.launch_app_window(url, _window_profile(), _free_port())
    if not b:
        browser_env.open_default_browser(url)


def _cdp_window_alive(debug_port: int) -> bool:
    """通过 CDP 判断该浏览器实例是否还有页面（窗口）。"""
    try:
        d = json.loads(urllib.request.urlopen(
            f"http://127.0.0.1:{debug_port}/json/list", timeout=1).read())
        # 只要还有 app 页面就认为窗口活着
        return any(p.get("type") == "page" for p in d)
    except Exception:
        return False


def _keep_serving(data_dir: str):
    """没有独立窗口时（系统浏览器回退）：服务保持运行，等用户从界面退出。

    macOS 的 .app 没有控制台，Ctrl+C 不可用，所以界面里提供了「退出程序」按钮
    （调用 /api/shutdown）。
    """
    print("[桌面模式] 服务保持运行中（可在界面右上角点「退出程序」结束）")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            _server.shutdown()
        except Exception:
            pass
        _release_lock(data_dir)
        print("[桌面模式] 服务已停止")


def run(flask_app, host: str, port: int, data_dir: str):
    """阻塞运行：单实例检查 → 起服务 → 开独立窗口 → 等窗口关闭 → 退出。"""
    global _browser_proc, _server

    browser = browser_env.detect()

    # 先拿单实例锁：拿不到说明本程序已在跑 → 读它记录的实际端口并聚焦
    if not _acquire_lock(data_dir, port):
        running_port = _read_lock_port(data_dir) or port
        _focus_existing(running_port)
        return

    # 拿到锁 = 没有本程序实例。此时端口被占只能是别的程序 → 自动换端口
    from werkzeug.serving import make_server
    if _port_open(port, host):
        print(f"[桌面模式] 端口 {port} 被其它程序占用，自动寻找可用端口…")
        for candidate in range(port + 1, port + 21):
            if not _port_open(candidate, host):
                port = candidate
                break
        else:
            print("[桌面模式] 连续端口都被占用，启动失败")
            _release_lock(data_dir)
            return
        print(f"[桌面模式] 改用端口 {port}")

    try:
        _server = make_server(host, port, flask_app, threaded=True)
    except OSError as e:
        print(f"[桌面模式] 端口 {port} 绑定失败: {e}")
        _release_lock(data_dir)
        return
    threading.Thread(target=_server.serve_forever, daemon=True).start()
    # 端口可能已换，更新端口文件供下次双击聚焦
    _write_port(data_dir, port)

    url = f"http://{host}:{port}/"
    print(f"[桌面模式] 服务已启动 {url}")

    profile = _window_profile()
    try:
        os.makedirs(profile, exist_ok=True)
    except Exception:
        profile = os.path.join(data_dir, "_app_win")
    _prepare_profile(profile)

    # 没有 Chromium 系浏览器：不报错退出，改用系统默认浏览器打开，界面照常可用
    if not browser or not browser.get("path"):
        browser_env.set_mode("default")
        _no_chromium_notice()
        browser_env.open_default_browser(url)
        _keep_serving(data_dir)
        return

    # CDP 调试端口：动态挑一个空闲端口（固定端口被占会导致关窗检测失效）
    debug_port = _free_port()
    proc, b = browser_env.launch_app_window(url, profile, debug_port)
    if not proc:
        browser_env.set_mode("default")
        print("[桌面模式] 启动窗口失败: 回退到系统默认浏览器")
        browser_env.open_default_browser(url)
        _keep_serving(data_dir)
        return

    browser_env.set_mode("app")
    _browser_proc = proc
    print(f"[桌面模式] 已打开独立窗口（{b.get('name') or '浏览器'}）")

    # 等窗口关闭：先给 CDP 端口时间起来；再同时看 CDP 页面 + 进程
    # 关键：Popen 进程常早退（URL 交给已有实例），不能只看 poll()，否则误杀服务
    cdp_ready = False
    grace = time.time() + 15
    while time.time() < grace:
        if _cdp_window_alive(debug_port):
            cdp_ready = True
            break
        time.sleep(0.5)

    if cdp_ready:
        # CDP 可用：以"页面是否还在"为准
        while _cdp_window_alive(debug_port):
            time.sleep(1.0)
    else:
        # CDP 不可用：进程常驻才算数；Popen 早退也保持服务常驻（不自杀）
        while _browser_proc.poll() is None:
            time.sleep(1.0)
        print("[桌面模式] 浏览器进程已退出，保持服务常驻（可手动关闭）")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass

    try:
        _browser_proc.terminate()
    except Exception:
        pass
    try:
        _server.shutdown()
    except Exception:
        pass
    _release_lock(data_dir)
    print("[桌面模式] 窗口已关闭，程序退出")
