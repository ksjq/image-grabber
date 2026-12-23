#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批量去除截图水印（可选工具）

针对 B站视频截图的固定水印：左上角「作者名 bilibili」半透明白字。
原理：在左上角水印区域检测高亮低饱和的白色文字像素，生成掩膜，
用 OpenCV inpaint（TELEA）从周围像素插值填充。

注意：
- 只处理固定角落区域，不动画面主体
- 若水印压在白色背景（如白发/白裙/蕾丝）上，检测可能误伤背景，
  提供 --region 手动指定范围 + --preview 先预览再决定
- 去水印属于图像处理，不改变图片内容主体；请遵守来源平台条款与版权

用法：
    python remove_watermark.py gallery/video_BVxxx          # 处理整个目录
    python remove_watermark.py 单张.jpg                     # 处理单张
    python remove_watermark.py <路径> --preview             # 只生成预览，不覆盖
    python remove_watermark.py <路径> --region 0,0,200,55   # 手动指定水印框

输出：默认生成 去水印_xxx.jpg 副本（不覆盖原图）；--overwrite 才覆盖。
"""
import argparse
import glob
import os
import sys

import cv2
import numpy as np

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# 默认水印区域（左上角）：x1,y1,x2,y2，按 360x640 竖屏设计，按比例适配
DEFAULT_REGION = (0, 0, 210, 55)


def _white_detail(roi: np.ndarray, thresh: int = 20) -> np.ndarray:
    """局部白细节：白色且比周围亮的像素（来自 GitHub mengguoying1/bili-video 思路）。

    用局部对比度而非绝对亮度：gray - blur(gray,25)，避免把白墙/白发整体误判成水印。
    """
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    local = cv2.blur(gray, (25, 25))
    diff = cv2.subtract(gray, local)  # gray - localmean, clamped at 0
    sat = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)[:, :, 1]
    return (gray > 130) & (sat < 85) & (diff > thresh) & (local < 230)


def _region_pixels(region: tuple, w: int, h: int) -> tuple:
    """把 360x640 基准的区域坐标按比例缩放到当前图片。"""
    x1, y1, x2, y2 = region
    sx, sy = w / 360.0, h / 640.0
    x1, x2 = int(x1 * sx), int(x2 * sx)
    y1, y2 = int(y1 * sy), int(y2 * sy)
    return max(0, x1), max(0, y1), min(w, x2), min(h, y2)


def build_mask_simple(img: np.ndarray, region: tuple, absolute: bool = False) -> np.ndarray:
    """单图模式：绝对亮度检测（简单，适合水印压深色背景）。

    absolute=True 时 region 为原图像素坐标（自动检测结果），不做比例缩放。
    """
    h, w = img.shape[:2]
    x1, y1, x2, y2 = region if absolute else _region_pixels(region, w, h)
    x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w, x2), min(h, y2)
    crop = img[y1:y2, x1:x2]
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array([0, 0, 170]), np.array([180, 90, 255]))
    mask = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)), 1)
    full = np.zeros((h, w), dtype=np.uint8)
    full[y1:y2, x1:x2] = mask
    return full


def build_mask_stable(images: list, region: tuple, vote_frac: float = 0.5,
                      absolute: bool = False, thresh: float = 12.0) -> np.ndarray:
    """多帧稳定异常检测（不限颜色）：抓淡灰字/白logo/任意颜色角标。

    原理：水印在每帧固定位置，且是"局部异常"（与周围有差异）；
    背景/人物每帧在变 → 多帧投票后只有水印残留。
    用 大核中值滤波背景差分，对白字、灰字、彩色 logo 都敏感。
    """
    h, w = images[0].shape[:2]
    x1, y1, x2, y2 = region if absolute else _region_pixels(region, w, h)
    x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w, x2), min(h, y2)
    bh, bw = y2 - y1, x2 - x1
    if bh <= 0 or bw <= 0:
        return np.zeros((h, w), np.uint8)
    acc = np.zeros((bh, bw), np.uint16)
    # 核必须大于水印字高才能把文字当"局部细节"抹掉；用区域宽度的 1/4
    k = max(21, bw // 4) | 1
    for im in images:
        roi = im[y1:y2, x1:x2]
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        bg = cv2.medianBlur(gray, k)
        diff = cv2.absdiff(gray, bg)
        acc += (diff > thresh).astype(np.uint16)
    need = max(1, int(round(len(images) * vote_frac)))
    m = ((acc >= need).astype(np.uint8)) * 255
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    full = np.zeros((h, w), np.uint8)
    full[y1:y2, x1:x2] = m
    return full


def build_mask_glyph(images: list, region: tuple, vote_frac: float = 0.5,
                     absolute: bool = False) -> np.ndarray:
    """多图交叉验证：同一位置、多数帧都出现的白细节=水印，字形级 mask。

    来自 GitHub mengguoying1/bili-video 的 detect_glyph_mask 思路：
    局部白细节逐图累加，>=vote_frac 的像素才保留（水印每帧都在，头发/背景会变）。
    absolute=True 时 region 为原图像素坐标（自动检测结果）。
    """
    h, w = images[0].shape[:2]
    x1, y1, x2, y2 = region if absolute else _region_pixels(region, w, h)
    x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w, x2), min(h, y2)
    bh, bw = y2 - y1, x2 - x1
    acc = np.zeros((bh, bw), np.uint16)
    for im in images:
        roi = im[y1:y2, x1:x2]
        if roi.shape[:2] != (bh, bw):
            continue
        acc += _white_detail(roi).astype(np.uint16)
    need = max(1, int(round(len(images) * vote_frac)))
    glyph = ((acc >= need).astype(np.uint8)) * 255
    # 闭运算填补 logo 空心，轻微膨胀吃抗锯齿边
    glyph = cv2.morphologyEx(glyph, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    glyph = cv2.dilate(glyph, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)), 1)
    full = np.zeros((h, w), dtype=np.uint8)
    full[y1:y2, x1:x2] = glyph
    return full


def build_mask(img: np.ndarray, region: tuple) -> np.ndarray:
    """兼容旧调用：单图简单模式。"""
    return build_mask_simple(img, region)


def remove_watermark(img: np.ndarray, region: tuple, radius: int = 3,
                     mask: np.ndarray = None) -> np.ndarray:
    m = mask if mask is not None else build_mask(img, region)
    # TELEA 修复：从掩膜边缘向内插值（不用矩形，避免硬边）
    return cv2.inpaint(img, m, radius, cv2.INPAINT_TELEA)


def process_path(path: str, region: tuple, overwrite: bool, preview: bool,
                 radius: int, simple: bool = False, vote: float = 0.5) -> tuple:
    is_dir = os.path.isdir(path)
    if is_dir:
        files = sorted(glob.glob(os.path.join(path, "*.jpg")) +
                       glob.glob(os.path.join(path, "*.png")) +
                       glob.glob(os.path.join(path, "*.webp")))
        # 排除之前生成的副图，避免二次处理
        files = [f for f in files if "去水印" not in os.path.basename(f)]
    else:
        files = [path]

    # 先读全部图（目录模式用多图交叉验证生成字形级 mask）
    images = {}
    for f in files:
        im = cv2.imread(f, cv2.IMREAD_COLOR)
        if im is not None:
            images[f] = im
    if not images:
        return 0, len(files)

    if simple or len(images) == 1:
        # 简单模式：每张图独立按绝对亮度检测
        masks = {f: build_mask_simple(im, region) for f, im in images.items()}
        mode = "单图简单模式"
    else:
        # 字形级模式：多图多数投票（水印每帧固定，头发/背景会变）
        base_mask = build_mask_glyph(list(images.values()), region, vote)
        masks = {f: base_mask.copy() for f in images}
        mode = f"多图交叉验证（字形级，{len(images)} 张投票）"
    print(f"检测模式: {mode} | 水印掩膜像素: {int((masks[next(iter(masks))] > 0).sum())}")

    ok, fail = 0, len(files) - len(images)
    preview_dir = os.path.join(BASE_DIR, "_wm_preview")
    if preview:
        os.makedirs(preview_dir, exist_ok=True)
    for f, img in images.items():
        result = remove_watermark(img, region, radius, masks[f])
        if preview:
            out = os.path.join(preview_dir, "预览_" + os.path.basename(f))
        elif overwrite:
            out = f
        else:
            base, ext = os.path.splitext(f)
            out = base + "_去水印" + ext
        cv2.imwrite(out, result, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
        ok += 1
        print(f"  {os.path.basename(f)} -> {os.path.basename(out)}")
    if preview:
        print(f"预览图已生成到: {preview_dir}")
    return ok, fail


def main() -> int:
    ap = argparse.ArgumentParser(description="批量去除截图水印（B站固定角落水印）")
    ap.add_argument("path", help="图片文件或目录")
    ap.add_argument("--region", default=",".join(map(str, DEFAULT_REGION)),
                    help="水印区域 x1,y1,x2,y2（基于360x640，自动按比例缩放）")
    ap.add_argument("--radius", type=int, default=3, help="修复半径（默认3）")
    ap.add_argument("--overwrite", action="store_true", help="覆盖原图（默认生成副本）")
    ap.add_argument("--preview", action="store_true", help="只生成预览到 _wm_preview 目录")
    ap.add_argument("--simple", action="store_true", help="强制单图简单模式（默认目录用多图交叉验证）")
    ap.add_argument("--vote", type=float, default=0.5, help="多图投票比例阈值（默认0.5）")
    args = ap.parse_args()

    region = tuple(int(x) for x in args.region.split(","))
    if len(region) != 4:
        print("region 格式错误，应为 x1,y1,x2,y2")
        return 1

    print("=" * 60)
    print("批量去水印（B站固定角落水印）")
    print("=" * 60)
    ok, fail = process_path(args.path, region, args.overwrite, args.preview,
                            args.radius, args.simple, args.vote)
    print(f"完成：成功 {ok}，失败 {fail}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
