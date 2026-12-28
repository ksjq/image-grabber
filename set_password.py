#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""设置/清除「图片库前端」访问密码（命令行，仅源码版/本地使用）。

用法：
    python set_password.py 123456                      # 设置密码（默认只保护图片库）
    python set_password.py 123456 --scope all          # 设置密码并保护整个前端
    python set_password.py --scope gallery             # 仅修改生效范围（保持原密码）
    python set_password.py --clear                     # 清除密码（恢复免密访问）
    python set_password.py --status                    # 查看当前状态

生效范围：
    gallery（默认）只保护图片库：/media/* 图片文件与 /api/images/* 接口
    all           整个前端：未登录时页面跳 /login，所有 /api/* 返回 401

说明：
    - 密码以 PBKDF2-HMAC-SHA256 加盐哈希保存在 api_keys.json 的 web_password 字段
    - 也可以在前端右上角点「🔑 设置密码」直接设置
    - 忘记密码时运行本脚本 --clear 即可清除
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import web_auth


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="设置/清除图片库前端访问密码")
    ap.add_argument("password", nargs="?", help="新密码（至少 4 位）")
    ap.add_argument("--scope", choices=list(web_auth.SCOPES),
                    help="生效范围：gallery=仅图片库（默认） / all=整个前端")
    ap.add_argument("--clear", action="store_true", help="清除访问密码（恢复免密访问）")
    ap.add_argument("--status", action="store_true", help="查看当前是否已设置密码与生效范围")
    a = ap.parse_args(argv)

    if a.status:
        if web_auth.is_enabled():
            sc = web_auth.get_scope()
            print("已设置访问密码 | 生效范围:", sc, "（仅图片库）" if sc == "gallery" else "（整个前端）")
        else:
            print("未设置访问密码（免密访问）")
        return 0
    if a.clear:
        web_auth.clear_password()
        print("已清除访问密码，前端恢复免密访问")
        return 0
    if not a.password:
        if a.scope and web_auth.is_enabled():
            r = web_auth.set_scope(a.scope)
            if not r.get("ok"):
                print("设置失败:", r.get("error", "未知错误"))
                return 1
            print("生效范围已改为:", a.scope, "（仅图片库）" if a.scope == "gallery" else "（整个前端）")
            return 0
        ap.print_help()
        return 1
    r = web_auth.set_password(a.password, a.scope or None)
    if not r.get("ok"):
        print("设置失败:", r.get("error", "未知错误"))
        return 1
    sc = web_auth.get_scope()
    print("已设置访问密码 | 生效范围:", sc, "（仅图片库）" if sc == "gallery" else "（整个前端）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
