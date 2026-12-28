# Pending Release Notes（待发布更新包前兆）

> **当前已发布最新安装包基线**：`v1.0.10`（2026-12-29）
> **状态**：正在累积下一版本（`v1.0.11` 候选）变更；用户未明确要求发版前，所有日常小更新只推送 `main` 并在此登记，不打安装包、不发 GitHub Release。

---

## Features / 新增功能
<!-- 格式：- [YYYY-MM-DD] (<short-sha>) 简明面向用户说明（涉及模块） -->
- _（暂无）_

## Improvements / 体验与界面优化
- [2026-12-29] (`0b63e9e`) 提速应用内自动更新检测：后端 Release 缓存由 5 分钟缩短至 60 秒；前端页面首载/刷新自动穿透缓存、后台轮询由 10 分钟缩短至 2 分钟，并在切回标签页或浏览器窗口（`visibilitychange` / `focus`）满 60 秒时自动静默复查更新（`backend/app/services/updater.py`、`frontend/src/App.tsx`）。

## Fixes / 缺陷修复
- _（暂无）_

## Packaging & Notes / 打包与注意事项
- 发版整理时请合并同类项并删除 `_（暂无）_` 占位行，整理入 `CHANGELOG.md` 后重置本文件。
