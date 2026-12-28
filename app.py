#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
图片抓取管理器 — Web 后端 (app.py)
=====================================================================
在 image_scraper.py 之上提供一套本地 Web 管理界面与 REST API，
实现抓取任务、图片、执行日志的增删查改，并可后台执行抓取。

【合规使用声明】
  仅用于个人合法的图片素材整理。图片版权归原作者所有，请遵守来源站点
  条款、尊重版权与肖像权；禁止用于跟踪骚扰、抓取私密或违法违规内容。
  详见 image_scraper.py 头部声明。

启动:
    python app.py            # 默认 http://127.0.0.1:5000
    python app.py --port 8080
=====================================================================
"""

import argparse
import base64
import hashlib
import io
import json
import os
import re
import sqlite3
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime

from flask import Flask, jsonify, redirect, request, send_from_directory

import image_scraper as scraper

import runtime_paths as _rp
import web_auth
BASE_DIR = _rp.DATA_DIR          # 数据目录：源码=脚本目录，exe=exe 同级（可写）
DB_PATH = _rp.data_path("manager.db")
GALLERY_ROOT = _rp.data_path("gallery")
STATIC_DIR = _rp.res_path("static")   # 只读资源：随 exe 打包
VIDEO_CACHE = _rp.data_path("_video_cache")
os.makedirs(GALLERY_ROOT, exist_ok=True)
os.makedirs(VIDEO_CACHE, exist_ok=True)

app = Flask(__name__, static_folder=STATIC_DIR, static_url_path="/static")
app.config["SEND_MAX_AGE"] = 0  # 静态文件不缓存，避免改了JS/HTML浏览器还用旧的

_db_lock = threading.Lock()
_conn = None

# 正在运行的任务 id 集合，防止重复启动
_running = set()
_running_lock = threading.Lock()

# 统一进度注册表：job_id -> {type, status, done, total, phase, detail, result, started_at}
PROGRESS = {}
_progress_lock = threading.Lock()


def progress_update(job_id: str, **fields):
    """原子更新进度条目。"""
    with _progress_lock:
        p = PROGRESS.setdefault(job_id, {"job_id": job_id, "status": "running",
                                          "done": 0, "total": 0, "phase": "", "detail": ""})
        p.update(fields)


class JobControl:
    """协作式任务控制：暂停/继续/停止。在循环安全点调用 wait_if_paused()。"""

    def __init__(self):
        self._cv = threading.Condition()
        self.paused = False
        self.stopped = False

    def wait_if_paused(self):
        """暂停时阻塞等待；返回 False 表示收到停止信号。"""
        with self._cv:
            while self.paused and not self.stopped:
                self._cv.wait(timeout=0.5)
            return not self.stopped

    def pause(self):
        with self._cv:
            self.paused = True
            self._cv.notify_all()

    def resume(self):
        with self._cv:
            self.paused = False
            self._cv.notify_all()

    def stop(self):
        with self._cv:
            self.stopped = True
            self.paused = False
            self._cv.notify_all()

    def state(self):
        with self._cv:
            return {"paused": self.paused, "stopped": self.stopped}


# 任务控制注册表：job_id -> JobControl
JOB_CONTROLS = {}
_job_ctrl_lock = threading.Lock()


def job_control(job_id: str) -> JobControl:
    with _job_ctrl_lock:
        c = JOB_CONTROLS.get(job_id)
        if c is None:
            c = JobControl()
            JOB_CONTROLS[job_id] = c
        return c


def job_control_drop(job_id: str):
    with _job_ctrl_lock:
        JOB_CONTROLS.pop(job_id, None)


def _sleep_with_control(ctrl, seconds: float) -> bool:
    """可被暂停/停止打断的等待。返回 False 表示收到停止信号。"""
    end = time.time() + max(0.0, float(seconds or 0))
    while time.time() < end:
        if not ctrl.wait_if_paused():
            return False
        time.sleep(min(0.5, max(0.0, end - time.time())))
    return True


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
    return _conn


def init_db() -> None:
    conn = get_conn()
    with _db_lock:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                mode TEXT NOT NULL DEFAULT 'author',
                query TEXT NOT NULL DEFAULT '',
                site TEXT NOT NULL DEFAULT '',
                pages INTEGER NOT NULL DEFAULT 2,
                per_page INTEGER NOT NULL DEFAULT 35,
                size_filter TEXT NOT NULL DEFAULT 'large',
                min_width INTEGER NOT NULL DEFAULT 1280,
                min_height INTEGER NOT NULL DEFAULT 720,
                author_dir INTEGER NOT NULL DEFAULT 1,
                portrait_only INTEGER NOT NULL DEFAULT 0,
                engines TEXT NOT NULL DEFAULT '["bing"]',
                match_mode TEXT NOT NULL DEFAULT 'any',
                workers INTEGER NOT NULL DEFAULT 4,
                delay REAL NOT NULL DEFAULT 0.5,
                status TEXT NOT NULL DEFAULT 'idle',
                created_at TEXT NOT NULL,
                last_run TEXT
            );

            CREATE TABLE IF NOT EXISTS images (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id INTEGER,
                author TEXT NOT NULL DEFAULT '',
                file TEXT NOT NULL,
                rel_path TEXT NOT NULL UNIQUE,
                image_url TEXT NOT NULL DEFAULT '',
                source_page TEXT NOT NULL DEFAULT '',
                width INTEGER NOT NULL DEFAULT 0,
                height INTEGER NOT NULL DEFAULT 0,
                bytes INTEGER NOT NULL DEFAULT 0,
                sha256 TEXT NOT NULL DEFAULT '',
                composition TEXT NOT NULL DEFAULT '',
                suspect INTEGER NOT NULL DEFAULT 0,
                favorite INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS blacklist (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                word TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id INTEGER NOT NULL,
                status TEXT NOT NULL,
                total INTEGER NOT NULL DEFAULT 0,
                saved INTEGER NOT NULL DEFAULT 0,
                message TEXT NOT NULL DEFAULT '',
                started_at TEXT NOT NULL,
                finished_at TEXT
            );

            CREATE TABLE IF NOT EXISTS pending_images (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id INTEGER, task_id INTEGER,
                file TEXT, rel_path TEXT, image_url TEXT, source_page TEXT,
                author TEXT, title TEXT,
                width INTEGER, height INTEGER, bytes INTEGER, sha256 TEXT,
                composition TEXT, suspect INTEGER DEFAULT 0,
                created_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_pending_run ON pending_images(run_id);

            CREATE INDEX IF NOT EXISTS idx_images_author ON images(author);
            CREATE INDEX IF NOT EXISTS idx_images_task ON images(task_id);
            CREATE INDEX IF NOT EXISTS idx_runs_task ON runs(task_id);
            """
        )
        # 兼容旧库：缺列则补上
        cols = {r[1] for r in conn.execute("PRAGMA table_info(tasks)")}
        if "portrait_only" not in cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN portrait_only INTEGER NOT NULL DEFAULT 0")
        if "engines" not in cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN engines TEXT NOT NULL DEFAULT '[\"bing\"]'")
        if "match_mode" not in cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN match_mode TEXT NOT NULL DEFAULT 'any'")
        img_cols = {r[1] for r in conn.execute("PRAGMA table_info(images)")}
        if "composition" not in img_cols:
            conn.execute("ALTER TABLE images ADD COLUMN composition TEXT NOT NULL DEFAULT ''")
        if "suspect" not in img_cols:
            conn.execute("ALTER TABLE images ADD COLUMN suspect INTEGER NOT NULL DEFAULT 0")
        conn.commit()


def q(sql: str, params=()) -> list:
    with _db_lock:
        rows = get_conn().execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def q1(sql: str, params=()):
    rows = q(sql, params)
    return rows[0] if rows else None


def execute(sql: str, params=()) -> int:
    with _db_lock:
        cur = get_conn().execute(sql, params)
        get_conn().commit()
        return cur.lastrowid


def execute_rc(sql: str, params=()) -> int:
    """执行写语句，返回受影响行数。

    用于区分「真的插入了」与「被 OR IGNORE 忽略掉了」——
    之前黑名单接口无论有没有真插入都记 added += 1，会谎报新增数量。
    """
    with _db_lock:
        cur = get_conn().execute(sql, params)
        get_conn().commit()
        return cur.rowcount


# ---------------------------------------------------------------- 任务执行

def available_memory_gb() -> float:
    """返回当前系统可用物理内存（GB）。Windows 用 GlobalMemoryStatusEx。"""
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
        return stat.ullAvailPhys / (1024 ** 3)
    except Exception:
        return -1.0  # 探测失败：不做限制


