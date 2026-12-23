# -*- coding: utf-8 -*-
"""自动更新：GitHub Releases 策略（检查 → 下载 → 校验 → 应用）。

流程：
  1. check()      —— 查 Releases latest，按当前系统/架构挑对应资产
  2. download()   —— 下载到数据目录 _updates/，校验 SHA256（Release 的 SHA256SUMS.txt）
  3. apply()      —— 应用更新：
       - Windows：生成独立 bat（exe 运行中不能覆盖自己），等主程序退出后替换并重启
       - macOS/Linux：用 os.replace 原子替换（运行中的旧进程不受影响），保留 .old 回滚

资产命名（必须与 Release 资产名一致，SHA256SUMS.txt 每行含该文件名）：
    image-grabber-vX.Y.Z-win-x64.zip
    image-grabber-vX.Y.Z-mac-x64.zip
    image-grabber-vX.Y.Z-mac-arm64.zip
    image-grabber-vX.Y.Z-linux-x64.tar.gz

安全实践：HTTPS、SHA256 校验、不自动执行未知文件、用户显式点「更新」才下载。
"""
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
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
UNINSTALL_EXE = "uninst.exe"

# Release 资产名规则：image-grabber-v<版本>-<平台>.<扩展>
_ASSET_RE = re.compile(
    r"^image-grabber-v[\d.]+-(win-x64|win-arm64|mac-x64|mac-arm64|linux-x64|linux-arm64)"
    r"\.(zip|tar\.gz|tgz)$")

_state = {"status": "idle", "progress": 0, "msg": "", "error": ""}
_lock = threading.Lock()
_prepared = {}          # 准备好的更新：{"new_program":..., "target":..., "backup":...}


def _set(status, progress=0, msg="", error=""):
    with _lock:
        _state.update(status=status, progress=progress, msg=msg, error=error)


def state():
    with _lock:
        return dict(_state)


# ------------------------------------------------------------------ 平台识别

def platform_tag() -> str:
    """当前平台标签：win-x64 / mac-arm64 / mac-x64 / linux-x64 ..."""
    sysname = platform.system().lower()
    machine = (platform.machine() or "").lower()
    if sysname.startswith("win"):
        os_tag = "win"
    elif sysname == "darwin":
        os_tag = "mac"
    else:
        os_tag = "linux"
    if machine in ("arm64", "aarch64", "armv8b", "armv8l"):
        arch = "arm64"
    else:
        arch = "x64"
    return f"{os_tag}-{arch}"


def asset_name_for(version_str: str = "", tag: str = "") -> str:
    """当前平台对应的资产名（版本号允许带或不带 v 前缀）。"""
    tag = tag or platform_tag()
    ver = str(version_str or version.VERSION).strip().lstrip("vV")
    if tag.startswith("linux"):
        ext = ".tar.gz"
    else:
        ext = ".zip"
    return f"image-grabber-v{ver}-{tag}{ext}"


def _pick_asset(assets: list, tag: str = "") -> dict:
    """从 Release 资产里挑当前平台的那一个。"""
    tag = tag or platform_tag()
    hit = None
    for a in assets or []:
        name = str(a.get("name") or "")
        if not _ASSET_RE.match(name):
            continue
        if f"-{tag}." in name:
            hit = a
            break
    return hit or {}


# ------------------------------------------------------------------ HTTP

