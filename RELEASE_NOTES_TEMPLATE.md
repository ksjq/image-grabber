<!--
用法：把 {{VERSION}} / {{DATE}} / {{SHA256}} 等占位符替换成实际值（publish.py 会自动渲染）。
结构参考了 restflux/domi、shijiecloud/rhost、0xfed/DiscImageStudio 等 GitHub 桌面项目
（功能/修复/平台/校验/已知限制），完整清单见 REFERENCES.md。
-->

## 图片抓取管理器 v{{VERSION}}

发布日期：{{DATE}}

### 简介

一个本地运行的图片/视频截帧管理工具：多平台图源抓取、博主批量抓封面、视频定帧截帧、自动去水印、构图分类整理。免安装绿色版，数据全部本地存储。

### 适配平台与浏览器

| 项目 | 支持情况 |
|---|---|
| 操作系统 | **Windows 10 / 11 x64**、**macOS 12+（Intel x64 / Apple Silicon arm64）**、**Linux x64**（Ubuntu 22.04+ / Debian 12+ 等） |
| 浏览器 | **Chrome / Edge / Chromium / Brave 任一 Chromium 系浏览器即可**（程序自动探测，不强制 Edge）；可用 `IMG_BROWSER_PATH` 指定 |
| 不依赖浏览器 | 手动填入 Cookie / 填写图源 API Key 时无需打开浏览器；**没有 Chromium 系时主界面仍可用**（改用系统默认浏览器打开） |
| 运行环境 | 无需 Python、yt-dlp 或管理员权限（运行库已打包） |
| 不捆绑 | 安装包**不包含任何浏览器**，体积不受浏览器影响 |
| 未适配 | Windows 7/8、Windows ARM64、Linux arm64、移动端 |

> 程序不会读取或上传你日常浏览器的数据；独立窗口使用单独的配置目录，与日常浏览器完全隔离。

### 本次更新

- **跨平台**：新增 macOS（Intel / Apple Silicon）与 Linux x64 版本，Windows 体验保持不变
- **浏览器泛化**：不再写死 Microsoft Edge，自动探测 Chrome / Edge / Chromium / Brave 任一；
  一个 Chromium 系都没有时不再报错退出，改用系统默认浏览器打开界面并保持服务运行
- 辅助登录与博主采集（抖音 / 快手 / B站）改用统一的 Chromium 驱动工厂，
  找不到 Chromium 系时给出明确可操作提示（装其一或设 `IMG_BROWSER_PATH`）而不是崩溃
- 界面新增浏览器选择下拉框，可手动切换使用哪个浏览器
- 一键更新按当前系统/架构自动挑选对应平台的安装包，校验 SHA256；macOS / Linux 替换失败自动回滚
- 跨平台数据目录：Windows 保持原样（老用户数据不动），macOS / Linux 使用系统标准目录
- 修正旧版提示里失效的「双击 xx登录.bat」（仓库中并无 .bat 文件）
- 许可说明：本项目**保留所有权利**（不使用 MIT 等开源许可），官方完全免费，禁止商用、转售或经营性用途；个人非商业使用与学习可自由使用
- 运行时不调用 AI 服务、不上传任何数据

### 功能概览

- 多平台图源：Pixabay / Unsplash / Gelbooru / Wallhaven 等
- 博主批量：B站（匿名）、抖音（抖音号/sec_uid/主页）、快手（userId/主页）
- 视频截帧：B站 BV 号、抖音/快手/YouTube 等链接
- 抓取图片先待选、勾选后入库；关键词三模式匹配（任一/全部/模糊）
- 长任务暂停/继续/停止；智能去水印（默认关闭，效果自行鉴别）

### 下载与安装

| 文件 | 平台 | 说明 |
|---|---|---|
| `image-grabber-v{{VERSION}}-win-x64.zip` | Windows 10/11 x64 | 完整包（安装器 + 主程序 + 空配置模板） |
| `image-grabber-v{{VERSION}}-mac-x64.zip` | macOS 12+ Intel | `.app` 包 |
| `image-grabber-v{{VERSION}}-mac-arm64.zip` | macOS 12+ Apple Silicon | `.app` 包 |
| `image-grabber-v{{VERSION}}-linux-x64.tar.gz` | Linux x64 | 二进制 + 桌面项 + 安装脚本 |
| `SHA256SUMS.txt` | 全部 | 校验和（每行含对应文件名） |

