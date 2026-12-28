# -*- coding: utf-8 -*-
"""生成 GitHub Releases 发布包：各平台安装包 + SHA256SUMS.txt。

用法：
    python make_release.py                          # 打当前平台的包（版本读 version.py）
    python make_release.py 1.4.0                    # 指定版本
    python make_release.py --platform mac --arch arm64
    python make_release.py --list                   # 只看 release/ 里已有哪些包

产物（资产名必须是 ASCII，GitHub 会丢弃中文）：
    release/image-grabber-vX.Y.Z-win-x64.zip       （安装器 + 主程序 + 空配置模板）
    release/image-grabber-vX.Y.Z-mac-x64.zip        （.app 包）
    release/image-grabber-vX.Y.Z-mac-arm64.zip      （.app 包）
    release/image-grabber-vX.Y.Z-linux-x64.tar.gz   （二进制 + 桌面项 + 安装脚本）
    release/SHA256SUMS.txt                          （每行：哈希 + 两空格 + 文件名）

各平台必须在对应系统上构建（Windows 包只能在 Windows 打，mac 包只能在 mac 打）。
"""
import hashlib
import os
import shutil
import sys
import tarfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "release")
PACKAGING_DIR = os.path.join(HERE, "packaging")
APP_NAME = "图片抓取管理器"
LINUX_NAME = "image-grabber"

# 与 updater.py 的资产名规则保持一致
ASSET_RE = ("image-grabber-v", )


def get_version():
    try:
        import version
        return version.VERSION
    except Exception:
        return "1.0.0"


def platform_key() -> str:
    if sys.platform.startswith("win"):
        return "win32"
    if sys.platform == "darwin":
        return "darwin"
    return "linux"


def arch_tag() -> str:
    import platform
    m = (platform.machine() or "").lower()
    return "arm64" if m in ("arm64", "aarch64", "armv8b", "armv8l") else "x64"


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_sums(ver: str = ""):
    """按 release/ 里当前版本的发布包重新生成 SHA256SUMS.txt（每行含文件名）。"""
    prefix = f"image-grabber-v{ver}-" if ver else "image-grabber-v"
    files = []
    for f in sorted(os.listdir(OUT)):
        if f.startswith(prefix) and (f.endswith(".zip") or f.endswith(".tar.gz")):
            files.append(f)
    sums = os.path.join(OUT, "SHA256SUMS.txt")
    with open(sums, "w", encoding="utf-8") as fh:
        for f in files:
            fh.write(f"{_sha256(os.path.join(OUT, f))}  {f}\n")
    print(f"校验和文件: {sums}（{len(files)} 个包）")
    return files


def _add_readme(z):
    p = os.path.join(HERE, "README.md")
    if os.path.exists(p):
        z.write(p, "README.md")


# 打包后的 exe 里必须存在的 selenium 关键模块
# （少了它们 → `from selenium import webdriver` 在打包版直接 ImportError，
#   表现为「辅助登录拉不起浏览器」；v1.3.8 就是这么坏的）
REQUIRED_SELENIUM_MODULES = (
    "selenium.webdriver",
    "selenium.webdriver.common.selenium_manager",
    "selenium.webdriver.common.driver_finder",
    "selenium.webdriver.common.service",
    "selenium.webdriver.chromium.webdriver",
    "selenium.webdriver.edge.webdriver",
    "selenium.webdriver.chrome.webdriver",
    "selenium.webdriver.remote.client_config",
    "selenium.webdriver.support.ui",
)


