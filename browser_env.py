# -*- coding: utf-8 -*-
"""浏览器探测与 Selenium 驱动工厂（跨平台 · Chromium 系）。

设计原则
--------
1. **不捆绑浏览器**：安装包里不含任何浏览器，安装包体积不受影响。
2. **不强制单一浏览器**：自动探测本机已装的任一 Chromium 系浏览器
   （Edge / Chrome / Chromium / Brave）。探测顺序 Chromium 系优先，按平台定制。
3. **找不到 Chromium 系不崩溃**：
   - 独立窗口 → 回退系统默认浏览器打开 http://127.0.0.1:<port>/
   - 自动化功能 → 抛出带可操作提示的错误（安装 Chrome/Edge/Chromium/Brave 之一，
     或用 IMG_BROWSER_PATH 指定路径），不打印栈、不崩进程
4. **Firefox / Safari 不作为自动化后端**：采集用的 CDP 钩子
   （creator_capture.install_hook → execute_cdp_cmd）是 Chromium 私有协议。

指定浏览器的优先级（从高到低）
------------------------------
1. 环境变量 ``IMG_BROWSER_PATH``（指向浏览器可执行文件）
2. 数据目录下的 ``browser.json``（``{"path": "..."}`` 或 ``{"browser": "chrome"}``）
3. 按平台自动探测

profile 目录策略（保住老用户数据）
--------------------------------
- Edge 沿用旧目录 ``<DATA_DIR>/_browser_profile``（Windows 老用户的登录态不能丢）
- 其它浏览器用 ``<DATA_DIR>/_browser_profile_<kind>``（不同 Chromium 不能共用
  同一个 user-data-dir，会互相重置 profile）
"""
import json
import os
import re
import shutil
import subprocess
import sys

# ------------------------------------------------------------------ 常量

ENV_BROWSER_PATH = "IMG_BROWSER_PATH"
CONFIG_FILE = "browser.json"

KIND_EDGE = "edge"
KIND_CHROME = "chrome"
KIND_CHROMIUM = "chromium"
KIND_BRAVE = "brave"

DISPLAY = {
    KIND_EDGE: "Microsoft Edge",
    KIND_CHROME: "Google Chrome",
    KIND_CHROMIUM: "Chromium",
    KIND_BRAVE: "Brave",
}

# 探测顺序（Chromium 系优先，按平台定制）
PREFER_ORDER = {
    "win32": (KIND_EDGE, KIND_CHROME, KIND_CHROMIUM, KIND_BRAVE),
    "darwin": (KIND_CHROME, KIND_EDGE, KIND_CHROMIUM, KIND_BRAVE),
    "linux": (KIND_CHROME, KIND_CHROMIUM, KIND_EDGE, KIND_BRAVE),
}

# PATH 里的可执行名
WHICH_NAMES = {
    KIND_CHROME: ("google-chrome", "google-chrome-stable"),
    KIND_CHROMIUM: ("chromium", "chromium-browser"),
    KIND_EDGE: ("microsoft-edge", "microsoft-edge-stable", "msedge"),
    KIND_BRAVE: ("brave-browser", "brave"),
}

NO_CHROMIUM_HINT = (
    "未检测到可用的 Chromium 系浏览器（Chrome / Edge / Chromium / Brave 任一即可）。\n"
    "· 只用主界面（图库 / 抓图 / 截帧 / 去水印）：不需要浏览器，"
    "程序会用系统默认浏览器打开界面，功能不受影响。\n"
    "· 抖音 / 快手 / B站 辅助登录与博主采集：需要安装 Chrome / Edge / Chromium / "
    "Brave 之一；或手动指定路径：\n"
    "    环境变量 IMG_BROWSER_PATH = 浏览器可执行文件的完整路径\n"
    "    Windows 示例：setx IMG_BROWSER_PATH \"C:\\Program Files\\Google\\Chrome\\"
    "Application\\chrome.exe\"\n"
    "    macOS 示例：export IMG_BROWSER_PATH=\"/Applications/Google Chrome.app/"
    "Contents/MacOS/Google Chrome\"\n"
    "    Linux 示例：export IMG_BROWSER_PATH=/usr/bin/google-chrome"
)

