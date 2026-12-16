# 更新日志（CHANGELOG.md）

## v0.3.0 (2026-12-15) — V2.1 西班牙语 (`es`) 增量扩展 & 播放器音量优化
- 新增轻量语言适配层（`backend/app/languages/{registry.py,spanish.py}`）与无损 SQLite `language_code` / `source_lang` 迁移，在不引入 `spaCy`/`Stanza` 等重型框架的前提下支持西班牙语学习。
- 实现西语变位/词元还原、附着代词拆解（`explicármelo → explicar + me + lo`）、虚拟式/复合时态识别、重音同形异义词隔离（`si/sí`、`el/él`、`tu/tú`、`mas/más`、`ano/año`）及西语专业词典。
- 实现前端顶部 `🇷🇺 Русский | 🇪🇸 Español` 轻量切换、语言隔离的资料库/语料库/词典/缓存及能力驱动 UI（西语自动隐藏俄语重音开关）。
- 修复 YouTube 播放器默认静音问题，并在视频正下方增加进度条与可左右拖动的横向音量滑块。

## v0.2.0 (2026-12-15) — M4 高级俄语功能
- 扩充高置信俄语重音词表与 `ё` 必重音规则，歧义词保持不确定状态；新增 `POST /api/videos/{id}/reanalyze`。
- 新增智能断句合并与 `RawCue` 一键恢复（`resegment` / `restore-raw-cues`），自动重对齐中英文辅助轨道。
- 新增视频难度分析（`GET /api/videos/{id}/difficulty`）与口语/搭配提取（`POST /api/videos/{id}/expressions`），集成至「深度分析」弹窗。
- 新增多引擎/多模式翻译并行对比（`POST /api/translate/compare`）与词卡对比视图。
- 修复刷新词形时工作台整页 loading 卸载弹窗的问题（改为静默刷新 `loadData(true)`）。

## v0.1.0 (2026-12-15)
- 完成 9 个开源项目源码级调研与方案 C 架构决策。
- 实现 FastAPI + SQLite WAL + `pymorphy3` 本地后端与 React 19 + TypeScript + Vite 前端工作台。
- 完成 M1 精听播放器（`YouTubeAdapter` + `SubtitleSyncEngine`）、M2 三语字幕/翻译缓存/俄语词形分析/划词查词、M3 个人语料库/跨视频词元检索/备份恢复。
- 通过后端 pytest、前端 Vitest/TypeScript 构建及真实浏览器端到端验收；修复 `auto` 字幕格式误兜底为纯文本及顶部按钮换行问题。