def adaptive_workers(base: int, run_id: int = 0) -> int:
    """按可用内存动态决定本次并发数，内存恢复后自动升回。

    阈值：
      >=2.5GB → 用满 base（用户设定，最多16）
      1.5~2.5GB → base 的一半
      0.8~1.5GB → 1
      <0.8GB → 1 且记录一条提示
    探测失败（返回-1）→ 用满 base，不影响原行为。
    """
    avail = available_memory_gb()
    if avail < 0:
        return base
    if avail >= 2.5:
        n = base
    elif avail >= 1.5:
        n = max(1, base // 2)
    elif avail >= 0.8:
        n = 1
    else:
        n = 1
        if run_id:
            execute("UPDATE runs SET message=? WHERE id=? AND message=''",
                    (f"内存紧张(可用{avail:.1f}GB)，已降为单线程；内存恢复后自动恢复并发", run_id))
    return max(1, min(16, n))


def run_task_worker(task_id: int, run_id: int) -> None:
    """后台线程：执行一次抓取任务，并把成功结果写入 images 表。"""
    try:
        task = q1("SELECT * FROM tasks WHERE id=?", (task_id,))
        if not task:
            execute("UPDATE runs SET status='error', message='任务不存在', finished_at=? WHERE id=?",
                    (now(), run_id))
            return
        progress_update(f"imgjob-{run_id}", type="image", task_id=task_id,
                        total=0, done=0, phase="收集中", detail="正在搜索候选图片…",
                        status="running", started_at=now())

        session = scraper.make_session()

        def _collect(cfg):
            """按任务配置收集候选（暂停后改词时用新配置重收）。"""
            mode = cfg["mode"]
            parts = [p.strip() for p in
                     str(cfg["query"]).replace("\n", ",").split(",") if p.strip()]
            authors = parts if mode == "author" else []
            keywords = parts if mode == "keyword" else []
            if not authors and not keywords:
                raise ValueError("任务的作者/关键词为空")
            match_mode = str(cfg.get("match_mode") or "any").lower()
            search_keywords = keywords
            if mode == "keyword" and match_mode == "all" and len(keywords) > 1:
                search_keywords = [" ".join(keywords)]
            stasks = scraper.build_search_tasks(search_keywords, authors, cfg["site"])
            try:
                engines = json.loads(cfg["engines"]) if cfg["engines"] else ["bing"]
            except (ValueError, TypeError):
                engines = ["bing"]
            found = scraper.collect_urls(
                session, stasks, cfg["pages"], cfg["per_page"],
                cfg["size_filter"], cfg["delay"], engines)
            if mode == "keyword" and match_mode == "fuzzy" and keywords:
                def _itxt(it):
                    return " ".join(str(it.get(k, "") or "") for k in
                                    ("title", "source", "url")).lower()
                def _frags(w):
                    w = str(w).lower()
                    return [w] if len(w) <= 2 else [w[i:i+2] for i in range(len(w)-1)]
                frags = [f for kw in keywords for f in _frags(kw) if f]
                found = [it for it in found if any(f in _itxt(it) for f in frags)]
            return found, cfg

        execute("UPDATE tasks SET status='running' WHERE id=?", (task_id,))
        items, task = _collect(task)
        img_job = f"imgjob-{run_id}"
        progress_update(img_job, type="image", task_id=task_id, total=len(items), done=0,
                        phase="抓取中", detail=f"{task['name']} · 收集到 {len(items)} 个候选",
                        status="running", started_at=now())

        # 已知 sha256：图片表 + 待选表都算（避免待选图二次抓取重复）
        known = {r["sha256"] for r in q("SELECT sha256 FROM images WHERE sha256!=''")}
        known |= {r["sha256"] for r in q("SELECT sha256 FROM pending_images WHERE sha256!=''")}
        hash_lock = threading.Lock()
        saved_counter = {"n": 0}

        # 输出目录：gallery/task_<id>_<name>
        folder = scraper.safe_filename(f"task_{task_id}_{task['name']}", 60)
        out_dir = os.path.join(GALLERY_ROOT, folder)
        os.makedirs(out_dir, exist_ok=True)
        # 用户自定义黑名单词（任务开始时读取一次，全局用于标记疑似）
        blacklist_words = tuple(r["word"] for r in q("SELECT word FROM blacklist"))

        def on_ok(info: dict) -> None:
            # download_one 内部已用 seen_hashes(=known) 完成内容去重，这里直接入库即可
            rel = f"{folder}/{info['file']}"
            # 构图分类：头像/半身/全身（基于 YuNet 人脸框占比，失败则为 unknown）
            composition = ""
            try:
                import face_filter
                saved_path = os.path.join(out_dir, info["file"])
                composition = face_filter.classify_portrait(
                    saved_path, title=f"{info.get('author','')} {os.path.basename(info['file'])}"
                )
            except Exception:
                composition = "unknown"
            # 疑似标记：标题命中默认敏感词或用户黑名单则标记，但不丢弃
            suspect = 0
            try:
                import face_filter
                title_for_check = f"{info.get('title','')} {info.get('author','')} {os.path.basename(info['file'])}"
                suspect = 1 if face_filter.detect_suspect(title_for_check, blacklist_words) else 0
            except Exception:
                pass
            try:
                # 抓取的图片先进入待选缓存，不直接入库；用户在前端勾选后再正式入库
                execute(
                    """INSERT OR IGNORE INTO pending_images
                       (run_id, task_id, file, rel_path, image_url, source_page,
                        author, title, width, height, bytes, sha256, composition, suspect, created_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        run_id,
                        task_id,
                        os.path.basename(info["file"]),
                        rel,
                        info["image_url"],
                        info["source_page"],
                        info["author"],
                        str(info.get("title", ""))[:120],
                        info["size"][0],
                        info["size"][1],
                        info["bytes"],
                        info["sha256"],
                        composition,
                        suspect,
                        now(),
                    ),
                )
                with hash_lock:
                    saved_counter["n"] += 1
                    n = saved_counter["n"]
                execute("UPDATE runs SET saved=? WHERE id=?", (n, run_id))
                progress_update(img_job, done=n, detail=f"已下载 {n} 张到待选区")
            except Exception:
                pass

        from concurrent.futures import ThreadPoolExecutor, as_completed

        base_workers = max(1, min(16, int(task["workers"])))
        # 内存感知分批：每批前按可用内存重算并发，内存恢复后下一批自动升回。
        # 批次大小 = 当前并发 × 4，避免一次性提交上千 future 占内存。
        idx = 0
        total_items = len(items)
        max_bytes = int(task["size_filter"] == "wallpaper") * 50 * 1024 * 1024 or 12 * 1024 * 1024
        _ctrl = job_control(f"imgjob-{run_id}")
        while idx < total_items:
            # 暂停/停止：每批开始前检查，阻塞期间不占用下载线程
            if not _ctrl.wait_if_paused():
                break
            # 暂停期间用户改了筛选词/配置 → 用新配置重新收集，重置进度
            fresh = q1("SELECT * FROM tasks WHERE id=?", (task_id,))
            if fresh:
                keys = ("query", "match_mode", "site", "pages", "per_page",
                        "size_filter", "engines", "min_width", "min_height", "portrait_only")
                if any(str(fresh.get(k) or "") != str(task.get(k) or "") for k in keys):
                    print(f"[重载] 任务配置已变更，用新筛选词重新收集")
                    new_items, task = _collect(fresh)
                    items = [it for it in new_items if it.get("url") not in
                             {x.get("url") for x in items[:idx]}]  # 已处理的不再抓
                    idx = 0
                    total_items = len(items)
                    base_workers = max(1, min(16, int(task["workers"])))
                    progress_update(img_job, total=total_items, done=0,
                                    phase="重新收集", detail=f"筛选词已更新，{total_items} 个新候选")
            workers = adaptive_workers(base_workers, run_id)
            batch_size = workers * 4
            batch = list(enumerate(items[idx:idx + batch_size], idx + 1))
            idx += batch_size
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [
                    pool.submit(
                        scraper.download_one,
                        item,
                        i,
                        total_items,
                        out_dir,
                        task["min_width"],
                        task["min_height"],
                        max_bytes,
                        known,
                        hash_lock,
                        session,
                        task["delay"],
                        bool(task["author_dir"]),
                        on_ok,
                        bool(task["portrait_only"]),
                    )
                    for i, item in batch
                ]
                for f in as_completed(futures):
                    try:
                        f.result()
                    except Exception:
                        pass

        if _ctrl.state().get("stopped"):
            execute("UPDATE runs SET status='stopped', saved=?, finished_at=?, "
                    "message='用户停止任务' WHERE id=?",
                    (saved_counter["n"], now(), run_id))
            progress_update(f"imgjob-{run_id}", status="stopped", phase="已停止",
                            detail=f"用户停止，已下载 {saved_counter['n']} 张到待选区", finished_at=now())
        else:
            execute(
                "UPDATE runs SET status='success', saved=?, finished_at=? WHERE id=?",
                (saved_counter["n"], now(), run_id),
            )
            progress_update(f"imgjob-{run_id}", status="done", phase="完成",
                            detail=f"已尝试 {len(items)} 个候选，{saved_counter['n']} 张进入待选区"
                                   f"（其余为下载失败/重复/不符合尺寸，可在任务卡片查看待选）",
                            finished_at=now())
        execute("UPDATE tasks SET status='idle', last_run=? WHERE id=?", (now(), task_id))
        job_control_drop(f"imgjob-{run_id}")
    except Exception as exc:  # noqa: BLE001
        execute(
            "UPDATE runs SET status='error', message=?, finished_at=? WHERE id=?",
            (str(exc), now(), run_id),
        )
        progress_update(f"imgjob-{run_id}", status="error", phase="失败",
                        detail=str(exc)[:120], finished_at=now())
        execute("UPDATE tasks SET status='idle' WHERE id=?", (task_id,))
    finally:
        with _running_lock:
            _running.discard(task_id)


# ---------------------------------------------------------------- 前端访问密码（可选）
# 在 api_keys.json 设置 web_password 后启用：
#   scope=gallery（默认）：只保护图片库（/media/* 与 /api/images/*，作者筛选 /api/images/authors 除外）
#   scope=all：整个前端（未登录页面跳 /login、API 401）
# 未设置密码时完全不拦截（保持原有免密行为）。

_PUBLIC_PATHS = ("/login", "/api/auth/", "/static/", "/favicon.ico", "/api/images/authors")


def _gallery_protected(path: str) -> bool:
    return path.startswith("/media/") or path == "/api/images" or path.startswith("/api/images/")


@app.before_request
def _web_auth_gate():
    if not web_auth.is_enabled():
        return None
    p = request.path or "/"
    if p.startswith(_PUBLIC_PATHS):
        return None
    if web_auth.check_token(request.cookies.get(web_auth.COOKIE_NAME, "")):
        return None
    if web_auth.get_scope() == "gallery" and not _gallery_protected(p):
        return None
    if p.startswith("/api/"):
        return jsonify({"error": "需要访问密码", "need_login": True}), 401
    return redirect("/login")


@app.route("/login")
def login_page():
    if not web_auth.is_enabled():
        return redirect("/")
    try:
        return send_from_directory(_rp.RES_DIR, "login.html")
    except Exception:
        return "login.html 缺失", 500


@app.route("/api/auth/status")
def api_auth_status():
    enabled = web_auth.is_enabled()
    scope = web_auth.get_scope() if enabled else "gallery"
    authed = (not enabled) or web_auth.check_token(request.cookies.get(web_auth.COOKIE_NAME, ""))
    return jsonify({"enabled": enabled, "scope": scope, "authed": authed})


def _set_auth_cookie(resp):
    resp.set_cookie(web_auth.COOKIE_NAME, web_auth.make_token(),
                    max_age=web_auth.TOKEN_TTL, httponly=True, samesite="Lax", path="/")
    return resp


@app.route("/api/auth/login", methods=["POST"])
def api_auth_login():
    d = request.get_json(force=True) or {}
    if not web_auth.is_enabled():
        return jsonify({"ok": True, "enabled": False})
    if not web_auth.verify_password(str(d.get("password", ""))):
        time.sleep(0.8)  # 减缓暴力尝试
        return jsonify({"error": "密码错误"}), 403
    return _set_auth_cookie(jsonify({"ok": True}))


@app.route("/api/auth/logout", methods=["POST"])
def api_auth_logout():
    resp = jsonify({"ok": True})
    resp.delete_cookie(web_auth.COOKIE_NAME, path="/")
    return resp


@app.route("/api/auth/set", methods=["POST"])
def api_auth_set():
    """设置/修改访问密码与生效范围；已启用时需已登录（有效 Cookie）或提供当前密码。

    body: {password: 新密码(至少4位; 留空=清除密码, 或已启用且带 scope 时仅改范围),
           scope: "gallery"|"all"（可选）, current: 当前密码（可选）}
    """
    d = request.get_json(force=True) or {}
    new = str(d.get("password", "") or "")
    cur = str(d.get("current", "") or "")
    scope = str(d.get("scope", "") or "").strip().lower()
    if scope and scope not in web_auth.SCOPES:
        return jsonify({"error": "生效范围无效"}), 400
    enabled = web_auth.is_enabled()
    if enabled:
        tok_ok = web_auth.check_token(request.cookies.get(web_auth.COOKIE_NAME, ""))
        if not tok_ok and not web_auth.verify_password(cur):
            return jsonify({"error": "需要先登录或输入当前密码"}), 403
    if new == "":
        if enabled and scope:
            web_auth.set_scope(scope)
            return jsonify({"ok": True, "enabled": True, "scope": scope})
        web_auth.clear_password()
        resp = jsonify({"ok": True, "enabled": False, "scope": "gallery"})
        resp.delete_cookie(web_auth.COOKIE_NAME, path="/")
        return resp
    r = web_auth.set_password(new, scope or None)
    if not r.get("ok"):
        return jsonify({"error": r.get("error", "设置失败")}), 400
    return _set_auth_cookie(jsonify({"ok": True, "enabled": True, "scope": web_auth.get_scope()}))


# ---------------------------------------------------------------- 页面/静态

@app.route("/")
def index():
    return send_from_directory(_rp.RES_DIR, "index.html")


@app.route("/media/<path:filename>")
def media(filename: str):
    return send_from_directory(GALLERY_ROOT, filename)


# ---------------------------------------------------------------- 视频截帧工作台
# 视频缓存到 _video_cache/（不进图库），前端通过 /api/video/stream 播放（支持 Range 拖动）

def _pick_best_video_format(formats: list, max_height: int = 0) -> dict | None:
    """从 yt-dlp 格式列表里挑画质最高的纯视频流（只要画面，截帧用）。

    max_height>0 时只在该高度及以下的格式里挑；0=自动最高。
    优先：有 url、vcodec 非 none、高度最大、码率最高；避免 audio-only。
    """
    def _valid(f):
        return (f.get("url") and f.get("vcodec") not in (None, "none")
                and (f.get("height") or 0) > 0)

    # 竖屏视频 height=1280 width=720，按 height<=max_height 会被误筛掉。
    # 用短边 min(width,height) 判断清晰度档位（横屏短边=高，竖屏短边=宽）。
    def _short(f):
        w, h = f.get("width") or 0, f.get("height") or 0
        return min(x for x in (w, h) if x) if (w and h) else (h or w)

    cands = [f for f in formats if _valid(f)
             and (not max_height or _short(f) <= max_height)]
    if not cands:
        # 放宽：该档位没有就取所有有效格式里短边最小的（避免"图文帖"误判）
        cands = [f for f in formats if _valid(f)]
    if not cands:
        return None
    return max(cands, key=lambda f: (f.get("height") or 0, f.get("width") or 0,
                                     f.get("tbr") or 0))


_DEFAULT_VIDEO_MAX_MB = 1024   # 单个视频下载上限默认 1GB（api_keys.json 的 video_max_mb 可调）
_VIDEO_MAX_MB_MIN = 50
_VIDEO_MAX_MB_MAX = 8192       # 上限 8GB，避免误填一个超大数字把磁盘/内存吃满


def _video_max_mb() -> int:
    """读取单个视频下载上限（MB）：api_keys.json 的 video_max_mb，缺省 1024，范围 50~8192。"""
    val = 0
    try:
        with open(_rp.data_path("api_keys.json"), "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
        if isinstance(cfg, dict):
            val = int(cfg.get("video_max_mb") or 0)
    except Exception:
        val = 0
    if val <= 0:
        val = _DEFAULT_VIDEO_MAX_MB
    return max(_VIDEO_MAX_MB_MIN, min(_VIDEO_MAX_MB_MAX, val))


def _video_max_bytes() -> int:
    return _video_max_mb() * 1024 * 1024


def _video_deadline_sec(size: int) -> int:
    """下载总时长上限：200MB 以内 300 秒，超出部分每 MB 加 1 秒，封顶 1800 秒。"""
    over = max(0, int(size or 0) - 200 * 1024 * 1024) // (1024 * 1024)
    return int(min(1800, 300 + over))


def _fmt_mb(n: int) -> str:
    return f"{n / 1048576:.1f} MB"


_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "Chrome/126 Safari/537.36")

# 高消耗视频风险提示阈值（只做提醒、由用户决定是否继续，不替用户拦截）
_RISK_SIZE_WARN_MB = 200      # 体积达到该值提示
_RISK_SIZE_STRONG_MB = 500    # 体积达到该值强提示
_RISK_DURATION_WARN_SEC = 10 * 60   # 时长达到该值提示
_RISK_DURATION_STRONG_SEC = 20 * 60  # 时长达到该值强提示


def _total_ram_bytes() -> int:
    """本机物理内存总量（字节）；取不到返回 0。"""
    try:
        if os.name == "nt":
            import ctypes

            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong),
                            ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong),
                            ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong),
                            ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = _MEMORYSTATUSEX()
            m.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
                return int(m.ullTotalPhys)
            return 0
        return int(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"))
    except Exception:
        return 0


def _video_risk_report(size: int = 0, duration: float = 0, quality: str = "",
                       limit: int = 0, title: str = "") -> dict:
    """评估高消耗视频的解析风险，返回给前端展示的风险报告；未达阈值返回 None。

    只列出用户可据以决策的硬指标（体积/时长/本机内存占比），不代替用户做决定。
    """
    limit = limit or _video_max_bytes()
    limit_mb = limit // 1048576
    size = max(0, int(size or 0))
    try:
        duration = max(0.0, float(duration or 0))
    except (TypeError, ValueError):
        duration = 0.0
    size_mb = size / 1048576.0
    reasons, score = [], 0

    if size_mb >= _RISK_SIZE_STRONG_MB:
        score += 3
        reasons.append(f"体积约 {_fmt_mb(size)}，解析时整个视频要整体读入内存（约占用同等大小的内存）并写入磁盘缓存")
    elif size_mb >= _RISK_SIZE_WARN_MB:
        score += 1
        reasons.append(f"体积约 {_fmt_mb(size)}，解析时会占用约同等大小的内存与磁盘缓存")
    if duration >= _RISK_DURATION_STRONG_SEC:
        score += 2
        reasons.append(f"时长约 {int(round(duration / 60))} 分钟，下载等待久，截帧定位（seek）可能较慢")
    elif duration >= _RISK_DURATION_WARN_SEC:
        score += 1
        reasons.append(f"时长约 {int(round(duration / 60))} 分钟，下载与截帧会比短视频更久")
    ram = _total_ram_bytes()
    if ram and size:
        ratio = size / ram
        if ratio >= 0.5:
            score += 3
            reasons.append(f"预计占用内存约 {_fmt_mb(size)}，超过本机内存（约 {ram / 1073741824:.1f} GB）的一半，可能卡顿甚至内存不足")
        elif ratio >= 0.25:
            score += 1
            reasons.append(f"预计占用内存约 {_fmt_mb(size)}，约占本机内存（约 {ram / 1073741824:.1f} GB）的 {ratio * 100:.0f}%，同时做别的事会明显变卡")
    if score <= 0:
        return None
    return {
        "level": "high" if score >= 3 else "medium",
        "title": (title or "")[:80],
        "size_mb": round(size_mb, 1),
        "duration_sec": int(round(duration)),
        "quality": quality or "",
        "memory_mb": round(size_mb, 1),
        "ram_gb": round(ram / 1073741824, 1) if ram else 0,
        "limit_mb": limit_mb,
        "reasons": reasons,
        "advice": ("解析期间会占用较多内存、磁盘缓存与时间，长时间多连接下载也更容易触发平台限流；"
                   "可降低画质、换较小/较短的视频，或关闭其它占内存的程序。是否继续由你判断。"),
    }


def _probe_remote_size(sess, url: str, headers: dict):
    """探测远端视频大小与是否支持 Range。返回 (size_or_0, supports_range)。

    先发 HEAD 看 Content-Length / Accept-Ranges；拿不到再用 Range: bytes=0-0 探针
    （206 时从 Content-Range 解析总大小）。探测失败不报错，返回 (0, False)。
    """
    size = 0
    supports_range = False
    try:
        r = sess.head(url, headers=headers, timeout=(10, 20), allow_redirects=True)
        if r.status_code < 400:
            cl = (r.headers.get("Content-Length") or "").strip()
            if cl.isdigit() and int(cl) > 0:
                size = int(cl)
            if "bytes" in (r.headers.get("Accept-Ranges") or "").lower():
                supports_range = True
        r.close()
    except Exception:
        pass
    if size and supports_range:
        return size, True
    try:
        h = dict(headers); h["Range"] = "bytes=0-0"
        r = sess.get(url, headers=h, timeout=(10, 20), stream=True)
        try:
            if r.status_code == 206:
                supports_range = True
                cr = r.headers.get("Content-Range") or ""
                if "/" in cr:
                    total = cr.rsplit("/", 1)[-1].strip()
                    if total.isdigit() and int(total) > 0:
                        size = int(total)
            elif r.status_code == 200 and not size:
                cl = (r.headers.get("Content-Length") or "").strip()
                if cl.isdigit():
                    size = int(cl)
        finally:
            r.close()
    except Exception:
        pass
    return size, supports_range


def _stream_download(sess, url: str, headers: dict, known_size: int = 0) -> bytearray:
    """单连接顺序下载（带大小上限与总时长上限，上限默认 1GB，可用 video_max_mb 调整）。

    用 bytearray 顺序追加，避免 chunks 列表 + join 的双份内存峰值。
    """
    limit = _video_max_bytes()
    limit_mb = limit // 1048576
    r = sess.get(url, headers=headers, timeout=(10, 60), stream=True)
    r.raise_for_status()
    cl = (r.headers.get("Content-Length") or "").strip()
    if not known_size and cl.isdigit():
        known_size = int(cl)
    if known_size and known_size > limit:
        r.close()
        raise RuntimeError(
            f"视频大小约 {_fmt_mb(known_size)}，超过 {limit_mb}MB 上限，无法下载（可把 api_keys.json 的 video_max_mb 调大，或换较小的视频/降低画质）")
    buf = bytearray()
    size = 0
    deadline = time.time() + _video_deadline_sec(known_size or limit)
    for chunk in r.iter_content(1024 * 64):
        size += len(chunk)
        if size > limit:
            r.close()
            raise RuntimeError(f"视频超过 {limit_mb}MB 上限，已中止（可把 api_keys.json 的 video_max_mb 调大）")
        if time.time() > deadline:
            r.close()
            raise RuntimeError("视频下载超时，已中止")
        buf.extend(chunk)
    return buf


def _range_download(sess, url: str, headers: dict, total: int, workers: int = 8) -> bytearray:
    """多线程 Range 分段下载后按序合并（仅当 CDN 支持 Range 且总大小已知时使用）。

    参考 YunX-Desktop 的 ChunkDownloader 思路：探测总大小 → 分段（Range）并发下载 →
    单段失败重试 3 次 → 全部成功后按顺序合并并校验总长度；失败由调用方回退整文件下载。
    预分配一整块 bytearray，各段下载完直接写入对应区间，避免「分段列表 + join」的双份内存。
    """
    import concurrent.futures as _cf
    part = max(1024 * 1024, min(8 * 1024 * 1024, (total + workers - 1) // workers))

    def _fetch(start: int, end: int) -> bytes:
        h = dict(headers); h["Range"] = f"bytes={start}-{end}"
        last_exc = None
        for attempt in range(3):  # 单段最多尝试 3 次（对应 CHUNK_RETRIES=3）
            try:
                r = sess.get(url, headers=h, timeout=(10, 60), stream=True)
                if r.status_code != 206:
                    r.close()
                    raise RuntimeError(f"分段下载失败（HTTP {r.status_code}）")
                buf = bytearray()
                for chunk in r.iter_content(1024 * 64):
                    buf.extend(chunk)
                if len(buf) != (end - start + 1):
                    raise RuntimeError(f"分段长度不符（{len(buf)} != {end - start + 1}）")
                return bytes(buf)
            except Exception as exc:
                last_exc = exc
                time.sleep(0.4 * (attempt + 1))
        raise last_exc or RuntimeError("分段下载失败")

    ranges, s = [], 0
    while s < total:
        e = min(total - 1, s + part - 1)
        ranges.append((s, e))
        s = e + 1
    buf = bytearray(total)
    with _cf.ThreadPoolExecutor(max_workers=min(workers, len(ranges))) as ex:
        futs = {ex.submit(_fetch, a, b): (a, b) for a, b in ranges}
        for fut in _cf.as_completed(futs):
            a, b = futs[fut]
            buf[a:b + 1] = fut.result()
    return buf


def _download_ytdlp_format(fmt: dict, page_url: str) -> bytes:
    """下载 yt-dlp 解析出的单个视频格式（带来源页 Referer 防盗链）。

    1) 先探测视频大小（yt-dlp 元数据 / HEAD / Range 探针）：超过上限立刻报错并提示实际大小，
       不再先下载到上限才中止；上限默认 1GB，可在 api_keys.json 的 video_max_mb 调整（50~8192）；
    2) 大小已知且 ≤ 上限、CDN 支持 Range 时用多线程分段下载后合并（抖音等 CDN 单连接限速时更快）；
    3) 不支持 Range 或分段失败自动回退单连接顺序下载（仍带大小与总时长上限）。
    国内平台（抖音/快手/B站）直连，避免梯子代理导致 CDN 连接失败。
    """
    import image_scraper as s
    url = fmt["url"]
    cn_hosts = ("douyin", "kuaishou", "bilibili", "snssdk", "ixigua", "toutiao", "bytedance")
    is_cn = any(h in (url + page_url).lower() for h in cn_hosts)
    sess = s.make_session(use_proxy=not is_cn)
    headers = {"Referer": page_url, "User-Agent":
               "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36"}
    if fmt.get("http_headers"):
        headers.update(fmt["http_headers"])

    limit = _video_max_bytes()
    limit_mb = limit // 1048576
    size = 0
    for k in ("filesize", "filesize_approx"):
        try:
            v = int(fmt.get(k) or 0)
            if v > 0:
                size = v
                break
        except (TypeError, ValueError):
            pass
    probe_size, supports_range = _probe_remote_size(sess, url, headers)
    if probe_size:
        size = probe_size
    if size and size > limit:
        raise RuntimeError(
            f"视频大小约 {_fmt_mb(size)}，超过 {limit_mb}MB 上限，无法下载（可把 api_keys.json 的 video_max_mb 调大，或换较小的视频/降低画质）")

    if supports_range and size >= 4 * 1024 * 1024:
        for _ in range(2):  # 分段整体最多尝试 2 轮，仍失败则回退整文件单连接下载
            try:
                return _range_download(sess, url, headers, size, workers=8)
            except Exception:
                time.sleep(0.5)
    return _stream_download(sess, url, headers, known_size=size)


def _video_meta_path(vid: str) -> str:
    return os.path.join(VIDEO_CACHE, vid + ".json")


def _video_file_path(vid: str) -> str:
    return os.path.join(VIDEO_CACHE, vid + ".mp4")


def _safe_unlink(path: str) -> str:
    """删除单个文件，返回 ok / missing / failed / blocked。

    某些运行环境的安全策略会用 SystemExit 等 BaseException 中断删除；
    这里捕获后返回 blocked，避免任务线程静默退出、进度永远停在 running。
    """
    try:
        os.remove(path)
        return "ok"
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "failed"
    except BaseException:
        return "blocked"


def _drop_video_cache(vid: str) -> int:
    """删除单个视频的缓存（mp4 + 元数据），返回删除的文件数；失败静默，不阻塞批量任务。"""
    n = 0
    for p in (_video_file_path(vid), _video_meta_path(vid)):
        try:
            if os.path.exists(p) and _safe_unlink(p) == "ok":
                n += 1
        except OSError:
            pass
    return n


@contextmanager
def _db_lock_timeout(timeout: float = 30):
    """带超时的数据库锁：拿不到锁就报错跳过当前视频，避免任务无限卡死。"""
    if not _db_lock.acquire(timeout=timeout):
        raise RuntimeError(f"数据库写锁等待超过 {timeout:g} 秒，已跳过当前视频")
    try:
        yield
    finally:
        _db_lock.release()


def _load_video_meta(vid: str) -> dict | None:
    try:
        with open(_video_meta_path(vid), "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _probe_video(path: str) -> dict:
    """用 cv2 读视频元信息。"""
    import cv2
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 0
    frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    cap.release()
    return {"fps": round(fps, 2), "frames": frames,
            "duration": round(frames / fps, 2) if fps else 0,
            "width": w, "height": h}


def _resolve_video_source(src: str, want_q: int) -> dict:
    """解析视频来源元信息（不下载视频）：本地文件 / B站 BV 号 / 分享链接。

    返回 {kind, title, author, page_url, fmt, url, qn_desc, duration}；失败抛异常。
    B站/链接解析会发网络请求（B站取播放地址、yt-dlp 解析格式），不下载视频本体。
    """
    if os.path.isfile(src):
        return {"kind": "local", "path": src,
                "title": os.path.splitext(os.path.basename(src))[0],
                "author": "本地视频", "page_url": f"local://{src}",
                "fmt": None, "url": "", "qn_desc": "本地文件", "duration": 0}
    if re.match(r"^BV[a-zA-Z0-9]+$", src) or (
            re.search(r"BV[a-zA-Z0-9]+", src) and "bilibili" in src.lower()):
        import video_frames as vf
        bvid = re.search(r"BV[a-zA-Z0-9]+", src).group(0)
        bili_qn = {1080: 80, 720: 64, 480: 32, 360: 16}.get(want_q, 0)
        url, title, author, qn_desc = vf.bili_get_video_url(bvid, quality=bili_qn)
        return {"kind": "bilibili", "bvid": bvid, "title": title, "author": author,
                "page_url": f"https://www.bilibili.com/video/{bvid}",
                "fmt": {"url": url}, "url": url, "qn_desc": qn_desc, "duration": 0}
    if src.lower().startswith(("http://", "https://", "magnet:")):
        import link_parser as lp
        info = lp.parse_link(src)
        title = str(info.get("title") or src)[:120]
        author = str(info.get("uploader") or info.get("channel") or "")
        fmt = _pick_best_video_format(info.get("formats") or [], want_q)
        if not fmt:
            raise RuntimeError("该链接是图文帖（无视频流）。请用「链接解析入库」功能存图，或提供一个视频链接")
        qn_desc = f"{fmt.get('width','?')}×{fmt.get('height','?')} {fmt.get('ext','')}"
        dur = info.get("duration") or fmt.get("duration") or 0
        try:
            dur = float(dur or 0)
        except (TypeError, ValueError):
            dur = 0.0
        return {"kind": "link", "title": title, "author": author, "page_url": src,
                "fmt": fmt, "url": fmt.get("url", ""), "qn_desc": qn_desc, "duration": dur}
    raise RuntimeError("无法识别：请提供视频链接、BV 号或本地文件路径")


_RESOLVE_CACHE = {}
_RESOLVE_TTL = 120  # 秒：预检与正式加载共用一次解析结果，避免链接/播放地址解析两次
_RESOLVE_LOCK = threading.Lock()


def _resolve_cache_drop(src: str, want_q: int):
    with _RESOLVE_LOCK:
        _RESOLVE_CACHE.pop((src, want_q), None)


def _get_resolved(src: str, want_q: int) -> dict:
    key = (src, want_q)
    now_ts = time.time()
    with _RESOLVE_LOCK:
        hit = _RESOLVE_CACHE.get(key)
        if hit and now_ts - hit[0] < _RESOLVE_TTL:
            return hit[1]
    res = _resolve_video_source(src, want_q)
    with _RESOLVE_LOCK:
        if len(_RESOLVE_CACHE) > 20:
            for k in [k for k, v in _RESOLVE_CACHE.items() if now_ts - v[0] >= _RESOLVE_TTL]:
                _RESOLVE_CACHE.pop(k, None)
            if len(_RESOLVE_CACHE) > 20:
                _RESOLVE_CACHE.clear()
        _RESOLVE_CACHE[key] = (now_ts, res)
    return res


def _bili_video_duration(bvid: str) -> float:
    """B站视频时长（秒），失败返回 0。"""
    try:
        import image_scraper as s
        sess = s.make_session(use_proxy=False)
        r = sess.get("https://api.bilibili.com/x/web-interface/view",
                     params={"bvid": bvid},
                     headers={"Referer": f"https://www.bilibili.com/video/{bvid}/",
                              "User-Agent": "Mozilla/5.0"}, timeout=8).json()
        if r.get("code") == 0:
            return float((r.get("data") or {}).get("duration") or 0)
    except Exception:
        pass
    return 0.0


def _video_precheck(src: str, want_q: int = 0) -> dict:
    """解析前预检（不下载视频）：估算体积/时长，给出高消耗风险报告。

    返回 {"risk": dict|None, "over_limit": str, "error": str, "size": int,
          "duration": float, "title": str, "quality": str}。
    预检失败不阻断正式加载（error 仅供前端判断），正式加载仍走原流程报错。
    """
    out = {"risk": None, "over_limit": "", "error": "", "size": 0,
           "duration": 0.0, "title": "", "quality": ""}
    try:
        res = _get_resolved(src, want_q)
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {str(exc)[:150]}"
        return out
    limit = _video_max_bytes()
    size, duration = 0, 0.0
    kind = res.get("kind")
    if kind == "local":
        try:
            size = os.path.getsize(res["path"])
        except OSError:
            size = 0
        try:
            duration = float((_probe_video(res["path"]) or {}).get("duration") or 0)
        except Exception:
            duration = 0.0
    elif kind == "bilibili":
        try:
            import image_scraper as s
            sess = s.make_session(use_proxy=False)
            size, _ = _probe_remote_size(sess, res["url"],
                                         {"Referer": res["page_url"] + "/", "User-Agent": _UA})
        except Exception:
            size = 0
        duration = _bili_video_duration(res.get("bvid") or "")
    else:
        fmt = res.get("fmt") or {}
        try:
            duration = float(res.get("duration") or 0)
        except (TypeError, ValueError):
            duration = 0.0
        for k in ("filesize", "filesize_approx"):
            try:
                v = int(fmt.get(k) or 0)
                if v > 0:
                    size = v
                    break
            except (TypeError, ValueError):
                pass
        if not size:
            try:
                url = fmt.get("url") or ""
                page_url = res.get("page_url") or src
                cn_hosts = ("douyin", "kuaishou", "bilibili", "snssdk",
                            "ixigua", "toutiao", "bytedance")
                is_cn = any(h in (url + page_url).lower() for h in cn_hosts)
                import image_scraper as s
                sess = s.make_session(use_proxy=not is_cn)
                headers = {"Referer": page_url, "User-Agent": _UA}
                if fmt.get("http_headers"):
                    headers.update(fmt["http_headers"])
                size, _ = _probe_remote_size(sess, url, headers)
            except Exception:
                size = 0
    out.update(size=size, duration=duration, title=(res.get("title") or "")[:120],
               quality=res.get("qn_desc") or "")
    if size and kind != "local" and size > limit:
        out["over_limit"] = (f"视频大小约 {_fmt_mb(size)}，超过 {limit // 1048576}MB 上限，无法下载"
                             f"（可把 api_keys.json 的 video_max_mb 调大，或换较小的视频/降低画质）")
        return out
    out["risk"] = _video_risk_report(size, duration, out["quality"], limit=limit,
                                     title=out["title"])
    return out


def _want_q(d: dict) -> int:
    q = str(d.get("quality", "auto")).lower()
    return 0 if q == "auto" else (int(q) if q.isdigit() else 0)


def _do_video_load(src: str, want_q: int, job_id: str = "") -> tuple:
    """加载视频核心逻辑，返回 (meta_dict, error_str)。job_id 存在时写进度。"""
    def prog(phase, detail, done=0, total=4):
        if job_id:
            progress_update(job_id, phase=phase, detail=detail, done=done, total=total)

    qn_desc = "—"
    prog("解析中", "正在分析视频来源…", 1)
    try:
        if not os.path.isfile(src):
            if re.match(r"^BV[a-zA-Z0-9]+$", src) or (
                    re.search(r"BV[a-zA-Z0-9]+", src) and "bilibili" in src.lower()):
                prog("获取B站地址", "正在解析 B站视频流…", 1)
            else:
                prog("解析链接", "正在调用解析器获取视频信息…", 1)
        resolved = _get_resolved(src, want_q)
        kind = resolved["kind"]
        title, author, page_url = resolved["title"], resolved["author"], resolved["page_url"]
        qn_desc = resolved["qn_desc"]
        if kind == "local":
            raw = open(resolved["path"], "rb").read()
        elif kind == "bilibili":
            import video_frames as vf
            prog("下载视频", f"正在下载 {title[:28]}…", 2)
            raw = vf.download_video(resolved["url"])
        else:
            prog("下载视频", f"正在下载 {title[:28]}…", 2)
            raw = _download_ytdlp_format(resolved["fmt"], page_url)
    except Exception as exc:
        _resolve_cache_drop(src, want_q)  # 缓存的直链/解析结果可能过期，下次重新解析
        return None, f"加载失败: {type(exc).__name__}: {str(exc)[:150]}"

    prog("写入缓存", f"已下载 {len(raw)//1024//1024} MB，正在保存…", 3)
    vid = hashlib.sha256(raw).hexdigest()[:16]
    path = _video_file_path(vid)
    if not os.path.exists(path):
        with open(path, "wb") as fh:
            fh.write(raw)
    try:
        meta = _probe_video(path)
    except Exception as exc:
        return None, f"读取视频失败: {str(exc)[:120]}"
    if meta["duration"] > 30 * 60:
        return None, "视频超过 30 分钟上限"
    meta.update({"vid": vid, "title": title[:120], "author": author,
                 "source_page": page_url, "size": len(raw), "quality": qn_desc})
    with open(_video_meta_path(vid), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)
    prog("完成", f"{title[:28]} · {meta['width']}×{meta['height']}", 4)
    return meta, None


@app.route("/api/video/precheck", methods=["POST"])
def video_precheck():
    """解析前预检（不下载视频）：估算体积/时长，高消耗时返回风险报告供用户决定。"""
    d = request.get_json(force=True) or {}
    src = str(d.get("source", "")).strip()
    if not src:
        return jsonify({"error": "请提供视频链接、BV 号或本地文件路径"}), 400
    return jsonify(_video_precheck(src, _want_q(d)))


def _video_load_gate(d: dict, src: str, want_q: int):
    """加载前的统一闸门：超上限报错；高消耗且用户未确认 → 409 让前端弹风险提示。

    返回 None（放行）或 (payload_dict, http_status)。
    """
    pre = _video_precheck(src, want_q)
    if pre.get("over_limit"):
        return {"error": pre["over_limit"], "over_limit": True}, 400
    if pre.get("error"):
        return {"error": pre["error"]}, 500
    if pre.get("risk") and not bool(d.get("confirmed")):
        return {"need_confirm": True, "risk": pre["risk"]}, 409
    return None


@app.route("/api/video/load", methods=["POST"])
def video_load():
    """同步加载视频（兼容旧调用），返回 vid+元信息。

    高消耗视频未带 confirmed=true 时返回 409 {need_confirm, risk}，由用户判断是否继续。
    """
    d = request.get_json(force=True) or {}
    src = str(d.get("source", "")).strip()
    want_q = _want_q(d)
    if not src:
        return jsonify({"error": "请提供视频链接、BV 号或本地文件路径"}), 400
    gate = _video_load_gate(d, src, want_q)
    if gate is not None:
        payload, code = gate
        return jsonify(payload), code
    meta, err = _do_video_load(src, want_q)
    if err:
        return jsonify({"error": err}), 500
    return jsonify(meta)


@app.route("/api/video/load-async", methods=["POST"])
def video_load_async():
    """异步加载视频，立即返回 job_id 供前端轮询进度。

    高消耗视频未带 confirmed=true 时返回 409 {need_confirm, risk}，由用户判断是否继续。
    """
    d = request.get_json(force=True) or {}
    src = str(d.get("source", "")).strip()
    want_q = _want_q(d)
    if not src:
        return jsonify({"error": "请提供视频链接、BV 号或本地文件路径"}), 400
    gate = _video_load_gate(d, src, want_q)
    if gate is not None:
        payload, code = gate
        return jsonify(payload), code
    job_id = uuid.uuid4().hex[:12]
    progress_update(job_id, type="video_load", total=4, done=0,
                    phase="排队中", detail="准备加载视频", status="running",
                    started_at=now())

    def _run():
        try:
            meta, err = _do_video_load(src, want_q, job_id)
            if err:
                progress_update(job_id, status="error", detail=err, finished_at=now())
            else:
                progress_update(job_id, status="done", phase="完成", done=4,
                                detail=f"{meta['title'][:30]} · {meta['width']}×{meta['height']}",
                                result=meta, finished_at=now())
        except Exception as exc:
            progress_update(job_id, status="error", detail=str(exc)[:150], finished_at=now())

    threading.Thread(target=_run, daemon=True).start()
    return jsonify({"ok": True, "job_id": job_id})


@app.route("/api/video/list")
def video_list():
    """列出已缓存的视频。"""
    out = []
    try:
        names = os.listdir(VIDEO_CACHE)
    except OSError:
        # 缓存目录被删/不可写时不应整页报错，返回空列表即可
        return jsonify([])
    for fn in names:
        if fn.endswith(".json"):
            m = _load_video_meta(fn[:-5])
            if m and os.path.exists(_video_file_path(m["vid"])):
                out.append(m)
    return jsonify(sorted(out, key=lambda x: x["vid"]))


@app.route("/api/video/stream/<vid>")
def video_stream(vid: str):
    """流式返回视频（Flask send_from_directory 支持 Range，可拖动进度条）。"""
    path = _video_file_path(vid)
    if not os.path.exists(path):
        return jsonify({"error": "视频不存在"}), 404
    return send_from_directory(VIDEO_CACHE, vid + ".mp4", mimetype="video/mp4",
                               conditional=True)


def _frame_at(path: str, t: float):
    """从视频取 t 秒处的帧，返回 PIL.Image。"""
    import cv2
    from PIL import Image
    cap = cv2.VideoCapture(path)
    cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
    ok, frame = cap.read()
    cap.release()
    if not ok:
        return None
    return Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))


def _img_to_b64(img, quality: int = 88) -> str:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode("ascii")


@app.route("/api/video/frame", methods=["POST"])
def video_frame():
    """截取指定时间点的一帧，返回 base64 图片（前端预览用）。"""
    d = request.get_json(force=True) or {}
    vid = str(d.get("vid", ""))
    try:
        t = float(d.get("t", 0))
    except (TypeError, ValueError):
        return jsonify({"error": "时间点无效"}), 400
    path = _video_file_path(vid)
    if not os.path.exists(path):
        return jsonify({"error": "视频不存在"}), 404
    img = _frame_at(path, t)
    if img is None:
        return jsonify({"error": "该时间点无法取帧"}), 400
    return jsonify({"t": t, "width": img.width, "height": img.height,
                    "image": "data:image/jpeg;base64," + _img_to_b64(img)})


_FRAMES_BUSY = set()            # 正在批量截帧的 vid：防重复点击/并发重复抓取（同一视频同时只允许一个任务）
_FRAMES_BUSY_LOCK = threading.Lock()


def _frames_batch_times(d: dict, duration: float):
    """计算单视频批量截帧的时间点，返回 (ts, label)；参数非法抛 ValueError。"""
    mode = d.get("mode", "interval")
    if mode == "count":
        n = max(1, min(30, int(d.get("count", 10))))
        ts = [duration * (i + 0.5) / n for i in range(n)]
        return ts, f"均匀取 {n} 帧"
    step = max(0.2, float(d.get("interval", 2)))
    ts, t = [], 0.0
    while t < duration and len(ts) < 30:
        ts.append(round(t, 2))
        t += step
    return ts, f"每 {step:g} 秒 1 帧"


def _fmt_ts(sec: float) -> str:
    s = max(0, int(sec or 0))
    return f"{s // 60:02d}:{s % 60:02d}"


@app.route("/api/video/frames-batch", methods=["POST"])
def video_frames_batch():
    """定帧批量截取（同步、兼容旧调用）：按间隔/数量均匀采样，返回 base64 帧列表（不入库）。

    同一视频同一时间只允许一个批量截帧任务，重复/并发提交返回 409（防重复抓取）。
    """
    d = request.get_json(force=True) or {}
    vid = str(d.get("vid", ""))
    meta = _load_video_meta(vid) or {}
    duration = float(meta.get("duration") or 0)
    path = _video_file_path(vid)
    if not os.path.exists(path) or duration <= 0:
        return jsonify({"error": "视频不存在或元信息缺失"}), 404
    try:
        ts, _label = _frames_batch_times(d, duration)
    except (TypeError, ValueError):
        return jsonify({"error": "参数无效"}), 400
    if not ts:
        return jsonify({"error": "没有可截取的时间点"}), 400
    with _FRAMES_BUSY_LOCK:
        if vid in _FRAMES_BUSY:
            return jsonify({"error": "该视频正在批量截帧中，请等待当前任务完成", "busy": True}), 409
        _FRAMES_BUSY.add(vid)
    try:
        frames = []
        for t in ts:
            img = _frame_at(path, t)
            if img is None:
                continue
            frames.append({"t": t, "width": img.width, "height": img.height,
                           "image": "data:image/jpeg;base64," + _img_to_b64(img)})
        return jsonify({"frames": frames, "count": len(frames)})
    finally:
        with _FRAMES_BUSY_LOCK:
            _FRAMES_BUSY.discard(vid)


@app.route("/api/video/frames-batch-async", methods=["POST"])
def video_frames_batch_async():
    """定帧批量截取（后台任务 + 进度）：立即返回 job_id，前端轮询 /api/progress/<job_id> 取进度与结果。

    - 同一视频同时只允许一个批量截帧任务：重复点击/并发提交返回 409（防重复抓取）；
    - 每截一帧更新进度（done/total/当前时间点）；
    - 可 /api/job/<job_id>/stop 停止，已生成的帧保留在结果里。
    """
    d = request.get_json(force=True) or {}
    vid = str(d.get("vid", ""))
    meta = _load_video_meta(vid) or {}
    duration = float(meta.get("duration") or 0)
    path = _video_file_path(vid)
    if not os.path.exists(path) or duration <= 0:
        return jsonify({"error": "视频不存在或元信息缺失"}), 404
    try:
        ts, label = _frames_batch_times(d, duration)
    except (TypeError, ValueError):
        return jsonify({"error": "参数无效"}), 400
    if not ts:
        return jsonify({"error": "没有可截取的时间点"}), 400
    with _FRAMES_BUSY_LOCK:
        if vid in _FRAMES_BUSY:
            return jsonify({"error": "该视频正在批量截帧中，请等待当前任务完成", "busy": True}), 409
        _FRAMES_BUSY.add(vid)
        job_id = uuid.uuid4().hex[:12]
    progress_update(job_id, type="video_frames", total=len(ts), done=0,
                    phase="批量截帧", detail=f"{label} · 准备中", status="running",
                    started_at=now())
    ctrl = job_control(job_id)

    def _run():
        frames = []
        try:
            for i, t in enumerate(ts, 1):
                if not ctrl.wait_if_paused():
                    break
                progress_update(job_id, done=i - 1, phase="批量截帧",
                                detail=f"{label} · 正在截取 {_fmt_ts(t)}（{i}/{len(ts)}）")
                img = _frame_at(path, t)
                if img is None:
                    continue
                frames.append({"t": t, "width": img.width, "height": img.height,
                               "image": "data:image/jpeg;base64," + _img_to_b64(img)})
            stopped = ctrl.state().get("stopped")
            result = {"frames": frames, "count": len(frames)}
            progress_update(job_id, done=len(frames) if stopped else len(ts),
                            phase="已停止" if stopped else "完成",
                            detail=(f"已停止，已生成 {len(frames)} 帧" if stopped
                                    else f"生成 {len(frames)}/{len(ts)} 帧"),
                            status="stopped" if stopped else "done",
                            result=result, finished_at=now())
        except Exception as exc:
            progress_update(job_id, status="error", phase="失败",
                            detail=f"{type(exc).__name__}: {str(exc)[:120]}", finished_at=now())
        finally:
            job_control_drop(job_id)
            with _FRAMES_BUSY_LOCK:
                _FRAMES_BUSY.discard(vid)

    threading.Thread(target=_run, daemon=True).start()
    return jsonify({"ok": True, "job_id": job_id, "total": len(ts)})


@app.route("/api/video/preview-dewatermark", methods=["POST"])
def preview_dewatermark():
    """试运行：对单帧跑策略链，返回去水印前后对比 + 效果评估，供用户确认。"""
    import watermark_strategies as ws
    d = request.get_json(force=True) or {}
    data_url = str(d.get("image", ""))
    try:
        raw = base64.b64decode(data_url.split(",", 1)[1] if "," in data_url else data_url)
    except Exception:
        return jsonify({"error": "图片数据无效"}), 400
    source = str(d.get("source_page", ""))
    try:
        result = ws.preview_frame(raw, source)
    except Exception as exc:
        return jsonify({"error": f"试运行失败: {type(exc).__name__}: {str(exc)[:120]}"}), 500
    return jsonify(result)


def _dewatermark_frames(raws: list, source_page: str = "") -> tuple:
    """用策略系统对一批帧去水印，返回 (处理后bytes列表, 策略信息dict)。

    自动匹配专属/通用策略，效果不达标保留原图。
    """
    import watermark_strategies as ws
    result = ws.process_frames(raws, source_page)
    return result["images"], result


@app.route("/api/video/save-frames", methods=["POST"])
def video_save_frames():
    """把前端选中的帧（base64 dataURL）写入图库；可选自动去水印。"""
    import video_frames as vf
    from PIL import Image
    d = request.get_json(force=True) or {}
    vid = str(d.get("vid", ""))
    frames = d.get("frames") or []
    if not frames:
        return jsonify({"error": "没有选中任何帧"}), 400
    meta = _load_video_meta(vid) or {}
    author = str(d.get("author") or meta.get("author") or "")
    source = str(d.get("source_page") or meta.get("source_page") or "")
    title = str(d.get("title") or meta.get("title") or "视频截帧")
    folder = f"video_{vid}" if vid else "video_manual"
    out_dir = os.path.join(GALLERY_ROOT, folder)
    os.makedirs(out_dir, exist_ok=True)

    # 先解码所有帧；可选批量去水印（多图交叉验证，字形级）
    raws = []
    for fr in frames:
        data_url = fr.get("image", "")
        raws.append(base64.b64decode(data_url.split(",", 1)[1] if "," in data_url else data_url))
    strategy_info = {"strategy": "none", "dewatermarked": False}
    if bool(d.get("dewatermark", False)):
        try:
            raws, strategy_info = _dewatermark_frames(raws, source)
        except Exception as exc:
            print(f"[dewatermark] 失败，保存原图: {exc}", flush=True)

    conn = sqlite3.connect(DB_PATH)
    known = {r[0] for r in conn.execute("SELECT sha256 FROM images WHERE sha256!=''")}
    saved = 0
    for fr, raw in zip(frames, raws):
        try:
            img = Image.open(io.BytesIO(raw)).convert("RGB")
            digest = hashlib.sha256(raw).hexdigest()
            if digest in known:
                continue
            t = float(fr.get("t", 0))
            fname = f"frame_{int(t*10):05d}_{saved+1:03d}.jpg"
            with open(os.path.join(out_dir, fname), "wb") as fh:
                fh.write(raw)
            frame_title = f"{title} {int(t)}s"
            comp, suspect = vf.classify_and_flags(raw, frame_title)
            with _db_lock:
                conn.execute(
                    """INSERT INTO images
                       (task_id,author,file,rel_path,image_url,source_page,
                        width,height,bytes,sha256,composition,suspect,created_at)
                       VALUES (NULL,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (author, fname, f"{folder}/{fname}", "", source,
                     img.width, img.height, len(raw), digest, comp, suspect, now()))
                conn.commit()
            known.add(digest)
            saved += 1
        except Exception:
            continue
    conn.close()
    return jsonify({"ok": True, "saved": saved, "folder": folder,
                    "dewatermarked": strategy_info.get("dewatermarked", False),
                    "strategy": strategy_info.get("strategy", "none"),
                    "evaluation": strategy_info.get("evaluation", {})})


