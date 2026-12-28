# -*- coding: utf-8 -*-
"""一键打包脚本：生成单文件程序（Windows exe / macOS .app / Linux 二进制）。

用法：
    python build.py

产物：
    Windows：dist/图片抓取管理器.exe
    macOS  ：dist/图片抓取管理器.app          （Finder 双击即用）
    Linux  ：dist/image-grabber               （配合 make_release.py 打成 tar.gz）

打包内容只包含程序代码 + 只读资源（index.html/static/onnx/配置模板），
不含任何用户数据（图库/数据库/浏览器登录态/API key），也不捆绑任何浏览器。
"""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
APP_NAME = "图片抓取管理器"
LINUX_NAME = "image-grabber"
ENTRY = "app.py"
PACKAGING_DIR = os.path.join(HERE, "packaging")

# 随程序打包的只读资源（相对 HERE）
DATAS = [
    ("index.html", "."),
    ("login.html", "."),
    ("static", "static"),
    ("face_detection_yunet_2023mar.onnx", "."),
    ("api_keys.json", "."),   # 空模板，首次运行复制到数据目录
    ("proxy.json", "."),      # 空模板
]

# 需要显式包含的隐藏导入（PyInstaller 静态分析可能漏掉）
HIDDEN_IMPORTS = [
    "runtime_paths", "desktop", "browser_env", "version", "captcha_state", "updater",
    "credentials", "web_auth",
    "image_scraper", "video_frames", "link_parser", "platform_extractors",
    "face_filter", "remove_watermark", "watermark_auto", "watermark_strategies",
    "creator_capture", "creator_douyin", "creator_kuaishou", "creator_login",
    "douyin_resolve", "login_bilibili",
    "flask", "requests", "bs4", "PIL", "cv2", "numpy", "selenium", "yt_dlp",
    "curl_cffi", "yt_dlp.extractor", "yt_dlp.downloader",
]

# 明确排除（减小体积 / 不含调试工具）
EXCLUDES = [
    "dy_resolve_interactive",  # 交互式调试脚本，不需要进包
    "tkinter", "matplotlib", "scipy", "pandas",
]

# selenium 内部是层层传递导入（selenium.webdriver → chromium → common.service
# → driver_finder → selenium_manager …），只写 --hidden-import selenium 会漏掉
# 大部分子模块：打包后 `from selenium import webdriver` 直接 ImportError，
# 表现为「辅助登录拉不起浏览器」。--collect-all selenium 一次收全
# （含各平台的 selenium-manager 二进制）。
COLLECT_ALL = ["selenium"]


def platform_key() -> str:
    if sys.platform.startswith("win"):
        return "win32"
    if sys.platform == "darwin":
        return "darwin"
    return "linux"


def target_name() -> str:
    """当前平台的产物名（PyInstaller --name）。"""
    if platform_key() == "linux":
        return LINUX_NAME
    return APP_NAME


def ensure_pyinstaller():
    try:
        import PyInstaller
        return True
    except ImportError:
        print("未安装 PyInstaller，请先运行：")
        print(f'  "{sys.executable}" -m pip install pyinstaller')
        return False


def _clean_old():
    """只删本程序产物，不整目录删（dist 可能含用户测试数据）。"""
    names = {APP_NAME + ".exe", APP_NAME + ".spec", APP_NAME,
             LINUX_NAME + ".spec", LINUX_NAME}
    for d in ("build", "dist"):
        p = os.path.join(HERE, d)
        if os.path.isdir(p):
            for f in os.listdir(p):
                fp = os.path.join(p, f)
                if os.path.isfile(fp) and f in names:
                    try:
                        os.remove(fp)
                    except Exception:
                        pass
    # macOS 的 .app 是目录，单独清
    appdir = os.path.join(HERE, "dist", APP_NAME + ".app")
    if os.path.isdir(appdir):
        shutil.rmtree(appdir, ignore_errors=True)
    spec = os.path.join(HERE, f"{target_name()}.spec")
    if os.path.exists(spec):
        try:
            os.remove(spec)
        except Exception:
            pass


def _build_macos_app():
    """把 onefile 二进制装进一个标准 .app bundle（Contents/MacOS + Info.plist）。"""
    src_bin = os.path.join(HERE, "dist", APP_NAME)
    if not os.path.exists(src_bin):
        print("[警告] 未找到二进制，跳过 .app 打包")
        return ""
    app = os.path.join(HERE, "dist", APP_NAME + ".app")
    macos_dir = os.path.join(app, "Contents", "MacOS")
    res_dir = os.path.join(app, "Contents", "Resources")
    os.makedirs(macos_dir, exist_ok=True)
    os.makedirs(res_dir, exist_ok=True)
    shutil.copy2(src_bin, os.path.join(macos_dir, APP_NAME))
    os.chmod(os.path.join(macos_dir, APP_NAME), 0o755)

    tpl = os.path.join(PACKAGING_DIR, "Info.plist")
    if os.path.exists(tpl):
        try:
            import version
            ver = version.VERSION
        except Exception:
            ver = "0.0.0"
        with open(tpl, encoding="utf-8") as fh:
            text = fh.read()
        text = text.replace("{{VERSION}}", ver)
        with open(os.path.join(app, "Contents", "Info.plist"), "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        print("[警告] 缺少 packaging/Info.plist")
    # onefile 二进制不进 bundle，留在 dist 备用
    print(f"[打包] 已生成 .app: {app}")
    return app


def build():
    if not ensure_pyinstaller():
        return 1

    _clean_old()

    name = target_name()
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onefile",
        "--noconsole",                      # 无黑框（GUI 体验）；调试时改成 --console
        "--name", name,
        "--distpath", os.path.join(HERE, "dist"),
        "--workpath", os.path.join(HERE, "build"),
        "--specpath", HERE,
    ]
    for src, dst in DATAS:
        s = os.path.join(HERE, src)
        if os.path.exists(s):
            cmd += ["--add-data", f"{s}{os.pathsep}{dst}"]
        else:
            print(f"[警告] 缺少资源: {src}")
    for mod in HIDDEN_IMPORTS:
        cmd += ["--hidden-import", mod]
    for mod in COLLECT_ALL:
        cmd += ["--collect-all", mod]
    for mod in EXCLUDES:
        cmd += ["--exclude-module", mod]
    cmd.append(os.path.join(HERE, ENTRY))

    print("=" * 60)
    print(f"开始打包（{platform_key()}）：" + " ".join(cmd[:6]) + " ...")
    print("=" * 60)
    rc = subprocess.call(cmd, cwd=HERE)
    if rc != 0:
        print(f"打包失败，退出码 {rc}")
        return rc

    exe = os.path.join(HERE, "dist", name + (".exe" if os.name == "nt" else ""))
    print("=" * 60)
    print(f"打包完成: {exe}")
    if os.path.exists(exe):
        print(f"文件大小: {os.path.getsize(exe) / 1024 / 1024:.1f} MB")

    if platform_key() == "darwin":
        _build_macos_app()
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(build())