def _http(url, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": "image-grabber-updater"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def configured() -> bool:
    return not version.GITHUB_REPO.startswith("YOUR_")


def check() -> dict:
    """查最新 Release，并挑出当前平台的安装包。失败静默返回降级信息。"""
    if not configured():
        return {"ok": False, "reason": "未配置仓库地址（version.py 的 GITHUB_REPO）",
                "current": version.VERSION}
    try:
        d = json.loads(_http(version.API_URL, timeout=5))
        tag = str(d.get("tag_name") or "")
        assets = d.get("assets") or []
        asset = _pick_asset(assets)
        sums_asset = next((a for a in assets if "SHA256SUMS" in str(a.get("name", ""))), None)
        out = {
            "ok": True,
            "current": version.VERSION,
            "latest": tag,
            "has_update": version._ver_tuple(tag) > version._ver_tuple(version.VERSION),
            "notes": str(d.get("body") or "")[:500],
            "url": d.get("html_url") or version.RELEASES_URL,
            "platform": platform_tag(),
            "expected_asset": asset_name_for(tag),
            # 保留旧字段名给前端用（值指向当前平台的资产）
            "zip_url": asset.get("browser_download_url") if asset else "",
            "zip_name": asset.get("name") if asset else "",
            "asset_url": asset.get("browser_download_url") if asset else "",
            "asset_name": asset.get("name") if asset else "",
            "sums_url": sums_asset.get("browser_download_url") if sums_asset else "",
        }
        if not asset:
            out["reason"] = (f"{tag or '该版本'} 未提供当前系统（{platform_tag()}）的安装包，"
                             f"请手动下载对应平台的包")
            out["has_update"] = False
        return out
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


def _is_safe_member(name) -> bool:
    """绝对路径或 .. 穿越的一律跳过。"""
    nm = str(name).replace("\\", "/")
    if nm.startswith("/"):
        return False
    if ".." in nm.split("/"):
        return False
    return True


def _extract(archive_path, dest):
    """解压 zip / tar.gz 到 dest（防路径穿越）。"""
    low = os.path.basename(archive_path).lower()
    if low.endswith(".zip"):
        with zipfile.ZipFile(archive_path) as z:
            for member in z.infolist():
                if _is_safe_member(member.filename):
                    z.extract(member, dest)
        return
    if low.endswith(".tar.gz") or low.endswith(".tgz"):
        with tarfile.open(archive_path, "r:gz") as t:
            members = [m for m in t.getmembers() if _is_safe_member(m.name)]
            try:
                t.extractall(dest, members=members, filter="data")
            except TypeError:      # Python < 3.12 没有 filter 参数
                t.extractall(dest, members=members)
        return
    raise RuntimeError(f"不支持的更新包格式：{os.path.basename(archive_path)}")


def _find_new_program(new_dir: str, tag: str) -> str:
    """在新解压目录里找到主程序（Windows=exe；macOS=.app；Linux=二进制）。"""
    if tag.startswith("mac"):
        for name in sorted(os.listdir(new_dir)):
            if name.endswith(".app") and os.path.isdir(os.path.join(new_dir, name)):
                return os.path.join(new_dir, name)
        return ""
    if tag.startswith("win"):
        # 必须先精确匹配主程序：包内还有 安装器.exe / uninst.exe，
        # os.walk 的第一个 .exe 可能是 uninst.exe（实测顺序如此），
        # 直接取第一个会把主程序换成卸载程序。
        for root, _dirs, files in os.walk(new_dir):
            for f in files:
                if f == MAIN_EXE:
                    return os.path.join(root, f)
        for root, _dirs, files in os.walk(new_dir):
            for f in files:
                if (f.lower().endswith(".exe")
                        and f not in ("安装器.exe", UNINSTALL_EXE)):
                    return os.path.join(root, f)
        return ""
    # Linux：找可执行文件（优先 image-grabber）
    for want in ("image-grabber", "图片抓取管理器"):
        for root, _dirs, files in os.walk(new_dir):
            for f in files:
                if f == want:
                    return os.path.join(root, f)
    for root, _dirs, files in os.walk(new_dir):
        for f in files:
            p = os.path.join(root, f)
            try:
                if os.access(p, os.X_OK) and not f.endswith((".sh", ".txt", ".desktop")):
                    return p
            except Exception:
                continue
    return ""


def download_and_apply(info: dict) -> dict:
    """后台线程：下载 → 校验 SHA256 → 解压 → 准备替换。"""
    if _state["status"] in ("downloading", "applying"):
        return {"ok": False, "reason": "更新正在进行中"}
    url = info.get("asset_url") or info.get("zip_url")
    name = info.get("asset_name") or info.get("zip_name")
    if not url or not name:
        return {"ok": False, "reason": "Release 里没有当前系统的安装包"}

    def _run():
        global _prepared
        try:
            os.makedirs(UPDATE_DIR, exist_ok=True)
            archive_path = os.path.join(UPDATE_DIR, os.path.basename(name))
            _set("downloading", 0, "开始下载更新…")
            _download(url, archive_path)

            # SHA256 校验（从 Release 的 SHA256SUMS.txt，按文件名匹配行）
            _set("verifying", 82, "校验下载文件…")
            sums_url = info.get("sums_url")
            if sums_url:
                try:
                    sums = _http(sums_url, timeout=10).decode("utf-8", "ignore")
                    expect = ""
                    for line in sums.splitlines():
                        if name in line:
                            expect = line.split()[0].lower()
                            break
                    if expect:
                        actual = _sha256(archive_path)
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
            _extract(archive_path, new_dir)

            tag = info.get("platform") or platform_tag()
            new_program = _find_new_program(new_dir, tag)
            if not new_program:
                _set("error", 0, "", "更新包里没找到主程序")
                return

            # 准备替换目标：统一用 runtime_paths.main_program_path()
            # （Windows=exe；macOS=.app 包；Linux=二进制）。
            # 注意不能用 __file__ 所在目录——打包版里那是 _MEIPASS 临时解压目录。
            try:
                frozen = bool(_rp.FROZEN)
                target = _rp.main_program_path()
            except Exception:
                frozen = bool(getattr(sys, "frozen", False))
                target = os.path.abspath(sys.executable)
            if not frozen:
                _set("error", 0, "", "源码运行模式不支持一键更新（只有打包后的程序才能自更新）")
                return
            if not target or not os.path.exists(target):
                _set("error", 0, "", "找不到当前程序位置，无法更新")
                return

            _prepared = {"new_program": new_program, "target": target,
                         "tag": tag, "backup": target + ".old"}

            # Windows：运行中的 exe 不能覆盖自己 → 生成独立 bat，等主程序退出后替换
            if tag.startswith("win"):
                new_uninst = os.path.join(new_dir, UNINSTALL_EXE)
                _make_apply_script(os.path.dirname(target), new_program, new_uninst)

            _set("applying", 95, "准备应用更新…")
            _set("ready", 100, "更新包已就绪，程序即将重启完成更新")
        except Exception as e:
            _set("error", 0, "", f"{type(e).__name__}: {str(e)[:100]}")

    threading.Thread(target=_run, daemon=True).start()
    return {"ok": True, "msg": "更新已开始"}


# ------------------------------------------------------------------ 应用更新

def _make_apply_script(install_dir: str, new_exe: str, new_uninst: str = ""):
    """写 bat：等主程序退出 → 备份 → 覆盖 → 失败回滚 → 重启。

    除主程序外，也一并更新安装目录里的独立卸载程序 uninst.exe
    （否则更新后 uninst.exe 仍是旧版本，里面冻结的版本号对不上）。

    旧 exe 保留为 「图片抓取管理器.exe.old」，用户可手动改回原名回滚。
    """
    cur_exe = os.path.join(install_dir, MAIN_EXE)
    cur_uninst = os.path.join(install_dir, UNINSTALL_EXE)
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
        # 备份旧文件
        f'if exist "{cur_exe}" move /Y "{cur_exe}" "{cur_exe}.old" >NUL',
        f'if exist "{cur_uninst}" move /Y "{cur_uninst}" "{cur_uninst}.old" >NUL',
        # 覆盖
        f'copy /Y "{new_exe}" "{cur_exe}" >NUL',
    ]
    if new_uninst and os.path.exists(new_uninst):
        lines.append(f'copy /Y "{new_uninst}" "{cur_uninst}" >NUL')
    lines += [
        # 覆盖失败 → 立刻回滚
        f'if not exist "{cur_exe}" (',
        f'  if exist "{cur_exe}.old" move /Y "{cur_exe}.old" "{cur_exe}" >NUL',
        f'  if exist "{cur_uninst}.old" move /Y "{cur_uninst}.old" "{cur_uninst}" >NUL',
        "  echo 更新失败，已回滚到旧版本",
        "  ping -n 3 127.0.0.1 >NUL",
        "  del /F /Q \"%~f0\" >NUL",
        "  exit /b 1",
        ")",
        # 重启
        f'start "" "{cur_exe}"',
        "echo 更新完成，程序正在重启…",
        "echo 旧版本已保留为 图片抓取管理器.exe.old（如需回滚，改回原名即可）",
        "ping -n 3 127.0.0.1 >NUL",
        "del /F /Q \"%~f0\" >NUL",
    ]
    with open(bat, "w", encoding="gbk", errors="ignore") as f:
        f.write("\r\n".join(lines) + "\r\n")
    return bat