**Windows**：下载 zip → 解压 → 双击 `安装器.exe` → 选安装目录 → 安装；
也可以不安装，直接双击 zip 里的 `图片抓取管理器.exe` 绿色运行。

**macOS**：下载对应芯片的 zip → 解压得到 `图片抓取管理器.app` → 拖进「应用程序」→
首次打开若提示「无法验证开发者」，**右键点「打开」**（本程序未做苹果代码签名），
或执行 `xattr -dr com.apple.quarantine "/Applications/图片抓取管理器.app"`。

**Linux**：下载 tar.gz → 解压 → `sh install.sh`（装到 `~/.local`，不需要 root）→ 运行 `image-grabber`。

### 校验下载

```powershell
Get-FileHash .\image-grabber-v{{VERSION}}-win-x64.zip -Algorithm SHA256
```

```bash
sha256sum image-grabber-v{{VERSION}}-linux-x64.tar.gz
```

对比 `SHA256SUMS.txt` 中对应文件名的值（本版 Windows 包：`{{SHA256}}`）。

### 平台与依赖

- Windows 10/11 x64、macOS 12+（Intel / Apple Silicon）、Linux x64（见上方「适配平台与浏览器」）
- 独立窗口、辅助登录、博主采集需要 **Chromium 系浏览器**（Chrome / Edge / Chromium / Brave 任一）；
  没有时主界面照常可用，相关功能会明确提示
- 无需 Python / yt-dlp（已打包）；无需管理员权限

### 已知限制

- 未签名 exe 会触发 Windows SmartScreen 提示，选择「仍要运行」即可（个人项目无代码签名证书）
- macOS 的 `.app` 未做苹果代码签名，首次打开需「右键 → 打开」或用 `xattr -dr com.apple.quarantine` 去掉隔离标记
- 浏览器首次启动可能弹「同步浏览器数据」——这是浏览器自身行为，点「明白」即可，程序不上传任何数据
- 智能去水印效果不稳定，可能破坏构图，默认关闭，请先试运行鉴别
- 抖音/快手平台接口可能变动，届时程序会报错提示，不会静默失败
- 一键更新检查已启用（仅向 GitHub API 查询最新版本号，2 秒超时、失败静默，不上传任何数据）

### 隐私与安全

- 项目不含任何个人数据（无真实 key/Cookie/图库/登录态）
- 图库、配置、登录态只存本地，不上传
- 登录凭证风险自行承担（见 DISCLAIMER.md）
- 首次启动显示免责声明，可勾选永久关闭

### 公开 Cookie / 配置的后果（务必阅读）

> **Cookie、API Key 与浏览器登录态等同于账号密码。**

- 请勿把含真实 Cookie 的 `api_keys.json`、浏览器配置目录或相关截图发布到公网（GitHub、论坛、群聊、网盘等），也不要提交到公开仓库或 Issue。
- **一旦公开，任何人都可能冒用你的账号**：查看或修改你的数据、以你的名义发布内容，甚至导致账号被限制、冻结或封禁。
- 本项目仓库与发布包只包含**空配置模板**，不含任何真实凭证；凭证泄露只可能来自使用者本机。
- 如不慎泄露：请立即在对应平台退出登录、修改密码，并在程序「登录凭证」面板点「清除」本机凭证。由此产生的一切后果由使用者自行承担。

### 参考项目与侵权处理

本项目在功能设计、发布流程与文档结构上参考了许多公开的开源项目（完整清单见仓库 [`REFERENCES.md`](https://github.com/ksjq/image-grabber/blob/main/REFERENCES.md)），仅借鉴其结构与工程实践，未复制其代码或文案。

若相关权利人认为本项目存在侵权或不当引用，请通过仓库 Issues 联系，核实后会立即修改或删除相关内容。本项目与所参考的项目及平台无任何隶属、合作或背书关系。

### 问题反馈

遇到问题请提 Issue，附上：系统版本、操作步骤、错误提示（不要贴你的 Cookie/API Key）。
