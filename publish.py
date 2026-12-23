# -*- coding: utf-8 -*-
"""发布到 GitHub Releases（草稿）—— 维护者用。

参考 GitHub 桌面项目的发布流程：构建 → 打 tag → 创建草稿 Release → 上传资产 →
人工验证后手动 Publish。脚本只做"准备草稿"，不自动公开 Release（安全实践）。

前置条件：
  1. 已安装 GitHub CLI 并登录：gh auth login
  2. version.py 的 GITHUB_REPO 已改成 用户名/仓库名
  3. 已运行 python make_release.py 生成 release/*.zip + SHA256SUMS.txt

用法：
  python publish.py                 # 用 version.py 的版本号，创建草稿 Release
  python publish.py 1.3.8           # 指定版本
  python publish.py --check         # 只检查发布前条件，不推送
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
GH = os.environ.get("GH_PATH", r"D:\GitHubCLI\bin\gh.exe")


def run(cmd, **kwargs):
    print("$ " + " ".join(str(x) for x in cmd))
    return subprocess.run(cmd, cwd=HERE, **kwargs)


def version():
    try:
        import version as v
        return v.VERSION, v.GITHUB_REPO
    except Exception:
        return "1.3.8", "YOUR_USERNAME/YOUR_REPO"


def check(ver, repo):
    """发布前检查。返回是否通过。"""
    ok = True
    print("=" * 60)
    print("发布前检查")
    print("=" * 60)

    if repo.startswith("YOUR_"):
        print("✗ version.py 的 GITHUB_REPO 未配置（需改成 用户名/仓库名）")
        ok = False
    else:
        print(f"✓ GITHUB_REPO = {repo}")

    if not os.path.exists(GH):
        print(f"✗ 找不到 GitHub CLI: {GH}（设 GH_PATH 环境变量或安装到默认位置）")
        ok = False
    else:
        print(f"✓ GitHub CLI: {GH}")

    # 登录状态
    r = run([GH, "auth", "status"], capture_output=True, text=True)
    if r.returncode == 0:
        print("✓ GitHub CLI 已登录")
    else:
        print("✗ GitHub CLI 未登录（先运行 gh auth login）")
        ok = False

    # 发布资产
    zip_path = os.path.join(HERE, "release", f"图片抓取管理器-v{ver}-win-x64.zip")
    sums = os.path.join(HERE, "release", "SHA256SUMS.txt")
    if os.path.exists(zip_path):
        print(f"✓ 发布包: {os.path.getsize(zip_path)/1024/1024:.1f} MB")
    else:
        print(f"✗ 缺少发布包: {zip_path}（先运行 python make_release.py）")
        ok = False
    if os.path.exists(sums):
        print("✓ SHA256SUMS.txt")
    else:
        print("✗ 缺少 SHA256SUMS.txt")
        ok = False

    # CHANGELOG / 免责声明
    for f in ("README.md", "CHANGELOG.md", "DISCLAIMER.md", "AI_DISCLOSURE.md",
              "RELEASE_NOTES_TEMPLATE.md", "REFERENCES.md"):
        print(("✓ " if os.path.exists(os.path.join(HERE, f)) else "✗ 缺少 ") + f)
        if not os.path.exists(os.path.join(HERE, f)):
            ok = False
    return ok


def main():
    args = sys.argv[1:]
    if "--check" in args:
        ver, repo = version()
        check(ver, repo)
        return

    ver = next((a for a in args if a and a[0].isdigit()), version()[0])
    _, repo = version()
    if not check(ver, repo):
        print("\n发布前检查未通过，请先修复上述问题")
        return 1

    tag = f"v{ver}"
    zip_path = os.path.join("release", f"图片抓取管理器-v{ver}-win-x64.zip")
    sums = os.path.join("release", "SHA256SUMS.txt")

    print("\n" + "=" * 60)
    print("创建草稿 Release（不会自动公开）")
    print("=" * 60)

    # 1) 打 tag 并推送（若已存在则跳过）
    r = run(["git", "tag", "-a", tag, "-m", f"图片抓取管理器 {tag}"], capture_output=True, text=True)
    if r.returncode != 0 and "already exists" not in (r.stderr or ""):
        print("警告: 打 tag 失败:", r.stderr[:200])
    run(["git", "push", "origin", tag])

    # 2) 创建草稿 Release（用模板文件作为说明）
    cmd = [GH, "release", "create", tag,
           "--title", f"图片抓取管理器 {tag}",
           "--notes-file", "RELEASE_NOTES_TEMPLATE.md",
           "--draft",
           zip_path, sums]
    r = run(cmd)
    if r.returncode == 0:
        print("\n✓ 草稿 Release 已创建")
        print("下一步：到 GitHub Releases 页面检查草稿，手动点 Publish release 公开")
        print("（公开前请下载 zip 验证 SHA256、确认无个人信息）")
    else:
        print("\n✗ 创建草稿失败")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