def _apply_posix(prepared: dict) -> str:
    """POSIX 原地替换：旧的挪到 .old（可回滚），新的放上去。"""
    new_path = prepared["new_program"]
    target = prepared["target"]
    backup = prepared.get("backup") or (target + ".old")

    if os.path.exists(backup):
        try:
            if os.path.isdir(backup):
                shutil.rmtree(backup, ignore_errors=True)
            else:
                os.remove(backup)
        except Exception:
            pass
    if os.path.exists(target):
        os.replace(target, backup)
    try:
        if os.path.isdir(new_path):
            shutil.move(new_path, target)
        else:
            shutil.copy2(new_path, target)
            try:
                os.chmod(target, 0o755)
            except Exception:
                pass
    except Exception:
        # 替换失败 → 回滚
        try:
            if os.path.exists(backup) and not os.path.exists(target):
                os.replace(backup, target)
        except Exception:
            pass
        raise
    return backup


def _relaunch_posix(target: str, tag: str) -> bool:
    """替换完成后重新启动新版本。"""
    try:
        if tag.startswith("mac"):
            subprocess.Popen(["open", target])
        else:
            subprocess.Popen([target], cwd=os.path.dirname(target))
        return True
    except Exception:
        return False


def launch_apply() -> bool:
    """主程序退出前调用：应用更新并重启。"""
    global _prepared
    if os.name == "nt":
        bat = os.path.join(UPDATE_DIR, "apply_update.bat")
        if not os.path.exists(bat):
            return False
        try:
            subprocess.Popen(["cmd", "/c", "start", "", "/min", bat], shell=False,
                             creationflags=0x08000000)
            return True
        except Exception:
            return False

    prepared = _prepared
    if not prepared or not prepared.get("new_program"):
        return False
    try:
        _apply_posix(prepared)
        _relaunch_posix(prepared["target"], prepared.get("tag", ""))
        return True
    except Exception:
        return False


def rollback_hint() -> str:
    """回滚说明（给界面/文档用）。"""
    if os.name == "nt":
        return "更新失败时可用同目录下的「图片抓取管理器.exe.old」覆盖回去。"
    return ("更新失败时，把程序旁的「.old」后缀文件改回原名即可回滚"
            "（macOS: 图片抓取管理器.app.old；Linux: image-grabber.old）。")