# ---------------------------------------------------------------- 代理状态提示
#
# 说明（重要）：
#   程序自己的 HTTP 请求走 proxy.json / IMG_PROXY（默认直连），而浏览器跟随**系统代理**。
#   两者出口 IP 不一致时，扫码登录建立的会话 IP 会和采集时的请求 IP 不同 →
#   平台风控判定「当前请求存在风险，请使用其他登录方式」（快手/抖音常见）。
#   这里**只做检测与提示，不改浏览器的网络行为**：是否关代理由用户自己决定。
def system_proxy_info() -> dict:
    """检测系统代理状态（Windows 读 WinINET 注册表，其它平台读环境变量）。"""
    if os.name == "nt":
        try:
            import winreg
            key = (r"Software\Microsoft\Windows\CurrentVersion\Internet Settings")
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                try:
                    enable = int(winreg.QueryValueEx(k, "ProxyEnable")[0])
                except FileNotFoundError:
                    enable = 0
                try:
                    server = str(winreg.QueryValueEx(k, "ProxyServer")[0])
                except FileNotFoundError:
                    server = ""
            return {"enabled": bool(enable), "server": server}
        except Exception:
            return {"enabled": False, "server": ""}
    env = (os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
           or os.environ.get("HTTP_PROXY") or os.environ.get("http_proxy") or "")
    return {"enabled": bool(env), "server": env}


def login_risk_hints() -> list:
    """扫码登录被平台风控时的排查提示（按可能性排序）。"""
    hints = []
    info = system_proxy_info()
    if info.get("enabled"):
        hints.append(
            f"检测到系统代理已开启（{info.get('server') or '未知'}）："
            f"扫码会话的出口 IP 会和采集时的请求 IP 不一致，容易被判定为「请求存在风险」，"
            f"建议扫码登录时临时关闭代理/梯子")
    hints.append("手机扫码要和电脑连同一个 WiFi（同一出口 IP），别用 4G/流量")
    hints.append("账号本身可能已被平台风控，可换网络或过段时间再试")
    return hints

# 找不到浏览器时给前端看的简版提示
NO_CHROMIUM_SHORT = (
    "未检测到 Chromium 系浏览器：主界面可用（已用系统默认浏览器打开），"
    "但辅助登录与博主采集需要 Chrome / Edge / Chromium / Brave 之一，"
    "或设置 IMG_BROWSER_PATH 环境变量。"
)

_cache = None
_mode = "unknown"   # app（独立窗口） / default（系统浏览器回退） / unknown


class BrowserUnavailable(RuntimeError):
    """找不到可用 Chromium 系浏览器（提示信息可直接展示给用户）。"""

    def __init__(self, message: str = ""):
        super().__init__(message or NO_CHROMIUM_HINT)
        self.hint = message or NO_CHROMIUM_HINT


class BrowserLaunchError(RuntimeError):
    """浏览器/驱动启动失败（提示信息可直接展示给用户）。"""


# 用户把登录浏览器窗口关掉时，selenium 抛的异常特征
_BROWSER_CLOSED_MARKERS = (
    "no such window", "disconnected", "invalid session id", "target closed",
    "chrome not reachable", "web view closed", "session deleted",
    "unable to connect to renderer", "no such frame",
)


def is_browser_closed(exc: Exception) -> bool:
    """判断异常是不是「用户把浏览器窗口关了」造成的。

    登录轮询里必须区分两种情况：
      · 页面跳转中的临时报错 → 继续等
      · 窗口被用户关掉 → 立刻结束登录流程（否则会空转到超时，
        期间界面一直显示「登录已在进行中」，再点也起不来）
    """
    msg = f"{type(exc).__name__}: {exc}".lower()
    return any(m in msg for m in _BROWSER_CLOSED_MARKERS)


# 登录流程的退出码
LOGIN_OK = 0
LOGIN_FAILED = 1
LOGIN_CANCELLED = 2       # 用户关掉了登录浏览器窗口
LOGIN_TIMEOUT = 3         # 等待超时（窗口还开着但一直没检测到登录）


# ------------------------------------------------------------------ 基础工具

def platform_key() -> str:
    """win32 / darwin / linux。"""
    if sys.platform.startswith("win"):
        return "win32"
    if sys.platform == "darwin":
        return "darwin"
    return "linux"


def data_dir() -> str:
    """可写数据目录（与 runtime_paths 保持一致）。"""
    try:
        import runtime_paths as _rp
        return _rp.DATA_DIR
    except Exception:
        return os.path.dirname(os.path.abspath(__file__))


