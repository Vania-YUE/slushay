# Pending Release Notes（待发布更新包前兆）

> **当前已发布最新安装包基线**：`v1.0.10`（2026-12-29）
> **状态**：正在累积下一版本（`v1.0.11` 候选）变更；用户未明确要求发版前，所有日常小更新只推送 `main` 并在此登记，不打安装包、不发 GitHub Release。

---

## Features / 新增功能
<!-- 格式：- [YYYY-MM-DD] (<short-sha>) 简明面向用户说明（涉及模块） -->
- [2026-12-29] (7a87760) 首页和精听台新增苏联构成主义与黑白 35mm 电影主题，可独立选择并记住视频封面滤镜，支持减少动态效果（frontend/src/theme、LibraryView、WorkbenchView、Brand）。

## Improvements / 体验与界面优化
- [2026-12-29] (`0b63e9e`) 提速应用内自动更新检测：后端 Release 缓存由 5 分钟缩短至 60 秒；前端页面首载/刷新自动穿透缓存、后台轮询由 10 分钟缩短至 2 分钟，并在切回标签页或浏览器窗口（`visibilitychange` / `focus`）满 60 秒时自动静默复查更新（`backend/app/services/updater.py`、`frontend/src/App.tsx`）。
- [2026-12-29] (1c0d14d) 重绘构成主义海报与 35mm 电影主题，新增人像拼贴、12 格原创电影画面、逐字笔画与默片字幕卡动效，支持减少动态效果（Brand、Appearance、editions.css）。
- [2026-12-29] (8ccdaca) 用真实电影画面和历史印刷品替换生成图。构成主义采用海报网格与左侧字幕，电影主题采用主片和片目双栏及逐句字幕卡，并修复分栏拖动（LibraryView、WorkbenchView、theme/archive）。

## Fixes / 缺陷修复
- [2026-12-29] (`c74dacd`) 修复 Windows 静默更新卡在 96% 转圈并提示「暂未确认新版启动」的根因：为 `/api/health` 增加非敏感 `instance_id` 隔离本机不同实例（避免 8765 端口被其他实例占用时新版启动器误判退出）、在升级前 `PrepareToInstall` 通过 `--stop --preserve-port` 持久化原监听端口至 `relaunch_port.json` 并在新版启动后无缝回绑、消除旧进程已退出时 `taskkill` 误报中止；同时后端监控安装器提前退出并写入 `.install.log`，前端顶栏按钮改为显示「正在安装 XX%」且超时/失败时自动退出转圈并展示重试入口（`backend/app/main.py`、`backend/app/services/updater.py`、`packaging/windows/slushay_desktop.py`、`packaging/windows/slushay.iss`、`frontend/src/components/UpdateBanner.tsx`、`frontend/src/App.tsx`）。
- [2026-12-29] (`d837122`) 一劳永逸修复 B 站视频粘贴后「暂时没有字幕」（含扫码登录后仍失败）的 4 项根因：B 站音轨下载改为优先走免登录 WBI `playurl` 轻量语音流（携带 `Range: bytes=0-` 与 `Referer` 穿透海外/国内 CDN 567/403 并自动切换备用节点，免除必须配置 `SESSDATA`）；修复 `auto` 模式下因中文片头导致 Whisper 误判 `zh` 丢弃整篇转写、以及外站 ASR `strict_words=True` 在 98% 分句时崩溃的问题；支持 `?bvid=` 等播放列表链接；Lite 版无离线识别时前置快速提示且不再把 `NO_CC_CAPTIONS` 死循环引导去配 SESSDATA（`backend/app/services/media_sources/bilibili_provider.py`、`backend/app/services/youtube.py`、`backend/app/services/youtube_panel.py`、`backend/app/services/cloud_asr.py`、`frontend/src/utils/captionEmptyActions.ts`、`frontend/src/components/LibraryView.tsx`）。

## Packaging & Notes / 打包与注意事项
- 发版整理时请合并同类项并删除 `_（暂无）_` 占位行，整理入 `CHANGELOG.md` 后重置本文件。
