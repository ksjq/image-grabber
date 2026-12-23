#!/bin/sh
# 图片抓取管理器 · Linux 安装脚本
# 用法：解压 tar.gz 后，进入目录执行  sh install.sh
#
# 安装内容（全部在用户目录下，不需要 root）：
#   ~/.local/bin/image-grabber                     命令行启动
#   ~/.local/share/image-grabber-linux-x64/        程序本体
#   ~/.local/share/applications/image-grabber.desktop  桌面菜单项
#
# 数据目录：~/.local/share/image-grabber
#   （数据库 / 图库 / 配置 / 浏览器登录态；可用环境变量 IMG_DATA_DIR 改）
set -e

SRC_DIR="$(cd "$(dirname "$0")" && pwd)"
BIN_NAME="image-grabber"
APP_DIR="$HOME/.local/share/image-grabber-linux-x64"
BIN_DIR="$HOME/.local/bin"
APP_SHARE="$HOME/.local/share"
APPS_DIR="${XDG_DATA_HOME:-$APP_SHARE}/applications"

if [ ! -f "$SRC_DIR/$BIN_NAME" ]; then
  echo "错误：当前目录里没有 $BIN_NAME，请先完整解压 tar.gz"
  exit 1
fi

mkdir -p "$APP_DIR" "$BIN_DIR" "$APPS_DIR"

echo "安装程序本体到 $APP_DIR"
cp -f "$SRC_DIR/$BIN_NAME" "$APP_DIR/$BIN_NAME"
chmod +x "$APP_DIR/$BIN_NAME"

echo "注册桌面菜单项"
cp -f "$SRC_DIR/image-grabber.desktop" "$APPS_DIR/image-grabber.desktop"
# 把 Exec 指向真实路径（图标缺失也不影响启动）
if command -v sed >/dev/null 2>&1; then
  sed -i "s|^Exec=.*|Exec=$APP_DIR/$BIN_NAME|" "$APPS_DIR/image-grabber.desktop"
fi

echo "创建命令行入口"
ln -sf "$APP_DIR/$BIN_NAME" "$BIN_DIR/$BIN_NAME"

echo ""
echo "安装完成。"
echo "  启动：image-grabber        （需要 $BIN_DIR 在 PATH 里）"
echo "  或直接：$APP_DIR/$BIN_NAME"
echo "  桌面菜单：图片抓取管理器"
echo ""
echo "提示：程序会用 Chromium 系浏览器（Chrome / Edge / Chromium / Brave 任一）"
echo "      打开独立窗口；没有也能用主界面，可用环境变量 IMG_BROWSER_PATH 指定路径。"
echo "      数据目录：$APP_SHARE/image-grabber"