def config_path() -> str:
    return os.path.join(data_dir(), CONFIG_FILE)


def read_config() -> dict:
    try:
        with open(config_path(), encoding="utf-8") as fh:
            cfg = json.load(fh)
        return cfg if isinstance(cfg, dict) else {}
    except Exception:
        return {}


def write_config(cfg: dict) -> bool:
    """写 browser.json（原子替换，避免半截文件）。"""
    p = config_path()
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, p)
        return True
    except Exception:
        return False


def clear_config() -> bool:
    try:
        p = config_path()
        if os.path.exists(p):
            os.remove(p)
        invalidate()
        return True
    except Exception:
        return False


# ------------------------------------------------------------------ 候选路径

def _win_candidates(kind: str) -> list:
    pf = os.environ.get("PROGRAMFILES(X86)", "")
    pf2 = os.environ.get("PROGRAMFILES", "")
    la = os.environ.get("LOCALAPPDATA", "")
    if kind == KIND_EDGE:
        rel = ("Microsoft", "Edge", "Application", "msedge.exe")
    elif kind == KIND_CHROME:
        rel = ("Google", "Chrome", "Application", "chrome.exe")
    elif kind == KIND_CHROMIUM:
        rel = ("Chromium", "Application", "chrome.exe")
    else:
        rel = ("BraveSoftware", "Brave-Browser", "Application", "brave.exe")
    out = []
    for root in (pf, pf2, la):
        if root:
            out.append(os.path.join(root, *rel))
    return out


def _mac_candidates(kind: str) -> list:
    if kind == KIND_CHROME:
        app = "Google Chrome.app"
        exe = "Google Chrome"
    elif kind == KIND_EDGE:
        app = "Microsoft Edge.app"
        exe = "Microsoft Edge"
    elif kind == KIND_CHROMIUM:
        app = "Chromium.app"
        exe = "Chromium"
    else:
        app = "Brave Browser.app"
        exe = "Brave Browser"
    roots = ("/Applications", os.path.expanduser("~/Applications"))
    return [os.path.join(r, app, "Contents", "MacOS", exe) for r in roots]


def _linux_candidates(kind: str) -> list:
    if kind == KIND_CHROME:
        return ("/usr/bin/google-chrome", "/usr/bin/google-chrome-stable",
                "/opt/google/chrome/chrome", "/opt/google/chrome/google-chrome")
    if kind == KIND_CHROMIUM:
        return ("/usr/bin/chromium", "/usr/bin/chromium-browser",
                "/snap/bin/chromium", "/usr/lib/chromium/chromium")
    if kind == KIND_EDGE:
        return ("/usr/bin/microsoft-edge", "/usr/bin/microsoft-edge-stable",
                "/opt/microsoft/msedge/msedge")
    return ("/usr/bin/brave-browser", "/usr/bin/brave",
            "/opt/brave.com/brave/brave-browser")


def _which_candidates(kind: str) -> list:
    out = []
    for name in WHICH_NAMES.get(kind, ()):
        p = shutil.which(name)
        if p:
            out.append(p)
    return out


def candidates(kind: str) -> list:
    """某浏览器类型在本机的候选可执行文件路径（按可信度排序）。"""
    pk = platform_key()
    if pk == "win32":
        fixed = _win_candidates(kind)
    elif pk == "darwin":
        fixed = _mac_candidates(kind)
    else:
        fixed = _linux_candidates(kind)
    return fixed + _which_candidates(kind)


def guess_kind(path: str) -> str:
    """从路径猜浏览器类型。"""
    p = (path or "").lower().replace("\\", "/")
    if "brave" in p:
        return KIND_BRAVE
    if "edge" in p or "msedge" in p:
        return KIND_EDGE
    if "chromium" in p:
        return KIND_CHROMIUM
    return KIND_CHROME


def browser_version(path: str) -> str:
    """尽力读取版本号（失败返回空串，失败不影响主流程）。"""
    try:
        r = subprocess.run([path, "--version"], capture_output=True, timeout=6)
        out = ((r.stdout or b"").decode("utf-8", "ignore") + " "
               + (r.stderr or b"").decode("utf-8", "ignore"))
    except Exception:
        return ""
    m = re.search(r"(\d+\.\d+\.\d+(?:\.\d+)?)", out)
    return m.group(1) if m else ""


# ------------------------------------------------------------------ 探测

