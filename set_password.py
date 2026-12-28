#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""设置/清除「图片库前端」访问密码（命令行，仅源码版/本地使用）。

用法：
    python set_password.py 123456       # 设置或修改访问密码（至少 4 位）
    python set_password.py --clear      # 清除密码（恢复免密访问）
    python set_password.py --status     # 查看当前是否已设置密码

说明：
    - 密码以 PBKDF2-HMAC-SHA256 加盐哈希保存在 api_keys.json 的 web_password 字段
    - 也可以在前端右上角点「🔑 设置密码」直接设置；锁定后用 /login 页输入密码进入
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
    ap.add_argument("--clear", action="store_true", help="清除访问密码（恢复免密访问）")
    ap.add_argument("--status", action="store_true", help="查看当前是否已设置密码")
    a = ap.parse_args(argv)

    if a.status:
        print("已设置访问密码" if web_auth.is_enabled() else "未设置访问密码（免密访问）")
        return 0
    if a.clear:
        web_auth.clear_password()
        print("已清除访问密码，前端恢复免密访问")
        return 0
    if not a.password:
        ap.print_help()
        return 1
    r = web_auth.set_password(a.password)
    if not r.get("ok"):
        print("设置失败:", r.get("error", "未知错误"))
        return 1
    print("已设置访问密码（下次打开前端需输入密码；已登录的浏览器会话仍有效）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
