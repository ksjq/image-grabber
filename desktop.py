# -*- coding: utf-8 -*-
"""桌面独立窗口模式：后台起 Web 服务 + Edge 应用模式窗口。

- 单实例：同一时间只允许一个程序实例，重复双击只聚焦已有窗口，不开第二个
- 显式使用 Microsoft Edge；未检测到则明确报错退出
- 关窗退出：用 CDP 检测窗口是否真关闭（Edge 常把 URL 交给已有实例导致 Popen 早退，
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

_edge_proc = None
_server = None
_LOCK_FILE = None


def find_edge() -> str:
    candidates = []
    pf = os.environ.get("PROGRAMFILES(X86)", "")
    pf2 = os.environ.get("PROGRAMFILES", "")
    la = os.environ.get("LOCALAPPDATA", "")
    if pf:
        candidates.append(os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"))
    if pf2:
        candidates.append(os.path.join(pf2, "Microsoft", "Edge", "Application", "msedge.exe"))
    if la:
        candidates.append(os.path.join(la, "Microsoft", "Edge", "Application", "msedge.exe"))
    for c in candidates:
        if c and os.path.exists(c):
            return c
    try:
        import shutil
        p = shutil.which("msedge") or ""
        return p if p and os.path.exists(p) else ""
    except Exception:
        return ""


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


def _no_edge_error():
    msg = ("未检测到 Microsoft Edge 浏览器。\n\n"
           "本程序需要 Edge 来显示独立窗口。请先安装 Microsoft Edge，然后重试。")
    print("[桌面模式] 错误: " + msg.replace("\n", " "))
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk(); root.withdraw()
        messagebox.showerror("缺少 Microsoft Edge", msg)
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
    """单实例锁：拿到返回 True；已有实例返回 False。端口另存 .app.port（不锁定，可读）。"""
    global _LOCK_FILE
    lock = os.path.join(data_dir, ".app.lock")
    try:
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
    except ImportError:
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


def _release_lock():
    try:
        import msvcrt
        if _LOCK_FILE:
            _LOCK_FILE.seek(0)
            msvcrt.locking(_LOCK_FILE.fileno(), msvcrt.LK_UNLCK, 1)
            _LOCK_FILE.close()
    except Exception:
        pass


def _focus_existing(port: int):
    """已有实例：用 Edge 再开一次同一 URL（会聚焦已有标签/窗口），然后退出。"""
    edge = find_edge()
    if edge:
        try:
            subprocess.Popen([edge, f"--app=http://127.0.0.1:{port}/",
                              "--no-first-run", "--no-default-browser-check"])
        except Exception:
            pass
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk(); root.withdraw()
        messagebox.showinfo("已在运行", "程序已经在运行，已为你打开窗口。")
        root.destroy()
    except Exception:
        pass


def _cdp_window_alive(debug_port: int) -> bool:
    """通过 CDP 判断该 Edge 实例是否还有页面（窗口）。"""
    try:
        d = json.loads(urllib.request.urlopen(
            f"http://127.0.0.1:{debug_port}/json/list", timeout=1).read())
        # 只要还有 app 页面就认为窗口活着
        return any(p.get("type") == "page" for p in d)
    except Exception:
        return False


def run(flask_app, host: str, port: int, data_dir: str):
    """阻塞运行：单实例检查 → 起服务 → 开 Edge 窗口 → 等窗口关闭 → 退出。"""
    global _edge_proc, _server

    edge = find_edge()
    if not edge:
        _no_edge_error()
        return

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
            _release_lock()
            return
        print(f"[桌面模式] 改用端口 {port}")

    try:
        _server = make_server(host, port, flask_app, threaded=True)
    except OSError as e:
        print(f"[桌面模式] 端口 {port} 绑定失败: {e}")
        _release_lock()
        return
    threading.Thread(target=_server.serve_forever, daemon=True).start()
    # 端口可能已换，更新端口文件供下次双击聚焦
    _write_port(data_dir, port)

    url = f"http://{host}:{port}/"
    print(f"[桌面模式] 服务已启动 {url}")

    profile = os.path.join(data_dir, "_app_window_profile")
    try:
        os.makedirs(profile, exist_ok=True)
    except Exception:
        profile = os.path.join(data_dir, "_app_win")
    _prepare_profile(profile)

    # 固定调试端口：单实例下不会冲突，用于可靠判断窗口是否关闭
    debug_port = 19222
    args = [
        edge,
        f"--app={url}",
        f"--user-data-dir={profile}",
        f"--remote-debugging-port={debug_port}",
        "--window-size=1360,860",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-sync",
        "--disable-signin-promo",
        "--disable-features=Translate,msEdgeSplitScreen,msEdgeSigninPromo,"
        "msEdgeSyncPromo,SigninInterceptBubble,EdgeSigninInProduct",
    ]
    try:
        _edge_proc = subprocess.Popen(args)
        print("[桌面模式] 已打开独立窗口（Edge）")
    except Exception as e:
        print(f"[桌面模式] 启动窗口失败: {e}")
        _no_edge_error()
        return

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
        while _edge_proc.poll() is None:
            time.sleep(1.0)
        print("[桌面模式] Edge 进程已退出，保持服务常驻（可手动关闭）")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass

    try:
        _edge_proc.terminate()
    except Exception:
        pass
    try:
        _server.shutdown()
    except Exception:
        pass
    _release_lock()
    print("[桌面模式] 窗口已关闭，程序退出")
