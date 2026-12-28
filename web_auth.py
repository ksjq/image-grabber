# -*- coding: utf-8 -*-
"""图片库前端访问密码（可选，本地保护）。

- 密码以 PBKDF2-HMAC-SHA256 加盐哈希保存在 api_keys.json 的 web_password 字段（只存本机）
- 登录成功后下发 HMAC 签名的 HttpOnly Cookie（ig_auth，默认 7 天有效）
- 签名密钥保存在数据目录 .web_secret（首次使用自动生成）
- 未设置密码时不做任何拦截，行为与之前一致
"""
import hashlib
import hmac
import json
import os
import secrets
import time

COOKIE_NAME = "ig_auth"
TOKEN_TTL = 7 * 86400
SCOPES = ("gallery", "all")  # gallery=仅图片库（默认）；all=整个前端
_ITER = 200_000
_SECRET_CACHE = None


def _data_dir() -> str:
    try:
        import runtime_paths as rp
        return rp.DATA_DIR
    except Exception:
        return os.path.dirname(os.path.abspath(__file__))


def _keys_path() -> str:
    return os.path.join(_data_dir(), "api_keys.json")


def _secret_path() -> str:
    return os.path.join(_data_dir(), ".web_secret")


def _load_cfg() -> dict:
    try:
        with open(_keys_path(), "r", encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save_cfg(cfg: dict) -> None:
    with open(_keys_path(), "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, ensure_ascii=False, indent=2)


def _secret() -> bytes:
    global _SECRET_CACHE
    if _SECRET_CACHE:
        return _SECRET_CACHE
    p = _secret_path()
    s = ""
    try:
        if os.path.exists(p):
            s = open(p, "r", encoding="utf-8").read().strip()
    except OSError:
        s = ""
    if len(s) < 32:
        s = secrets.token_hex(32)
        try:
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(s)
        except OSError:
            pass
    _SECRET_CACHE = s.encode("ascii")
    return _SECRET_CACHE


def is_enabled() -> bool:
    return bool(str(_load_cfg().get("web_password", "") or "").strip())


def get_scope() -> str:
    """生效范围：gallery=仅图片库（默认）；all=整个前端。"""
    s = str(_load_cfg().get("web_password_scope", "") or "").strip().lower()
    return s if s in SCOPES else "gallery"


def set_scope(scope: str) -> dict:
    scope = str(scope or "").strip().lower()
    if scope not in SCOPES:
        return {"ok": False, "error": "生效范围无效"}
    cfg = _load_cfg()
    cfg["web_password_scope"] = scope
    _save_cfg(cfg)
    return {"ok": True, "scope": scope}


def set_password(password: str, scope: str = None) -> dict:
    """设置/修改密码（PBKDF2 加盐哈希，不保存明文）。scope 缺省保持原有或 gallery。"""
    password = str(password or "")
    if len(password) < 4:
        return {"ok": False, "error": "密码至少 4 位"}
    if scope is not None:
        scope = str(scope).strip().lower()
        if scope not in SCOPES:
            return {"ok": False, "error": "生效范围无效"}
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITER)
    cfg = _load_cfg()
    cfg["web_password"] = f"pbkdf2${_ITER}${salt.hex()}${dk.hex()}"
    if scope is not None:
        cfg["web_password_scope"] = scope
    elif str(cfg.get("web_password_scope", "") or "").strip().lower() not in SCOPES:
        cfg["web_password_scope"] = "gallery"
    _save_cfg(cfg)
    return {"ok": True}


def clear_password() -> dict:
    cfg = _load_cfg()
    cfg["web_password"] = ""
    cfg["web_password_scope"] = ""
    _save_cfg(cfg)
    return {"ok": True}


def verify_password(password: str) -> bool:
    stored = str(_load_cfg().get("web_password", "") or "").strip()
    if not stored:
        return True
    try:
        algo, iters, salt_hex, hash_hex = stored.split("$")
        if algo != "pbkdf2":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", str(password or "").encode("utf-8"),
                                 bytes.fromhex(salt_hex), int(iters))
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


def make_token(ttl: int = TOKEN_TTL) -> str:
    """生成带过期时间的签名 Cookie 值：<过期时间戳>.<hmac>。"""
    exp = str(int(time.time()) + int(ttl))
    sig = hmac.new(_secret(), exp.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def check_token(token: str) -> bool:
    """校验 Cookie 值；未启用密码时直接视为通过。"""
    if not is_enabled():
        return True
    token = str(token or "")
    if not token or "." not in token:
        return False
    try:
        exp_s, sig = token.split(".", 1)
        if int(exp_s) < int(time.time()):
            return False
        good = hmac.new(_secret(), exp_s.encode("ascii"), hashlib.sha256).hexdigest()
        return hmac.compare_digest(sig, good)
    except Exception:
        return False
