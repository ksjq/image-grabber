#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""多平台水印自动检测（不假设水印颜色/位置）。

融合两种互补策略：
  A. 角落异常检测（来自 GitHub kangyu-ky/image-watermark-remover 思路）：
     大核中值滤波估计背景 → 差分找局部结构 → 四角 ROI 搜索 → 连通块打分 + NMS。
     不假设颜色，能抓任意角落的半透明 Logo / 文字（抖音/快手/小红书角标）。
  B. 局部白细节检测：白色半透明文字（B站作者名/bilibili）用白细节更精确。

对外主接口：
  detect_watermark_regions(images) -> list[(x1,y1,x2,y2)]
      输入同一视频的一批帧（cv2 BGR ndarray），输出水印候选框（原图坐标）。
      多帧交叉验证：水印固定、画面变化 → 只在多数帧同一位置出现的才算。
"""
import cv2
import numpy as np

CORNER_NAMES = {"tl": "top-left", "tr": "top-right", "bl": "bottom-left", "br": "bottom-right"}
MIN_CONF = 0.55  # 角落异常候选的最低置信度（宁可漏检不误伤）


def _iou(a: dict, b: dict) -> float:
    ax1, ay1, ax2, ay2 = a["x"], a["y"], a["x"] + a["w"], a["y"] + a["h"]
    bx1, by1, bx2, by2 = b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"]
    ix1, iy1, ix2, iy2 = max(ax1, bx1), max(ay1, by1), min(ax2, bx2), min(ay2, by2)
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    union = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - inter
    return inter / union if union > 0 else 0.0


def _corner_roi(w: int, h: int, corner: str, frac: float = 0.26):
    sw, sh = max(8, int(w * frac)), max(8, int(h * frac))
    return {"tl": (0, 0, sw, sh), "tr": (w - sw, 0, w, sh),
            "bl": (0, h - sh, sw, h), "br": (w - sw, h - sh, w, h)}[corner]


def detect_corners(img: np.ndarray, max_side: int = 1600) -> list:
    """角落异常检测：返回 [{x,y,w,h,corner,confidence}]（原图坐标）。"""
    h, w = img.shape[:2]
    scale = 1.0
    work = img
    if min(h, w) > max_side:
        scale = max_side / float(min(h, w))
        work = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
        h, w = work.shape[:2]
    gray = cv2.GaussianBlur(cv2.cvtColor(work, cv2.COLOR_BGR2GRAY), (3, 3), 0)
    k = int(max(15, min(h, w) / 40)) | 1
    bg = cv2.medianBlur(gray, k)
    diff = cv2.absdiff(gray, bg).astype(np.float32)

    cands = []
    for corner in ("tl", "tr", "bl", "br"):
        x0, y0, x1, y1 = _corner_roi(w, h, corner)
        roi = diff[y0:y1, x0:x1]
        if roi.size < 40:
            continue
        thr = max(float(roi.mean() + 1.6 * roi.std()), 12.0)
        msk = (roi > thr).astype(np.uint8) * 255
        msk = cv2.morphologyEx(msk, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
        msk = cv2.dilate(msk, np.ones((9, 9), np.uint8))
        cnts, _ = cv2.findContours(msk, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        rw, rh = x1 - x0, y1 - y0
        for c in cnts:
            bx, by, bw, bh = cv2.boundingRect(c)
            if bw < 8 or bh < 6 or bw > rw * 0.6 or bh > rh * 0.6:
                continue
            area_ratio = (bw * bh) / float(rw * rh)
            if area_ratio < 0.006:
                continue
            gx, gy = x0 + bx + bw / 2.0, y0 + by + bh / 2.0
            d_norm = min(gx, w - gx, gy, h - gy) / (0.5 * min(w, h))
            inner = roi[by:by + bh, bx:bx + bw]
            score_c = float(np.clip(1.0 - d_norm / 0.7, 0, 1))
            score_s = 1.0 if 0.006 <= area_ratio <= 0.30 else max(0.0, 1 - abs(area_ratio - 0.12) / 0.3)
            score_d = float(np.clip(float(inner.mean()) / 60.0, 0, 1))
            conf = 0.45 * score_c + 0.25 * score_s + 0.30 * score_d
            if conf < MIN_CONF:
                continue
            cands.append({
                "x": int((x0 + bx) / scale), "y": int((y0 + by) / scale),
                "w": int(bw / scale), "h": int(bh / scale),
                "corner": CORNER_NAMES[corner], "confidence": round(float(conf), 3),
            })
    cands.sort(key=lambda c: c["confidence"], reverse=True)
    kept = []
    for c in cands:
        if all(_iou(c, k) <= 0.5 for k in kept):
            kept.append(c)
    return kept


def detect_white_detail(img: np.ndarray, region: tuple, thresh: int = 20) -> np.ndarray:
    """局部白细节掩膜（白色半透明文字，来自既有 remove_watermark 思路）。"""
    x1, y1, x2, y2 = region
    roi = img[y1:y2, x1:x2]
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    local = cv2.blur(gray, (25, 25))
    diff = cv2.subtract(gray, local)
    sat = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)[:, :, 1]
    return (gray > 130) & (sat < 85) & (diff > thresh) & (local < 230)


def regions_from_boxes(boxes: list, w: int, h: int, pad: int = 8) -> list:
    """把候选 box 转成带 padding 的水印区域 (x1,y1,x2,y2)。"""
    out = []
    for b in boxes:
        x1 = max(0, b["x"] - pad); y1 = max(0, b["y"] - pad)
        x2 = min(w, b["x"] + b["w"] + pad); y2 = min(h, b["y"] + b["h"] + pad)
        if x2 <= x1 or y2 <= y1:
            continue
        out.append((x1, y1, x2, y2))
    return out


def detect_watermark_regions(images: list, min_votes: float = 0.65) -> list:
    """主接口：对一批帧自动检测水印区域（多帧交叉验证）。

    返回 list[(x1,y1,x2,y2)]（原图坐标系）；无检测返回 []。
    """
    if not images:
        return []
    h, w = images[0].shape[:2]

    # 策略 A：四角异常检测，逐帧跑；按 IoU 聚类后要求"多数帧出现在同一处"
    clusters = []  # [{"box":代表框, "count":次数, "sum_conf":置信度和}]
    for im in images:
        # 每个角只取置信度最高的一个，避免同一角多个候选互相干扰
        per_corner = {}
        for b in detect_corners(im):
            c = b["corner"]
            if c not in per_corner or b["confidence"] > per_corner[c]["confidence"]:
                per_corner[c] = b
        for b in per_corner.values():
            bb = {"x": b["x"], "y": b["y"], "w": b["w"], "h": b["h"]}
            hit = next((cl for cl in clusters if _iou(bb, cl["box"]) > 0.5), None)
            if hit:
                hit["count"] += 1
                hit["sum_conf"] += b["confidence"]
            else:
                clusters.append({"box": bb, "count": 1, "sum_conf": b["confidence"],
                                 "corner": b["corner"]})
    need = max(2, int(round(len(images) * min_votes)))
    boxes = [cl for cl in clusters if cl["count"] >= need]

    def near_corner(b):
        cx, cy = b["x"] + b["w"] / 2, b["y"] + b["h"] / 2
        return (min(cx, w - cx) <= w * 0.22 or min(cy, h - cy) <= h * 0.16)

    boxes = [b for b in boxes if near_corner(b["box"])]
    boxes.sort(key=lambda c: c["sum_conf"] / c["count"], reverse=True)
    if boxes:
        # 检测框只用来判断"哪个角落有水印"；实际去水印区域用足够大的角落条带，
        # 因为水印常是"作者名+logo"横向排布，精确小框会漏掉一部分。
        out = []
        for b in boxes[:2]:
            bb = b["box"]
            cx, cy = bb["x"] + bb["w"] / 2, bb["y"] + bb["h"] / 2
            if cx < w * 0.2:    # 左侧
                x1, x2 = 0, int(w * 0.6)
            elif cx > w * 0.8:  # 右侧
                x1, x2 = int(w * 0.4), w
            else:
                x1, x2 = max(0, bb["x"] - 30), min(w, bb["x"] + bb["w"] + 30)
            if cy < h * 0.2:    # 顶部
                y1, y2 = 0, int(h * 0.26)
            elif cy > h * 0.8:  # 底部
                y1, y2 = int(h * 0.74), h
            else:
                y1, y2 = max(0, bb["y"] - 30), min(h, bb["y"] + bb["h"] + 30)
            out.append((x1, y1, x2, y2))
        return out

    # 策略 B：没检测到角落异常 → 局部白细节投票，精确定位白色半透明文字
    corners = [(0, 0, int(w * 0.34), int(h * 0.20)),
               (int(w * 0.66), 0, w, int(h * 0.20)),
               (0, int(h * 0.80), int(w * 0.34), h),
               (int(w * 0.66), int(h * 0.80), w, h)]
    acc = np.zeros((len(corners),), np.int32)
    votes_masks = []
    for im in images:
        vm = []
        for i, reg in enumerate(corners):
            m = detect_white_detail(im, reg)
            vm.append(m)
            acc[i] += int(m.sum())
        votes_masks.append(vm)
    need = max(1, int(round(len(images) * min_votes)))
    out = []
    for i, reg in enumerate(corners):
        area = (reg[2] - reg[0]) * (reg[3] - reg[1])
        if acc[i] / max(1, len(images)) <= area * 0.003:
            continue
        # 多数帧都出现的白细节像素 → 连通块 → 精确框
        rw, rh = reg[2] - reg[0], reg[3] - reg[1]
        stack = np.stack([vm[i] for vm in votes_masks]).astype(np.uint16)
        stable = (stack.sum(axis=0) >= need).astype(np.uint8) * 255  # 跨帧投票→2D
        stable = cv2.morphologyEx(stable, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
        cnts, _ = cv2.findContours(stable, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if cnts:
            # 检测到白字→返回整个角落条带（水印常是多段文字/logo横排，小框会漏）
            rx1, ry1, rx2, ry2 = reg
            out.append((rx1, ry1, rx2, ry2))
    return out