def check_exe_modules(exe_path: str) -> str:
    """检查 exe 的 PYZ 里是否含关键 selenium 模块。返回缺失说明（空串=全部齐了）。"""
    try:
        from PyInstaller.archive.readers import CArchiveReader, ZlibArchiveReader
    except ImportError:
        return ""      # 没装 PyInstaller 就跳过检查，不拦打包
    try:
        import tempfile
        arch = CArchiveReader(exe_path)
        raw = arch.extract("PYZ.pyz")
        tmp = os.path.join(tempfile.gettempdir(), "_ig_pyz_check.pyz")
        with open(tmp, "wb") as fh:
            fh.write(raw)
        z = ZlibArchiveReader(tmp)
        names = set(z.toc)
        try:
            os.remove(tmp)
        except OSError:
            pass
    except Exception as e:
        return f"（无法读取 exe 内部结构：{type(e).__name__}）"
    missing = [m for m in REQUIRED_SELENIUM_MODULES if m not in names]
    if missing:
        return ("exe 里缺少 selenium 模块：" + "、".join(missing)
                + "。打包时需加 --collect-all selenium，否则打包版无法启动浏览器自动化。")
    return ""


def _installer_stale_reason() -> str:
    """检查安装器 / 独立卸载程序是否落后于 version.py / installer.py。

    安装器把 version.VERSION 冻结在打包那一刻；如果改了版本号却没重打安装器，
    用户打开安装器会看到旧版本号（v1.3.8 的包显示「升级到 v1.3.8」这种）。
    用文件修改时间判断，简单可靠。
    """
    for exe_name in ("安装器.exe", "uninst.exe"):
        inst = os.path.join(HERE, "dist", exe_name)
        if not os.path.exists(inst):
            continue
        inst_m = os.path.getmtime(inst)
        for dep in ("version.py", "installer.py", "uninstaller.py",
                    "browser_env.py", "runtime_paths.py"):
            p = os.path.join(HERE, dep)
            if os.path.exists(p) and os.path.getmtime(p) > inst_m + 1:
                return f"{exe_name}（{dep} 比它新）"
    return ""


INSTALLER_BUILD_CMD = (
    'py -3.14 -m PyInstaller '
    '--onefile --noconsole --name 安装器 --distpath dist --workpath build_inst --specpath . '
    '--hidden-import version --hidden-import tkinter --hidden-import browser_env '
    '--hidden-import runtime_paths --exclude-module selenium installer.py\n'
    '  py -3.14 -m PyInstaller '
    '--onefile --noconsole --name uninst --distpath dist --workpath build_inst --specpath . '
    '--hidden-import version --hidden-import tkinter '
    '--exclude-module selenium --exclude-module browser_env uninstaller.py'
)


