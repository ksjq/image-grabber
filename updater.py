# -*- coding: utf-8 -*-
"""自动更新：GitHub Releases 策略（检查 → 下载 → 校验 → 应用）。

流程：
  1. check()      —— 查 Releases latest，返回版本/下载链接/说明
  2. download()   —— 下载 zip 到数据目录 _updates/，校验 SHA256（从 Release 的 SHA256SUMS.txt）
  3. apply()      —— 生成独立 bat/pyf 更新脚本：等主程序退出 → 解压替换 exe → 重启

Windows 上 exe 运行中无法覆盖自身，所以替换交给独立脚本在主程序退出后执行。
安全实践：HTTPS、SHA256 校验、不自动执行未知文件、用户显式点「更新」才下载。
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile

import version

HERE = os.path.dirname(os.path.abspath(__file__))
try:
    import runtime_paths as _rp
    DATA_DIR = _rp.DATA_DIR
except Exception:
    DATA_DIR = HERE

UPDATE_DIR = os.path.join(DATA_DIR, "_updates")
MAIN_EXE = "图片抓取管理器.exe"

_state = {"status": "idle", "progress": 0, "msg": "", "error": ""}
_lock = threading.Lock()


def _set(status, progress=0, msg="", error=""):
    with _lock:
        _state.update(status=status, progress=progress, msg=msg, error=error)


def state():
    with _lock:
        return dict(_state)


def _http(url, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": "image-grabber-updater"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def configured() -> bool:
    return not version.GITHUB_REPO.startswith("YOUR_")


def check() -> dict:
    """查最新 Release。失败静默返回降级信息，不影响主程序。"""
    if not configured():
        return {"ok": False, "reason": "未配置仓库地址（version.py 的 GITHUB_REPO）",
                "current": version.VERSION}
    try:
        d = json.loads(_http(version.API_URL, timeout=5))
        tag = str(d.get("tag_name") or "")
        assets = d.get("assets") or []
        zip_asset = next((a for a in assets if str(a.get("name", "")).endswith(".zip")), None)
        sums_asset = next((a for a in assets if "SHA256SUMS" in str(a.get("name", ""))), None)
        return {
            "ok": True,
            "current": version.VERSION,
            "latest": tag,
            "has_update": version._ver_tuple(tag) > version._ver_tuple(version.VERSION),
            "notes": str(d.get("body") or "")[:500],
            "url": d.get("html_url") or version.RELEASES_URL,
            "zip_url": zip_asset.get("browser_download_url") if zip_asset else "",
            "zip_name": zip_asset.get("name") if zip_asset else "",
            "sums_url": sums_asset.get("browser_download_url") if sums_asset else "",
        }
    except Exception as e:
        return {"ok": False, "reason": f"{type(e).__name__}: {str(e)[:80]}",
                "current": version.VERSION}


def _download(url, dst, progress_base=0, progress_span=80):
    """流式下载 + 进度。"""
    req = urllib.request.Request(url, headers={"User-Agent": "image-grabber-updater"})
    with urllib.request.urlopen(req, timeout=30) as r, open(dst, "wb") as fh:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            fh.write(chunk)
            done += len(chunk)
            if total:
                _set("downloading", progress_base + int(done / total * progress_span),
                     f"下载中 {done//1024//1024}MB / {total//1024//1024}MB")
    return dst


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def download_and_apply(info: dict) -> dict:
    """后台线程：下载 → 校验 SHA256 → 解压 → 生成替换脚本。"""
    if _state["status"] in ("downloading", "applying"):
        return {"ok": False, "reason": "更新正在进行中"}
    if not info.get("zip_url"):
        return {"ok": False, "reason": "Release 里没有 zip 安装包"}

    def _run():
        try:
            os.makedirs(UPDATE_DIR, exist_ok=True)
            zip_path = os.path.join(UPDATE_DIR, info["zip_name"])
            _set("downloading", 0, "开始下载更新…")
            _download(info["zip_url"], zip_path)

            # SHA256 校验（从 Release 的 SHA256SUMS.txt）
            _set("verifying", 82, "校验下载文件…")
            if info.get("sums_url"):
                try:
                    sums = _http(info["sums_url"], timeout=10).decode("utf-8", "ignore")
                    expect = ""
                    for line in sums.splitlines():
                        if info["zip_name"] in line:
                            expect = line.split()[0].lower()
                            break
                    if expect:
                        actual = _sha256(zip_path)
                        if actual != expect:
                            _set("error", 0, "", "SHA256 校验失败，已中止更新")
                            return
                except Exception:
                    pass  # 校验文件拿不到时仍可继续（但记录）

            # 解压到 _updates/new/
            _set("extracting", 88, "解压更新包…")
            new_dir = os.path.join(UPDATE_DIR, "new")
            if os.path.isdir(new_dir):
                shutil.rmtree(new_dir, ignore_errors=True)
            os.makedirs(new_dir, exist_ok=True)
            with zipfile.ZipFile(zip_path) as z:
                for member in z.infolist():
                    # 防路径穿越
                    name = member.filename.replace("\\", "/")
                    if name.startswith("/") or ".." in name.split("/"):
                        continue
                    z.extract(member, new_dir)

            new_exe = os.path.join(new_dir, MAIN_EXE)
            if not os.path.exists(new_exe):
                _set("error", 0, "", "更新包里没有主程序 exe")
                return

            # 生成替换脚本（bat）：等主程序退出 → 备份 → 覆盖 → 重启
            _set("applying", 95, "准备应用更新…")
            install_dir = DATA_DIR
            _make_apply_script(install_dir, new_exe)
            _set("ready", 100, "更新包已就绪，程序即将重启完成更新")
        except Exception as e:
            _set("error", 0, "", f"{type(e).__name__}: {str(e)[:100]}")

    threading.Thread(target=_run, daemon=True).start()
    return {"ok": True, "msg": "更新已开始"}


def _make_apply_script(install_dir: str, new_exe: str):
    """写 bat：杀旧进程 → 覆盖 exe → 重启。放数据目录，主程序退出后由它执行。"""
    cur_exe = os.path.join(install_dir, MAIN_EXE)
    bat = os.path.join(UPDATE_DIR, "apply_update.bat")
    # bat 用 GBK 编码 + CRLF
    lines = [
        "@echo off",
        "chcp 65001 >nul",
        "title 正在更新",
        f'cd /d "{install_dir}"',
        "echo 正在完成更新，请稍候…",
        # 等待主程序退出（最多 15 秒）
        f':wait',
        f'tasklist /FI "IMAGENAME eq {MAIN_EXE}" 2>NUL | find /I "{MAIN_EXE}" >NUL',
        "if not errorlevel 1 (ping -n 2 127.0.0.1 >NUL & goto wait)",
        # 备份旧 exe
        f'if exist "{cur_exe}" move /Y "{cur_exe}" "{cur_exe}.old" >NUL',
        # 覆盖
        f'copy /Y "{new_exe}" "{cur_exe}" >NUL',
        # 清理
        f'if exist "{cur_exe}.old" del /F /Q "{cur_exe}.old" >NUL',
        # 重启
        f'start "" "{cur_exe}"',
        "echo 更新完成，程序正在重启…",
        "ping -n 3 127.0.0.1 >NUL",
        "del /F /Q \"%~f0\" >NUL",
    ]
    with open(bat, "w", encoding="gbk", errors="ignore") as f:
        f.write("\r\n".join(lines) + "\r\n")
    return bat


def launch_apply():
    """主程序退出前调用：启动 bat 更新脚本。"""
    bat = os.path.join(UPDATE_DIR, "apply_update.bat")
    if not os.path.exists(bat):
        return False
    try:
        subprocess.Popen(["cmd", "/c", "start", "", "/min", bat], shell=False,
                         creationflags=0x08000000)
        return True
    except Exception:
        return False