def _entry(kind: str, path: str, source: str) -> dict:
    return {"kind": kind, "path": path, "name": DISPLAY.get(kind, kind),
            "source": source}


def _find_kind(kind: str) -> str:
    for p in candidates(kind):
        try:
            if p and os.path.isfile(p) and os.access(p, os.X_OK):
                return p
        except Exception:
            continue
    return ""


def _detect() -> dict:
    """按优先级探测浏览器。找不到返回 None。"""
    # 1) 环境变量
    env_path = (os.environ.get(ENV_BROWSER_PATH) or "").strip()
    if env_path:
        env_path = os.path.expanduser(env_path)
        if os.path.isfile(env_path):
            return _entry(guess_kind(env_path), env_path, "env")
        return {"kind": "", "path": "", "name": "", "source": "env",
                "error": f"{ENV_BROWSER_PATH} 指向的路径不存在：{env_path}"}

    # 2) 配置文件
    cfg = read_config()
    cfg_path = str(cfg.get("path") or "").strip()
    if cfg_path:
        cfg_path = os.path.expanduser(cfg_path)
        if os.path.isfile(cfg_path):
            return _entry(guess_kind(cfg_path), cfg_path, "config")
        return {"kind": "", "path": "", "name": "", "source": "config",
                "error": f"{CONFIG_FILE} 里的路径不存在：{cfg_path}"}
    cfg_kind = str(cfg.get("browser") or "").strip().lower()
    if cfg_kind:
        if cfg_kind in DISPLAY:
            p = _find_kind(cfg_kind)
            if p:
                return _entry(cfg_kind, p, "config")
            return {"kind": "", "path": "", "name": "", "source": "config",
                    "error": f"{CONFIG_FILE} 指定的 {DISPLAY[cfg_kind]} 未找到"}
        return {"kind": "", "path": "", "name": "", "source": "config",
                "error": f"{CONFIG_FILE} 里的 browser 取值无效：{cfg_kind}"}

    # 3) 自动探测
    for kind in PREFER_ORDER.get(platform_key(),
                                 (KIND_CHROME, KIND_EDGE, KIND_CHROMIUM, KIND_BRAVE)):
        p = _find_kind(kind)
        if p:
            return _entry(kind, p, "auto")
    return None


def detect(refresh: bool = False) -> dict:
    """探测可用的 Chromium 系浏览器。找不到返回 None。"""
    global _cache
    if _cache is not None and not refresh:
        return _cache
    _cache = _detect()
    return _cache


def invalidate():
    """清缓存（用户改配置后调用）。"""
    global _cache
    _cache = None


def detect_all(with_version: bool = False) -> list:
    """列出本机所有能探测到的 Chromium 系浏览器（用于界面选择）。"""
    out = []
    for kind in PREFER_ORDER.get(platform_key(),
                                 (KIND_CHROME, KIND_EDGE, KIND_CHROMIUM, KIND_BRAVE)):
        p = _find_kind(kind)
        if not p:
            continue
        item = _entry(kind, p, "auto")
        if with_version:
            item["version"] = browser_version(p)
        out.append(item)
    return out


def available() -> bool:
    b = detect()
    return bool(b and b.get("path"))


def browser_path() -> str:
    b = detect()
    return (b or {}).get("path", "") or ""


def browser_kind() -> str:
    b = detect()
    return (b or {}).get("kind", "") or ""


def browser_name() -> str:
    b = detect()
    return (b or {}).get("name", "") or ""


# ------------------------------------------------------------------ 窗口模式

def set_mode(mode: str):
    """记录当前窗口模式（app / default），供前端提示用。"""
    global _mode
    _mode = mode


def get_mode() -> str:
    return _mode


def _is_root() -> bool:
    """Linux 下以 root 运行需要 --no-sandbox，否则 Chromium 拒绝启动。"""
    try:
        return hasattr(os, "geteuid") and os.geteuid() == 0
    except Exception:
        return False


