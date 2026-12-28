# 更新日志

## [1.4.6] - 2026-12-28

### 打包版本同步
- **前端访问密码（可选、可设生效范围）**：默认仅保护图片库（`gallery`：`/media/*` 与 `/api/images/*`），可切换为整个前端（`all`）；顶栏弹窗可设密码、改范围、清除、锁定；仅图片库范围下进入图片库显示内嵌解锁面板；密码以 PBKDF2 加盐哈希存本机 `api_keys.json` 的 `web_password`
- **清空视频缓存改为服务端后台批量 + 进度条**：`POST /api/video/cache/clear`（走 `/api/progress/<job_id>`），缓存管理页显示进度条与当前文件；删除被运行环境安全策略/占用中断时如实报告「已删 X、剩余 Y」并结束任务
- 包含 1.4.5 起的全部改动：博主封面墙作品总数/抓取数量 N/自动分批、多视频批量截帧与存封面分批、批量截帧收尾卡 304/305 修复等
- **P站（Pixiv）按 PID 搜索 / 登录获取 Cookie 仅源码版保留**：`build.py` 打包时从临时副本剔除 `pixiv_api.py`、`login_pixiv.py`、`/api/pixiv/*` 路由、界面「P站搜索」与 `api_keys.json` 的 `pixiv_cookie` 字段，安装包不含该功能
- **修复抖音验证码误报**：`creator_capture.detect_captcha` 之前把 URL 里的 `verifyFp` 参数、页面里普通的 `class*="slide"`/`*verify*` 元素和泛泛的「验证码」文字都当成验证码，导致没被拦也弹「需要完成验证码」且不断延长等待；现在只认独立验证域名/验证路径，或**可见的**验证码/滑块组件与明确的滑块提示文案；同一段验证码只延长一次等待，验证解除即清除提示；`captcha_state` 不再重置起始时间（「已等待 N 秒」真实递增）
- **抖音/快手等视频下载优化**：先探测视频大小（yt-dlp 元数据 / HEAD / Range 探针），超过 200MB 立即报错并提示实际大小（不再先下 200MB 才中止、也不再空等）；大小 ≤200MB 且 CDN 支持 Range 时参考 YunX-Desktop 的 ChunkDownloader 思路改为 **8 线程 Range 分段并发下载**（单段失败重试 3 次，分段整体最多 2 轮）后按序合并并校验总长度，不支持 Range 或分段失败自动回退整文件单连接下载（仍带 200MB / 300 秒上限）
- **打包隐私加固**：`build.py` 与 `make_release.py` 打包时强制把 `api_keys.json` / `proxy.json` 的非空值全部清空（并去掉 pixiv 字段），即使本机源码版填了真实 cookie/代理也不会进安装包/zip

## [1.4.5] - 2026-12-27

