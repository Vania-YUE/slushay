# Pending Release Notes（待发布更新包前兆）

> **当前已发布最新安装包基线**：`v1.0.12`（2026-12-29）
> **状态**：正在累积下一版本（`v1.0.13` 候选）变更；用户未明确要求发版前，所有日常小更新只推送 `main` 并在此登记，不打安装包、不发 GitHub Release。

---

## Features / 新增功能
<!-- 格式：- [YYYY-MM-DD] (<short-sha>) 简明面向用户说明（涉及模块） -->
- _（暂无）_

## Improvements / 体验与界面优化
- _（暂无）_

## Fixes / 缺陷修复
- [2026-12-29] (`1af368d` / `4046072`) 修复 YouTube 视频曾被标记 `embed_status='blocked'` 后永久跳过嵌入播放器并陷入「媒体加载失败」死循环的问题：改为优先尝试 YouTube 嵌入并在播通后自动修复状态，后端透传人机验证/限流真实原因（HTTP 502）并短路冗余重复下载，支持可选 `SLUSHAY_YOUTUBE_COOKIES` 环境变量，错误层提供「重试 YouTube 嵌入」与「选择本地音视频」一键恢复入口（`catalog.py`、`asr.py`、`youtube_provider.py`、`streamMediaAdapter.ts`、`WorkbenchView.tsx`）

## Packaging & Notes / 打包与注意事项
- 发版整理时请合并同类项并删除 `_（暂无）_` 占位行，整理入 `CHANGELOG.md` 后重置本文件。
