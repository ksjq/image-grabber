# -*- coding: utf-8 -*-
"""统一路径解析：区分「只读资源目录」和「可写数据目录」。

源码运行时两者都指向脚本所在目录；PyInstaller 打包后：
  - RES_DIR  = sys._MEIPASS（临时解压目录，放 index.html/static/onnx 等只读资源）
  - DATA_DIR = exe 所在目录（放 manager.db/gallery/_video_cache/配置/浏览器 profile）
"""
import os
import sys

FROZEN = getattr(sys, "frozen", False)

if FROZEN:
    RES_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    DATA_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    RES_DIR = os.path.dirname(os.path.abspath(__file__))
    DATA_DIR = RES_DIR


def res_path(*parts):
    """只读资源路径（随 exe 打包）。"""
    return os.path.join(RES_DIR, *parts)


def data_path(*parts):
    """可写数据路径（exe 同级，首次运行自动创建）。"""
    p = os.path.join(DATA_DIR, *parts)
    parent = os.path.dirname(p)
    if parent and not os.path.isdir(parent):
        try:
            os.makedirs(parent, exist_ok=True)
        except Exception:
            pass
    return p
