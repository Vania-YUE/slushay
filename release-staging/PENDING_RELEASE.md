# Pending Release Notes（待发布更新包前兆）

> **当前已发布最新安装包基线**：`v1.0.12`（2026-12-29）
> **状态**：正在累积下一版本（`v1.0.13` 候选）变更；用户未明确要求发版前，所有日常小更新只推送 `main` 并在此登记，不打安装包、不发 GitHub Release。

---

## Features / 新增功能
<!-- 格式：- [YYYY-MM-DD] (<short-sha>) 简明面向用户说明（涉及模块） -->
- _（暂无）_

## Improvements / 体验与界面优化
- [2026-12-29] (b1aa46f) 优化苏联黑白 35mm 电影与苏联构成主义主题的桌面工作台媒体栏布局：收紧顶部胶片/海报带与进度条留白，将播放控制与音量倍速合并为紧凑单行（并支持窄栏自适应及移除构成主义静音键重复边框），查词面板展开时自适应收窄视频最大高度并精简词卡吸顶头部与手写体行高，确保下方单词释义与掌握程度栏完整可见不被遮挡（`editions.css`）。

## Fixes / 缺陷修复
- [2026-12-29] (`743acfd`) 修复 10-Agent 实测发现的第一批高频痛点：① B 站 `av` 号视频传 `avid`/`bvid` + `fnval=1` 并增加原子写入、`Content-Length` 与 `ftyp` 校验、无 `ffmpeg` 快速失败与降级音频显式提示；② 媒体缓存改按 `(platform, source_id)` 哈希隔离并在删课时自动清理，杜绝跨视频串片；③ B 站触发 `need_login_subtitle` 或 `SESSDATA` 失效（`login_mid=0`）时立即弹出登录引导，不再被本地 Whisper 吞掉卡死；④ 修复西语 `¿/¡` 前连词导致整篇有效字幕被 `422` 丢弃的问题；⑤ 修复 YouTube 坏代理被误报为人机验证、删除视频误触发回退、直播流/超长课下载熔断、禁嵌入状态持久化与错误码 `152` 识别；⑥ 修复 B 站封面 `ERR_BLOCKED_BY_ORB`、粘贴预览、工作台外链文案及音画切换状态错乱/锁死（`bilibili_provider.py`、`catalog.py`、`videos.py`、`youtube.py`、`youtube_panel.py`、`segmenter.py`、`captions.py`、`asr.py`、`youtube_provider.py`、`streamMediaAdapter.ts`、`playerAdapter.ts`、`WorkbenchView.tsx`、`LibraryView.tsx`）
- [2026-12-29] (`1af368d` / `4046072`) 修复 YouTube 视频曾被标记 `embed_status='blocked'` 后永久跳过嵌入播放器并陷入「媒体加载失败」死循环的问题：改为优先尝试 YouTube 嵌入并在播通后自动修复状态，后端透传人机验证/限流真实原因（HTTP 502）并短路冗余重复下载，支持可选 `SLUSHAY_YOUTUBE_COOKIES` 环境变量，错误层提供「重试 YouTube 嵌入」与「选择本地音视频」一键恢复入口（`catalog.py`、`asr.py`、`youtube_provider.py`、`streamMediaAdapter.ts`、`WorkbenchView.tsx`）

## Packaging & Notes / 打包与注意事项
- 发版整理时请合并同类项并删除 `_（暂无）_` 占位行，整理入 `CHANGELOG.md` 后重置本文件。