### 博主封面墙增强
- 「查作者」自动检测作品总数（抖音 `aweme_count` / B站 `space/navnum` / 快手字段），界面显示「作品约 N 个」
- 新增「抓取数量」输入框：**留空 = 全部**（硬上限 2000），也可填 N 只抓前 N 个
- 大批量改为**自动分批抓取**：每抓满 20 个自动暂停（抖音/快手 4 秒、B站 1.5 秒）再继续，降低风控概率
- `/api/creator/videos` 改为后台任务 + `/api/progress/<job_id>` 轮询，抓取过程实时显示「已抓到 X 个 / 批次休息 / 完成」
- B站动态 feed 翻页上限 8 → 60 页；抖音/快手超时按目标数量自动放宽（全部时 600 秒）
- **多视频批量截帧/存封面也分批**：每处理 10 个自动暂停 5 秒（界面可改「每批 N 个 · 停 N 秒」），暂停/停止可打断；轮询超时由 30 分钟放宽到 6 小时；存封面按来源选 Referer（抖音/快手 CDN 不再 403）
- **修复批量截帧收尾卡在 304/305**：每个视频处理完就更新进度并立即释放该视频缓存，完成状态在兜底清理前写出；数据库写锁等待加 30 秒超时；视频下载总时长上限 300 秒（避免单个视频/收尾清理卡死整个批量任务）
- **P站（Pixiv）按 PID 搜索（独立搜索口，仅源码版，未打进 v1.4.5 发布包）**：侧栏新增「P站搜索」，支持 PID / 作品链接（多个用空格或逗号分隔）；后端 `pixiv_api.py` 走 Pixiv 网页 ajax 接口（`/ajax/illust/{pid}`、`/ajax/illust/{pid}/pages`），图片下载带 `Referer: https://www.pixiv.net/`，支持原图 / regular 画质、SHA256 去重、可选 Pixiv Cookie（PHPSESSID，R-18 需要）；海外站点走 `proxy.json` / `IMG_PROXY`
- **Pixiv 登录自动获取 Cookie**：新增 `login_pixiv.py`（`python login_pixiv.py [--proxy URL]`）——打开 Chromium 系浏览器临时窗口，登录后自动检测并校验 `PHPSESSID`（登录后格式 `数字_随机串` + 同源 `/ajax/my_profile` 校验），写入 `api_keys.json` 的 `pixiv_cookie`；「P站搜索」页新增「自动登录获取 Cookie」按钮（`/api/pixiv/login` 后台执行 + 状态轮询）
- **清空缓存改为后台任务 + 进度条**：新增 `POST /api/video/cache/clear`（服务端一次清空 `_video_cache/` 的 mp4/json，后台线程写进度，走 `/api/progress/<job_id>`），缓存管理页清空时显示进度条与当前文件，结束显示删除/失败数量；不再由前端逐个发 DELETE（缓存文件多时又慢又像卡死）；删除被运行环境安全策略/占用中断时如实报告「已删 X、剩余 Y」并结束任务（不再让进度永远停在 running）
- **前端访问密码（可选，可设生效范围）**：`web_auth.py` + `login.html` + `set_password.py`；生效范围 `gallery`（默认，仅保护图片库：`/media/*` 与 `/api/images/*`，作者筛选 `/api/images/authors` 除外）或 `all`（整个前端）；密码以 PBKDF2-HMAC-SHA256 加盐哈希存 `api_keys.json` 的 `web_password`，登录用 HMAC 签名 HttpOnly Cookie（`ig_auth`，7 天）；顶栏「🔑 设置密码 / 🔐 密码·仅图片库」弹窗可设密码、改范围、清除、锁定；仅图片库范围下未解锁时进入图片库显示内嵌解锁面板，其余页面可正常用；未设置密码时行为不变

## [1.4.4] - 2026-12-24

### 许可变更
- 项目改为 **GNU GPL v3.0（GPL-3.0）** 开源许可，新增 `LICENSE` 全文：`platform_extractors.py` 改编自 GPL-3.0 项目 MoyerZhang-Claude/link-downloader，按 GPL 要求整体以 GPL-3.0 发布
- 同步更新 README / DISCLAIMER 第三条 / 开屏声明第三条 / Release 说明 / Info.plist / REFERENCES；不再写「保留所有权利、禁止商用」，保留「官方完全免费、付费购买请退款」说明

### 修复
- **单个视频截帧解析 YouTube 等海外链接失败（配了代理也没用）**：`link_parser.parse_link()`
  调 yt-dlp 时没传 `proxy`，解析阶段直连被墙（`ConnectionResetError 10054`）。
  现在海外链接自动使用 `proxy.json` / `IMG_PROXY` 指定的代理，国内平台（B站/抖音/快手/小红书/视频号等）保持直连
- 未配置代理时解析海外链接，错误信息会附带配置代理的提示（不再只有一串英文报错）

## [1.4.3] - 2026-12-23

### 修复（发布前复核）
- **Windows 一键更新会选错主程序**：`updater._find_new_program()` 之前取解压目录里
  第一个 `.exe`，实测顺序是 `uninst.exe` 在前 → 会把主程序替换成卸载程序。
  现在优先精确匹配 `图片抓取管理器.exe`，并排除 `安装器.exe` / `uninst.exe`
- **登录等待超时被误报成「已取消」**：新增 `LOGIN_TIMEOUT` 退出码，超时与用户关窗分开上报
  （超时状态 `timeout`，关窗状态 `cancelled`）
- **`/api/shutdown` 的 Origin 校验过宽**：`startswith("http://127.0.0.1")` 会放行
  `http://127.0.0.1.evil.com` 之类的源 → 改为严格校验 hostname
- **`make_release.py` 里硬编码了本机 Python 路径**（含个人用户名目录）→ 改为通用命令
- `make_release.py` 安装器新鲜度检查补充 `browser_env.py` / `runtime_paths.py` 依赖
- macOS 更新后重启改用 `open <app路径>`（`open -a` 只接受应用名，传路径可能失败）

