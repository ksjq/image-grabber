#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""清空视频缓存（命令行，不影响已入库图片）。

用法：
    python clear_cache.py          # 删除 _video_cache/ 下全部 *.mp4 与 *.json（保留 covers 子目录）
    python clear_cache.py --yes    # 不询问，直接删除

也可以双击源码目录的「清空缓存.bat」。
前端「视频截帧 → 缓存管理 → 清空缓存」清的就是这个目录（带进度条）。
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="清空视频缓存（_video_cache 下的 mp4/json）")
    ap.add_argument("--yes", "-y", action="store_true", help="不询问，直接删除")
    a = ap.parse_args(argv)

    try:
        import runtime_paths as rp
        cache = rp.data_path("_video_cache")
    except Exception:
        cache = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_video_cache")

    if not os.path.isdir(cache):
        print("缓存目录不存在：", cache)
        return 0
    files = []
    for name in os.listdir(cache):
        if name.endswith((".mp4", ".json")):
            p = os.path.join(cache, name)
            if os.path.isfile(p):
                files.append(p)
    if not files:
        print("缓存已经是空的（无 mp4/json 文件）")
        return 0
    total_bytes = sum(os.path.getsize(p) for p in files)
    print(f"缓存目录：{cache}")
    print(f"共 {len(files)} 个文件，{total_bytes / 1048576:.1f} MB（不会影响已入库的图片）")
    if not a.yes:
        try:
            ans = input("确认全部删除？(y/N): ").strip().lower()
        except EOFError:
            ans = ""
        if ans not in ("y", "yes"):
            print("已取消")
            return 0

    deleted = failed = 0
    t0 = time.time()
    n = len(files)
    for i, p in enumerate(files, 1):
        try:
            os.remove(p)
            deleted += 1
        except FileNotFoundError:
            pass
        except BaseException as exc:
            failed += 1
            if failed == 1:
                print(f"\n⚠ 删除被中断（{type(exc).__name__}）：可能是当前运行环境的安全策略限制批量删除。")
                print("  请在资源管理器里直接删除 _video_cache 下的 mp4/json 文件，或在本机终端运行本脚本。")
            break
        if i % 10 == 0 or i == n:
            pct = i / n * 100
            filled = int(pct / 4)
            bar = "#" * filled + "-" * (25 - filled)
            print(f"\r[{bar}] {pct:5.1f}%  ({i}/{n}) 已删 {deleted}", end="", flush=True)
    print()
    print(f"完成：已删除 {deleted} 个，失败/中断 {failed} 个，耗时 {time.time() - t0:.1f}s")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
