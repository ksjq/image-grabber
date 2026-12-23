#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""多平台水印去除策略系统：专属脚本 + 通用脚本 + 自动匹配 + 效果评估。

架构：
  1. 各平台专属策略（B站/抖音/快手/小红书/微信视频号）——带平台先验（水印常驻角落+样式）
  2. 通用策略（角落异常检测 / 白字检测）——兜底所有未知平台
  3. MatchEngine：按来源平台算各策略匹配度，专属优先；专属效果不达标自动降通用
  4. evaluate()：改动比例 / 主体误伤 / 水印残留下降 三项打分，决定是否保留结果

对外接口：
  process_frames(raws, source_page='', quality_mode='auto') -> dict
    {
      'images': [jpeg bytes...],          # 处理后的图（可能=原图，若全部策略失败）
      'strategy': 'bilibili_glyph',       # 最终采用的策略
      'chain': ['bilibili_glyph'],        # 尝试过的策略链
      'evaluation': {...},                # 首帧效果评估
      'dewatermarked': bool,              # 是否真的去了水印
      'reason': ''
    }
  preview_frame(raw, source_page='') -> dict   # 试运行：返回前后对比+评估
"""
import base64
import cv2
import numpy as np

import remove_watermark as rw
import watermark_auto as wa

# ---------------------------------------------------------------- 平台先验
# (角落, 颜色特征, 水印常占区域比例)。专属策略据此限定搜索范围，减少误伤。
PLATFORM_HINTS = {
    "bilibili":  {"corners": ["tl"], "color": "white", "region": (0.00, 0.00, 0.58, 0.26)},
    "douyin":    {"corners": ["tr", "bl"], "color": "white", "region": (0.55, 0.00, 1.00, 0.18)},
    "kuaishou":  {"corners": ["br", "tr"], "color": "white", "region": (0.60, 0.70, 1.00, 1.00)},
    "xiaohongshu": {"corners": ["br", "bl"], "color": "white", "region": (0.45, 0.78, 1.00, 1.00)},
    "weixin":    {"corners": ["br"], "color": "white", "region": (0.55, 0.80, 1.00, 1.00)},
    "youtube":   {"corners": ["br"], "color": "white", "region": (0.60, 0.82, 1.00, 1.00)},
}


def detect_platform(source_page: str) -> str:
    """从来源链接识别平台。"""
    s = (source_page or "").lower()
    if "bilibili.com" in s or "b23.tv" in s or s.startswith("local://"):
        # local 文件默认按 B 站处理（本项目的图库来源），但也可能是别的
        return "bilibili" if s.startswith("local://") else "bilibili"
    if "douyin.com" in s or "iesdouyin.com" in s:
        return "douyin"
    if "kuaishou.com" in s:
        return "kuaishou"
    if "xiaohongshu.com" in s or "xhslink.com" in s:
        return "xiaohongshu"
    if "weixin.qq.com" in s or "weixin" in s or "channels.weixin" in s:
        return "weixin"
    if "youtube.com" in s or "youtu.be" in s:
        return "youtube"
    return "unknown"


# ---------------------------------------------------------------- 策略基类
class BaseStrategy:
    name = "base"
    platform = None
    priority = 0  # 数字越小越优先

    def match(self, platform: str, images: list) -> float:
        """匹配度 0~1。专属策略对对应平台给高分。"""
        return 0.0

    def regions(self, images: list, platform: str) -> list:
        """返回水印区域列表 [(x1,y1,x2,y2)]（原图绝对坐标）。"""
        return []

    def apply(self, images: list, regions: list) -> list:
        """对一批帧去水印，返回 jpeg bytes 列表。"""
        if not regions:
            return [self._encode(im) for im in images]
        masks = {}
        for im in images:
            m = np.zeros(im.shape[:2], np.uint8)
            for reg in regions:
                rm = self._mask(im, reg, images)
                if rm.shape == m.shape:
                    m[rm > 0] = 255
            masks[id(im)] = m
        out = []
        for im in images:
            repaired = cv2.inpaint(im, masks[id(im)], 3, cv2.INPAINT_TELEA)
            out.append(self._encode(repaired))
        return out

    def _mask(self, im, reg, images):
        return rw.build_mask_glyph(images, reg, absolute=True)

    @staticmethod
    def _encode(im) -> bytes:
        ok, buf = cv2.imencode(".jpg", im, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
        return buf.tobytes() if ok else b""


# ---------------------------------------------------------------- 专属策略
class BilibiliGlyphStrategy(BaseStrategy):
    """B站：左上角「作者名 + bilibili」白色半透明字，字形级多帧投票最准。"""
    name = "bilibili_glyph"
    platform = "bilibili"
    priority = 10

    def match(self, platform, images):
        return 0.95 if platform == "bilibili" else 0.0

    def regions(self, images, platform):
        h, w = images[0].shape[:2]
        # B站水印固定在左上角，用平台先验区域；同时跑自动检测确认
        auto = wa.detect_watermark_regions(images)
        hint = PLATFORM_HINTS["bilibili"]["region"]
        hint_reg = (int(w * hint[0]), int(h * hint[1]), int(w * hint[2]), int(h * hint[3]))
        # 自动检测若也指向左上则采用更大的 hint 区域（覆盖作者名+logo）
        for r in auto:
            if r[0] < w * 0.15 and r[1] < h * 0.2:
                return [hint_reg]
        return [hint_reg] if auto else []

    def _mask(self, im, reg, images):
        g = rw.build_mask_glyph(images, reg, absolute=True)
        s = rw.build_mask_stable(images, reg, absolute=True)
        return cv2.bitwise_or(g, s)


class DouyinCornerStrategy(BaseStrategy):
    """抖音：右上抖音号 + 左下/右下角标，半透明白字，角落先验 + 稳定异常。"""
    name = "douyin_corner"
    platform = "douyin"
    priority = 10

    def match(self, platform, images):
        return 0.95 if platform == "douyin" else 0.0

    def regions(self, images, platform):
        h, w = images[0].shape[:2]
        auto = wa.detect_watermark_regions(images)
        if not auto:
            return []
        out = []
        for r in auto:
            cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
            if cx > w * 0.6 and cy < h * 0.3:
                out.append((int(w * 0.55), 0, w, int(h * 0.22)))
            elif cx < w * 0.4 and cy > h * 0.7:
                out.append((0, int(h * 0.75), int(w * 0.45), h))
        return out[:2]

    def _mask(self, im, reg, images):
        return rw.build_mask_stable(images, reg, absolute=True)


class KuaishouCornerStrategy(BaseStrategy):
    """快手：右下角快手 logo + 作者，角落异常检测。"""
    name = "kuaishou_corner"
    platform = "kuaishou"
    priority = 10

    def match(self, platform, images):
        return 0.95 if platform == "kuaishou" else 0.0

    def regions(self, images, platform):
        h, w = images[0].shape[:2]
        auto = wa.detect_watermark_regions(images)
        if not auto:
            return []
        out = []
        for r in auto:
            cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
            if cx > w * 0.5 and cy > h * 0.6:
                out.append((int(w * 0.55), int(h * 0.72), w, h))
        return out[:1]

    def _mask(self, im, reg, images):
        return rw.build_mask_stable(images, reg, absolute=True)


class XiaohongshuCornerStrategy(BaseStrategy):
    """小红书：底部/右下角水印文字，角落异常检测。"""
    name = "xiaohongshu_corner"
    platform = "xiaohongshu"
    priority = 10

    def match(self, platform, images):
        return 0.95 if platform == "xiaohongshu" else 0.0

    def regions(self, images, platform):
        h, w = images[0].shape[:2]
        auto = wa.detect_watermark_regions(images)
        if not auto:
            return []
        out = []
        for r in auto:
            cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
            if cy > h * 0.7:
                out.append((0 if cx < w * 0.5 else int(w * 0.45),
                            int(h * 0.75), int(w * 0.55) if cx < w * 0.5 else w, h))
        return out[:1]

    def _mask(self, im, reg, images):
        return rw.build_mask_stable(images, reg, absolute=True)


class WeixinCornerStrategy(BaseStrategy):
    """微信视频号：右下角水印，角落异常检测。"""
    name = "weixin_corner"
    platform = "weixin"
    priority = 10

    def match(self, platform, images):
        return 0.95 if platform == "weixin" else 0.0

    def regions(self, images, platform):
        h, w = images[0].shape[:2]
        auto = wa.detect_watermark_regions(images)
        if not auto:
            return []
        out = []
        for r in auto:
            cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
            if cx > w * 0.5 and cy > h * 0.65:
                out.append((int(w * 0.55), int(h * 0.75), w, h))
        return out[:1]

    def _mask(self, im, reg, images):
        return rw.build_mask_stable(images, reg, absolute=True)


# ---------------------------------------------------------------- 通用策略
class GenericCornerStrategy(BaseStrategy):
    """通用：四角异常检测（任意颜色），不限平台。"""
    name = "generic_corner"
    priority = 50

    def match(self, platform, images):
        return 0.6  # 通用兜底，匹配度中等

    def regions(self, images, platform):
        return wa.detect_watermark_regions(images)

    def _mask(self, im, reg, images):
        g = rw.build_mask_glyph(images, reg, absolute=True)
        s = rw.build_mask_stable(images, reg, absolute=True)
        return cv2.bitwise_or(g, s)


class GenericWhiteTextStrategy(BaseStrategy):
    """通用：白色半透明文字（很多平台通用），局部白细节。"""
    name = "generic_white_text"
    priority = 60

    def match(self, platform, images):
        return 0.5

    def regions(self, images, platform):
        h, w = images[0].shape[:2]
        # 四角大条带
        return [(0, 0, int(w * 0.5), int(h * 0.2)),
                (int(w * 0.5), 0, w, int(h * 0.2)),
                (0, int(h * 0.8), int(w * 0.5), h),
                (int(w * 0.5), int(h * 0.8), w, h)]

    def _mask(self, im, reg, images):
        return rw.build_mask_glyph(images, reg, absolute=True)


STRATEGIES = [
    BilibiliGlyphStrategy(), DouyinCornerStrategy(), KuaishouCornerStrategy(),
    XiaohongshuCornerStrategy(), WeixinCornerStrategy(),
    GenericCornerStrategy(), GenericWhiteTextStrategy(),
]

# ---------------------------------------------------------------- 效果评估
def evaluate(before: np.ndarray, after_bytes: bytes, regions: list) -> dict:
    """评估去水印效果：改动比例 / 主体误伤 / 水印残留下降。

    返回 score(0~100) 和 passed(bool)。passed 为 False 表示该策略效果不佳，应降级或保留原图。
    """
    after = cv2.imdecode(np.frombuffer(after_bytes, np.uint8), cv2.IMREAD_COLOR)
    if after is None or after.shape != before.shape:
        return {"score": 0, "passed": False, "reason": "结果图无效"}
    diff = cv2.absdiff(before, after).astype(np.int16).max(axis=2)
    total = diff.size
    changed = int((diff > 12).sum())
    change_ratio = changed / total

    h, w = diff.shape
    # 主体区域（中心 60%×60%）改动——水印在角落，主体不该被大改
    cy1, cy2, cx1, cx2 = int(h * 0.2), int(h * 0.8), int(w * 0.2), int(w * 0.8)
    center = diff[cy1:cy2, cx1:cx2]
    center_ratio = int((center > 12).sum()) / center.size

    # 水印区改动强度（有改动才可能去掉了水印）
    region_change = 0.0
    if regions:
        masks = np.zeros((h, w), np.uint8)
        for x1, y1, x2, y2 in regions:
            masks[max(0, y1):min(h, y2), max(0, x1):min(w, x2)] = 255
        if int(masks.sum()) > 0:
            region_change = int(((diff > 12) & (masks > 0)).sum()) / max(1, int((masks > 0).sum()))

    # 打分：改动适中(0.1%~8%)、主体几乎不动(<3%)、水印区有实质改动(>8%)
    score = 100.0
    if change_ratio < 0.0005:
        score -= 60  # 几乎没动 → 没去掉
    elif change_ratio > 0.15:
        score -= 50  # 改动过大 → 可能误伤
    if center_ratio > 0.03:
        score -= 40  # 主体被改 → 误伤
    if region_change < 0.04:
        score -= 35  # 水印区没怎么动 → 没去掉
    score = max(0.0, min(100.0, score))
    passed = score >= 55 and center_ratio < 0.05 and region_change >= 0.03
    return {
        "score": round(score, 1), "passed": passed,
        "change_ratio": round(change_ratio * 100, 2),
        "center_change": round(center_ratio * 100, 2),
        "region_change": round(region_change * 100, 2),
        "reason": "OK" if passed else ("改动过小/未检出" if region_change < 0.04
                                       else "主体误伤过大" if center_ratio >= 0.05
                                       else "综合评分不足"),
    }


# ---------------------------------------------------------------- 匹配引擎
def process_frames(raws: list, source_page: str = "", quality_mode: str = "auto") -> dict:
    """自动匹配策略链处理一批帧：专属优先，不达标降级通用，全失败保留原图。

    quality_mode: 'auto'(自动确认) / 'keep_original_if_unsure'(保守，默认等效 auto)
    """
    images = [cv2.imdecode(np.frombuffer(r, np.uint8), cv2.IMREAD_COLOR) for r in raws]
    images = [im for im in images if im is not None]
    if not images:
        return {"images": raws, "strategy": "none", "chain": [],
                "evaluation": {"score": 0, "passed": False, "reason": "无有效图像"},
                "dewatermarked": False, "reason": "无有效图像"}

    platform = detect_platform(source_page)
    # 按匹配度从高到低排序（专属在前，通用在后）
    ranked = sorted(STRATEGIES, key=lambda s: -s.match(platform, images))
    chain = []
    best = None
    for strat in ranked:
        m = strat.match(platform, images)
        if m <= 0:
            continue
        try:
            regions = strat.regions(images, platform)
        except Exception:
            regions = []
        if not regions:
            chain.append({"strategy": strat.name, "status": "no_region"})
            continue
        try:
            out_bytes = strat.apply(images, regions)
        except Exception as exc:
            chain.append({"strategy": strat.name, "status": "error", "reason": str(exc)[:80]})
            continue
        ev = evaluate(images[0], out_bytes[0], regions)
        chain.append({"strategy": strat.name, "status": "evaluated",
                      "score": ev["score"], "passed": ev["passed"],
                      "region_change": ev["region_change"]})
        if ev["passed"]:
            best = {"images": out_bytes, "strategy": strat.name, "evaluation": ev,
                    "chain": chain, "dewatermarked": True, "reason": ""}
            break
        # 不达标 → 继续尝试下一个策略
        if best is None:
            best = {"images": out_bytes, "strategy": strat.name, "evaluation": ev,
                    "chain": chain, "dewatermarked": False, "reason": ev.get("reason", "")}

    if best is None:
        best = {"images": raws, "strategy": "none", "chain": chain,
                "evaluation": {"score": 0, "passed": False, "reason": "未匹配到策略"},
                "dewatermarked": False, "reason": "未匹配到策略"}
    else:
        best["platform"] = platform
        best["chain"] = chain
        # 保守模式：所有策略都不达标 → 保留原图
        if not best["dewatermarked"] and quality_mode == "auto":
            best["images"] = raws
            best["strategy"] = "none(kept_original)"
    return best


def preview_frame(raw: bytes, source_page: str = "") -> dict:
    """试运行：处理单帧，返回前后对比（base64）+ 评估，供前端展示确认。"""
    result = process_frames([raw], source_page)
    before_b64 = "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")
    after_raw = result["images"][0] if result["images"] else raw
    after_b64 = "data:image/jpeg;base64," + base64.b64encode(after_raw).decode("ascii")
    return {
        "before": before_b64, "after": after_b64,
        "strategy": result["strategy"], "platform": result.get("platform", ""),
        "evaluation": result["evaluation"], "chain": result["chain"],
        "dewatermarked": result["dewatermarked"], "reason": result.get("reason", ""),
        "passed": result["evaluation"].get("passed", False),
    }