## [1.4.2] - 2026-12-23

### 修复
- **辅助登录关掉浏览器后卡住、无法再次打开**：登录轮询把「浏览器窗口被用户关掉」
  的异常当成「还没登录」吞掉，继续空转 3–5 分钟；这期间界面一直显示「登录已在进行中」，
  再点也起不来；等超时后又被误报成「登录完成」，于是再点就又拉起一个浏览器。
  现在能识别窗口关闭（no such window / disconnected / invalid session id 等），
  立刻结束本次登录、如实提示「已取消」，可以马上再点一次
- 辅助登录等待超时（没登录就放着不管）也不再报「登录完成」，改为提示未检测到登录
- 「该平台登录已在进行中」的提示改为说明原因（登录浏览器还开着）
- 独立卸载程序**不再创建桌面快捷方式**：它和主程序用的是同一个 PyInstaller 默认图标，
  桌面上并排放两个一模一样的图标，用户容易点错（实测已发生）。卸载入口仍在
  安装目录的 `uninst.exe` 与「设置 → 应用 → 卸载」
- **打包版「辅助登录拉不起浏览器」**（v1.3.8 起就存在）：PyInstaller 只把 selenium 的
  16/335 个模块打进了 exe（`selenium_manager` / `driver_finder` / `common.service`
  / `edge.webdriver` / `remote.*` / `support.*` 全缺），打包版 `from selenium import webdriver`
  直接 ImportError → 浏览器永远起不来。改用 `--collect-all selenium` 修好；
  `make_release.py` 增加闸门：打包前校验 exe 内关键 selenium 模块，缺失就拒绝打包
- 辅助登录失败不再误报「登录完成」：现在如实显示错误（含 selenium 异常链的根因）与处理建议
- **一键更新在打包版找不到替换目标**：原来回退到 `__file__` 所在目录，而打包版的
  `__file__` 是临时解压目录 `_MEIPASS`，不是 exe 所在目录 → 改用
  `runtime_paths.main_program_path()`
- 源码模式下点「一键更新」会生成指向不存在 exe 的替换脚本 → 现在明确提示
  「源码运行模式不支持一键更新」
- Windows 一键更新现在会一并更新安装目录里的独立卸载程序 `uninst.exe`
  （否则更新后 uninst.exe 里冻结的版本号对不上）
- `/api/video/list` 在 `_video_cache` 目录缺失时抛异常导致整个页面 500 → 现在返回空列表
- 黑名单重复添加同一词时接口谎报「新增 1 个」（`INSERT OR IGNORE` 实际没插入）→ 改用受影响行数计数

### 升级说明
- 1.4.0 / 1.4.1 都在测试阶段分发过，但**从未公开发布**。1.4.2 是面向公众的第一个版本。
- 从 1.4.0 升级到 1.4.2 建议用**安装器**（安装器会刷新主程序 + uninst.exe + 配置模板）；
  一键更新也能升（主程序会替换），但 1.4.0 自带的旧更新器不认识 uninst.exe，
  会留下旧版本的 uninst.exe —— 之后再更新就正常了。

## [1.4.0] - 2026-12-23

### 跨平台适配 + 浏览器泛化
- 新增 `browser_env.py`：跨平台探测本机 Chromium 系浏览器（Edge / Chrome / Chromium / Brave），
  支持 `IMG_BROWSER_PATH` 环境变量与 `browser.json` 配置指定；不再写死 Microsoft Edge
- 独立窗口改用任一 Chromium 系浏览器 `--app=` 打开；一个 Chromium 系都没有时**不再报错退出**，
  改为用系统默认浏览器打开界面并保持服务运行，页面顶部给出提示
- 全部 Selenium 调用点（B站辅助登录 / 抖音 / 快手 / 抖音号解析）改用统一驱动工厂：
  Edge 走 msedgedriver，其它 Chromium 系走 chromedriver（Selenium Manager 自动解析）
- 找不到 Chromium 系时，辅助登录与博主采集给出明确可操作提示（装 Chrome/Edge/Chromium/Brave 之一
  或设置 `IMG_BROWSER_PATH`），不再崩溃
- 界面「登录凭证 → 管理」新增浏览器选择下拉框，可手动切换使用的浏览器
- 跨平台数据目录：Windows 保持 exe 同级（老用户数据原地不动）；
  macOS 用 `~/Library/Application Support/图片抓取管理器`；Linux 用 `~/.local/share/image-grabber`；
  支持 `IMG_DATA_DIR` 覆盖与 `IMG_PORTABLE=1` 便携模式