def launch_app_window(url: str, profile: str, debug_port: int,
                      size: str = "1360,860"):
    """用找到的 Chromium 系浏览器以 --app= 打开独立窗口。

    返回 ``(proc, browser)``；找不到浏览器时返回 ``(None, None)``。
    """
    b = detect()
    if not b or not b.get("path"):
        return None, None
    args = [
        b["path"],
        f"--app={url}",
        f"--user-data-dir={profile}",
        f"--remote-debugging-port={debug_port}",
        f"--window-size={size}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-sync",
        "--disable-signin-promo",
    ]
    if b.get("kind") == KIND_EDGE:
        args.append("--disable-features=Translate,msEdgeSplitScreen,msEdgeSigninPromo,"
                    "msEdgeSyncPromo,SigninInterceptBubble,EdgeSigninInProduct")
    else:
        args.append("--disable-features=Translate")
    if _is_root():
        args.append("--no-sandbox")
    try:
        proc = subprocess.Popen(args)
    except Exception:
        return None, None
    return proc, b


def open_default_browser(url: str) -> bool:
    """用系统默认浏览器打开（找不到 Chromium 系时的回退）。"""
    try:
        import webbrowser
        return bool(webbrowser.open(url))
    except Exception:
        return False


# ------------------------------------------------------------------ profile

def profile_dir(base: str = "_browser_profile", kind: str = "") -> str:
    """profile 目录。Edge 沿用旧目录（保老用户登录态），其它浏览器用独立目录。"""
    kind = kind or browser_kind() or KIND_CHROME
    root = os.path.join(data_dir(), base)
    if kind == KIND_EDGE:
        return root
    return os.path.join(data_dir(), f"{base}_{kind}")


def profile_dirs(base: str = "_browser_profile") -> list:
    """候选 profile 目录（活动浏览器 + 旧 Edge 目录），用于登录态检测。"""
    out = []
    for d in (profile_dir(base), os.path.join(data_dir(), base)):
        if d and d not in out:
            out.append(d)
    return out


# ------------------------------------------------------------------ 驱动工厂

def make_options(profile: str = "", args=(), headless: bool = False,
                 exclude_automation: bool = True, kind: str = "") -> object:
    """按浏览器类型构造 selenium Options。"""
    kind = kind or browser_kind()
    if not kind:
        raise BrowserUnavailable()
    path = ""
    b = detect()
    if b and b.get("kind") == kind:
        path = b.get("path", "")
    else:
        # 指定了别的浏览器类型：按类型单独找路径，避免 binary_location 指错浏览器
        path = _find_kind(kind)
    if kind == KIND_EDGE:
        from selenium.webdriver.edge.options import Options
    else:
        # Chrome / Chromium / Brave 都用 Chrome 的 Options（Chromium 系通用）
        from selenium.webdriver.chrome.options import Options
    options = Options()
    if path:
        try:
            options.binary_location = path
        except Exception:
            pass
    if profile:
        options.add_argument(f"--user-data-dir={profile}")
    if headless:
        options.add_argument("--headless=new")
    for a in (args or ()):
        options.add_argument(a)
    options.add_argument("--no-first-run")
    options.add_argument("--no-default-browser-check")
    if exclude_automation:
        try:
            options.add_experimental_option("excludeSwitches", ["enable-automation"])
            options.add_experimental_option("useAutomationExtension", False)
        except Exception:
            pass
    return options


def make_driver(options=None, profile: str = "", args=(), headless: bool = False,
                exclude_automation: bool = True, kind: str = ""):
    """创建 Selenium 驱动实例。

    找不到 Chromium 系浏览器时抛 :class:`BrowserUnavailable`（提示可直接展示）；
    驱动启动失败抛 :class:`BrowserLaunchError`（带上原始错误与排查建议）。
    """
    b = detect()
    if not b or not b.get("path"):
        raise BrowserUnavailable()
    kind = kind or b.get("kind")
    if options is None:
        options = make_options(profile=profile, args=args, headless=headless,
                               exclude_automation=exclude_automation, kind=kind)
    try:
        from selenium import webdriver
    except ImportError:
        raise BrowserUnavailable(
            "缺少 selenium 组件，无法启动浏览器自动化。"
            "请在源码环境运行：pip install selenium")
    try:
        if kind == KIND_EDGE:
            return webdriver.Edge(options=options)
        # Chrome / Chromium / Brave 都走 chromedriver（Brave 是 Chromium 改版）
        return webdriver.Chrome(options=options)
    except Exception as exc:
        raise BrowserLaunchError(_launch_error_text(exc, b, kind))


def _unwrap(exc: Exception, depth: int = 6) -> list:
    """展开异常链，拿到真正的根因（selenium 会把细节包在 __cause__ 里）。"""
    chain = []
    cur = exc
    while cur is not None and len(chain) < depth:
        text = f"{type(cur).__name__}: {str(cur)[:300]}"
        if text not in chain:
            chain.append(text)
        nxt = cur.__cause__ or cur.__context__
        if nxt is cur:
            break
        cur = nxt
    return chain