def extract_bili_uid(raw: str) -> str:
    """从输入提取 B站 UID（数字），支持多种直链格式。

    优先级：space.bilibili.com/<uid> > 其它 bilibili 链接里的 mid 参数 > 纯数字 UID。
    关键：不能对整个链接用 re.sub(r'\\D','')，那会把 query 里的数字也拼进 UID。
    """
    s = str(raw or "").strip()
    # 1) 标准空间直链：https://space.bilibili.com/<uid>?spm_id_from=...
    m = re.search(r"space\.bilibili\.com/(\d+)", s)
    if m:
        return m.group(1)
    # 2) 短链/其它 bilibili 链接里带 mid= 参数
    m = re.search(r"[?&]mid=(\d+)", s)
    if m:
        return m.group(1)
    # 3) 移动端 m.bilibili.com/space/uid
    m = re.search(r"bilibili\.com/space/(\d+)", s)
    if m:
        return m.group(1)
    # 4) bilibili.com 域名下的兜底：路径末尾的数字（非 BV 号）
    if "bilibili.com" in s and not re.search(r"BV[a-zA-Z0-9]", s):
        m = re.search(r"bilibili\.com/(\d+)(?:/|\?|$)", s)
        if m:
            return m.group(1)
    # 5) 纯数字 UID（整串就是数字，不能含字母/符号）
    if re.fullmatch(r"\d{1,20}", s):
        return s
    return ""


