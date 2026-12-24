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
import datetime
import hashlib
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
GH = os.environ.get("GH_PATH", r"D:\GitHubCLI\bin\gh.exe")


def render_notes(ver, zip_path):
    """把 RELEASE_NOTES_TEMPLATE.md 渲染成实际发布说明（去注释、替换占位符）。"""
    tpl = os.path.join(HERE, "RELEASE_NOTES_TEMPLATE.md")
    if not os.path.exists(tpl):
        return None
    text = open(tpl, encoding="utf-8").read()
    idx = text.find("\n## ")
    if idx != -1:
        text = text[idx + 1:]
    sha = ""
    if os.path.exists(zip_path):
        h = hashlib.sha256()
        with open(zip_path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        sha = h.hexdigest()
    text = (text.replace("{{VERSION}}", ver)
                .replace("{{DATE}}", datetime.date.today().isoformat())
                .replace("{{SHA256}}", sha))
    out = os.path.join(HERE, "release", f"RELEASE_NOTES_v{ver}.md")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(text)
    return out


def run(cmd, **kwargs):
    print("$ " + " ".join(str(x) for x in cmd))
    return subprocess.run(cmd, cwd=HERE, **kwargs)


def version():
    try:
        import version as v
        return v.VERSION, v.GITHUB_REPO
    except Exception:
        return "1.4.0", "YOUR_USERNAME/YOUR_REPO"


def find_assets(ver: str) -> list:
    """当前版本的所有平台发布包（资产名必须是 ASCII）。"""
    rel = os.path.join(HERE, "release")
    if not os.path.isdir(rel):
        return []
    out = []
    prefix = f"image-grabber-v{ver}-"
    for f in sorted(os.listdir(rel)):
        if f.startswith(prefix) and (f.endswith(".zip") or f.endswith(".tar.gz")):
            out.append(os.path.join(rel, f))
    return out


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

    # 发布资产：当前版本的所有平台包 + SHA256SUMS.txt
    assets = find_assets(ver)
    if assets:
        for p in assets:
            print(f"✓ 发布包: {os.path.basename(p)} "
                  f"({os.path.getsize(p)/1024/1024:.1f} MB)")
    else:
        print(f"✗ 缺少发布包: release/image-grabber-v{ver}-<平台>.<zip|tar.gz>")
        print("  （先在对应系统上运行 python build.py && python make_release.py）")
        ok = False
    sums = os.path.join(HERE, "release", "SHA256SUMS.txt")
    if os.path.exists(sums):
        print("✓ SHA256SUMS.txt")
    else:
        print("✗ 缺少 SHA256SUMS.txt")
        ok = False

    # CHANGELOG / 免责声明
    for f in ("README.md", "CHANGELOG.md", "DISCLAIMER.md", "AI_DISCLOSURE.md",
              "LICENSE", "RELEASE_NOTES_TEMPLATE.md", "REFERENCES.md"):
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
    assets = find_assets(ver)
    sums = os.path.join("release", "SHA256SUMS.txt")

    print("\n" + "=" * 60)
    print("创建草稿 Release（不会自动公开）")
    print("=" * 60)

    # 1) 打 tag 并推送（若已存在则跳过）
    r = run(["git", "tag", "-a", tag, "-m", f"图片抓取管理器 {tag}"], capture_output=True, text=True)
    if r.returncode != 0 and "already exists" not in (r.stderr or ""):
        print("警告: 打 tag 失败:", r.stderr[:200])
    run(["git", "push", "origin", tag])

    # 2) 创建草稿 Release（用渲染后的说明文件）
    #    说明里的 {{SHA256}} 用 Windows 包（若有），其余平台的哈希见 SHA256SUMS.txt
    win_zip = next((p for p in assets if p.endswith("-win-x64.zip")), "")
    notes = render_notes(ver, win_zip) or os.path.join(HERE, "RELEASE_NOTES_TEMPLATE.md")
    print(f"发布说明: {notes}")
    cmd = [GH, "release", "create", tag,
           "--title", f"图片抓取管理器 {tag}",
           "--notes-file", notes,
           "--draft"] + assets + [sums]
    r = run(cmd)
    if r.returncode == 0:
        print("\n✓ 草稿 Release 已创建")
        print("下一步：到 GitHub Releases 页面检查草稿，手动点 Publish release 公开")
        print("（公开前请下载各平台包验证 SHA256、确认无个人信息）")
    else:
        print("\n✗ 创建草稿失败")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
