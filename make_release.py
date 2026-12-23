# -*- coding: utf-8 -*-
"""生成 GitHub Release 发布包：zip + SHA256SUMS.txt。

用法：python make_release.py [版本号，默认读 version.py]
产物：release/image-grabber-vX.Y.Z-win-x64.zip + release/SHA256SUMS.txt
"""
import hashlib
import os
import shutil
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "release")


def get_version():
    try:
        import version
        return version.VERSION
    except Exception:
        return "1.0.0"


def main():
    ver = sys.argv[1] if len(sys.argv) > 1 else get_version()
    exe = os.path.join(HERE, "dist", "图片抓取管理器.exe")
    installer = os.path.join(HERE, "dist", "安装器.exe")
    if not os.path.exists(exe):
        print("找不到 exe，请先运行 python build.py")
        return 1

    os.makedirs(OUT, exist_ok=True)
    zip_name = f"image-grabber-v{ver}-win-x64.zip"
    zip_path = os.path.join(OUT, zip_name)

    # zip 内容：安装器 + 主程序 + 空配置模板 + 说明（不含任何用户数据）
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        if os.path.exists(installer):
            z.write(installer, "安装器.exe")
        z.write(exe, "图片抓取管理器.exe")
        for f in ("api_keys.json", "proxy.json", "README.md"):
            p = os.path.join(HERE, f)
            if os.path.exists(p):
                z.write(p, f)
        print("打包:", zip_name)

    # SHA256 校验和
    sha = hashlib.sha256()
    with open(zip_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            sha.update(chunk)
    sums = os.path.join(OUT, "SHA256SUMS.txt")
    with open(sums, "w", encoding="utf-8") as fh:
        fh.write(f"{sha.hexdigest()}  {zip_name}\n")

    print(f"完成: {zip_path}")
    print(f"大小: {os.path.getsize(zip_path)/1024/1024:.1f} MB")
    print(f"SHA256: {sha.hexdigest()}")
    print(f"校验和文件: {sums}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
