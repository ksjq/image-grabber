# 参考项目

本项目的发布流程、Release Notes、免责声明与功能设计参考了以下 GitHub 开源项目。
只借鉴其结构与工程实践，未复制其代码或文案。

## 发布流程与 Release Notes

| 项目 | 参考文件 | 借鉴点 |
|---|---|---|
| [restflux/domi](https://github.com/restflux/domi/blob/main/docs/releasing.md) | `docs/releasing.md` | tag 与版本号一致性校验、Draft Release、人工检查后手动 Publish、未签名 Windows 包明确说明 SmartScreen、Release 资产只包含安装包与校验和 |
| [shijiecloud/rhost](https://shijiecloud.github.io/rhost/reference/release-notes-template) | Release Notes 模板 | 下载表 + SHA256 校验表 + 平台矩阵、校验命令示例 |
| [LING71671/patina](https://github.com/LING71671/patina/blob/HEAD/docs/versioning-and-release-policy.md) | `docs/versioning-and-release-policy.md` | 版本号多处一致、根级 `SHA256SUMS.txt` 格式规范（64 位小写 + 两空格 + 无路径前缀 + LF 结尾）、发布前必须重新计算最终公开文件摘要 |
| [0xfed/DiscImageStudio](https://github.com/0xfed/DiscImageStudio/blob/main/docs/RELEASING.zh-TW.md) | `docs/RELEASING.zh-TW.md` | 从 CHANGELOG 校验版本、草稿 Release 由人工公开发布、SHA-256 写进 Release 说明 |
| [OrangeCatzhang/orange-schedule](https://github.com/OrangeCatzhang/orange-schedule/blob/main/docs/releasing.md) | `docs/releasing.md` | 发布顺序（先版本/CHANGELOG 再构建）、无凭据请求验证公开下载与校验文件、更新清单晚于安装包公开 |
| [aamir-dev7/GhostFrame](https://github.com/aamir-dev7/GhostFrame/blob/main/RELEASING.md) | `RELEASING.md` | 一键发布脚本、维护者清单式流程、草稿不自动公开、更新清单与安装包配套 |

## 免责声明

| 项目 | 参考文件 | 借鉴点 |
|---|---|---|
| [youth007/ai-goofish-monitor](https://github.com/youth007/ai-goofish-monitor/blob/master/DISCLAIMER.md) | `DISCLAIMER.md` | 仅供学习研究、合法使用、使用者自担责任、按「现状」提供无担保、责任限制 |
| [LoscX-X/Tempo](https://github.com/LoscX-X/Tempo/blob/latest/docs/DISCLAIMER.zh-CN.md) | `docs/DISCLAIMER.zh-CN.md` | 非盈利承诺、风险告知与备份提示、第三方权利声明、第三方行为责任归属 |
| [a15846/helm-d](https://github.com/a15846/helm-d/blob/HEAD/DISCLAIMER.md) | `DISCLAIMER.md` | 无担保条款（适销性/特定用途/不侵权）、责任限制、非官方声明与商标归属 |

## 功能设计

| 项目 | 参考文件 | 借鉴点 |
|---|---|---|
| [yuzi-ska/OCR-Finder](https://github.com/yuzi-ska/OCR-Finder/blob/main/SPEC.md) | `SPEC.md` | 多关键词匹配模式（and/or/not、逗号/分号分隔、默认 or）启发了本项目的「任一命中 / 全部命中 / 模糊片段」三模式 |
| [1327976509/multi-platform-downloader](https://github.com/1327976509/multi-platform-downloader) | `engines/bilibili/b23_dl.py` | B站匿名会话初始化顺序（首页 → `x/frontend/finger/spi` 取 buvid3/buvid4 → 空间页）用于避开 412/-352 风控；动态图文抓取思路（`x/polymer/web-dynamic/v1/feed/space` 列表 → `MAJOR_TYPE_DRAW` 取 `draw.items[].src`、`MAJOR_TYPE_OPUS` 取 `opus.pics[].url`）。该仓库原名 `bilibili-downloader`，2026-12-17 改名为现名 |
| [MoyerZhang-Claude/link-downloader](https://github.com/MoyerZhang-Claude/link-downloader) | `app/extractors.py` → 本项目的 `platform_extractors.py` | **直接改编代码**：抖音/快手/小红书/微信视频号的 yt-dlp 提取器（补 yt-dlp 内置不支持的平台）。原项目许可为 **GPL-3.0**，本项目因此整体采用 GPL-3.0（见 [LICENSE](LICENSE)） |

---

> 说明：除上面明确注明「直接改编代码」的项目外，其余条目仅作结构、思路与实践参考；因包含改编自 GPL-3.0 项目的代码，本项目整体以 GPL-3.0 许可发布。