def _clean_config_for_package(path: str, drop_pixiv: bool = False) -> bytes:
    """打包进 zip 的配置模板：去掉 pixiv 字段（仅源码版），并把所有非空值清空。

    这样即使打包前本机 api_keys.json / proxy.json 填了真实 cookie、key 或代理地址，
    发布包里也只会是空模板。
    """
    try:
        import json
        with open(path, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
        if not isinstance(cfg, dict):
            raise ValueError("not dict")
        if drop_pixiv:
            for k in list(cfg.keys()):
                if k == "pixiv_cookie" or k.startswith("_pixiv"):
                    cfg.pop(k, None)
        for k, v in list(cfg.items()):
            if not str(k).startswith("_") and isinstance(v, str) and v.strip():
                cfg[k] = ""
        return (json.dumps(cfg, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    except Exception:
        with open(path, "rb") as fh:
            return fh.read()


def build_windows(ver):
    exe = os.path.join(HERE, "dist", APP_NAME + ".exe")
    installer = os.path.join(HERE, "dist", "安装器.exe")
    uninstaller = os.path.join(HERE, "dist", "uninst.exe")
    if not os.path.exists(exe):
        print("找不到 dist/图片抓取管理器.exe，请先运行 python build.py")
        return None
    stale = _installer_stale_reason()
    if stale:
        print(f"✗ 安装器已过期（{stale}）：安装器里冻结的还是旧版本号，")
        print("  打出来的包会让用户看到「升级到 <旧版本>」。请先重打安装器与独立卸载程序：")
        print("  " + INSTALLER_BUILD_CMD)
        return None
    missing = check_exe_modules(exe)
    if missing:
        print("✗ " + missing)
        print("  请用 python build.py 重新打包（build.py 已加 --collect-all selenium）。")
        return None
    name = f"image-grabber-v{ver}-win-x64.zip"
    path = os.path.join(OUT, name)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        if os.path.exists(installer):
            z.write(installer, "安装器.exe")
        if os.path.exists(uninstaller):
            z.write(uninstaller, "uninst.exe")
        z.write(exe, APP_NAME + ".exe")
        for f in ("api_keys.json", "proxy.json", "README.md"):
            p = os.path.join(HERE, f)
            if not os.path.exists(p):
                continue
            if f in ("api_keys.json", "proxy.json"):
                z.writestr(f, _clean_config_for_package(p, drop_pixiv=(f == "api_keys.json")))
            else:
                z.write(p, f)
    return path


def build_macos(ver, arch):
    app = os.path.join(HERE, "dist", APP_NAME + ".app")
    if not os.path.isdir(app):
        print("找不到 dist/图片抓取管理器.app，请先在 macOS 上运行 python build.py")
        return None
    name = f"image-grabber-v{ver}-mac-{arch}.zip"
    path = os.path.join(OUT, name)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for root, _dirs, files in os.walk(app):
            for f in files:
                full = os.path.join(root, f)
                rel = os.path.relpath(full, os.path.dirname(app))
                z.write(full, rel)
        _add_readme(z)
        note = os.path.join(PACKAGING_DIR, "macos-note.txt")
        if os.path.exists(note):
            z.write(note, "安装说明.txt")
    return path


def build_linux(ver, arch):
    binary = os.path.join(HERE, "dist", LINUX_NAME)
    if not os.path.exists(binary):
        print("找不到 dist/image-grabber，请先在 Linux 上运行 python build.py")
        return None
    top = f"image-grabber-linux-{arch}"
    name = f"image-grabber-v{ver}-linux-{arch}.tar.gz"
    path = os.path.join(OUT, name)
    with tarfile.open(path, "w:gz") as t:
        # 显式写权限：Windows 上打包时 tar 里的默认 0644 会导致二进制不可执行
        ti = t.gettarinfo(binary, arcname=f"{top}/{LINUX_NAME}")
        ti.mode = 0o755
        with open(binary, "rb") as fh:
            t.addfile(ti, fh)
        for extra, mode in (("image-grabber.desktop", 0o644), ("install.sh", 0o755)):
            p = os.path.join(PACKAGING_DIR, extra)
            if os.path.exists(p):
                ti = t.gettarinfo(p, arcname=f"{top}/{extra}")
                ti.mode = mode
                with open(p, "rb") as fh:
                    t.addfile(ti, fh)
        p = os.path.join(HERE, "README.md")
        if os.path.exists(p):
            t.add(p, arcname=f"{top}/README.md")
    return path


def main():
    args = sys.argv[1:]
    ver = next((a for a in args if a and a[0].isdigit()), get_version())
    plat = next((a for a in args if a.startswith("--platform")), None)
    arch = next((a for a in args if a.startswith("--arch")), None)
    plat = plat.split("=", 1)[1] if plat else platform_key()
    arch = arch.split("=", 1)[1] if arch else arch_tag()
    if plat.startswith("--platform="):
        plat = plat.split("=", 1)[1]

    if "--list" in args:
        if os.path.isdir(OUT):
            for f in sorted(os.listdir(OUT)):
                if f.startswith("image-grabber-v") or f == "SHA256SUMS.txt":
                    print(" ", f)
        return 0

    os.makedirs(OUT, exist_ok=True)
    if plat in ("win32", "win", "windows"):
        path = build_windows(ver)
    elif plat in ("darwin", "mac", "macos"):
        path = build_macos(ver, arch)
    elif plat in ("linux",):
        path = build_linux(ver, arch)
    else:
        print(f"未知平台：{plat}")
        return 1
    if not path:
        return 1

    print("打包:", os.path.basename(path))
    print(f"大小: {os.path.getsize(path)/1024/1024:.1f} MB")
    print(f"SHA256: {_sha256(path)}")
    _write_sums(ver)
    return 0


if __name__ == "__main__":
    sys.exit(main())
