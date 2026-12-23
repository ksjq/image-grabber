#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""人像检测模块 (face_filter.py)

判定"是否含真人面部"，叠加多重规则过滤非人像：
  1. 标题黑名单：短剧/小说推文/表情包/素材图等特征词，直接判非人像
  2. 人脸检测：优先 YuNet（OpenCV Zoo, MIT，置信度 0.7），Haar 级联作为降级
  3. 人脸占比：最大人脸面积占画面 >= 0.9%，过滤"封面上有小人头"的图
  4. 卡通/插画检测：画面色彩数量过少（扁平卡通）判非人像

YuNet 由参考项目 Bionus/imgbrd-grabber 与 ncoevoet/facet 的架构调研引入：
实测对侧脸/大刘海 cos 图的检出率显著高于 Haar（Haar 完全漏检的侧脸图 YuNet 得分 0.76）。
权重 face_detection_yunet_2023mar.onnx（232KB，SHA256 校验）随项目存放。

依赖：opencv-contrib-python-headless
"""
import os
import cv2

import runtime_paths as _rp
_HERE = _rp.RES_DIR
_YUNET_WEIGHTS = os.path.join(_HERE, "face_detection_yunet_2023mar.onnx")
_CASCADE_DIR = cv2.data.haarcascades

_face = None
_eye = None
_yunet = None
_yunet_ok = None

# 标题/来源黑名单：命中即判非人像（短剧/推文/表情包/素材/设计图）
_TITLE_BLACKLIST = (
    "表情包", "表情设计", "qq_害羞表情", "emoji", "素材", "免抠", "贴纸",
    "数字艺术", "卡通", "设计图", "psd", "c4d", "平面元素", "插画素材",
    "短剧", "秒拍", "弹幕", "开局", "撞破", "捉奸", "踹飞", "渣男", "逆袭",
    "剧本", "小说", "网文", "爽文", "长公主", "王妃", "穿越", "重生",
    " redirect", "推文",
    # 注意：平台名（bilibili/抖音/快手等）不作为过滤词——
    # 现在已接入这些平台的图源，标题带平台名是正常来源标注，不是非人像特征。
)

# 疑似敏感词（默认标记，不丢弃）：多为引流标题党，命中只标记 suspect=1，
# 由用户决定在界面查看/过滤/删除。可用用户黑名单补充（见 blacklist 表）。
_SUSPECT_TITLE = (
    "初中生", "小学生", "高中生", "未成年", "萝莉", "正太", "儿童",
    "幼儿园", "juvenile", "_child", "loli", "shota",
)


def detect_suspect(title: str, extra_words=()) -> bool:
    """标题是否命中疑似敏感词（默认词表 + 用户自定义词）。命中返回 True。

    只用于"标记"，不改变是否抓取/入库，避免过度过滤导致抓取率下降。
    """
    if not title:
        return False
    low = title.lower()
    if any(kw in low for kw in _SUSPECT_TITLE):
        return True
    return any(kw and kw.lower() in low for kw in extra_words)

# 非人物主体关键词：这些图即便检出入脸也多为误检（动物/风景），不参与构图分类
_NON_HUMAN_TITLE = (
    "野生动物", "动物", "老虎", "大象", "犀牛", "长颈鹿", "森林", "风景",
    "摄图网", "昵图网", "海报", "背景图", "插画", "动漫", "动画",
)

# 卡通/插画检测：量化后唯一颜色数低于此值视为扁平卡通
_CARTOON_COLOR_THRESHOLD = 24

# YuNet 参数（参考 facet 的实测配置）
_YUNET_SCORE = 0.7
_YUNET_NMS = 0.3
_DETECT_MAX_SIDE = 1280


def _load_yunet():
    """尝试加载 YuNet 检测器；失败返回 None 由 Haar 降级。"""
    global _yunet, _yunet_ok
    if _yunet_ok is not None:
        return _yunet
    _yunet = None
    try:
        if os.path.exists(_YUNET_WEIGHTS) and hasattr(cv2, "FaceDetectorYN"):
            _yunet = cv2.FaceDetectorYN.create(
                _YUNET_WEIGHTS, "", (320, 320),
                score_threshold=_YUNET_SCORE,
                nms_threshold=_YUNET_NMS,
                top_k=5000,
            )
    except Exception:
        _yunet = None
    _yunet_ok = _yunet is not None
    return _yunet


def _load_haar():
    global _face, _eye
    if _face is None:
        _face = cv2.CascadeClassifier(
            os.path.join(_CASCADE_DIR, "haarcascade_frontalface_default.xml")
        )
    if _eye is None:
        _eye = cv2.CascadeClassifier(os.path.join(_CASCADE_DIR, "haarcascade_eye.xml"))
    return _face, _eye


def title_rejected(title: str) -> bool:
    """标题是否命中非人像黑名单。"""
    if not title:
        return False
    low = title.lower()
    return any(kw in low for kw in _TITLE_BLACKLIST)


def _looks_cartoon(img) -> bool:
    """粗略判断扁平卡通：量化后颜色种类很少。真人照片通常色彩丰富。"""
    small = cv2.resize(img, (80, 80))
    q = (small // 52).reshape(-1, 3)
    colors = set(map(tuple, q.tolist()))
    return len(colors) < _CARTOON_COLOR_THRESHOLD


def _detect_yunet(img, with_boxes: bool = False):
    """YuNet 检测。

    默认返回 (最大人脸面积占比, 检出数) 保持向后兼容；
    with_boxes=True 时返回 (最大占比, 检出数, boxes)，boxes 为
    [(x, y, w, h, img_w, img_h), ...] 归一化前的像素坐标（按输入尺寸）。
    """
    det = _load_yunet()
    if det is None:
        return None
    h, w = img.shape[:2]
    scale = min(1.0, _DETECT_MAX_SIDE / max(h, w))
    small = cv2.resize(img, None, fx=scale, fy=scale) if scale < 1.0 else img
    sh, sw = small.shape[:2]
    try:
        det.setInputSize((sw, sh))
        _, faces = det.detect(small)
    except Exception:
        return None
    if faces is None or not len(faces):
        return (0.0, 0, []) if with_boxes else (0.0, 0)
    area = float(sh * sw)
    boxes = [(float(f[0]), float(f[1]), float(f[2]), float(f[3]), sw, sh) for f in faces]
    ratios = [(bw * bh) / area * 100.0 for (x, y, bw, bh, _, _) in boxes]
    if with_boxes:
        return (max(ratios), len(faces), boxes)
    return (max(ratios), len(faces))


def _detect_haar(gray):
    """Haar 降级检测，返回 (最大可用人脸占比, 检出数)。"""
    face, eye = _load_haar()
    faces = face.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=8, minSize=(60, 60))
    if not len(faces):
        return (0.0, 0)
    h, w = gray.shape
    area = float(h * w)
    best = 0.0
    for (x, y, fw, fh) in faces:
        ratio = (fw * fh) / area * 100.0
        if ratio < 0.9:
            continue
        roi = gray[y : y + fh, x : x + fw]
        eyes = eye.detectMultiScale(roi, scaleFactor=1.1, minNeighbors=5)
        if len(eyes) >= 1 or ratio >= 2.0:
            best = max(best, ratio)
    return (best, len(faces))


def is_portrait(path_or_bytes, title: str = "", min_face_ratio: float = 0.9) -> bool:
    """判断是否为人像图（含较大的真人面部）。

    Args:
        path_or_bytes: 文件路径或图片字节
        title: 图片标题/文件名，用于黑名单过滤（可选）
        min_face_ratio: 人脸占画面面积的最小百分比，默认 0.9%

    Returns:
        True 仅当：标题未命中黑名单 + 检出入脸(占比达标) + 非扁平卡通
    """
    # 规则1：标题黑名单
    if title_rejected(title):
        return False

    if isinstance(path_or_bytes, (bytes, bytearray)):
        import numpy as np
        arr = np.frombuffer(path_or_bytes, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    else:
        img = cv2.imread(str(path_or_bytes))
    if img is None:
        return False

    # 规则4：扁平卡通检测
    if _looks_cartoon(img):
        return False

    # 规则2+3：优先 YuNet，降级 Haar
    yunet_result = _detect_yunet(img)
    if yunet_result is not None:
        max_ratio, n = yunet_result
        return max_ratio >= min_face_ratio

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if max(gray.shape) > 1600:
        scale = 1600.0 / max(gray.shape)
        gray = cv2.resize(gray, None, fx=scale, fy=scale)
    max_ratio, n = _detect_haar(gray)
    return max_ratio >= min_face_ratio


# ---- 人像构图分类：头像/特写、半身、全身 ----
# 判据：最大人脸高度 / 图片高度。经验阈值：
#   >= 0.33  脸占画面三分之一以上 -> 头像/特写
#   0.13~0.33 脸中等大小        -> 半身人像（肩胸以上）
#   < 0.13   脸较小            -> 全身人像
_FACE_H_CLOSEUP = 0.33
_FACE_H_HALF = 0.13


def classify_portrait(path_or_bytes, title: str = "") -> str:
    """按构图把人像分为 headshot（头像/特写）/ halfbody（半身）/ fullbody（全身）。

    基于 YuNet 检出的人脸框高度占图片高度比例；无法检测时返回 'unknown'。
    前置过滤标题黑名单与扁平卡通，避免动物图/设计图被误判为头像。
    这是启发式分类，边界附近会有误差，适合做大致归档/筛选而非精确标注。
    """
    # 前置过滤：黑名单标题（动物素材/表情包等）与扁平卡通图不参与分类
    if title and (title_rejected(title) or any(kw in title for kw in _NON_HUMAN_TITLE)):
        return "unknown"

    if isinstance(path_or_bytes, (bytes, bytearray)):
        import numpy as np
        arr = np.frombuffer(path_or_bytes, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    else:
        img = cv2.imread(str(path_or_bytes))
    if img is None:
        return "unknown"
    if _looks_cartoon(img):
        return "unknown"

    result = _detect_yunet(img, with_boxes=True)
    if result is None:
        # YuNet 不可用，尝试 Haar 粗判（只有框没有精确比例时按经验估计）
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        face, _ = _load_haar()
        faces = face.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=8, minSize=(40, 40))
        if not len(faces):
            return "unknown"
        x, y, fw, fh = max(faces, key=lambda f: f[2] * f[3])
        ratio = float(fh) / float(gray.shape[0])
    else:
        max_ratio, n, boxes = result
        if not boxes:
            return "unknown"
        # 取最大的人脸框（按面积）
        x, y, bw, bh, iw, ih = max(boxes, key=lambda b: b[2] * b[3])
        ratio = float(bh) / float(ih)

    if ratio >= _FACE_H_CLOSEUP:
        return "headshot"
    if ratio >= _FACE_H_HALF:
        return "halfbody"
    return "fullbody"
