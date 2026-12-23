#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""独立卸载程序入口。

打包成 `uninst.exe`，安装时会被放进安装目录，用户可以直接双击它卸载，
不用再找安装器。行为与安装器里的「卸载」按钮完全一致：
可以选择保留数据（图库/配置/登录态）或一并删除。

用法：
    双击 uninst.exe
    或：安装器.exe --uninstall
"""
import sys

import installer


def main() -> int:
    return installer.run_uninstall()


if __name__ == "__main__":
    sys.exit(main() or 0)