- 单实例锁跨平台：Windows 用 msvcrt，POSIX 用 fcntl.flock（此前 macOS/Linux 上单实例完全失效）
- CDP 调试端口改为动态分配空闲端口，避免固定端口被占导致关窗检测失效
- 一键更新跨平台：按当前系统/架构挑选 Release 资产
  （`-win-x64.zip` / `-mac-x64.zip` / `-mac-arm64.zip` / `-linux-x64.tar.gz`），
  校验 SHA256SUMS.txt；Windows 保留 bat 替换，macOS/Linux 用 os.replace 原子替换并保留 `.old` 回滚；
  Windows bat 增加「覆盖失败自动回滚」
- 回退到系统浏览器时新增「退出程序」入口（macOS 的 .app 没有控制台可用）
- 打包：Windows 保持不变；新增 macOS `.app` bundle + zip（含未签名 Gatekeeper 说明）；
  新增 Linux tar.gz（含 `.desktop` 桌面项与 `install.sh` 安装脚本）
- 打包不捆绑任何浏览器，包体体积不受影响
- 修正 app.py 里「请先双击『抖音登录.bat』」的失效提示（仓库中并无 .bat 文件）

### 卸载体验
- 新增**独立卸载程序 `uninst.exe`**：安装时会被复制进安装目录，用户可直接双击它卸载
  （和常见软件一样，卸载程序就放在安装根目录），桌面另有「卸载 图片抓取管理器」快捷方式
- 卸载向导三选一（保留数据 / 删除全部数据 / 取消）与安装器里的「卸载」完全一致
- 修复注册表 `UninstallString` 为空、导致「设置 → 应用 → 图片抓取管理器 → 卸载」点了没反应
  （PowerShell 里 `\"` 不是转义符，改用单引号字面量拼值）
- 修复卸载程序正在运行时无法删除自己的问题（改由临时 bat 在进程退出后清理）
- 注册表 `Publisher` 由 `Open Source` 改为程序名（本项目保留所有权利，并非开源许可）

### 修复
- **打包版「辅助登录拉不起浏览器」**（v1.3.8 起就存在）：PyInstaller 只把 selenium 的
  16/335 个模块打进了 exe（`selenium_manager` / `driver_finder` / `common.service`
  / `edge.webdriver` / `remote.*` / `support.*` 全缺），打包版 `from selenium import webdriver`
  直接 ImportError → 浏览器永远起不来，而源码运行却正常。改用 `--collect-all selenium` 修好；
  `make_release.py` 增加闸门：打包前校验 exe 内关键 selenium 模块，缺失就拒绝打包
- 辅助登录失败不再误报「登录完成」：现在如实显示错误（含 selenium 异常链的根因）与处理建议

### 隐私与许可
- 许可与免责声明条款未做任何改动；运行时不新增任何联网上传、统计或 AI 调用
- `browser.json`（浏览器手动指定配置，含本机路径）已加入 .gitignore

## [模板] - 2026-12-23

### AI 声明 + 发布前隐私终审
- 新增 AI_DISCLOSURE.md（AI 辅助开发声明：维护者负责、核心功能人工审查实测、不保证逐条复核、运行时不调用AI服务不上传数据）
- 开屏免责声明加「七、AI 辅助开发声明」（原条款变更顺延为八）；DISCLAIMER.md、README.md、publish.py 同步
- 隐私终审：发现 app.py 注释与 CHANGELOG 里残留真实 B站 UID → 改为占位；审查脚本自身已删
- 终审结果：39 个发布源码文件、zip 5 个资产、两个 exe 二进制均无个人信息/凭证（仅 image_scraper.py 文档示例 "SESSDATA=xxx"）
- 发布前复核修正：DISCLAIMER.md 中 AI 声明链接笔误（AI_DISCLAIMER.md → AI_DISCLOSURE.md）；.gitignore 补齐 build_inst/、_verify_clean/、_updates/、*.zip，避免验证目录被误提交
- 新增「公开 Cookie / 配置的后果」风险提示（开屏声明、凭证面板、DISCLAIMER、README、Release 说明同步）：Cookie 等同于账号密码，公开后可能被冒用账号、修改数据、导致账号受限/封禁
- 新增「参考项目与侵权处理」声明（开屏声明第八条、DISCLAIMER 第八条、Release 说明）：参考项目见 REFERENCES.md，如有侵权请通过 Issues 联系删除
- 许可说明统一：不使用 MIT 等开源许可，明确「保留所有权利、禁止商用/转售」；修正 README 指向不存在 LICENSE 文件的残留链接，DISCLAIMER 第三条同步
- 表述统一：开屏声明与 DISCLAIMER 第一条「完全免费开源」改为「完全免费发布」；仓库简介同步改为「完全免费，禁止商用」

