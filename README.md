# 图片抓取管理器

一个本地运行的图片/视频截帧管理工具：抓取图库图片、按博主批量抓封面、视频定帧截帧、自动去水印、构图分类整理。带 Web 界面，双击即可用。

## 功能

- 多平台图源抓取（Pixabay / Unsplash / Gelbooru / Wallhaven 等）
- 博主批量抓封面墙：**B站**（匿名）、**抖音**（抖音号/sec_uid/主页）、**快手**（userId/主页）
- 视频定帧截帧：B站 BV 号、抖音/快手/YouTube 等分享链接
- 自动去水印：平台专属脚本 + 通用脚本自动匹配，批量前可试运行预览
- 构图自动分类（头像/半身/全身）、可疑内容标记
- 批量任务进度显示、暂停/继续/停止（安全点生效，已完成部分保留）
- **抓取图片先缓存待选，勾选后才入库**（避免废图直接进图库）
- **关键词多词条匹配**：任一命中 / 全部命中 / 模糊片段（模糊有误抓风险，界面已标注）
- 待选帧放大筛选（滚轮缩放）、自动去水印（默认关闭）、平台专属/通用策略链
- 开屏免责声明（可勾选永久关闭）
- **登录凭证管理**：辅助登录（打开浏览器扫码）+ 手动填入 Cookie，B站/抖音/快手状态一目了然（凭证风险自行承担）

### 抓取图片待选流程

图片抓取任务执行后，图片**不会直接进图库**，而是先进入待选区：

1. 任务完成后，在任务卡片点「**查看待选**」
2. 缩略图网格里勾选想要的，点「**选中入库**」才正式写入图库
3. 不想要的可以「删除选中」或「清空全部」
4. 待选图片长期不处理会占用空间，建议定期清理

### 关键词匹配模式（仅"按关键词"任务）

| 模式 | 语义 |
|---|---|
| 任一命中（OR，默认） | 每个词单独搜，命中任意一个即保留 |
| 全部命中（AND） | 多词合并成一个查询交给搜索引擎（AND 语义） |
| 模糊片段 | 命中词中任意两字即保留，**误抓率高，请谨慎使用** |

作者模式不受此选项影响。

## 支持平台与浏览器

| 操作系统 | 支持情况 | 安装包 |
|---|---|---|
| **Windows 10 / 11 x64** | ✅ 完整支持（安装器 + 绿色版） | `image-grabber-vX.Y.Z-win-x64.zip` |
| **macOS 12+ · Intel x64** | ✅ 支持 | `image-grabber-vX.Y.Z-mac-x64.zip` |
| **macOS 12+ · Apple Silicon arm64** | ✅ 支持 | `image-grabber-vX.Y.Z-mac-arm64.zip` |
| **Linux x64**（Ubuntu 22.04+ / Debian 12+ 等） | ✅ 支持 | `image-grabber-vX.Y.Z-linux-x64.tar.gz` |
| Windows 7/8、Windows ARM64、Linux arm64、移动端 | ❌ 未适配 | — |

| 浏览器 | 要求 |
|---|---|
| **独立窗口 / 辅助登录 / 博主采集** | 需要本机装有 **Chrome / Edge / Chromium / Brave 任一**（Chromium 系）；程序自动探测，**不强制 Edge** |
| **只使用主界面**（图库 / 抓图 / 截帧 / 去水印） | **不需要浏览器**：没有 Chromium 系时程序会用系统默认浏览器打开界面，功能不受影响 |

- 程序**不捆绑任何浏览器**，安装包体积不受影响。
- 想手动指定浏览器：设置环境变量 `IMG_BROWSER_PATH` 指向浏览器可执行文件，
  或在界面「登录凭证 → 管理 → 浏览器」下拉框里选。

| 环境变量 | 作用 |
|---|---|
| `IMG_BROWSER_PATH` | 指定浏览器可执行文件路径（优先于自动探测） |
| `IMG_DATA_DIR` | 指定数据目录（数据库 / 图库 / 配置 / 登录态） |
| `IMG_PORTABLE=1` | 便携模式：数据放程序同级目录 |