def detect_creator_platform(raw: str) -> str:
    """从输入识别平台：bilibili / douyin / kuaishou。"""
    s = (raw or "").strip().lower()
    if "douyin.com" in s or "iesdouyin" in s or s.startswith("ms4wl"):
        return "douyin"
    if "kuaishou.com" in s or "kuaishouapp" in s or re.match(r"^3x[a-z0-9]{8,}$", s):
        return "kuaishou"
    return "bilibili"  # 默认 B站（纯数字 UID）


def _download_video_for_item(item: dict, quality: int = 0) -> bytes:
    """通用视频下载：B站走DASH(可1080P)，抖音/快手走 link_parser+yt-dlp。

    item 需含 bvid（BVxxx / dy_xxx / ks_xxx）与可选 url（真实作品链接）。
    """
    bid = str(item.get("bvid", ""))
    page = str(item.get("url") or item.get("source_page") or "")
    if bid.startswith("BV"):
        import video_frames as vf
        url, title, author, qn = vf.bili_get_video_url(bid, quality=quality)
        return vf.download_video(url)
    # 抖音/快手：用 link_parser 解析出最高画质视频流
    import link_parser as lp
    if not page:
        if bid.startswith("dy_"):
            page = f"https://www.douyin.com/video/{bid[3:]}"
        elif bid.startswith("ks_"):
            page = f"https://www.kuaishou.com/short-video/{bid[3:]}"
        else:
            raise RuntimeError(f"未知视频标识: {bid}")
    info = lp.parse_link(page)
    fmt = _pick_best_video_format(info.get("formats") or [],
                                  quality if quality in (360, 480, 720, 1080) else 0)
    if not fmt:
        raise RuntimeError("该作品没有可下载的视频流（可能是图文帖）")
    return _download_ytdlp_format(fmt, page)