## [模板] - 2026-12-21

### GitHub 发布模板
- 新增 RELEASE_NOTES_TEMPLATE.md（Release Notes 固定结构，参考 GitHub 桌面项目）
- 新增 publish.py（发布前检查 + 打tag + 创建草稿Release + 上传资产，不自动公开）
- GitHub CLI 装到 D:\GitHubCLI\bin\gh.exe（v2.108.0）
- README 加发布模板章节

## [1.3.8] - 2026-12-21

### 凭证管理 + 打包修复
- 封装版登录凭证管理：辅助登录（Edge扫码）/ 手动填入Cookie / 清除，三平台状态可视
- 免责声明加"登录凭证风险自行承担"条款
- 修复辅助登录写cookie路径：login_bilibili.py 改用 runtime_paths.DATA_DIR（打包后原__file__指向只读_MEIPASS会写失败）
- 修复 build.py 清理逻辑：不整目录删dist（1073文件触发安全策略拦截），只删主程序exe；且不误删安装器
- 打包v1.3.8：解压到全新目录验证待选/图库为空、无manager.db、版本1.3.8、隐私终检无残留

## [未打包] - 2026-12-21

### 凭证管理（未打包）
- 封装版新增登录凭证管理：B站/抖音/快手状态一目了然，辅助登录（后端线程调登录脚本打开Edge扫码）、手动填入Cookie（B站）、清除凭证
- 新增 credentials.py + /api/credentials/status|login|set|clear；creator_login.py拆出run_login()供API调用
- 免责声明加"登录凭证风险自行承担"条款（开屏+DISCLAIMER.md）：凭证真实性/安全性用户自负，泄露/封号后果自担
- 实测三平台状态显示、辅助登录按钮、管理面板展开正常。未打包

### 暂停改词/去重/完成提示修复（未打包）
- 暂停后改筛选词保存→继续时用新词：worker在暂停点检测query/match_mode/site等配置变化，变了重新收集候选并重置进度（已处理的URL不再抓）
- 待选图重复问题：known去重集合从只查images改为images+pending_images，二次抓取不再重复下载待选图
- "显示完成但实际没完成"：完成提示改为真实情况"已尝试N个候选，M张进入待选区（其余失败/重复/尺寸不符）"

### 版本显示串到源码服务修复（未打包）
- 根因：源码测试服务占着5000端口，exe单实例检测把"端口被占"误判为"程序已在运行"，只聚焦了旧源码窗口
- 修复：exe默认端口改17890（源码仍5000）；单实例判断改为先拿文件锁、端口占用自动换到17891~17910；实际端口写独立.app.port文件（不锁定，可读），下次双击聚焦正确窗口
- 实测：17890被真服务占用时自动换到17891、端口文件正确记录。未打包

### P0修复 + 文档同步（打包前）
- 修复待选入库文案误导：进度/日志从"成功入库N张"改为"待选N张/进入待选区"
- 修复ALL模式抓不到图：改为搜索层把多词合并成查询串（搜索引擎AND语义），不再下载前按"标题含所有词"硬过滤
- 加"清空全部待选"API/按钮，清理长期未入库的孤儿文件
- README补待选流程/三模式/免责声明说明；修正Edge文案（未装明确报错，不再回退）
- 版本号同步到1.3.6

### 开屏免责声明
- 首次启动显示全屏免责声明（7 条：免费/退款、合法使用、禁止商用、无担保责任限制、数据隐私、第三方非官方、条款变更）
- 勾选「不再显示」后写 localStorage 永久关闭；新增 DISCLAIMER.md 供 GitHub 发布
- 条款框架参考 GitHub 多个开源项目 DISCLAIMER 通用实践

