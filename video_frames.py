#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""视频截帧 → 图片图库（可选工具）

把视频里的画面截成图片，直接写入本项目的图库（gallery/ + manager.db），
复用现有的人像过滤、构图分类、疑似标记、SHA256 去重机制。

支持两类输入：
  1. B站视频 BV 号（匿名拿视频直链，需梯子环境）：python video_frames.py BV1xx411c7mD
  2. 本地视频文件：python video_frames.py D:/path/to/video.mp4

方法参考 GitHub 项目：
  - joelibaceta/video-keyframe-detector（关键帧思路）
  - chi0tzp/PyVideoFramesExtractor（OpenCV 截帧）
  - jinyu121/video2frame（易用封装）
本实现不依赖 ffmpeg，用项目已有的 opencv 5.1（cv2.VideoCapture）。

安全限制（防止误下超大文件）：
  - 视频时长上限 30 分钟
  - 单视频下载上限默认 1GB（api_keys.json 的 video_max_mb 可调，范围 50~8192 MB）
  - 每个视频最多截 12 帧（均匀采样）
  - 默认只保留检出入脸的帧（人像图库定位），--no-face 可关闭

合规：仅用于个人素材整理，请尊重版权与肖像权，勿用于违法违规内容。
"""
import argparse
import hashlib
import io
import json
import os
import re
import sqlite3
import sys
import time
from datetime import datetime

import cv2

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "manager.db")
GALLERY_ROOT = os.path.join(BASE_DIR, "gallery")
sys.path.insert(0, BASE_DIR)

MAX_DURATION_SEC = 30 * 60      # 30 分钟
_DEFAULT_MAX_VIDEO_MB = 1024    # 单视频下载上限默认 1GB（api_keys.json 的 video_max_mb 可调）
_VIDEO_MAX_MB_MIN = 50
_VIDEO_MAX_MB_MAX = 8192
MAX_FRAMES = 12


def max_video_bytes() -> int:
    """单个视频下载上限（字节）：api_keys.json 的 video_max_mb，缺省 1024，范围 50~8192。"""
    mb = 0
    try:
        import runtime_paths as _rp
        with open(_rp.data_path("api_keys.json"), "r", encoding="utf-8") as fh:
            mb = int((json.load(fh) or {}).get("video_max_mb") or 0)
    except Exception:
        mb = 0
    if mb <= 0:
        mb = _DEFAULT_MAX_VIDEO_MB
    return max(_VIDEO_MAX_MB_MIN, min(_VIDEO_MAX_MB_MAX, mb)) * 1024 * 1024


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def ensure_db():
    """确保 manager.db 已初始化（委托 app.init_db，避免重复建表逻辑）。"""
    import app
    app.init_db()


def bili_get_video_url(bvid: str, session=None, quality: int = 0):
    """B站拿视频直链，自动选账号可用的最高画质。

    qn: 16=360P 32=480P 64=720P 80=1080P 112=1080P+ 116=4K
    quality=0（默认）时请求 80（1080P），B站 API 会自动降级到当前账号可用的最高档：
      - 匿名：实测降到 720P（比旧的固定 360P 清晰一倍）
      - 登录普通账号：1080P 高清（无需大会员）
      - 大会员：1080P+/4K
    返回 (url, title, author, quality_desc)。
    """
    import image_scraper as s
    sess = session or s.make_session()
    s._bili_init_cookies(sess)  # 配置了登录 cookie 时会自动注入，决定能拿到的最高画质
    headers = {"Referer": "https://www.bilibili.com/"}
    v = sess.get(
        "https://api.bilibili.com/x/web-interface/view",
        params={"bvid": bvid}, headers=headers, timeout=20,
    ).json()
    if v.get("code") != 0:
        raise RuntimeError(f"获取视频信息失败: code={v.get('code')} {v.get('message','')}")
    data = v["data"]
    cid = data["cid"]
    title = data.get("title", bvid) or bvid
    owner = data.get("owner") or {}
    author = owner.get("name", "") or ""
    # 优先走 DASH（fnval=16）拿最高画质纯视频流：
    # 合流 mp4（fnval=0）登录也只给 720P；DASH 接口登录普通账号能拿 1080P、大会员能上 4K。
    # 截帧只需要视频流，不必下载音频合并。
    headers_ref = {"Referer": f"https://www.bilibili.com/video/{bvid}/"}
    qn = quality if quality in (16, 32, 64, 80, 112, 116) else 80
    dash = sess.get(
        "https://api.bilibili.com/x/player/playurl",
        params={"bvid": bvid, "cid": cid, "qn": qn, "fnval": 16, "fourk": 1},
        headers=headers_ref, timeout=20,
    ).json()
    dash_data = dash.get("data") or {}
    video_streams = (dash_data.get("dash") or {}).get("video") or []
    if video_streams:
        # quality=0 → 自动最高；指定 qn → 只在该档选流，没有则降到最接近的更低档
        if quality in (16, 32, 64, 80, 112, 116):
            sids = sorted({v.get("id", 0) for v in video_streams if v.get("id", 0) <= quality},
                          reverse=True)
        else:
            sids = sorted({v.get("id", 0) for v in video_streams}, reverse=True)
        best = None
        for sid in sids:
            cands = [v for v in video_streams if v.get("id") == sid]
            avc = next((v for v in cands if "avc" in (v.get("codecs") or "")), None)
            best = avc or cands[0]
            break  # 取最高档（或指定档的最高可用）
        url = (best.get("baseUrl") or best.get("base_url") or
               (best.get("backupUrl") or best.get("backup_url") or [""])[0])
        if url:
            aid = best.get("id", 0)
            w, h = best.get("width", 0), best.get("height", 0)
            qn_desc = {16: "360P 流畅", 32: "480P 标清", 64: "720P 准高清",
                       80: "1080P 高清", 112: "1080P+", 116: "4K"}.get(aid, f"qn={aid}")
            if w and h:
                qn_desc += f" ({w}×{h})"
            return url, title, author, qn_desc

    # 回退：合流 mp4（匿名/无 DASH 时用，逐级降级）
    p = None
    for trial_qn in (qn, 64, 32, 16):
        resp = sess.get(
            "https://api.bilibili.com/x/player/playurl",
            params={"bvid": bvid, "cid": cid, "qn": trial_qn, "fnval": 0, "fourk": 1},
            headers=headers_ref, timeout=20,
        ).json()
        if resp.get("code") == 0 and ((resp.get("data") or {}).get("durl") or []):
            p = resp
            break
    if not p:
        raise RuntimeError("获取视频直链失败：所有画质档位均不可用")
    pd = p["data"]
    url = pd["durl"][0]["url"]
    actual_qn = pd.get("quality", 0)
    qn_desc = {16: "360P 流畅", 32: "480P 标清", 64: "720P 准高清",
               80: "1080P 高清", 112: "1080P+", 116: "4K"}.get(actual_qn, f"qn={actual_qn}")
    return url, title, author, qn_desc


def download_video(url: str, session=None) -> bytes:
    """下载视频字节（带大小上限，默认 1GB，可用 api_keys.json 的 video_max_mb 调整）。"""
    import image_scraper as s
    sess = session or s.make_session()
    limit = max_video_bytes()
    r = sess.get(url, headers={"Referer": "https://www.bilibili.com/"},
                 timeout=(10, 60), stream=True)
    r.raise_for_status()
    buf = bytearray()
    size = 0
    # 总时长上限按体积放宽：200MB 内 300 秒，超出部分每 MB 加 1 秒，封顶 1800 秒
    over = max(0, limit // (1024 * 1024) - 200)
    deadline = time.time() + min(1800, 300 + over)
    for chunk in r.iter_content(1024 * 64):
        size += len(chunk)
        if size > limit:
            r.close()
            raise RuntimeError(
                f"视频超过 {limit // 1024 // 1024}MB 上限，已中止（可把 api_keys.json 的 video_max_mb 调大）")
        if time.time() > deadline:
            r.close()
            raise RuntimeError("视频下载超时，已中止")
        buf.extend(chunk)
    return buf


def extract_frames(video_bytes: bytes, max_frames: int = MAX_FRAMES,
                   need_face: bool = True, min_width: int = 400,
                   min_height: int = 300):
    """从视频字节均匀采样截帧，返回 [(PIL.Image, timestamp_sec), ...]。

    need_face=True 时只保留检出入脸的帧（用项目的 face_filter，兼容 YuNet）。
    """
    from PIL import Image
    arr = __import__("numpy").frombuffer(video_bytes, dtype=__import__("numpy").uint8)
    # cv2.VideoCapture 无法直接从内存读，写临时文件
    import tempfile
    tmp = tempfile.NamedTemporaryFile(suffix=".mp4", delete=False)
    tmp.write(video_bytes)
    tmp.close()
    frames = []
    cap = None
    try:
        cap = cv2.VideoCapture(tmp.name)
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        duration = n / fps if fps and n else 0
        if not duration:
            raise RuntimeError("无法读取视频时长")
        if duration > MAX_DURATION_SEC:
            raise RuntimeError(f"视频时长 {duration/60:.0f} 分钟超过 {MAX_DURATION_SEC//60} 分钟上限")
        # 均匀采样时间点（避开首尾黑帧）
        step = duration / (max_frames + 1)
        for i in range(1, max_frames + 1):
            t = step * i
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
            ok, frame = cap.read()
            if not ok:
                continue
            h, w = frame.shape[:2]
            if w < min_width or h < min_height:
                continue
            if need_face:
                try:
                    import face_filter
                    if not face_filter.is_portrait(frame, title=""):
                        continue
                except Exception:
                    pass  # 检测组件异常时放行，不阻断
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            frames.append((Image.fromarray(rgb), round(t, 1)))
    finally:
        if cap:
            cap.release()
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
    return frames


def classify_and_flags(img_bytes: bytes, title: str):
    """复用项目的构图分类与疑似标记。"""
    import face_filter
    comp, suspect = "unknown", 0
    try:
        comp = face_filter.classify_portrait(img_bytes, title=title)
    except Exception:
        pass
    try:
        words = tuple(r["word"] for r in get_conn().execute("SELECT word FROM blacklist"))
        suspect = 1 if face_filter.detect_suspect(title, words) else 0
    except Exception:
        pass
    return comp, suspect


def save_frames(frames, folder_name: str, author: str, source: str,
                known_hashes: set) -> int:
    """把截帧写入 gallery 目录 + manager.db，返回保存数量。"""
    from PIL import Image
    out_dir = os.path.join(GALLERY_ROOT, folder_name)
    os.makedirs(out_dir, exist_ok=True)
    conn = get_conn()
    saved = 0
    for i, (img, t) in enumerate(frames, 1):
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=92)
        data = buf.getvalue()
        digest = hashlib.sha256(data).hexdigest()
        if digest in known_hashes:
            continue
        fname = f"video_{int(time.time())}_{i:03d}_{int(t)}s.jpg"
        path = os.path.join(out_dir, fname)
        with open(path, "wb") as fh:
            fh.write(data)
        title = f"{author} 视频截帧 {int(t)}s"
        comp, suspect = classify_and_flags(data, title)
        conn.execute(
            """INSERT INTO images
               (task_id, author, file, rel_path, image_url, source_page,
                width, height, bytes, sha256, composition, suspect, created_at)
               VALUES (NULL,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (author, fname, f"{folder_name}/{fname}", "", source,
             img.width, img.height, len(data), digest, comp, suspect, now()),
        )
        conn.commit()
        known_hashes.add(digest)
        saved += 1
        print(f"  [{i}/{len(frames)}] 保存 {fname} ({img.width}x{img.height}, {t}s)")
    conn.close()
    return saved