def _bili_video_count(sess, uid: str) -> int:
    """查 B站博主投稿视频总数（space/navnum 接口；失败返回 0，不影响主流程）。"""
    try:
        r = sess.get("https://api.bilibili.com/x/space/navnum",
                     params={"mid": uid},
                     headers={"Referer": f"https://space.bilibili.com/{uid}",
                              "User-Agent": "Mozilla/5.0"},
                     timeout=8).json()
        if r.get("code") == 0:
            return int((r.get("data") or {}).get("video") or 0)
    except Exception:
        pass
    return 0


def _fetch_creator_videos(uid: str, max_items: int = 0, batch_size: int = 20,
                          batch_pause: float = 1.5, progress=None) -> list:
    """抓 B站博主动态里的视频列表（BV号/标题/封面/时长），供封面墙选取。

    max_items: 0/空 = 尽量抓全部（动态 feed 翻页上限 60 页）
    batch_size/batch_pause: 每抓满 batch_size 个暂停 batch_pause 秒，分批抓取降低风控
    progress: 可选回调 progress(done, phase, detail)
    """
    import image_scraper as s
    sess = s.make_session()
    s._bili_init_cookies(sess)
    uid = extract_bili_uid(uid)
    out, offset = [], None
    seen = set()
    target = int(max_items or 0)
    if target <= 0:
        target = 2000
    batch_size = max(1, int(batch_size or 20))
    batch_pause = max(0.0, float(batch_pause or 0.0))
    max_pages = 60 if target >= 2000 else max(8, min(60, target // 10 + 3))
    next_batch = batch_size

    def _prog(done, phase="抓取中", detail=""):
        if progress:
            try:
                progress(done, phase, detail)
            except Exception:
                pass

    headers = {"Referer": f"https://space.bilibili.com/{uid}/dynamic",
               "User-Agent": "Mozilla/5.0"}
    for page in range(max_pages):
        params = {"host_mid": uid, "features": "itemOpusStyle"}
        if offset:
            params["offset"] = offset
        data = None
        for attempt in range(3):  # B站随机 -352，重试
            try:
                r = sess.get("https://api.bilibili.com/x/polymer/web-dynamic/v1/feed/space",
                             params=params, headers=headers, timeout=20).json()
                if r.get("code") == 0:
                    data = r.get("data") or {}
                    break
            except Exception:
                pass
            time.sleep(1.2)
        if not data:
            break
        items = data.get("items") or []
        for it in items:
            md = ((it.get("modules") or {}).get("module_dynamic") or {})
            major = md.get("major") or {}
            if major.get("type") != "MAJOR_TYPE_ARCHIVE":
                continue
            a = major.get("archive") or {}
            bvid = a.get("bvid")
            if not bvid or bvid in seen:
                continue
            seen.add(bvid)
            cover = a.get("cover") or ""
            if cover.startswith("//"):
                cover = "https:" + cover
            out.append({
                "bvid": bvid,
                "title": str(a.get("title") or "")[:120],
                "cover": cover,
                "duration": a.get("duration") or 0,  # 秒
                "author": str((md.get("author") or {}).get("name") or a.get("author_name") or ""),
            })
            if len(out) >= target:
                break
        _prog(len(out), "抓取中", f"已抓到 {len(out)} 个视频（第 {page + 1} 页）…")
        if len(out) >= target:
            break
        if (batch_size and len(out) >= next_batch and len(out) < target):
            _prog(len(out), "批次休息",
                  f"已抓 {len(out)} 个，暂停 {batch_pause:g} 秒后继续下一批…")
            time.sleep(batch_pause)
            next_batch = len(out) + batch_size
        offset = data.get("offset")
        if not data.get("has_more") or not offset:
            break
    _prog(len(out), "完成", f"共抓到 {len(out)} 个视频")
    return out[:target]


@app.route("/api/credentials/status")
def api_credentials_status():
    """登录凭证状态（B站/抖音/快手）。"""
    import credentials
    return jsonify(credentials.status())


@app.route("/api/credentials/login/<platform>", methods=["POST"])
def api_credentials_login(platform: str):
    """辅助登录：打开浏览器让用户扫码（后台线程）。"""
    import credentials
    return jsonify(credentials.login_async(platform))


@app.route("/api/credentials/set", methods=["POST"])
def api_credentials_set():
    """手动填入 cookie（B站写配置；抖音/快手引导辅助登录）。"""
    import credentials
    d = request.get_json(force=True) or {}
    return jsonify(credentials.set_cookie(d.get("platform", ""), d.get("cookie", "")))


@app.route("/api/credentials/clear", methods=["POST"])
def api_credentials_clear():
    """清除凭证。"""
    import credentials
    d = request.get_json(force=True) or {}
    return jsonify(credentials.clear_cookie(d.get("platform", "")))


# ---------------------------------------------------------------- 浏览器

@app.route("/api/browser/status", methods=["GET"])
def api_browser_status():
    """浏览器状态：探测到的 Chromium 系浏览器、当前使用的、窗口模式。"""
    import browser_env
    try:
        return jsonify(browser_env.status())
    except Exception as exc:
        return jsonify({"available": False, "error": f"{type(exc).__name__}: {str(exc)[:100]}"})


@app.route("/api/browser/select", methods=["POST"])
def api_browser_select():
    """手动选择浏览器（写 browser.json）。kind 传 chrome/edge/chromium/brave；
    path 传浏览器可执行文件完整路径（优先于 kind）。"""
    import browser_env
    d = request.get_json(force=True) or {}
    return jsonify(browser_env.select(d.get("kind", ""), d.get("path", "")))


@app.route("/api/browser/reset", methods=["POST"])
def api_browser_reset():
    """清除手动指定，恢复自动探测。"""
    import browser_env
    return jsonify(browser_env.reset_selection())


@app.route("/api/runtime-info", methods=["GET"])
def api_runtime_info():
    """运行环境信息：平台、数据目录、浏览器模式（给界面与排障用）。"""
    import platform as _pl
    info = {
        "platform": _pl.system(),
        "machine": _pl.machine(),
        "python": _pl.python_version(),
        "frozen": bool(getattr(sys, "frozen", False)),
    }
    try:
        info.update(_rp.data_dir_info())
    except Exception:
        pass
    try:
        import browser_env
        info["browser_mode"] = browser_env.get_mode()
    except Exception:
        info["browser_mode"] = "unknown"
    return jsonify(info)


@app.route("/api/shutdown", methods=["POST"])
def api_shutdown():
    """退出程序（回退到系统浏览器时没有独立窗口，需要一个退出入口）。

    安全：只接受同源 JSON 请求（跨站表单无法带 application/json，
    会被浏览器预检拦截），并校验 Origin。
    """
    origin = (request.headers.get("Origin") or "").strip()
    if origin:
        from urllib.parse import urlparse
        u = urlparse(origin)
        host = (u.hostname or "").lower()
        if u.scheme != "http" or host not in ("127.0.0.1", "localhost", "::1"):
            return jsonify({"ok": False, "error": "拒绝跨站请求"}), 403
    if not (request.is_json or request.data):
        return jsonify({"ok": False, "error": "需要 JSON 请求"}), 400

    def _quit():
        time.sleep(0.4)
        try:
            os._exit(0)
        except Exception:
            pass

    threading.Thread(target=_quit, daemon=True).start()
    return jsonify({"ok": True, "msg": "程序已退出"})


@app.route("/api/creator/login-status")
def creator_login_status():
    """查询抖音/快手浏览器登录态（只读 Cookies 文件，不打开浏览器）。"""
    out = {}
    for plat in ("douyin", "kuaishou"):
        try:
            mod = __import__(f"creator_{plat}")
            out[plat] = bool(mod.profile_ok())
        except Exception:
            out[plat] = False
    return jsonify(out)


@app.route("/api/creator/info", methods=["POST"])
def creator_info():
    """先查作者信息（名字/头像/粉丝/签名）供确认，避免 UID 输错抓无用封面。

    用 x/web-interface/card 接口（轻量、单请求），不抓任何视频。
    """
    d = request.get_json(force=True) or {}
    raw = str(d.get("uid", "")).strip()
    # 前端主动选择的站点优先；auto 才按链接特征自动识别
    explicit = str(d.get("platform", "auto")).strip().lower()
    platform = explicit if explicit in ("bilibili", "douyin", "kuaishou")         else detect_creator_platform(raw)

    if platform in ("douyin", "kuaishou"):
        # 抖音/快手：用登录态浏览器抓作者信息（昵称/头像），供确认卡展示
        name = "抖音" if platform == "douyin" else "快手"
        try:
            mod = __import__(f"creator_{platform}")
            logged = mod.profile_ok()
        except Exception:
            logged = False
        if not logged:
            return jsonify({"uid": raw[:60], "platform": platform,
                            "name": f"{name}博主（未登录）", "face": "", "fans": 0,
                            "sign": "", "level": None, "source": "browser",
                            "need_login": True, "video_count": 0,
                            "hint": f"请在「登录凭证」面板点「辅助登录」完成扫码"})
        # 已登录：真正抓作者信息
        try:
            prof = mod.fetch_profile(raw)
            return jsonify({"uid": prof.get("sec_uid") or prof.get("douyin_id") or raw[:60],
                            "platform": platform,
                            "name": prof.get("name") or f"{name}博主",
                            "face": prof.get("face") or "",
                            "fans": prof.get("fans") or 0,
                            "sign": prof.get("sign") or "",
                            "level": None, "source": "browser",
                            "need_login": False, "hint": "",
                            "video_count": int(prof.get("video_count") or 0),
                            "resolved_id": prof.get("douyin_id", "")})
        except Exception as exc:
            return jsonify({"uid": raw[:60], "platform": platform,
                            "name": f"{name}博主（信息获取失败）",
                            "face": "", "fans": 0, "sign": "",
                            "level": None, "source": "browser",
                            "need_login": False, "video_count": 0,
                            "hint": str(exc)[:80]})

    uid = extract_bili_uid(raw)
    if not uid:
        return jsonify({"error": "请提供 B站 UID 或主页链接"}), 400
    try:
        import image_scraper as s
        sess = s.make_session()
        vcount = _bili_video_count(sess, uid)
        # 优先用动态 feed 的作者信息（接口稳定，card 接口常撞 -352 风控）
        feed_ok = False
        for attempt in range(3):
            try:
                fr = sess.get("https://api.bilibili.com/x/polymer/web-dynamic/v1/feed/space",
                              params={"host_mid": uid},
                              headers={"Referer": f"https://space.bilibili.com/{uid}/dynamic"},
                              timeout=15).json()
                if fr.get("code") == 0:
                    items = (fr.get("data") or {}).get("items") or []
                    # 按 mid 精确匹配博主本人（跳过转发的别人动态）
                    for it in items:
                        ma = ((it.get("modules") or {}).get("module_author") or {})
                        if str(ma.get("mid") or "") == uid and ma.get("name"):
                            face = ma.get("face") or ma.get("avatar") or ""
                            if face.startswith("//"):
                                face = "https:" + face
                            return jsonify({"uid": uid, "name": ma["name"], "face": face,
                                            "fans": None, "sign": "", "level": None,
                                            "video_count": vcount,
                                            "source": "dynamic"})
                    feed_ok = True  # feed 通了但没匹配到作者，继续用 card 补全粉丝数
                    break
            except Exception:
                pass
            time.sleep(1.0)

        # card 接口补粉丝/签名/等级（有随机风控，重试）
        r = None
        for attempt in range(5):
            r = sess.get("https://api.bilibili.com/x/web-interface/card",
                         params={"mid": uid}, headers={"Referer": "https://www.bilibili.com/"},
                         timeout=15).json()
            if r.get("code") == 0:
                break
            time.sleep(1.2)
        if r is None or r.get("code") != 0:
            if feed_ok:
                return jsonify({"error": "动态里没找到该博主，且作者详情接口被风控，请稍后重试"}), 404
            return jsonify({"error": f"查不到该 UID 的作者（code={r.get('code') if r else '?'}）：{r.get('message','') if r else ''}"}), 404
        data = r.get("data") or {}
        card = data.get("card") or {}
        face = card.get("face") or ""
        if face.startswith("//"):
            face = "https:" + face
        return jsonify({
            "uid": uid, "name": card.get("name") or "", "face": face,
            "fans": data.get("follower") or 0, "sign": str(card.get("sign") or "")[:120],
            "level": card.get("level_info", {}).get("current_level") if isinstance(card.get("level_info"), dict) else None,
            "video_count": vcount,
            "source": "card",
        })
    except Exception as exc:
        return jsonify({"error": f"查询作者失败: {type(exc).__name__}: {str(exc)[:120]}"}), 500


@app.route("/api/creator/cover")
def creator_cover():
    """代理抓 B站封面（浏览器直连会因 Referer=localhost 被 403）。

    用法：/api/creator/cover?url=<封面URL>&bvid=<BV号>
    缓存到 _video_cache/covers/，命中直接返回，避免重复请求。
    """
    from urllib.parse import unquote
    url = request.args.get("url", "")
    bvid = re.sub(r"[^A-Za-z0-9]", "", request.args.get("bvid", ""))[:20]
    if not url.startswith(("http://", "https://")):
        return jsonify({"error": "封面 URL 无效"}), 400
    covers_dir = os.path.join(VIDEO_CACHE, "covers")
    os.makedirs(covers_dir, exist_ok=True)
    cache = os.path.join(covers_dir, (bvid or hashlib.md5(url.encode()).hexdigest()[:16]) + ".jpg")
    # 简单内存缓存命中检查：文件存在且 24 小时内
    if os.path.exists(cache) and time.time() - os.path.getmtime(cache) < 86400:
        return send_from_directory(covers_dir, os.path.basename(cache), mimetype="image/jpeg")
    try:
        import requests as _req
        # 按图片域名选 Referer；用裸 requests 避免代理影响 CDN
        if "douyin" in url or "douyinpic" in url:
            referer = "https://www.douyin.com/"
        elif "kuaishou" in url:
            referer = "https://www.kuaishou.com/"
        else:
            referer = "https://www.bilibili.com/"
        r = _req.get(url, headers={"Referer": referer,
                                   "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
                     timeout=15)
        r.raise_for_status()
        with open(cache, "wb") as fh:
            fh.write(r.content)
        return send_from_directory(covers_dir, os.path.basename(cache), mimetype="image/jpeg")
    except Exception as exc:
        return jsonify({"error": f"封面代理失败: {str(exc)[:100]}"}), 502


@app.route("/api/creator/videos", methods=["POST"])
def creator_videos():
    """抓取博主视频列表（含封面 URL）供封面墙选取 —— 后台任务 + 进度轮询。

    自动识别平台：B站(动态feed匿名) / 抖音 / 快手(需登录态浏览器)。
    参数：
      max         0/空 = 全部（默认）；>0 = 只抓前 N 个
      batch_size  每批抓多少个后暂停一次（默认 20）
      batch_pause 批次间暂停秒数（默认：B站 1.5s / 抖音快手 4s）
    返回 {ok, job_id}，前端轮询 /api/progress/<job_id> 拿结果。
    """
    d = request.get_json(force=True) or {}
    raw = str(d.get("uid", "")).strip()
    # 前端主动选择的站点优先；auto 才按链接特征自动识别
    explicit = str(d.get("platform", "auto")).strip().lower()
    platform = explicit if explicit in ("bilibili", "douyin", "kuaishou") \
        else detect_creator_platform(raw)
    try:
        max_items = int(d.get("max") or 0)
    except Exception:
        max_items = 0
    if max_items < 0:
        max_items = 0
    try:
        batch_size = max(1, int(d.get("batch_size") or 20))
    except Exception:
        batch_size = 20

    uid = ""
    if platform == "bilibili":
        uid = extract_bili_uid(raw)
        if not uid:
            return jsonify({"error": "请提供 B站 UID 或主页链接"}), 400

    job_id = uuid.uuid4().hex[:12]
    progress_update(job_id, total=max_items, done=0, phase="准备中",
                    detail="正在启动抓取…", status="running", started_at=now())

    def _run():
        def cb(done, phase="抓取中", detail=""):
            progress_update(job_id, done=int(done or 0), phase=phase, detail=detail)
        try:
            if platform == "bilibili":
                videos = _fetch_creator_videos(uid, max_items=max_items,
                                               batch_size=batch_size,
                                               batch_pause=1.5, progress=cb)
                result = {"uid": uid, "platform": platform,
                          "count": len(videos), "videos": videos}
            else:
                if platform == "douyin":
                    import creator_douyin as cd
                    videos = cd.fetch_user_videos(raw, max_items=max_items,
                                                  batch_size=batch_size,
                                                  batch_pause=4.0, progress=cb)
                    name = "抖音"
                else:
                    import creator_kuaishou as ck
                    videos = ck.fetch_user_videos(raw, max_items=max_items,
                                                  batch_size=batch_size,
                                                  batch_pause=4.0, progress=cb)
                    name = "快手"
                result = {"uid": raw[:60], "platform": platform,
                          "count": len(videos), "videos": videos,
                          "hint": f"{name}采集需先登录：python creator_login.py {platform}"}
            progress_update(job_id, status="done", done=result["count"], phase="完成",
                            detail=f"共抓到 {result['count']} 个视频", result=result,
                            finished_at=now())
        except Exception as exc:
            msg = str(exc)[:200]
            progress_update(job_id, status="error", phase="失败",
                            detail=f"{type(exc).__name__}: {msg}",
                            need_login=("未登录" in msg or "profile" in msg.lower()),
                            finished_at=now())

    threading.Thread(target=_run, daemon=True).start()
    return jsonify({"ok": True, "job_id": job_id, "platform": platform,
                    "uid": uid or raw[:60], "max": max_items})


class _SkipHighCost(RuntimeError):
    """批量截帧：按用户在抓取前的选择跳过该高消耗视频（记为已跳过，不算失败、不终止批量）。"""


def _do_creator_batch(job_id: str, d: dict):
    """后台执行批量抓取，实时写进度到 PROGRESS[job_id]。

    大批量（如 300+ 个视频）自动分批：每处理 batch_size 个暂停 batch_pause 秒，
    期间可被暂停/停止打断；避免连续请求过密触发平台风控。
    """
    bvids = d.get("bvids") or []
    mode = d.get("mode", "cover")  # cover | frames
    videos = d.get("videos") or []  # 前端传来的完整视频信息（含封面）
    vmap = {v.get("bvid"): v for v in videos}
    results = []
    total = len(bvids)
    try:
        batch_size = max(1, int(d.get("batch_size") or 10))
    except Exception:
        batch_size = 10
    try:
        batch_pause = max(0.0, float(d.get("batch_pause") if d.get("batch_pause") is not None else 5.0))
    except Exception:
        batch_pause = 5.0
    _ctrl = job_control(job_id)

    def _maybe_rest(vi: int) -> bool:
        """每处理完一批就休息一下；返回 False 表示收到停止信号。"""
        if batch_size and vi % batch_size == 0 and vi < total:
            progress_update(job_id, done=vi, phase="批次休息",
                            detail=f"已完成 {vi}/{total}，暂停 {batch_pause:g} 秒后继续下一批…")
            return _sleep_with_control(_ctrl, batch_pause)
        return True

    progress_update(job_id, total=total, done=0, phase="准备中",
                    detail=f"模式:{'存封面' if mode=='cover' else '定帧截帧'} · 共{total}个视频"
                           f" · 每 {batch_size} 个暂停 {batch_pause:g} 秒")
    cleaned = 0  # 已清理的视频缓存数（每个视频处理完立即清理）

    if mode == "cover":
        # 只存封面：下载封面图入库（快，不下载视频）
        import io as _io
        import hashlib as _hl
        from PIL import Image
        import video_frames as vf
        conn = sqlite3.connect(DB_PATH)
        known = {r[0] for r in conn.execute("SELECT sha256 FROM images WHERE sha256!=''")}
        folder = "creator_covers"
        out_dir = os.path.join(GALLERY_ROOT, folder)
        os.makedirs(out_dir, exist_ok=True)
        import image_scraper as s
        sess = s.make_session(use_proxy=False)   # 封面 CDN 都在国内，直连即可
        for vi, bv in enumerate(bvids, 1):
            if not _ctrl.wait_if_paused():
                break
            progress_update(job_id, done=vi - 1, phase="存封面", detail=f"({vi}/{total}) {bv}")
            info = vmap.get(bv, {})
            cover = info.get("cover") or ""
            if not cover:
                results.append({"bvid": bv, "ok": False, "reason": "无封面"})
                if not _maybe_rest(vi):
                    break
                continue
            try:
                # 按来源选 Referer（抖音/快手封面用各自站点，否则 CDN 可能 403）
                low = (cover + " " + str(info.get("url") or "") + " " + str(bv)).lower()
                if "douyin" in low or "douyinpic" in low or str(bv).startswith("dy_"):
                    referer = "https://www.douyin.com/"
                elif "kuaishou" in low or str(bv).startswith("ks_"):
                    referer = "https://www.kuaishou.com/"
                else:
                    referer = "https://www.bilibili.com/"
                r = sess.get(cover, headers={"Referer": referer}, timeout=15)
                r.raise_for_status()
                img = Image.open(_io.BytesIO(r.content)).convert("RGB")
                buf = _io.BytesIO(); img.save(buf, format="JPEG", quality=90)
                raw = buf.getvalue(); digest = _hl.sha256(raw).hexdigest()
                if digest not in known:
                    fname = f"{bv}_cover.jpg"
                    with open(os.path.join(out_dir, fname), "wb") as fh:
                        fh.write(raw)
                    comp, suspect = vf.classify_and_flags(raw, info.get("title", ""))
                    with _db_lock_timeout(30):
                        conn.execute(
                            """INSERT INTO images (task_id,author,file,rel_path,image_url,source_page,
                               width,height,bytes,sha256,composition,suspect,created_at)
                               VALUES (NULL,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (info.get("author", ""), fname, f"{folder}/{fname}", cover,
                             info.get("url") or info.get("source_page") or
                             (f"https://www.bilibili.com/video/{bv}" if bv.startswith("BV") else bv),
                             img.width, img.height, len(raw), digest, comp, suspect, now()))
                        conn.commit()
                    known.add(digest)
                results.append({"bvid": bv, "ok": True, "title": info.get("title", "")})
            except Exception as exc:
                results.append({"bvid": bv, "ok": False, "reason": str(exc)[:80]})
            progress_update(job_id, done=vi, phase="存封面", detail=f"({vi}/{total}) {bv}")
            if not _maybe_rest(vi):
                break
        conn.close()

    else:
        # 定帧截帧：逐个下载视频到本地缓存，批量截帧入库
        import video_frames as vf
        quality = d.get("quality", "auto")
        try:
            quality = int(quality)
        except (TypeError, ValueError):
            quality = 0
        frame_mode = d.get("frame_mode", "count")  # count | interval
        frame_arg = d.get("frame_arg", 10)
        # 高消耗视频（时长 ≥10 分钟）的批量策略：抓取前由用户在界面选择
        #   "all"=全部下载；"selected"=只下载 high_cost_bvids 里勾选的；"none"=不下载（仅短视频）
        # 兼容旧字段 allow_high_cost=true 视为 "all"；未传策略时默认 "none"（高消耗不下载）
        hc_policy = str(d.get("high_cost_policy") or "").strip().lower()
        if hc_policy not in ("all", "selected", "none"):
            hc_policy = "all" if bool(d.get("allow_high_cost")) else "none"
        hc_include = {str(x) for x in (d.get("high_cost_bvids") or [])}
        for vi, bv in enumerate(bvids, 1):
            if not _ctrl.wait_if_paused():
                break
            progress_update(job_id, done=vi - 1, phase="下载并截帧", detail=f"({vi}/{total}) {bv}")
            info = vmap.get(bv, {})
            try:
                if hc_policy != "all" and not (hc_policy == "selected" and str(bv) in hc_include):
                    try:
                        dur = float(info.get("duration") or 0)
                    except (TypeError, ValueError):
                        dur = 0.0
                    if dur >= _RISK_DURATION_WARN_SEC:
                        raise _SkipHighCost(
                            f"时长约 {int(round(dur / 60))} 分钟的高消耗视频，按你的选择未下载")
                raw = _download_video_for_item(info or {"bvid": bv}, quality=quality)
                title = info.get("title") or bv
                author = info.get("author") or ""
                qn = info.get("quality_desc") or (f"{quality}P" if quality else "auto")
                real_url = (info.get("url") or info.get("source_page") or
                            (f"https://www.bilibili.com/video/{bv}" if bv.startswith("BV") else bv))
                vid = hashlib.sha256(raw).hexdigest()[:16]
                path = _video_file_path(vid)
                if not os.path.exists(path):
                    with open(path, "wb") as fh:
                        fh.write(raw)
                meta = _probe_video(path)
                meta.update({"vid": vid, "title": title[:120], "author": author,
                             "source_page": real_url,
                             "size": len(raw), "quality": qn})
                with open(_video_meta_path(vid), "w", encoding="utf-8") as fh:
                    json.dump(meta, fh, ensure_ascii=False, indent=2)
                # 生成时间点
                duration = meta["duration"]
                if frame_mode == "interval":
                    step = max(0.2, float(frame_arg)); ts = []
                    t = 0.0
                    while t < duration and len(ts) < 30:
                        ts.append(round(t, 2)); t += step
                else:
                    n = max(1, min(30, int(frame_arg)))
                    ts = [duration * (i + 0.5) / n for i in range(n)]
                frames = []
                for t in ts:
                    img = _frame_at(path, t)
                    if img:
                        frames.append({"t": t, "image": "data:image/jpeg;base64," + _img_to_b64(img)})
                # 可选：策略链自动去水印（专属→通用→保留原图）
                frame_raws = [base64.b64decode(f["image"].split(",", 1)[1]) for f in frames]
                if bool(d.get("dewatermark", False)):
                    try:
                        frame_raws, _ = _dewatermark_frames(frame_raws, real_url)
                    except Exception:
                        pass
                # 入库
                conn = sqlite3.connect(DB_PATH)
                known = {r[0] for r in conn.execute("SELECT sha256 FROM images WHERE sha256!=''")}
                folder = f"video_{vid}"
                out_dir = os.path.join(GALLERY_ROOT, folder)
                os.makedirs(out_dir, exist_ok=True)
                saved = 0
                for fr, raw2 in zip(frames, frame_raws):
                    digest = hashlib.sha256(raw2).hexdigest()
                    if digest in known:
                        continue
                    fname = f"frame_{int(fr['t']*10):05d}_{saved+1:03d}.jpg"
                    with open(os.path.join(out_dir, fname), "wb") as fh:
                        fh.write(raw2)
                    ft = f"{title} {int(fr['t'])}s"
                    comp, suspect = vf.classify_and_flags(raw2, ft)
                    with _db_lock_timeout(30):
                        conn.execute(
                            """INSERT INTO images (task_id,author,file,rel_path,image_url,source_page,
                               width,height,bytes,sha256,composition,suspect,created_at)
                               VALUES (NULL,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (author, fname, f"{folder}/{fname}", "", real_url,
                             meta["width"], meta["height"], len(raw2), digest, comp, suspect, now()))
                        conn.commit()
                    known.add(digest); saved += 1
                conn.close()
                results.append({"bvid": bv, "ok": True, "title": title,
                                "saved": saved, "quality": qn, "vid": vid})
            except _SkipHighCost as exc:
                results.append({"bvid": bv, "ok": False, "skipped": True,
                                "title": info.get("title") or bv,
                                "duration": info.get("duration") or 0,
                                "reason": str(exc)[:100]})
            except Exception as exc:
                results.append({"bvid": bv, "ok": False, "reason": str(exc)[:100]})
            # 处理完一个视频就立刻释放它的缓存，避免最后集中删除上百个文件时卡住收尾
            cur = results[-1] if results else {}
            if bool(d.get("cleanup_cache", True)) and cur.get("vid"):
                cleaned += _drop_video_cache(cur["vid"])
            progress_update(job_id, done=vi, phase="下载并截帧",
                            detail=f"({vi}/{total}) {bv}")
            if not _maybe_rest(vi):
                break

    ok_n = sum(1 for r in results if r.get("ok"))
    skipped_n = sum(1 for r in results if r.get("skipped"))
    stopped = _ctrl.state().get("stopped")
    result = {"ok": not stopped, "total": len(results), "success": ok_n,
              "skipped": skipped_n, "stopped": stopped, "cleaned": cleaned,
              "results": results}
    # 先把完成状态写出去（界面立即结束），再做兜底清理：
    # 避免最后一个文件删除/收尾被系统 I/O 卡住时任务一直停在 304/305。
    progress_update(job_id, done=len(results),
                    phase="已停止" if stopped else "完成",
                    detail=(f"用户停止，已处理 {len(results)}/{total}" if stopped
                            else f"成功 {ok_n}/{total}"
                                 + (f" · 按选择跳过{skipped_n}个高消耗" if skipped_n else "")
                                 + (f" · 清理{cleaned}个缓存" if cleaned else "")),
                    status="stopped" if stopped else "done",
                    result=result, finished_at=now())
    job_control_drop(job_id)

    # 兜底：清理本批仍未释放的视频缓存（入库图片不受影响）
    if mode == "frames" and bool(d.get("cleanup_cache", True)):
        for r in results:
            vid = r.get("vid")
            if vid and os.path.exists(_video_file_path(vid)):
                cleaned += _drop_video_cache(vid)
    return result


@app.route("/api/creator/batch-capture", methods=["POST"])
def creator_batch_capture():
    """启动批量抓取任务（后台执行），立即返回 job_id 供前端轮询进度。"""
    d = request.get_json(force=True) or {}
    bvids = d.get("bvids") or []
    mode = d.get("mode", "cover")
    if not bvids:
        return jsonify({"error": "没有选中的视频"}), 400
    if mode not in ("cover", "frames"):
        return jsonify({"error": "模式无效"}), 400
    job_id = uuid.uuid4().hex[:12]
    progress_update(job_id, total=len(bvids), done=0, phase="排队中",
                    detail=f"模式:{'存封面' if mode=='cover' else '定帧截帧'} · 共{len(bvids)}个视频",
                    status="running", started_at=now())
    def _run():
        try:
            _do_creator_batch(job_id, d)
        except Exception as exc:
            progress_update(job_id, status="error", phase="失败",
                            detail=f"{type(exc).__name__}: {str(exc)[:120]}", finished_at=now())

    th = threading.Thread(target=_run, daemon=True)
    th.start()
    return jsonify({"ok": True, "job_id": job_id, "total": len(bvids)})


@app.route("/api/progress/<job_id>", methods=["GET"])
def api_progress(job_id: str):
    """查询任意任务（批量截帧/批量封面）的实时进度。"""
    with _progress_lock:
        p = PROGRESS.get(job_id)
        return jsonify(dict(p) if p else {"job_id": job_id, "status": "not_found"})


@app.route("/api/job/<job_id>/<action>", methods=["POST"])
def api_job_control(job_id: str, action: str):
    """任务控制：pause / resume / stop（协作式，安全点生效）。"""
    if action not in ("pause", "resume", "stop"):
        return jsonify({"error": "无效操作"}), 400
    c = job_control(job_id)
    getattr(c, action)()
    progress_update(job_id, **({"status": "paused"} if action == "pause" else
                               {"status": "running"} if action == "resume" else
                               {"status": "stopping"}))
    return jsonify({"ok": True, "job_id": job_id, "action": action,
                    "state": c.state()})


@app.route("/api/job/<job_id>/state")
def api_job_state(job_id: str):
    """查询任务暂停/停止状态。"""
    return jsonify(job_control(job_id).state())


@app.route("/api/video/<vid>", methods=["DELETE"])
def video_delete(vid: str):
    """删除缓存的视频（不影响已入库的图片）。"""
    blocked = False
    for p in (_video_file_path(vid), _video_meta_path(vid)):
        try:
            if os.path.exists(p):
                res = _safe_unlink(p)
                if res == "blocked":
                    blocked = True
                elif res == "failed":
                    blocked = True
        except OSError:
            pass
    if blocked:
        return jsonify({"error": "删除被当前运行环境的安全策略拦截（或文件被占用），请关闭正在播放的视频后重试"}), 409
    return jsonify({"ok": True})


@app.route("/api/video/cache/clear", methods=["POST"])
def video_cache_clear():
    """清空视频缓存（后台任务 + 进度；不影响已入库图片）。

    由服务端一次性删除 `_video_cache/` 下的 *.mp4 与 *.json，
    避免前端逐个发 DELETE 请求在文件多时又慢又像卡死。
    """
    job_id = uuid.uuid4().hex[:12]
    progress_update(job_id, type="cache_clear", total=0, done=0, phase="准备中",
                    detail="正在扫描缓存目录…", status="running", started_at=now())

    def _run():
        try:
            files = []
            try:
                names = os.listdir(VIDEO_CACHE)
            except OSError:
                names = []
            for name in names:
                if not (name.endswith(".mp4") or name.endswith(".json")):
                    continue
                p = os.path.join(VIDEO_CACHE, name)
                try:
                    if os.path.isfile(p):
                        files.append(p)
                except OSError:
                    pass
            total = len(files)
            progress_update(job_id, total=total, done=0, phase="清空缓存",
                            detail=f"共 {total} 个缓存文件，开始删除…")
            deleted, failed, processed = 0, [], 0
            blocked = False
            for i, p in enumerate(files, 1):
                res = _safe_unlink(p)
                processed = i
                if res == "ok":
                    deleted += 1
                elif res in ("failed", "blocked"):
                    failed.append(os.path.basename(p))
                if res == "blocked":
                    # 运行环境的安全策略中断了批量删除（如沙箱/安全软件限制单次删除数量）：
                    # 立刻停止并如实报告，不要让线程静默退出、进度永远停在 running。
                    blocked = True
                    break
                if i % 5 == 0 or i == total:
                    progress_update(job_id, done=i, phase="清空缓存",
                                    detail=f"({i}/{total}) {os.path.basename(p)}")
            remaining = max(0, total - processed)
            if blocked:
                detail = (f"已删除 {deleted} 个，剩余 {remaining} 个未删："
                          "当前运行环境的安全策略限制了批量删除。"
                          "请在终端/双击启动脚本自行启动服务后再点「清空缓存」，或稍后重试。")
                phase = "已中断"
            else:
                detail = (f"已删除 {deleted} 个缓存文件"
                          + (f"，{len(failed)} 个失败（可能被占用，关闭正在播放的视频后重试）" if failed else ""))
                phase = "完成"
            progress_update(
                job_id, done=processed, total=total, phase=phase, detail=detail,
                status="done", finished_at=now(),
                result={"total": total, "deleted": deleted, "failed": failed,
                        "blocked": blocked, "remaining": remaining})
        except BaseException as exc:
            progress_update(job_id, status="error", phase="失败",
                            detail=f"{type(exc).__name__}: {str(exc)[:120]}", finished_at=now())

    threading.Thread(target=_run, daemon=True).start()
    return jsonify({"ok": True, "job_id": job_id})


# <PIXIV_SOURCE_ONLY_BEGIN>
# ---------------------------------------------------------------- P站按 PID 搜索（源码版独立搜索口）
# 仅在源码版提供，不并入原有抓取任务/图源；依赖 pixiv_api.py（延迟导入，打包版不主动加载）。
# 打包时 build.py 会整段移除本 BEGIN/END 之间的代码与 pixiv_api.py / login_pixiv.py。

@app.route("/api/pixiv/status")
def api_pixiv_status():
    """Pixiv 接入状态：是否已配置代理、是否已填 Cookie。"""
    import pixiv_api
    return jsonify(pixiv_api.status())


@app.route("/api/pixiv/cookie", methods=["POST"])
def api_pixiv_cookie():
    """保存/清除 Pixiv Cookie（PHPSESSID），写 api_keys.json 的 pixiv_cookie。"""
    import pixiv_api
    d = request.get_json(force=True) or {}
    return jsonify(pixiv_api.set_cookie(d.get("cookie", "")))


@app.route("/api/pixiv/login", methods=["POST"])
def api_pixiv_login():
    """后台启动「登录自动获取 Cookie」：打开浏览器登录 Pixiv，自动提取 PHPSESSID。"""
    import pixiv_api
    return jsonify(pixiv_api.login_async())


@app.route("/api/pixiv/search", methods=["POST"])
def api_pixiv_search():
    """按作品 PID 查询（支持多个 PID/链接，最多 20 个），返回作品信息与每页地址。"""
    import pixiv_api
    d = request.get_json(force=True) or {}
    raw = str(d.get("pid", "") or "")
    pids = pixiv_api.extract_pids(raw)[:20]
    if not pids:
        return jsonify({"error": "请输入 Pixiv 作品 PID（如 12345678）或作品链接"}), 400
    results = []
    for pid in pids:
        try:
            results.append({"pid": pid, "ok": True, "info": pixiv_api.illust_info(pid)})
        except Exception as exc:
            results.append({"pid": pid, "ok": False, "error": str(exc)[:200]})
    return jsonify({"results": results})


@app.route("/api/pixiv/image/<pid>/<int:page>")
def api_pixiv_image(pid: str, page: int):
    """预览图代理（浏览器无法直连 i.pximg.net，由后端带 Referer 取回）。"""
    import pixiv_api
    if not pid.isdigit():
        return jsonify({"error": "PID 无效"}), 400
    try:
        raw, ctype = pixiv_api.preview_bytes(pid, page)
        resp = app.response_class(raw, mimetype=ctype or "image/jpeg")
        resp.headers["Cache-Control"] = "private, max-age=600"
        return resp
    except Exception as exc:
        return jsonify({"error": str(exc)[:160]}), 502


@app.route("/api/pixiv/save", methods=["POST"])
def api_pixiv_save():
    """把指定 PID 的作品页保存到图库（原图/regular 可选，SHA256 去重）。"""
    import hashlib as _hl
    import io as _io
    from PIL import Image
    import pixiv_api

    d = request.get_json(force=True) or {}
    pid = str(d.get("pid", "") or "").strip()
    if not pid.isdigit():
        return jsonify({"error": "PID 无效"}), 400
    quality = "regular" if str(d.get("quality", "original")) == "regular" else "original"
    try:
        info = pixiv_api.illust_info(pid)
    except Exception as exc:
        return jsonify({"error": str(exc)[:200]}), 502
    pages = info.get("pages") or []
    if not pages:
        return jsonify({"error": "该作品没有可保存的图片页"}), 400

    sel = d.get("pages")
    idxs = list(range(len(pages)))
    if isinstance(sel, list) and sel:
        try:
            idxs = sorted({int(x) for x in sel if 0 <= int(x) < len(pages)})
        except (TypeError, ValueError):
            idxs = list(range(len(pages)))

    folder = f"pixiv_{pid}"
    out_dir = os.path.join(GALLERY_ROOT, folder)
    os.makedirs(out_dir, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    known = {r[0] for r in conn.execute("SELECT sha256 FROM images WHERE sha256!=''")}
    saved, skipped, failed = [], [], []
    ext_map = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "GIF": ".gif", "BMP": ".bmp"}
    try:
        for i in idxs:
            try:
                url = pixiv_api.page_image_url(pid, i, quality)
                raw = pixiv_api.fetch_bytes(url)
                img = Image.open(_io.BytesIO(raw))
                fmt = (img.format or "JPEG").upper()
                w, h = img.size
                digest = _hl.sha256(raw).hexdigest()
                if digest in known:
                    skipped.append(i)
                    continue
                fname = f"{pid}_p{i + 1}{ext_map.get(fmt, '.jpg')}"
                rel = f"{folder}/{fname}"
                with open(os.path.join(out_dir, fname), "wb") as fh:
                    fh.write(raw)
                try:
                    import video_frames as vf
                    comp, suspect = vf.classify_and_flags(raw, f"{info.get('title', '')} p{i + 1}")
                except Exception:
                    comp, suspect = "", 0
                with _db_lock:
                    conn.execute(
                        """INSERT OR IGNORE INTO images (task_id,author,file,rel_path,image_url,source_page,
                           width,height,bytes,sha256,composition,suspect,created_at)
                           VALUES (NULL,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (info.get("author", ""), fname, rel, url, info.get("page_url", ""),
                         w, h, len(raw), digest, comp, suspect, now()))
                    conn.commit()
                known.add(digest)
                saved.append(i)
            except Exception as exc:
                failed.append({"page": i, "error": str(exc)[:100]})
    finally:
        conn.close()

    return jsonify({"ok": True, "pid": pid, "title": info.get("title", ""),
                    "author": info.get("author", ""), "page_url": info.get("page_url", ""),
                    "total": len(idxs), "saved": len(saved), "skipped": len(skipped),
                    "failed": failed, "ugoira_note": info.get("ugoira_note", "")})


# <PIXIV_SOURCE_ONLY_END>
# ---------------------------------------------------------------- 统计

@app.route("/api/update/check")
def api_update_check():
    """检查 GitHub Releases 是否有新版本（非阻塞，失败静默）。"""
    import updater
    return jsonify(updater.check())


@app.route("/api/update/apply", methods=["POST"])
def api_update_apply():
    """开始下载并应用更新（后台线程）。"""
    import updater
    d = request.get_json(force=True) or {}
    info = d.get("info") or updater.check()
    return jsonify(updater.download_and_apply(info))


@app.route("/api/update/exit", methods=["POST"])
def api_update_exit():
    """退出主程序以让更新脚本替换 exe（延迟 1 秒让响应先返回）。"""
    import updater

    def _do():
        time.sleep(1.0)
        updater.launch_apply()
        os._exit(0)

    threading.Thread(target=_do, daemon=True).start()
    return jsonify({"ok": True})


@app.route("/api/update/state")
def api_update_state():
    """查询更新进度。"""
    import updater
    return jsonify(updater.state())


@app.route("/api/captcha-status")
def api_captcha_status():
    """采集时若遇到验证码，前端轮询此接口提示用户去浏览器处理。"""
    import captcha_state
    return jsonify(captcha_state.get_state())


@app.route("/api/version")
def api_version():
    """当前版本 + 更新检查结果（后台非阻塞检查）。"""
    import version as ver
    ver.check_update_async()
    return jsonify(ver.update_info())


@app.route("/api/stats")
def api_stats():
    return jsonify(
        {
            "tasks": q1("SELECT COUNT(*) c FROM tasks")["c"],
            "images": q1("SELECT COUNT(*) c FROM images")["c"],
            "authors": q1("SELECT COUNT(DISTINCT author) c FROM images WHERE author!=''")["c"],
            "favorites": q1("SELECT COUNT(*) c FROM images WHERE favorite=1")["c"],
            "runs": q1("SELECT COUNT(*) c FROM runs")["c"],
            "bytes": q1("SELECT COALESCE(SUM(bytes),0) c FROM images")["c"],
        }
    )


# ---------------------------------------------------------------- 任务 CRUD

@app.route("/api/tasks", methods=["GET"])
def tasks_list():
    rows = q(
        """SELECT t.*,
                  (SELECT COUNT(*) FROM images i WHERE i.task_id=t.id) image_count,
                  (SELECT COUNT(*) FROM runs r WHERE r.task_id=t.id) run_count
           FROM tasks t ORDER BY t.id DESC"""
    )
    with _progress_lock:
        progs = [dict(p) for p in PROGRESS.values()
                 if p.get("type") == "image" and p.get("status") in ("running", "paused")]
    for r in rows:
        r["running"] = r["id"] in _running
        r["progress"] = next((p for p in progs if p.get("task_id") == r["id"]), None)
    return jsonify(rows)


@app.route("/api/tasks", methods=["POST"])
def tasks_create():
    d = request.get_json(force=True)
    if not str(d.get("name", "")).strip():
        return jsonify({"error": "任务名称不能为空"}), 400
    tid = execute(
        """INSERT INTO tasks
           (name, mode, query, site, pages, per_page, size_filter, min_width,
            min_height, author_dir, portrait_only, engines, match_mode,
            workers, delay, created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            str(d["name"]).strip(),
            d.get("mode", "author"),
            str(d.get("query", "")).strip(),
            str(d.get("site", "")).strip(),
            int(d.get("pages", 2)),
            int(d.get("per_page", 35)),
            d.get("size_filter", "large"),
            int(d.get("min_width", 1280)),
            int(d.get("min_height", 720)),
            int(bool(d.get("author_dir", True))),
            int(bool(d.get("portrait_only", False))),
            json.dumps(d.get("engines") or ["bing"], ensure_ascii=False),
            d.get("match_mode", "any"),
            int(d.get("workers", 4)),
            float(d.get("delay", 0.5)),
            now(),
        ),
    )
    return jsonify(q1("SELECT * FROM tasks WHERE id=?", (tid,))), 201


@app.route("/api/tasks/<int:tid>", methods=["GET"])
def tasks_get(tid: int):
    row = q1("SELECT * FROM tasks WHERE id=?", (tid,))
    return jsonify(row) if row else (jsonify({"error": "未找到"}), 404)


@app.route("/api/tasks/<int:tid>", methods=["PUT"])
def tasks_update(tid: int):
    d = request.get_json(force=True)
    allowed = [
        "name", "mode", "query", "site", "pages", "per_page", "size_filter",
        "min_width", "min_height", "author_dir", "portrait_only", "engines", "match_mode",
        "workers", "delay",
    ]
    fields, vals = [], []
    for key in allowed:
        if key in d:
            if key == "engines":
                vals.append(json.dumps(d[key] or ["bing"], ensure_ascii=False))
            elif key in ("pages", "per_page", "min_width", "min_height", "workers", "author_dir", "portrait_only"):
                vals.append(int(d[key]))
            elif key == "delay":
                vals.append(float(d[key]))
            else:
                vals.append(str(d[key]))
            fields.append(f"{key}=?")
    if fields:
        with _db_lock:
            get_conn().execute(f"UPDATE tasks SET {','.join(fields)} WHERE id=?", (*vals, tid))
            get_conn().commit()
    return jsonify(q1("SELECT * FROM tasks WHERE id=?", (tid,)))


@app.route("/api/tasks/<int:tid>", methods=["DELETE"])
def tasks_delete(tid: int):
    execute("DELETE FROM tasks WHERE id=?", (tid,))
    return jsonify({"ok": True})


@app.route("/api/tasks/<int:tid>/run", methods=["POST"])
def tasks_run(tid: int):
    with _running_lock:
        if tid in _running:
            return jsonify({"error": "该任务正在运行中"}), 409
        _running.add(tid)
    run_id = execute(
        "INSERT INTO runs (task_id, status, started_at) VALUES (?, 'running', ?)", (tid, now())
    )
    th = threading.Thread(target=run_task_worker, args=(tid, run_id), daemon=True)
    th.start()
    return jsonify({"ok": True, "run_id": run_id}), 202


# ---------------------------------------------------------------- 图片 CRUD

def _image_filter_clause(args) -> tuple:
    """把图片列表的筛选参数构造成 SQL WHERE 子句与参数。

    复用给 images_list（分页查询）与 images_delete_by_filter（按筛选批量删除），
    保证"全选当前筛选结果"与界面看到的范围完全一致。
    """
    where, params = [], []
    if args.get("task_id"):
        where.append("task_id=?")
        params.append(int(args["task_id"]))
    if args.get("author"):
        where.append("author=?")
        params.append(args["author"])
    if args.get("favorite") in ("1", "true"):
        where.append("favorite=1")
    if args.get("q"):
        where.append("author LIKE ?")
        params.append(f"%{args['q']}%")
    # 分辨率档位筛选（借鉴 gallery-dl 的 post-filter 思路）：
    # 按较短边/较长边判定，比单纯 width>= 更贴近"720P/1080P/2K/4K"的直观含义
    res = args.get("res", "")
    res_map = {
        "sd": ("height>=640",),                    # 标清以上
        "720p": ("height>=720",),                  # 720P 以上
        "1080p": ("height>=1080",),                # 1080P 以上
        "2k": ("width>=2048 OR height>=1440",),    # 2K 以上
        "4k": ("width>=3840 OR height>=2160",),    # 4K
        "portrait": ("height>width",),             # 竖屏
        "landscape": ("width>=height",),           # 横屏
    }
    if res in res_map:
        where.append(f"({res_map[res][0]})")
    # 构图分类筛选：headshot/halfbody/fullbody/unknown
    comp = args.get("composition", "")
    if comp in ("headshot", "halfbody", "fullbody", "unknown"):
        where.append("composition=?")
        params.append(comp)
    # 疑似标记筛选：1=只看疑似，0=排除疑似
    if args.get("suspect") in ("0", "1"):
        where.append("suspect=?")
        params.append(int(args["suspect"]))
    clause = " WHERE " + " AND ".join(where) if where else ""
    return clause, tuple(params)


# 图片列表排序白名单（借鉴 gallery-dl 的 order 配置项）
_SORT_MAP = {
    "newest": "id DESC", "oldest": "id ASC",
    "largest": "width*height DESC", "smallest": "width*height ASC",
    "author": "author ASC, id DESC",
}


@app.route("/api/pending-images", methods=["GET"])
def pending_images_list():
    """列出待选图片（抓取后入库前的缓存）。"""
    run_id = request.args.get("run_id", "")
    if run_id:
        rows = q("SELECT * FROM pending_images WHERE run_id=? ORDER BY id", (run_id,))
    else:
        rows = q("SELECT * FROM pending_images ORDER BY id DESC LIMIT 500")
    return jsonify({"items": rows, "total": len(rows)})


@app.route("/api/pending-images/commit", methods=["POST"])
def pending_images_commit():
    """把勾选的待选图片正式入库到 images 表，并清理待选记录。"""
    d = request.get_json(force=True) or {}
    ids = d.get("ids") or []
    if not ids:
        return jsonify({"error": "没有选中的图片"}), 400
    placeholders = ",".join("?" for _ in ids)
    rows = q(f"SELECT * FROM pending_images WHERE id IN ({placeholders})", tuple(ids))
    saved = 0
    for r in rows:
        # 文件必须存在
        if not os.path.exists(os.path.join(GALLERY_ROOT, r["rel_path"])):
            continue
        try:
            execute(
                """INSERT OR IGNORE INTO images
                   (task_id, author, file, rel_path, image_url, source_page,
                    width, height, bytes, sha256, composition, suspect, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (r["task_id"], r["author"], r["file"], r["rel_path"],
                 r["image_url"], r["source_page"], r["width"], r["height"],
                 r["bytes"], r["sha256"], r["composition"], r["suspect"], now()),
            )
            saved += 1
        except Exception:
            pass
    # 清理已处理的待选记录（无论是否成功入库）
    execute(f"DELETE FROM pending_images WHERE id IN ({placeholders})", tuple(ids))
    return jsonify({"ok": True, "saved": saved, "total": len(ids)})


@app.route("/api/pending-images/clear-all", methods=["POST"])
def pending_images_clear_all():
    """清空全部待选图片（删记录 + 删文件），用于清理长期未入库的孤儿文件。"""
    rows = q("SELECT rel_path FROM pending_images")
    deleted = 0
    for r in rows:
        try:
            p = os.path.join(GALLERY_ROOT, r["rel_path"])
            if os.path.exists(p):
                os.remove(p)
                deleted += 1
        except Exception:
            pass
    execute("DELETE FROM pending_images")
    return jsonify({"ok": True, "deleted": deleted, "records": len(rows)})


@app.route("/api/pending-images/clear", methods=["POST"])
def pending_images_clear():
    """清空待选图片（删除记录 + 删除文件）。"""
    d = request.get_json(force=True) or {}
    ids = d.get("ids") or []
    if not ids:
        return jsonify({"error": "没有指定的图片"}), 400
    placeholders = ",".join("?" for _ in ids)
    rows = q(f"SELECT rel_path FROM pending_images WHERE id IN ({placeholders})", tuple(ids))
    for r in rows:
        try:
            p = os.path.join(GALLERY_ROOT, r["rel_path"])
            if os.path.exists(p):
                os.remove(p)
        except Exception:
            pass
    execute(f"DELETE FROM pending_images WHERE id IN ({placeholders})", tuple(ids))
    return jsonify({"ok": True, "deleted": len(rows)})


@app.route("/api/images", methods=["GET"])
def images_list():
    clause, params = _image_filter_clause(request.args)
    limit = min(500, int(request.args.get("limit", 200)))
    offset = int(request.args.get("offset", 0))
    order = _SORT_MAP.get(request.args.get("sort", ""), "id DESC")
    rows = q(
        f"SELECT * FROM images{clause} ORDER BY {order} LIMIT ? OFFSET ?",
        (*params, limit, offset),
    )
    total = q1(f"SELECT COUNT(*) c FROM images{clause}", params)["c"]
    return jsonify({"items": rows, "total": total})


@app.route("/api/images/authors")
def images_authors():
    rows = q("SELECT author, COUNT(*) c FROM images WHERE author!='' GROUP BY author ORDER BY c DESC")
    return jsonify(rows)


# ---------------------------------------------------------------- 用户黑名单
@app.route("/api/blacklist", methods=["GET"])
def blacklist_list():
    """列出用户自定义黑名单词。"""
    return jsonify(q("SELECT id, word, created_at FROM blacklist ORDER BY id DESC"))


@app.route("/api/blacklist", methods=["POST"])
def blacklist_add():
    """添加一个黑名单词（可批量：words=[...]），返回新增数量。"""
    d = request.get_json(force=True) or {}
    words = d.get("words") or ([d["word"]] if d.get("word") else [])
    added = 0
    for w in words:
        w = str(w).strip()
        if not w:
            continue
        try:
            # OR IGNORE 时重复词不会被插入，用受影响行数判断，别把「没插入」也算成新增
            if execute_rc("INSERT OR IGNORE INTO blacklist (word, created_at) VALUES (?,?)",
                          (w, now())) > 0:
                added += 1
        except Exception:
            pass
    return jsonify({"ok": True, "added": added})


@app.route("/api/blacklist/<int:bid>", methods=["DELETE"])
def blacklist_delete(bid: int):
    execute("DELETE FROM blacklist WHERE id=?", (bid,))
    return jsonify({"ok": True})


@app.route("/api/blacklist/rescan", methods=["POST"])
def blacklist_rescan():
    """按当前黑名单重新扫描全部图片并更新 suspect 标记。

    返回 {scanned, suspects}。删除词后可调用以清除旧标记。
    """
    import face_filter
    words = tuple(r["word"] for r in q("SELECT word FROM blacklist"))
    rows = q("SELECT id, file, author FROM images ORDER BY id")
    suspects = 0
    for r in rows:
        title = f"{r.get('author','')} {r.get('file','')}"
        flag = 1 if face_filter.detect_suspect(title, words) else 0
        execute("UPDATE images SET suspect=? WHERE id=?", (flag, r["id"]))
        suspects += flag
    return jsonify({"ok": True, "scanned": len(rows), "suspects": suspects})


@app.route("/api/images/classify", methods=["POST"])
def images_classify():
    """批量分析图片构图（头像/半身/全身），写入 composition 字段。

    默认只处理未分类图片；body 含 force=true 则全部重算。
    返回 {scanned, updated}，供前端"整理构图"按钮调用。
    """
    import face_filter
    d = request.get_json(force=True) or {}
    force = bool(d.get("force"))
    rows = q("SELECT id, rel_path, author, file, composition FROM images ORDER BY id")
    updated = 0
    scanned = 0
    for r in rows:
        # 已有构图标签的跳过（除非 force 重算）；unknown 视为未分类需重试
        if not force and r.get("composition") and r.get("composition") != "unknown":
            continue
        path = os.path.join(GALLERY_ROOT, r["rel_path"])
        if not os.path.exists(path):
            continue
        scanned += 1
        try:
            comp = face_filter.classify_portrait(path, title=f"{r.get('author','')} {r.get('file','')}")
        except Exception:
            comp = "unknown"
        execute("UPDATE images SET composition=? WHERE id=?", (comp, r["id"]))
        updated += 1
    return jsonify({"ok": True, "scanned": scanned, "updated": updated})


@app.route("/api/images/<int:iid>", methods=["PATCH"])
def images_update(iid: int):
    d = request.get_json(force=True)
    if "favorite" in d:
        execute("UPDATE images SET favorite=? WHERE id=?", (int(bool(d["favorite"])), iid))
    return jsonify(q1("SELECT * FROM images WHERE id=?", (iid,)))


def _delete_image_files(rows: list) -> None:
    for r in rows:
        try:
            os.remove(os.path.join(GALLERY_ROOT, r["rel_path"]))
        except OSError:
            pass


@app.route("/api/images/<int:iid>", methods=["DELETE"])
def images_delete(iid: int):
    row = q1("SELECT * FROM images WHERE id=?", (iid,))
    if not row:
        return jsonify({"error": "未找到"}), 404
    execute("DELETE FROM images WHERE id=?", (iid,))
    _delete_image_files([row])
    return jsonify({"ok": True})


@app.route("/api/images/bulk-delete", methods=["POST"])
def images_bulk_delete():
    d = request.get_json(force=True)
    ids = d.get("ids", [])
    if not ids:
        return jsonify({"ok": True, "deleted": 0})
    placeholders = ",".join("?" for _ in ids)
    rows = q(f"SELECT * FROM images WHERE id IN ({placeholders})", tuple(ids))
    execute(f"DELETE FROM images WHERE id IN ({placeholders})", tuple(ids))
    _delete_image_files(rows)
    return jsonify({"ok": True, "deleted": len(rows)})


@app.route("/api/images/bulk-delete-filtered", methods=["POST"])
def images_bulk_delete_filtered():
    """按当前筛选条件删除全部匹配图片（不受分页上限影响）。

    借鉴 facet 的 view-scope 选择：用户在界面筛选后点"全选"再删除时，
    删除范围覆盖筛选结果全集，而不只是已加载的当前页。
    """
    clause, params = _image_filter_clause(request.args)
    rows = q(f"SELECT * FROM images{clause}", params)
    if not rows:
        return jsonify({"ok": True, "deleted": 0})
    ids = [r["id"] for r in rows]
    placeholders = ",".join("?" for _ in ids)
    execute(f"DELETE FROM images WHERE id IN ({placeholders})", tuple(ids))
    _delete_image_files(rows)
    return jsonify({"ok": True, "deleted": len(rows)})


# 明显的素材/表情包特征词：命中即判为非人像（比人脸检测更可靠，避免误删真人侧脸）
_MATERIAL_KEYWORDS = (
    "表情包", "表情设计", "qq_害羞表情", "emoji", "素材", "免抠", "贴纸",
    "数字艺术", "卡通", "设计图", "psd", "c4d", "平面元素", "插画素材",
    # 短剧/小说推文封面（与 face_filter 黑名单同步）
    "短剧", "弹幕", "开局", "撞破", "捉奸", "踹飞", "渣男", "逆袭",
    "剧本", "小说", "网文", "爽文", "长公主", "王妃",
    # 平台名不作为非人像特征（B站/抖音图源已接入，标题带平台名是正常来源标注）
)


def _find_non_portraits(task_id=None):
    """扫描图片库，返回应清理的非人像图片记录。

    只用标题素材关键词判定，不依赖人脸检测——因为 cos 人像常有侧脸、
    大刘海、艺术化处理，Haar 级联会漏检，若据此删除会误删用户想要的图。
    表情包/设计素材标题特征极明显（表情包/素材/免抠/贴纸等），据此清理最安全。
    """
    where = " WHERE task_id=?" if task_id else ""
    params = (task_id,) if task_id else ()
    rows = q(f"SELECT * FROM images{where} ORDER BY id", params)
    return [r for r in rows if any(kw in (r["file"] or "").lower() for kw in _MATERIAL_KEYWORDS)]


@app.route("/api/images/non-portraits", methods=["GET"])
def images_non_portraits():
    """预览非人像图片（不删除），供用户确认。"""
    tid = request.args.get("task_id")
    rows = _find_non_portraits(int(tid) if tid else None)
    return jsonify({"count": len(rows), "items": rows})


@app.route("/api/images/non-portraits/clean", methods=["POST"])
def images_clean_non_portraits():
    """删除非人像图片。body 可含 task_id 限定范围；confirm=true 才真正删除。"""
    d = request.get_json(force=True) or {}
    if not d.get("confirm"):
        return jsonify({"error": "需要 confirm=true 才会删除"}), 400
    tid = d.get("task_id")
    rows = _find_non_portraits(int(tid) if tid else None)
    ids = [r["id"] for r in rows]
    if ids:
        placeholders = ",".join("?" for _ in ids)
        execute(f"DELETE FROM images WHERE id IN ({placeholders})", tuple(ids))
        _delete_image_files(rows)
    return jsonify({"ok": True, "deleted": len(rows)})


# ---------------------------------------------------------------- 执行日志

@app.route("/api/runs", methods=["GET"])
def runs_list():
    where, params = [], []
    if request.args.get("task_id"):
        where.append("task_id=?")
        params.append(int(request.args["task_id"]))
    clause = " WHERE " + " AND ".join(where) if where else ""
    return jsonify(q(f"SELECT * FROM runs{clause} ORDER BY id DESC LIMIT 100", tuple(params)))


@app.route("/api/runs/<int:rid>", methods=["DELETE"])
def runs_delete(rid: int):
    execute("DELETE FROM runs WHERE id=?", (rid,))
    return jsonify({"ok": True})


# ---------------------------------------------------------------- 启动

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="图片抓取管理器")
    # 端口：exe 版用不易冲突的专用端口；源码运行保持 5000 便于调试
    import runtime_paths as _rp0
    _exe_default_port = 17890 if _rp0.FROZEN else 5000
    parser.add_argument("--port", type=int, default=_exe_default_port)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--window", action="store_true",
                        help="以独立窗口模式启动（Chromium 系浏览器应用模式，关窗即退出）")
    parser.add_argument("--no-window", action="store_true",
                        help="强制 Web 模式（不弹独立窗口）")
    args = parser.parse_args()
    # exe 打包后默认独立窗口模式；源码运行默认 Web 模式便于调试
    import runtime_paths as _rp0
    use_window = (not args.no_window) and (args.window or _rp0.FROZEN)

    # 旧数据搬迁（macOS/Linux 从「程序同级」迁到平台标准数据目录时）
    # 必须在 init_db 之前做，否则新目录里的空库会把搬迁挡掉
    try:
        _mig = _rp.migrate_legacy_data()
        if _mig:
            print(f"[初始化] {_mig}")
    except Exception:
        pass

    init_db()
    # 后台检查新版本（非阻塞，失败静默）
    try:
        import version as _ver
        _ver.check_update_async()
    except Exception:
        pass
    # 首次运行：把空配置模板复制到数据目录（exe 同级），仅当不存在时
    try:
        import shutil as _sh
        for _cfg in ("api_keys.json", "proxy.json"):
            _dst = _rp.data_path(_cfg)
            if not os.path.exists(_dst):
                _src = _rp.res_path(_cfg)
                if os.path.exists(_src):
                    _sh.copy2(_src, _dst)
                    print(f"[初始化] 已创建配置模板: {_cfg}")
    except Exception as _e:
        print(f"[初始化] 配置模板跳过: {_e}")
    # 自愈：上次服务被关时正在跑的任务不会自己结束，启动时标记为中断
    try:
        stale = q("SELECT id, task_id, started_at FROM runs WHERE status='running'")
        fixed = 0
        for r in stale:
            try:
                t = datetime.strptime(r["started_at"], "%Y-%m-%d %H:%M:%S")
                stale_min = (datetime.now() - t).total_seconds() / 60
            except Exception:
                stale_min = 999
            if stale_min >= 30:  # 超过30分钟仍是running = 上次被中断
                execute("UPDATE runs SET status='error', finished_at=?, "
                        "message='任务被中断（服务重启或异常退出）' WHERE id=?",
                        (now(), r["id"]))
                execute("UPDATE tasks SET status='idle' WHERE id=?", (r["task_id"],))
                fixed += 1
        if fixed:
            print(f"[自愈] 已标记 {fixed} 条中断的任务记录")
    except Exception as exc:
        print(f"[自愈] 跳过: {exc}")
    print("=" * 60)
    print("图片抓取管理器已启动")
    print(f"服务地址: http://{args.host}:{args.port}")
    print("=" * 60)
    if use_window:
        import desktop
        desktop.run(app, args.host, args.port, _rp.DATA_DIR)
    else:
        app.run(host=args.host, port=args.port, debug=False, threaded=True)
