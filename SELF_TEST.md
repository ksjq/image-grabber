# 自测清单（v1.4.0 跨平台适配）

> 用途：每次发布前在**真实系统**上逐项跑一遍。
> 状态列：`✅ 已验证` = 本次已在 Windows 11 x64 上实测通过；
> `⬜ 待验证` = 需要在对应的 macOS / Linux 真机上跑（本仓库没有 CI，按用户决策不启用 GitHub Actions）。

---

## 0. 通用前置

| # | 检查项 | 期望 | 状态 |
|---|---|---|---|
| 0.1 | `python -m py_compile` 全部 .py | 无报错 | ✅ 已验证（27 个文件） |
| 0.2 | `node --check static/app.js` | 无报错 | ✅ 已验证 |
| 0.3 | `api_keys.json` / `proxy.json` 是空模板 | 所有非 `_` 开头字段为空 | ✅ 已验证 |
| 0.4 | 仓库无 `manager.db` / `gallery` / `*.exe` / `*.zip` / `browser.json` | `git status` 干净 | ✅ 已验证 |
| 0.5 | 许可与免责声明条款未被改动 | LICENSE 为 GPL-3.0 全文；README / DISCLAIMER / 开屏声明均标明 GPL-3.0 | ✅ 已验证 |
| 0.6 | 运行时不联网（除 GitHub API 更新检查与图源请求） | 无统计 / 无 AI 调用 | ✅ 已验证（代码审查） |

---

## 1. 启动与独立窗口

| # | 检查项 | 期望 | 状态 |
|---|---|---|---|
| 1.1 | Windows：双击 exe | 弹出独立窗口（无地址栏），关窗即退出 | ✅ 已验证 |
| 1.2 | Windows：重复双击 | 只聚焦已有窗口，不起第二个服务 | ✅ 已验证（msvcrt 锁） |
| 1.3 | macOS：双击 `.app` | 弹出独立窗口 | ⬜ 待验证 |
| 1.4 | macOS：未签名提示 | 右键「打开」可启动；`xattr -dr com.apple.quarantine` 有效 | ⬜ 待验证 |
| 1.5 | Linux：执行二进制 | 弹出独立窗口 | ⬜ 待验证 |
| 1.6 | Linux：重复执行 | 第二个实例不启动（fcntl 锁） | ⬜ 待验证（逻辑已单测） |
| 1.7 | 端口被占用时 | 自动换端口并记录到 `.app.port` | ✅ 已验证 |

## 2. 浏览器泛化

| # | 检查项 | 期望 | 状态 |
|---|---|---|---|
| 2.1 | 自动探测 | 找到 Edge/Chrome/Chromium/Brave 任一 | ✅ 已验证（本机 Edge + Chrome） |
| 2.2 | `IMG_BROWSER_PATH` 指向有效路径 | 使用该浏览器 | ✅ 已验证 |
| 2.3 | `IMG_BROWSER_PATH` 指向无效路径 | 明确报错，不静默换成别的浏览器 | ✅ 已验证 |
| 2.4 | 界面「登录凭证 → 管理 → 浏览器」下拉框 | 能列出候选并切换 | ✅ 已验证（实机截图确认） |
| 2.5 | 完全没有 Chromium 系浏览器 | 主界面仍可用（回退系统默认浏览器），页面顶部有提示条 | ✅ 已验证（模拟无浏览器） |
| 2.6 | 没有 Chromium 系时点「辅助登录」 | 给出可操作提示（装 Chrome/Edge/Chromium/Brave 或设 `IMG_BROWSER_PATH`），不崩溃 | ✅ 已验证 |
| 2.7 | Chrome 137+ 自动化 | 能用独立 profile 正常起浏览器 | ⬜ 待验证（Chrome 实机） |
| 2.8 | Brave 作为后端 | chromedriver 能驱动 | ⬜ 待验证 |
| 2.9 | 安装包**不含**浏览器 | 包体与旧版同量级 | ✅ 已验证（97.2 MB exe，115.9 MB zip） |

## 3. 核心功能（三平台各跑一遍）

| # | 检查项 | 期望 | 状态 |
|---|---|---|---|
| 3.1 | 图库浏览 / 筛选 | 正常 | ✅ 已验证（Windows） |
| 3.2 | 抓图任务（Pixabay / Unsplash / Gelbooru / Wallhaven） | 正常，先进待选区 | ✅ 已验证（Windows） |
| 3.3 | 视频截帧（B站 / 抖音 / 快手 / YouTube / 本地文件） | 正常 | ⬜ 待验证（mac / Linux） |
| 3.4 | 去水印（试运行 + 正式） | 正常 | ⬜ 待验证（mac / Linux） |
| 3.5 | 构图分类 / 人像检测（YuNet onnx） | 正常 | ⬜ 待验证（mac / Linux） |
| 3.6 | 全部既有 `/api/*` 与前端行为 | 与 v1.3.8 一致 | ✅ 已验证（接口回归） |

## 4. 登录与博主采集（CDP 依赖 Chromium）