## 一键安装（Windows）

1. 到 [Releases](../../releases) 下载最新版 `image-grabber-vX.Y.Z-win-x64.zip`
2. 解压到任意目录
3. 双击 **`安装器.exe`** → 选择安装目录（可改）→ 点「安装」
4. 安装器会自动创建桌面和开始菜单快捷方式，并注册到「设置 → 应用」
5. 安装目录里会放一个 **`uninst.exe`**（独立卸载程序，不在桌面建快捷方式，避免和主程序图标混淆）
6. **双击快捷方式即弹出独立应用窗口**（无地址栏、无标签页，像原生软件），关闭窗口即退出
   - 没有 Chromium 系浏览器时，会改用系统默认浏览器打开界面（主界面功能不受影响）

### macOS

1. 下载 `image-grabber-vX.Y.Z-mac-arm64.zip`（M 系列芯片）或 `-mac-x64.zip`（Intel）
2. 解压得到 **`图片抓取管理器.app`**，拖进「应用程序」文件夹
3. 首次打开若提示「无法验证开发者」，**右键点「图片抓取管理器」→ 打开** 再点一次「打开」；
   或在终端执行 `xattr -dr com.apple.quarantine "/Applications/图片抓取管理器.app"`
   （本程序没有苹果开发者证书签名，这是个人项目的常态，不是程序损坏）

### Linux

1. 下载 `image-grabber-vX.Y.Z-linux-x64.tar.gz`
2. 解压后进入目录执行 `sh install.sh`（装到 `~/.local`，**不需要 root**）
3. 之后可用 `image-grabber` 启动，或从桌面菜单点「图片抓取管理器」

### 重复安装 / 版本更新

安装器会**自动检测已安装版本**：

- 已装时打开安装器，会显示「检测到已安装 vX」和当前安装位置
- 点「升级到 vY」→ **覆盖原目录的 exe**，不会另装一份
- 图库、数据库、配置、浏览器登录态**全部保留**，只替换程序本体
- 想换安装目录：在目录框选新路径再点升级（会装到新位置，旧目录数据需自行迁移）

### 一键卸载

两种方式，效果一致（都会问你要不要保留数据）：

- **独立卸载程序**：双击**安装目录里的 `uninst.exe`**（就像常见软件那样，卸载程序就放在安装根目录）
- **系统设置**：设置 → 应用 → 图片抓取管理器 → 卸载

> 卸载程序**不在桌面建快捷方式**：它和主程序用的是同一个图标，桌面上并排放两个
> 一模一样的图标容易点错。开始菜单里也只有主程序一项。

也可以随时打开 `安装器.exe` → 点「卸载」。

卸载会清理程序文件、快捷方式、注册表项；数据默认保留，可选删除。

### 免安装绿色版

如果不想用安装器，解压后**直接双击 `图片抓取管理器.exe`** 也能用（绿色模式），数据放 exe 同级目录，删文件夹即卸载。

### 校验下载（可选但推荐）

每个 Release 都附带 `SHA256SUMS.txt`（每行是 `哈希␣␣文件名`）：

```powershell
Get-FileHash .\image-grabber-vX.Y.Z-win-x64.zip -Algorithm SHA256
```

```bash
sha256sum image-grabber-vX.Y.Z-linux-x64.tar.gz
```

把结果和 `SHA256SUMS.txt` 里对应文件名的值对比，一致才说明文件没被篡改。

## 数据位置

| 平台 | 数据目录（数据库 / 图库 / 配置 / 浏览器登录态） |
|---|---|
| Windows | 程序（exe）同级目录 —— 与旧版本一致，老用户数据原地保留 |
| macOS | `~/Library/Application Support/图片抓取管理器` |
| Linux | `~/.local/share/image-grabber` |

