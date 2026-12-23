# -*- coding: utf-8 -*-
"""统一路径解析：区分「只读资源目录」和「可写数据目录」。

只读资源 RES_DIR（index.html / static / onnx / 空配置模板）
  - 源码运行：脚本所在目录
  - PyInstaller 打包：sys._MEIPASS（临时解压目录）

可写数据 DATA_DIR（manager.db / gallery / _video_cache / 配置 / 浏览器 profile / _updates）
  - Windows：exe（或脚本）所在目录 —— **保持不变**，老用户数据原地兼容
  - macOS  ：~/Library/Application Support/图片抓取管理器
  - Linux  ：~/.local/share/image-grabber
  - 覆盖优先级：环境变量 IMG_DATA_DIR > 平台默认目录
  - 便携模式：环境变量 IMG_PORTABLE=1 → 强制使用程序同级目录

为什么 macOS 不能用「exe 同级」：
  .app 包内的 Contents/MacOS 目录不可写，而且每次更新都会被整体替换，
  数据库和图库放那里等于每次更新都丢数据。
"""
import os
import shutil
import sys

FROZEN = getattr(sys, "frozen", False)

APP_NAME = "图片抓取管理器"
APP_DIR_NAME = "image-grabber"          # Linux 用 ASCII 目录名（XDG 惯例）
ENV_DATA_DIR = "IMG_DATA_DIR"
ENV_PORTABLE = "IMG_PORTABLE"


def _script_dir() -> str:
    return os.path.dirname(os.path.abspath(__file__))


def _exe_dir() -> str:
    """程序所在目录（打包后为 exe 所在目录）。"""
    if FROZEN:
        return os.path.dirname(os.path.abspath(sys.executable))
    return _script_dir()


def _platform_key() -> str:
    if sys.platform.startswith("win"):
        return "win32"
    if sys.platform == "darwin":
        return "darwin"
    return "linux"


def default_data_dir() -> str:
    """平台默认的可写数据目录。"""
    pk = _platform_key()
    if pk == "win32":
        # Windows 保持 exe 同级，老用户数据原地不动
        return _exe_dir()
    home = os.path.expanduser("~")
    if pk == "darwin":
        return os.path.join(home, "Library", "Application Support", APP_NAME)
    return os.path.join(home, ".local", "share", APP_DIR_NAME)


def _resolve_data_dir() -> str:
    env = (os.environ.get(ENV_DATA_DIR) or "").strip()
    if env:
        return os.path.abspath(os.path.expanduser(env))
    portable = (os.environ.get(ENV_PORTABLE) or "").strip().lower()
    if portable not in ("", "0", "false", "no"):
        return _exe_dir()
    return default_data_dir()


RES_DIR = getattr(sys, "_MEIPASS", _script_dir()) if FROZEN else _script_dir()
DATA_DIR = _resolve_data_dir()

# 需要在旧位置（程序同级）与新位置之间搬迁的数据
_LEGACY_NAMES = ("manager.db", "manager.db-wal", "manager.db-shm",
                 "api_keys.json", "proxy.json")
_LEGACY_DIRS = ("gallery", "_video_cache")


def res_path(*parts):
    """只读资源路径（随 exe 打包）。"""
    return os.path.join(RES_DIR, *parts)


def data_path(*parts):
    """可写数据路径（首次使用自动创建父目录）。"""
    p = os.path.join(DATA_DIR, *parts)
    parent = os.path.dirname(p)
    if parent and not os.path.isdir(parent):
        try:
            os.makedirs(parent, exist_ok=True)
        except Exception:
            pass
    return p


def data_dir_info() -> dict:
    """给界面/日志用：当前数据目录与它是怎么来的。"""
    env = (os.environ.get(ENV_DATA_DIR) or "").strip()
    portable = (os.environ.get(ENV_PORTABLE) or "").strip().lower() not in ("", "0", "false", "no")
    if env:
        source = "env"
    elif portable:
        source = "portable"
    else:
        source = "default"
    return {"data_dir": DATA_DIR, "source": source, "platform": _platform_key(),
            "portable": DATA_DIR == _exe_dir()}


def app_bundle_path() -> str:
    """macOS 的 .app 包路径（非 macOS 返回空串）。"""
    exe = os.path.abspath(sys.executable) if FROZEN else os.path.abspath(__file__)
    p = exe.replace("\\", "/")
    if ".app/Contents/" in p:
        return "/" + p.split(".app/Contents/")[0] + ".app"
    return ""


def program_dir() -> str:
    """程序本体所在目录（与数据目录不同：数据目录是可写的用户数据位置）。"""
    bundle = app_bundle_path()
    if bundle:
        return os.path.dirname(bundle)
    exe = os.path.abspath(sys.executable) if FROZEN else os.path.abspath(__file__)
    return os.path.dirname(exe)


def main_program_path() -> str:
    """当前运行的主程序路径（Windows=exe；macOS=.app 包；Linux=二进制）。"""
    bundle = app_bundle_path()
    if bundle:
        return bundle
    if FROZEN:
        return os.path.abspath(sys.executable)
    return os.path.abspath(__file__)


def migrate_legacy_data() -> str:
    """把「程序同级」的老数据搬到新的数据目录（只做一次，只在新目录还没有数据库时）。

    触发场景：macOS/Linux 上先用便携方式跑过，升级后默认目录变了。
    不会在 Windows 上触发（Windows 数据目录就是 exe 同级）。
    """
    try:
        if _platform_key() == "win32":
            return ""
        src = _exe_dir()
        if os.path.abspath(src) == os.path.abspath(DATA_DIR):
            return ""
        src_db = os.path.join(src, "manager.db")
        dst_db = os.path.join(DATA_DIR, "manager.db")
        if not os.path.isfile(src_db) or os.path.exists(dst_db):
            return ""
        os.makedirs(DATA_DIR, exist_ok=True)
        moved = []
        for name in _LEGACY_NAMES:
            s = os.path.join(src, name)
            d = os.path.join(DATA_DIR, name)
            if os.path.isfile(s) and not os.path.exists(d):
                shutil.move(s, d)
                moved.append(name)
        for name in _LEGACY_DIRS:
            s = os.path.join(src, name)
            d = os.path.join(DATA_DIR, name)
            if os.path.isdir(s) and not os.path.exists(d):
                shutil.move(s, d)
                moved.append(name + "/")
        if moved:
            return f"已从 {src} 迁移数据到 {DATA_DIR}：{', '.join(moved)}"
    except Exception as exc:
        return f"数据迁移跳过: {type(exc).__name__}: {str(exc)[:80]}"
    return ""


if __name__ == "__main__":
    import json
    print(json.dumps(data_dir_info(), ensure_ascii=False, indent=2))
    print("RES_DIR :", RES_DIR)
    print("DATA_DIR:", DATA_DIR)