### 暂停卡死修复 + 关键词三模式 + 待选入库
- 修复暂停后卡死：tasks_list 只返回 running 进度，暂停后 progress 丢失导致按钮消失；改为包含 paused，前端按 status 显示暂停/继续按钮，状态徽标显示「已暂停」
- 关键词多词条匹配模式（仅关键词任务）：tasks 表加 match_mode(any/all/fuzzy)，any=任一命中(默认)、all=全部命中(下载前过滤)、fuzzy=任意两字片段(高风险，前端标注警示)。作者模式不受影响。参考 GitHub OCR Finder 的 and/or/not 设计
- 抓取图片先缓存待选：新增 pending_images 表，抓取时图片下载到 gallery 但不入库，任务卡片「查看待选」打开待选网格，勾选后「选中入库」才写 images 表；可全选/全不选/删除选中
- 未打包，等用户验证

## [1.3.3] - 2026-12-21

### 安装/卸载进度 + 去水印声明 + B站直链修复
- 安装器加安装/卸载进度条（步骤可视化：准备→复制主程序→配置→快捷方式→注册表）
- 智能去水印默认关闭（两处勾选框），界面加醒目水印声明：效果不稳定、可能破坏构图、请试运行鉴别
- 修复 B站作者直链无法使用：带 query 参数的空间链接曾被 `re.sub(\D)` 抠成错误 UID；新增 extract_bili_uid() 按 URL 结构提取
- 发布前审计：确认无本机登录凭证（cookie/浏览器profile/真实key）进入发布包

## [1.3.2] - 2026-12-21

### 长任务暂停/继续/停止
- 图片抓取任务、批量截帧任务均支持暂停/继续/停止（协作式，在批次安全点生效，不破坏下载/入库中间状态）
- 任务卡片新增「⏸ 暂停 / ▶ 继续 / ⏹ 停止」按钮；批量进度条下也有暂停/停止
- 停止后已完成部分保留，任务状态标记为「已停止」

## [1.3.1] - 2026-12-21

### 隐私清理
- 移除图库页指向本机其它服务的跳转按钮
- 清理源码注释里写死的本机环境描述（代理端口、内部网络说明等）
- 移除构建中间产物（含本机绝对路径的 xref 页面）

## [1.3.0] - 2026-12-21

### 单实例 + 前端版本 + 自动更新
- 安装器覆盖前若检测到旧程序正在运行，先弹确认：「结束并更新 / 稍后更新 / 取消」，不擅自结束进程
- 修复"双击exe进不去"：Edge 复用已有实例导致启动器误判关窗、误杀服务；改用 CDP 检测窗口 + 进程早退常驻
- 单实例锁：重复双击只聚焦已有窗口，不再多开一堆窗口/服务
- 侧栏显示当前版本号（v1.3.0）
- 前端「一键更新」：查 GitHub Releases → 下载 zip → SHA256 校验 → 解压 → 独立脚本替换 exe 并重启（需先在 version.py 配置 GITHUB_REPO）

## [1.2.0] - 2026-12-21

### 浏览器适配与验证码提示
- 独立窗口显式拉起 Microsoft Edge（不再回退默认浏览器）；无 Edge 时明确报错提示安装
- 尽力抑制 Edge 首次启动的"同步浏览器数据"弹窗（独立配置 + 禁用同步参数）；微软强制行为无法 100% 根除，README 已写免责声明
- 抓取任务遇到验证码时，界面弹出醒目提示"请在 Edge 窗口中完成验证"，完成后自动继续
- Edge 未安装时不再启动服务，直接报错退出

## [1.1.0] - 2026-12-21

### 独立窗口 + 安装器
- 双击 exe 直接弹出**独立应用窗口**（Edge 应用模式，无地址栏/标签页），关闭窗口即退出
- 无 Edge 时自动回退系统浏览器，功能不受影响
- 安装器支持：安装目录可选、重复安装检测、原地覆盖升级（数据保留）、一键卸载
- 快捷方式注册到桌面/开始菜单/系统应用列表

## [1.0.0] - 2026-12-21

### 首个公开发布版

- 多平台图源抓取（Pixabay / Unsplash / Gelbooru / Wallhaven）
- 博主批量抓封面墙：B站 / 抖音 / 快手
- 视频定帧截帧（BV 号 / 分享链接）
- 自动去水印：平台专属 + 通用策略自动匹配，批量前去水印试运行预览
- 构图自动分类、可疑内容标记
- 批量任务进度、待选帧放大筛选（滚轮缩放）
- 免安装绿色版，数据本地存储，无个人信息
