# 图片抓取管理器 v{{VERSION}} — Release Notes 模板

> 用法：把 `{{VERSION}}` / `{{DATE}}` / `{{SHA256}}` 等占位符替换成实际值；
> 发布时把本文件内容贴到 GitHub Release 的 Description 框。
> 结构参考了 [restflux/domi](https://github.com/restflux/domi/blob/main/docs/releasing.md)、
> [shijiecloud/rhost](https://shijiecloud.github.io/rhost/reference/release-notes-template)、
> [0xfed/DiscImageStudio](https://github.com/0xfed/DiscImageStudio/blob/main/docs/RELEASING.zh-TW.md)
> 等 GitHub 桌面项目（功能/修复/平台/校验/已知限制），完整清单见 [REFERENCES.md](REFERENCES.md)。

---

## 图片抓取管理器 v{{VERSION}}

发布日期：{{DATE}}

### 简介

一个本地运行的图片/视频截帧管理工具：多平台图源抓取、博主批量抓封面、视频定帧截帧、自动去水印、构图分类整理。免安装绿色版，数据全部本地存储。

### 本次更新

<!-- 从 CHANGELOG.md 对应版本节摘取，用用户语言，不要整段复制 changelog -->
- {{新增功能}}
- {{修复问题}}
- {{体验改进}}

### 功能概览

- 多平台图源：Pixabay / Unsplash / Gelbooru / Wallhaven 等
- 博主批量：B站（匿名）、抖音（抖音号/sec_uid/主页）、快手（userId/主页）
- 视频截帧：B站 BV 号、抖音/快手/YouTube 等链接
- 抓取图片先待选、勾选后入库；关键词三模式匹配（任一/全部/模糊）
- 长任务暂停/继续/停止；智能去水印（默认关闭，效果自行鉴别）

### 下载与安装（Windows x64）

| 文件 | 说明 |
|---|---|
| `图片抓取管理器-v{{VERSION}}-win-x64.zip` | 完整包（安装器 + 主程序 + 空配置模板） |
| `SHA256SUMS.txt` | 校验和 |

1. 下载 zip 并解压（**不要放在 C:\Program Files**，避免权限问题）
2. 双击 `安装器.exe` → 选安装目录 → 安装
3. 双击桌面快捷方式弹出独立应用窗口

也可以不安装，直接双击 zip 里的 `图片抓取管理器.exe` 绿色运行。

### 校验下载

```powershell
Get-FileHash .\图片抓取管理器-v{{VERSION}}-win-x64.zip -Algorithm SHA256
```

对比 `SHA256SUMS.txt` 中的值（本版：`{{SHA256}}`）。

### 平台与依赖

- 仅 Windows 10/11 x64
- 需要 **Microsoft Edge**（独立窗口 + 抖音/快手采集）；未安装会明确报错
- 无需 Python / yt-dlp（已打包）；无需管理员权限

### 已知限制

- 未签名 exe 会触发 Windows SmartScreen 提示，选择「仍要运行」即可（个人项目无代码签名证书）
- Edge 首次启动可能弹「同步浏览器数据」——这是 Edge 自身行为，点「明白」即可，程序不上传任何数据
- 智能去水印效果不稳定，可能破坏构图，默认关闭，请先试运行鉴别
- 抖音/快手平台接口可能变动，届时程序会报错提示，不会静默失败
- 一键更新需发布者配置 `version.py` 的 `GITHUB_REPO`（当前构建可能未配置）

### 隐私与安全

- 项目不含任何个人数据（无真实 key/Cookie/图库/登录态）
- 图库、配置、登录态只存本地，不上传
- 登录凭证风险自行承担（见 DISCLAIMER.md）
- 首次启动显示免责声明，可勾选永久关闭

### 问题反馈

遇到问题请提 Issue，附上：系统版本、操作步骤、错误提示（不要贴你的 Cookie/API Key）。