可用 `IMG_DATA_DIR` 覆盖，或 `IMG_PORTABLE=1` 改成程序同级（便携模式）。

> macOS 的 `.app` 包内目录不可写且每次更新都会被整体替换，所以数据不能放在那里。

## 版本更新

侧栏底部显示当前版本号。程序启动时后台**非阻塞**检查 GitHub Releases（2 秒超时，失败静默跳过）。

发现新版本时侧栏出现提示条，有两种更新方式：

- **一键更新**：点「一键更新」→ 自动下载**当前平台对应的**安装包 → 校验 SHA256 → 解压 → 替换程序 → 点「完成更新并重启」
  - Windows：用独立 bat 脚本等主程序退出后覆盖 exe，覆盖失败自动回滚
  - macOS / Linux：用原子替换把旧版本挪成 `.old` 再放新版本（运行中的旧进程不受影响），需要回滚时把 `.old` 改回原名即可
- **手动下载**：点「手动下载」去 Releases 页面，下载对应平台的包

**你的数据不会丢**：更新只替换程序本体，不动数据库、图库、配置与登录态。

> ⚠️ **发布者必读**：一键更新需要在 `version.py` 里把 `GITHUB_REPO` 改成你的仓库（`用户名/仓库名`），且 Release 里要上传 `xxx.zip` 和 `SHA256SUMS.txt`（用 `python make_release.py` 生成）。未配置时更新检测会优雅降级，只显示版本号、不提示更新。

> 更新机制遵循安全实践：HTTPS 下载、SHA256 校验、防路径穿越、用户显式点击才执行替换。

## 首次配置（可选）

- **B站高画质**：需要在界面点「登录」生成 cookie（或设置环境变量 `IMG_BILIBILI_COOKIE`）
- **抖音/快手博主批量**：在界面「登录凭证 → 辅助登录」扫码登录，登录态保存在本地
- **海外图源代理**：编辑数据目录下的 `proxy.json`（留空则直连，国内平台不受影响）
- **图源 API key**：编辑数据目录下的 `api_keys.json`（留空则跳过对应图源）

> 这些配置文件首次运行自动生成空模板。**不要把你填了 key/cookie 的配置文件提交到公开仓库。**

## 从源码运行

```bash
pip install -r requirements.txt
python app.py
```

然后访问 `http://127.0.0.1:5000`。

## 自己打包

```bash
pip install pyinstaller
python build.py              # 产物在 dist/
python make_release.py       # 打当前平台的发布包到 release/
```

各平台要在对应系统上构建：

| 平台 | 打包命令 | 产物 |
|---|---|---|
| Windows | `python build.py` → `python make_release.py` | `dist/图片抓取管理器.exe` → `release/image-grabber-vX.Y.Z-win-x64.zip` |
| macOS | `python build.py` → `python make_release.py --platform mac --arch arm64` | `dist/图片抓取管理器.app` → `release/image-grabber-vX.Y.Z-mac-arm64.zip` |
| Linux | `python build.py` → `python make_release.py --platform linux` | `dist/image-grabber` → `release/image-grabber-vX.Y.Z-linux-x64.tar.gz` |

打包脚本只打包代码和空配置模板，不含任何个人数据，也**不捆绑浏览器**。

## 已知问题与免责声明

### 浏览器首次启动的"同步浏览器数据"提示

程序用 Chromium 系浏览器的应用模式打开独立窗口。如果你的系统账号会自动登录浏览器（例如 Windows 上的 Microsoft 账号），浏览器可能会**自行弹出"正在同步你的浏览数据"提示**——这是**浏览器自身的行为**，并非本程序收集或上传任何数据。

- 程序已通过启动参数（`--disable-sync`）和独立配置目录尽力抑制该提示，但**无法保证 100% 不出现**（部分浏览器会从自身账号层强制触发，命令行无法完全关闭）。
- 出现时直接点「明白」或关闭即可，**不影响程序功能**。
- 本程序**不读取、不上传、不存储**你的浏览器账号/同步数据；独立窗口使用单独的配置目录，与你的日常浏览器完全隔离。
- 抖音/快手抓取用的是另一个独立登录配置（`_browser_profile`），需你本人扫码登录，同样只存本地。