def _launch_error_text(exc: Exception, browser: dict, kind: str) -> str:
    """把驱动启动失败翻译成可操作的提示。"""
    chain = _unwrap(exc)
    detail = "\n".join(f"  · {c}" for c in chain)
    tips = [
        "浏览器辅助登录启动失败。",
        f"检测到的浏览器：{browser.get('name') or kind}（{browser.get('path') or '未知'}）",
        "原因链：",
        detail,
    ]
    low = " ".join(chain).lower()
    if "unable to obtain driver" in low:
        tips.append("→ 驱动（msedgedriver / chromedriver）没匹配上浏览器版本。")
        tips.append("   办法一：升级浏览器到最新版后重试（驱动会自动重新下载）。")
        tips.append("   办法二：设置 IMG_BROWSER_PATH 指向别的 Chromium 系浏览器。")
        tips.append("   办法三：若提示网络/代理问题，先让浏览器能正常联网再试。")
    elif "session not created" in low or "no such file" in low:
        tips.append("→ 浏览器本体启动失败（可能是 profile 目录被占用或无写入权限）。")
        tips.append("   可关闭其它用同一 profile 的浏览器窗口后重试。")
    elif "connection refused" in low or "timed out" in low or "timedout" in low:
        tips.append("→ 驱动服务没起来（可能被安全软件拦截），请允许该程序运行后重试。")
    elif "permission" in low or "access is denied" in low:
        tips.append("→ 权限不足，换个数据目录或以管理员身份重试。")
    else:
        tips.append("可尝试：升级浏览器到最新版，或设置 IMG_BROWSER_PATH 指向别的 Chromium 系浏览器。")
    return "\n".join(tips)


def require_browser(action: str = "该功能") -> dict:
    """取浏览器；没有就抛带可操作提示的异常。"""
    b = detect()
    if not b or not b.get("path"):
        raise BrowserUnavailable(
            f"{action}需要 Chromium 系浏览器（Chrome / Edge / Chromium / Brave 任一）。\n\n"
            + NO_CHROMIUM_HINT)
    return b


# ------------------------------------------------------------------ 状态/选择

def status() -> dict:
    """给前端的浏览器状态。"""
    b = detect()
    cfg = read_config()
    out = {
        "available": bool(b and b.get("path")),
        "active": b if (b and b.get("path")) else None,
        "candidates": detect_all(),
        "mode": get_mode(),
        "hint": NO_CHROMIUM_SHORT if not (b and b.get("path")) else "",
        "config": {"path": cfg.get("path", ""), "browser": cfg.get("browser", "")},
        "env": ENV_BROWSER_PATH,
        "config_file": CONFIG_FILE,
        "system_proxy": system_proxy_info(),
        "login_hints": login_risk_hints(),
    }
    if b and b.get("error"):
        out["error"] = b["error"]
    return out


def select(kind: str = "", path: str = "") -> dict:
    """用户手动选择浏览器（写 browser.json）。"""
    kind = str(kind or "").strip().lower()
    path = str(path or "").strip()
    if path:
        path = os.path.expanduser(path)
        if not os.path.isfile(path):
            return {"ok": False, "reason": f"路径不存在：{path}"}
        cfg = {"path": path}
    elif kind:
        if kind not in DISPLAY:
            return {"ok": False, "reason": f"不支持的浏览器类型：{kind}"}
        p = _find_kind(kind)
        if not p:
            return {"ok": False, "reason": f"未找到 {DISPLAY[kind]}"}
        cfg = {"browser": kind}
    else:
        return {"ok": False, "reason": "没有指定浏览器"}
    if not write_config(cfg):
        return {"ok": False, "reason": "配置文件写入失败"}
    invalidate()
    b = detect(refresh=True)
    return {"ok": True, "msg": f"已切换到 {b.get('name') if b else '自动探测'}",
            "active": b}


def reset_selection() -> dict:
    """清掉手动指定，回到自动探测。"""
    clear_config()
    b = detect(refresh=True)
    return {"ok": True, "msg": "已恢复自动探测", "active": b}


if __name__ == "__main__":
    print("平台:", platform_key())
    print("探测结果:", detect(refresh=True))
    print("全部候选:", detect_all(with_version=True))