| # | 检查项 | 期望 | 状态 |
|---|---|---|---|
| 4.1 | B站辅助登录 → 提取 Cookie | 正常写入 `api_keys.json` | ✅ 已验证（Windows / Edge） |
| 4.1b | **打包版**（不是源码模式）辅助登录 | 能真正拉起浏览器窗口 | ✅ 已验证（v1.4.0 修复打包漏模块后） |
| 4.2 | 抖音辅助登录 → 采集博主作品 | 正常（CDP 钩子生效） | ⬜ 待验证（Chrome / mac / Linux） |
| 4.3 | 快手辅助登录 → 采集博主作品 | 正常 | ⬜ 待验证（Chrome / mac / Linux） |
| 4.4 | 抖音号 → sec_uid 解析 | 正常 | ⬜ 待验证 |
| 4.5 | 验证码提示 | 界面弹提示，在浏览器完成验证后自动继续 | ⬜ 待验证 |
| 4.6 | 切换浏览器后 profile 隔离 | Edge 用 `_browser_profile`，其它用 `_browser_profile_<kind>`，互不重置 | ✅ 已验证（目录策略） |

## 5. 一键更新

| # | 检查项 | 期望 | 状态 |
|---|---|---|---|
| 5.1 | 按平台选资产 | win-x64 / mac-x64 / mac-arm64 / linux-x64 各自命中 | ✅ 已验证（选择逻辑） |
| 5.1b | **同版本不提示更新** | `1.4.2` vs `v1.4.2` → `has_update=False` | ✅ 已验证（本地 mock Release） |
| 5.1c | 下载→SHA256→解压→生成替换脚本 | 全链路跑通，脚本含 uninst.exe 更新与回滚 | ✅ 已验证（本地 mock Release，14 项） |
| 5.2 | SHA256 校验 | 从 `SHA256SUMS.txt` 按文件名匹配行并校验 | ✅ 已验证 |
| 5.3 | Windows 替换 | bat 等主程序退出 → 备份 `.old` → 覆盖 → 失败自动回滚 | ✅ 已验证（脚本生成） |
| 5.4 | macOS 替换 | 整体替换 `.app`，旧的保留为 `.app.old` | ⬜ 待验证（mac 真机） |
| 5.5 | Linux 替换 | `os.replace` 原子替换，旧的保留为 `.old` | ✅ 已验证（逻辑单测） |
| 5.6 | 回滚 | 把 `.old` 改回原名即可 | ✅ 已验证（逻辑） |
| 5.7 | 当前平台没有对应资产时 | 不提示更新，不下载错平台的包 | ✅ 已验证 |
| 5.8 | Release 资产名 | 全部 ASCII，且每行含对应文件名 | ✅ 已验证 |

## 6. 数据与兼容

| # | 检查项 | 期望 | 状态 |
|---|---|---|---|
| 6.1 | Windows 旧用户数据 | `manager.db` / `gallery` / `_browser_profile` 原地保留（数据目录不变） | ✅ 已验证（目录未变） |
| 6.2 | `manager.db` 表结构 | 与 v1.3.8 完全兼容（未改表结构） | ✅ 已验证（未动 schema） |
| 6.3 | macOS 数据目录 | `~/Library/Application Support/图片抓取管理器` | ⬜ 待验证 |
| 6.4 | Linux 数据目录 | `~/.local/share/image-grabber` | ⬜ 待验证 |
| 6.5 | `IMG_DATA_DIR` 覆盖 | 生效 | ✅ 已验证 |
| 6.6 | `IMG_PORTABLE=1` | 数据落程序同级 | ✅ 已验证 |
| 6.7 | 旧位置数据自动搬迁 | macOS/Linux 首次用标准目录时自动迁移 | ✅ 已验证（模拟搬迁） |

## 7. 打包

| # | 检查项 | 期望 | 状态 |
|---|---|---|---|
| 7.1 | Windows 打包 | `build.py` → exe 97.2 MB；`make_release.py` → win-x64.zip | ✅ 已验证 |
| 7.2 | macOS 打包 | `.app` bundle + zip | ⬜ 待验证（mac 真机） |
| 7.3 | Linux 打包 | tar.gz，含二进制（0755）+ `.desktop` + `install.sh` | ⬜ 待验证（Linux 真机） |
| 7.4 | Linux `install.sh` | 装到 `~/.local`，注册桌面菜单项 | ⬜ 待验证（Linux 真机） |
| 7.5 | zip / tar.gz 内容 | 无 `manager.db` / `gallery` / profile | ✅ 已验证 |
| 7.6 | 打包版全接口冒烟 | 27 项（基础接口/任务 CRUD/黑名单/图像链路/排序白名单/更新降级/退出） | ✅ 已验证（源码 + 打包版各跑一遍） |
| 7.7 | 冻结依赖闭包 | exe 内模块的第三方 import 都能解析（无 selenium 类漏模块） | ✅ 已验证 |
| 7.8 | 数据文件与编译扩展 | index.html/onnx/模板哈希一致；cv2.pyd/numpy/PIL 扩展齐全 | ✅ 已验证 |
| 7.9 | 前后端契约 | 前端 33 个接口都有路由；173 个 #id 都存在 | ✅ 已验证 |

---

## 8. 隐私终审（每次发布前必跑）

```bash
# 跟踪文件里不能出现这些
git ls-files | grep -Ei "manager\.db|gallery/|_browser_profile|\.exe$|\.zip$|browser\.json|\.db$"
# 期望：无输出

# 空模板
python -c "import json;[print(f,[v for k,v in json.load(open(f,encoding='utf-8')).items() if not k.startswith('_') and v]) for f in ('api_keys.json','proxy.json')]"
# 期望：两个都是 []

# 打包内容
python -c "import zipfile;print(zipfile.ZipFile('release/image-grabber-v1.4.0-win-x64.zip').namelist())"
# 期望：安装器.exe / 图片抓取管理器.exe / api_keys.json / proxy.json / README.md
```

> 扫描脚本放临时目录跑完即删，**不要把关键词清单写进项目文件**。
