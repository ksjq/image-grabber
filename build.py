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
import re
import shutil
import subprocess
import sys
import tempfile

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
    "pixiv_api", "login_pixiv",  # P站（Pixiv）仅源码版功能，打包版不包含
]

# 仅源码版功能（Pixiv）：打包前从临时副本里剔除这些文件与标记块
PIXIV_FILES = ("pixiv_api.py", "login_pixiv.py")
PIXIV_MARK_RE = re.compile(
    r"^[^\n]*<PIXIV_[A-Z_]+_BEGIN>[^\n]*\n.*?^[^\n]*<PIXIV_[A-Z_]+_END>[^\n]*(?:\n|$)",
    re.M | re.S,
)


def _strip_pixiv(stage: str):
    """从打包临时副本剔除 P站（Pixiv）接口/界面/配置，返回残留关键字列表。"""
    for fn in PIXIV_FILES:
        p = os.path.join(stage, fn)
        if os.path.exists(p):
            os.remove(p)
    for rel in ("app.py", "index.html", "static/app.js"):
        p = os.path.join(stage, rel)
        if not os.path.exists(p):
            continue
        with open(p, "r", encoding="utf-8") as fh:
            text = fh.read()
        text = PIXIV_MARK_RE.sub("", text)
        text = text.replace("pixiv:'P站搜索', ", "")
        # 任务表单里的站点示例换成非 Pixiv，避免打包版出现任何 pixiv 字样
        text = text.replace("例如 pixiv.net / artstation.com", "例如 bilibili.com / artstation.com")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
    # api_keys.json / proxy.json 一律只留空模板：去掉 pixiv 字段，并把任何非空值清空，
    # 避免本机真实 cookie / key / 代理地址被打进安装包
    import json as _json
    for fname in ("api_keys.json", "proxy.json"):
        p = os.path.join(stage, fname)
        if not os.path.exists(p):
            continue
        try:
            with open(p, "r", encoding="utf-8") as fh:
                cfg = _json.load(fh)
            if not isinstance(cfg, dict):
                continue
            if fname == "api_keys.json":
                for k in list(cfg.keys()):
                    if k == "pixiv_cookie" or k.startswith("_pixiv"):
                        cfg.pop(k, None)
            for k, v in list(cfg.items()):
                if not str(k).startswith("_") and isinstance(v, str) and v.strip():
                    cfg[k] = ""
            with open(p, "w", encoding="utf-8") as fh:
                _json.dump(cfg, fh, ensure_ascii=False, indent=2)
        except Exception as exc:
            print(f"[警告] 清理 {fname} 失败: {exc}")
    leftovers = []
    for rel in ("app.py", "index.html", "static/app.js"):
        p = os.path.join(stage, rel)
        if not os.path.exists(p):
            continue
        text = open(p, "r", encoding="utf-8").read()
        for kw in ("pixiv", "Pixiv", "P站"):
            if kw in text:
                leftovers.append((rel, kw))
    return leftovers


def _prepare_stage() -> str:
    """复制打包所需文件到临时目录，并剔除仅源码版功能（Pixiv）。"""
    stage = tempfile.mkdtemp(prefix="ig_build_stage_")
    need_files = ("index.html", "login.html", "face_detection_yunet_2023mar.onnx",
                  "api_keys.json", "proxy.json")
    for name in os.listdir(HERE):
        p = os.path.join(HERE, name)
        if os.path.isdir(p):
            if name == "static":
                shutil.copytree(p, os.path.join(stage, name))
            continue
        if name.endswith(".py") or name in need_files:
            shutil.copy2(p, os.path.join(stage, name))
    leftovers = _strip_pixiv(stage)
    if leftovers:
        print("[警告] 打包副本仍残留 Pixiv 关键字:", leftovers)
    else:
        print("[打包] 已剔除仅源码版的 P站（Pixiv）功能（接口/界面/配置/模块）")
    return stage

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

    stage = _prepare_stage()
    name = target_name()
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onefile",
        "--noconsole",                      # 无黑框（GUI 体验）；调试时改成 --console
        "--name", name,
        "--distpath", os.path.join(HERE, "dist"),
        "--workpath", os.path.join(HERE, "build"),
        "--specpath", stage,
    ]
    try:
        for src, dst in DATAS:
            s = os.path.join(stage, src)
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
        cmd.append(os.path.join(stage, ENTRY))

        print("=" * 60)
        print(f"开始打包（{platform_key()}）：" + " ".join(cmd[:6]) + " ...")
        print("=" * 60)
        rc = subprocess.call(cmd, cwd=stage)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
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
