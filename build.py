# -*- coding: utf-8 -*-
"""一键打包脚本：生成单文件 exe（图片抓取管理器）。

用法：
    python build.py

产物：
    dist/图片抓取管理器.exe   （Windows）
    dist/图片抓取管理器       （macOS/Linux）

打包前会自动检查 PyInstaller 是否安装，未安装则提示安装命令。
打包内容只包含程序代码 + 只读资源（index.html/static/onnx/配置模板），
不含任何用户数据（图库/数据库/浏览器登录态/API key）。
"""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
APP_NAME = "图片抓取管理器"
ENTRY = "app.py"

# 随 exe 打包的只读资源（相对 HERE）
DATAS = [
    ("index.html", "."),
    ("static", "static"),
    ("face_detection_yunet_2023mar.onnx", "."),
    ("api_keys.json", "."),   # 空模板，首次运行复制到数据目录
    ("proxy.json", "."),      # 空模板
]

# 需要显式包含的隐藏导入（PyInstaller 静态分析可能漏掉）
HIDDEN_IMPORTS = [
    "runtime_paths", "desktop", "version", "captcha_state", "updater", "credentials",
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


def ensure_pyinstaller():
    try:
        import PyInstaller
        return True
    except ImportError:
        print("未安装 PyInstaller，请先运行：")
        print(f'  "{sys.executable}" -m pip install pyinstaller')
        return False


def build():
    if not ensure_pyinstaller():
        return 1

    # 清理旧产物：只删旧 exe / spec，不整目录删（dist 可能含用户测试数据，
    # 且批量删除会被安全策略拦截）
    for d in ("build", "dist"):
        p = os.path.join(HERE, d)
        if os.path.isdir(p):
            for f in os.listdir(p):
                fp = os.path.join(p, f)
                # 只删本程序产物，不动安装器（避免先打安装器后打主程序时被误删）
                if os.path.isfile(fp) and (f == APP_NAME + ".exe" or f == APP_NAME + ".spec"):
                    try:
                        os.remove(fp)
                    except Exception:
                        pass
    spec = os.path.join(HERE, f"{APP_NAME}.spec")
    if os.path.exists(spec):
        os.remove(spec)

    # 组装 PyInstaller 参数
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onefile",
        "--noconsole",                      # 无黑框（GUI 体验）；调试时改成 --console
        "--name", APP_NAME,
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
    for mod in EXCLUDES:
        cmd += ["--exclude-module", mod]
    cmd.append(os.path.join(HERE, ENTRY))

    print("=" * 60)
    print("开始打包：" + " ".join(cmd[:6]) + " ...")
    print("=" * 60)
    rc = subprocess.call(cmd, cwd=HERE)
    if rc == 0:
        exe = os.path.join(HERE, "dist", APP_NAME + (".exe" if os.name == "nt" else ""))
        print("=" * 60)
        print(f"打包完成: {exe}")
        if os.path.exists(exe):
            print(f"文件大小: {os.path.getsize(exe) / 1024 / 1024:.1f} MB")
        print("=" * 60)
    else:
        print(f"打包失败，退出码 {rc}")
    return rc


if __name__ == "__main__":
    sys.exit(build())