def main() -> int:
    ap = argparse.ArgumentParser(description="视频截帧 → 图片图库")
    ap.add_argument("source", help="B站 BV 号 或 本地视频文件路径")
    ap.add_argument("--max-frames", type=int, default=MAX_FRAMES, help="最多截几帧（默认12）")
    ap.add_argument("--no-face", action="store_true", help="不要求检出入脸（默认只保留人像帧）")
    ap.add_argument("--author", default="", help="作者名（B站自动获取，本地文件可指定）")
    ap.add_argument("--min-width", type=int, default=400)
    ap.add_argument("--min-height", type=int, default=300)
    args = ap.parse_args()

    try:
        ensure_db()
    except Exception as exc:
        print(f"数据库初始化失败: {exc}")
        return 1

    src = args.source.strip()
    try:
        if os.path.isfile(src):
            print(f"读取本地视频: {src}")
            with open(src, "rb") as fh:
                video_bytes = fh.read()
            title = os.path.splitext(os.path.basename(src))[0]
            author = args.author or "本地视频"
            source = f"local://{src}"
            folder = "video_local"
        elif re.match(r"BV[a-zA-Z0-9]+", src):
            bvid = re.search(r"BV[a-zA-Z0-9]+", src).group(0)
            print(f"获取 B站视频 {bvid} ...")
            url, title, author, qn_desc = bili_get_video_url(bvid)
            print(f"  标题: {title[:60]}")
            print(f"  作者: {author or '未知'}")
            print(f"  画质: {qn_desc}")
            print("下载视频（受大小上限保护）...")
            video_bytes = download_video(url)
            print(f"  已下载 {len(video_bytes)//1024//1024} MB")
            source = f"https://www.bilibili.com/video/{bvid}"
            folder = f"video_{bvid}"
        else:
            print("无法识别输入：请提供 BV 号或本地视频文件路径")
            return 1
        print(f"截帧中（最多 {args.max_frames} 帧，{'仅人像' if not args.no_face else '全部帧'}）...")
        frames = extract_frames(video_bytes, args.max_frames, not args.no_face,
                                args.min_width, args.min_height)
        if not frames:
            print("没有符合条件的帧（可调低 --min-width/--min-height 或用 --no-face）")
            return 0
        conn = get_conn()
        known = {r[0] for r in conn.execute("SELECT sha256 FROM images WHERE sha256!=''")}
        conn.close()
        print(f"共截取 {len(frames)} 帧，开始入库...")
        saved = save_frames(frames, folder, author, source, known)
        print(f"完成：保存 {saved}/{len(frames)} 帧到图库（{folder}/）")
        return 0
    except Exception as exc:
        print(f"失败: {type(exc).__name__}: {str(exc)[:200]}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
