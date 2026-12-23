# 发布指南（维护者用）

这份文档记录如何把本项目打包并发布到 GitHub Releases，以及发布时的注意事项。整理自 GitHub 上多个开源桌面项目的发布实践。

## 发布前检查（隐私第一）

1. **绝不带个人数据**：仓库和发布包里不能有真实 API key、cookie、浏览器登录态（`_browser_profile/`）、图库（`gallery/`）、数据库（`manager.db`）。
   - `api_keys.json` / `proxy.json` 必须是空模板
   - `.gitignore` 已忽略上述文件，提交前用 `git status` 核对
2. **源码里不留硬编码个人信息**：项目名示例、账号、UID 用占位符。
3. **版本号三处一致**：`version.py` 的 `VERSION`、Release tag（`vX.Y.Z`）、README 下载链接示例。
4. **改仓库地址**：`version.py` 的 `GITHUB_REPO` 改成 `你的用户名/仓库名`。

## 打包

```bash
pip install -r requirements.txt
pip install pyinstaller
python build.py
```

产物：`dist/图片抓取管理器.exe`

打包脚本只打包代码 + 只读资源（index.html / static / onnx / 空配置模板），不含用户数据。

## 生成各平台安装包与校验和

各平台**必须在对应系统上构建**（Windows 包只能在 Windows 打，mac 包只能在 mac 打，
Linux 包只能在 Linux 打）。在每个平台分别执行：

```bash
# 1) 打主程序（产物在 dist/）
python build.py

# 2) 打发布包（产物在 release/，并自动更新 SHA256SUMS.txt）
python make_release.py                        # 当前平台
python make_release.py --platform mac --arch arm64
python make_release.py --platform mac --arch x64
python make_release.py --platform linux
```

各平台产物：

| 平台 | dist/ 产物 | release/ 资产 |
|---|---|---|
| Windows | `图片抓取管理器.exe` | `image-grabber-vX.Y.Z-win-x64.zip` |
| macOS | `图片抓取管理器.app` | `image-grabber-vX.Y.Z-mac-{x64,arm64}.zip` |
| Linux | `image-grabber` | `image-grabber-vX.Y.Z-linux-x64.tar.gz` |

`release/SHA256SUMS.txt` 每行格式为 `哈希␣␣文件名`（与 `sha256sum` 一致），
程序更新时按**文件名**匹配对应行，所以每个平台各自构建后累积即可。

> 资产名必须是 ASCII：GitHub 会丢弃资产名里的中文（曾经上传成 `-v1.3.8-win-x64.zip`）。
> zip 内部文件名可以是中文（如 `图片抓取管理器.exe`）。

## 发布到 GitHub Releases

用 GitHub CLI（推荐）或网页：

```bash
# 1. 打 tag 并推送
git tag v1.0.0
git push origin v1.0.0

# 2. 创建 Release 并上传产物（publish.py 会自动带上当前版本的所有平台包）
python publish.py
```

网页方式：仓库 → Releases → Draft a new release → 填 tag/title/说明 → 上传各平台包和 SHA256SUMS.txt → Publish。

## 发布注意事项（来自 GitHub 实践）

- **主分支只放源码和打包配置**，不要提交 `dist/` 里的 exe/zip（避免仓库体积膨胀，Release 才是放产物的地方）。
- **Release 放产物**：exe/zip 上传到 Release，自动获得固定下载链接、变更日志、校验和。
- **更新检查要克制**：后台线程、2 秒超时、失败静默、只提示不自动执行。GitHub 匿名 API 限流 60 次/小时，缓存 6 小时。
- **不要硬编码 Token**：公开仓库的更新检查不需要 Token。若将来用私有仓库，Token 走 GitHub Actions Secrets，不要写死在客户端。
- **SHA256 校验**：每个 Release 附 `SHA256SUMS.txt`，使用者可自行核对。
- **代码签名**：未签名 exe 会触发 Windows SmartScreen 警告，这是正常现象（需 OV/EV 证书才能消除，年费数百美元）。个人项目可先在 README 说明"未签名，选择仍要运行"。
- **可选：上架包管理器**：winget / Scoop 能实现 `winget install` 一键安装，但需要先有稳定的 Release 地址和 SHA256，提交 manifest 到对应仓库。个人小项目可暂不做。
- **自动构建**：进阶可用 GitHub Actions 在打 tag 时自动打包上传，保证构建环境干净、可复现。

## 更新流程（用户侧）

1. 程序启动后台检查新版本 → 界面侧栏出现"发现新版本"提示
2. 用户点"前往下载" → 到 Releases 下新版 zip
3. 解压覆盖 exe → 数据（图库/db/配置）留在原目录，不丢失

## 参考项目

发布流程与 Release Notes 模板的结构参考了以下 GitHub 项目，完整清单见 [REFERENCES.md](REFERENCES.md)：

- [restflux/domi](https://github.com/restflux/domi/blob/main/docs/releasing.md) — Draft Release、tag 校验、人工公开、SmartScreen 说明
- [LING71671/patina](https://github.com/LING71671/patina/blob/HEAD/docs/versioning-and-release-policy.md) — SHA256SUMS.txt 格式规范、版本一致性
- [0xfed/DiscImageStudio](https://github.com/0xfed/DiscImageStudio/blob/main/docs/RELEASING.zh-TW.md) — 草稿发布、不自动公开
- [OrangeCatzhang/orange-schedule](https://github.com/OrangeCatzhang/orange-schedule/blob/main/docs/releasing.md) — 发布顺序、公开下载验证
- [aamir-dev7/GhostFrame](https://github.com/aamir-dev7/GhostFrame/blob/main/RELEASING.md) — 一键发布脚本、维护者清单

## 回退

如果新版有问题：发布更高版本的修复版（更新器 never 降级），用户下新版覆盖即可。不要删除旧 Release（保留历史）。