### 验证码

抖音快捷搜索/批量抓取偶尔触发平台验证码。此时界面会弹出"需要完成验证码"提示，请在自动打开的浏览器窗口中手动完成滑块/短信验证，程序会自动继续。

### 平台适配

- 支持 Windows 10/11 x64、macOS 12+（Intel / Apple Silicon）、Linux x64
- 独立窗口与博主采集需要 **Chromium 系浏览器**（Chrome / Edge / Chromium / Brave 任一）；
  没有时主界面仍可用（回退系统默认浏览器），自动化功能会给出明确提示而不是崩溃
- 平台接口可能随官方改版失效，届时程序会报错提示，不会静默失败

## 发布模板（维护者）

仓库里准备了发布模板和脚本，参考 GitHub 桌面项目实践：

- `RELEASE_NOTES_TEMPLATE.md` — Release Notes 模板（简介/更新/下载/校验/平台/已知限制/隐私/反馈）
- `publish.py` — 发布脚本：检查发布前条件 → 打 tag → 创建**草稿** Release → 上传 zip + SHA256SUMS.txt
- `RELEASE.md` — 详细发布流程与注意事项
- `REFERENCES.md` — 发布流程 / 免责声明 / 功能设计参考的 GitHub 项目清单

发布流程：

```bash
python publish.py --check    # 检查发布前条件
python publish.py            # 创建草稿 Release（不自动公开）
```

然后到 GitHub Releases 页面检查草稿（下载验证 SHA256、确认无个人信息），手动点 Publish release 公开。

> 发布前需在 `version.py` 填 `GITHUB_REPO`，并登录 GitHub CLI（`gh auth login`）。

## 免责声明

首次启动会显示免责声明（免费/退款、合法使用、开源许可 GPL-3.0、责任限制、数据隐私、公开 Cookie 的后果、凭证风险、非官方声明、AI 辅助开发、参考项目与侵权处理）。勾选后可永久关闭。完整条款见 [DISCLAIMER.md](DISCLAIMER.md)，AI 辅助开发说明见 [AI_DISCLOSURE.md](AI_DISCLOSURE.md)，参考项目清单见 [REFERENCES.md](REFERENCES.md)。

## 隐私与安全

- 项目**不含任何个人数据**：没有真实 API key、cookie、浏览器登录态、图库图片
- 仓库里 `api_keys.json` / `proxy.json` 是空模板；填值后请自行保管
- ⚠ **Cookie / API Key 等同于账号密码**：切勿公开或提交到仓库、Issue、群聊或截图；一旦泄露，任何人都可能冒用你的账号，甚至导致账号被限制或封禁（详见 [DISCLAIMER.md](DISCLAIMER.md)）
- 程序只在本机运行（`127.0.0.1`），不上传你的数据
- 图库、数据库、登录态全部本地存储
- 本项目参考了多个开源项目的结构与工程实践；如有侵权或不当引用，请通过 Issues 联系，核实后立即修改或删除

## License

本项目以 **GNU General Public License v3.0（GPL-3.0）** 发布，完整条款见 [LICENSE](LICENSE)。

- 你可以自由使用、修改、分发本项目（**包括商业用途**），但基于本项目的**衍生作品必须同样以 GPL-3.0 开源**，保留版权声明并在分发时提供对应源代码
- 本项目包含改编自 [MoyerZhang-Claude/link-downloader](https://github.com/MoyerZhang-Claude/link-downloader)（GPL-3.0）的提取器代码（`platform_extractors.py`），版权归原作者所有
- 官方渠道完全免费发布；任何以本项目名义收费的行为均与作者无关，如果你付费购买请向卖家申请退款
- 参考项目清单见 [REFERENCES.md](REFERENCES.md)
