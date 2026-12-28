# CHANGELOG.md — Слушай 版本演进记录

## [v1.0.9] 2026-12-29 · 离线 ASR 分裂词对齐根治 + B 站手机扫码一键登录
### 修复：离线 ASR / 带真实词轴字幕入库 422 `word timing mismatch on import`
- `backend/app/services/asr.py`：在单段内合并 `faster-whisper` 无前导空格的子词/缩写/连字符/符号续片（如 `It+'s`、`don+'t`、`well+-known`、`30+-year+-old`、`по+-русски`、`50+%.`），严禁跨段或跨空格合并。
- `backend/app/services/segmenter.py`：增强 `match_words_grouped` / `_match_gap` 对子词元分裂（如 `30+s`）及紧邻起止标点词（如 `50+%?`、`$+100`）的无损单调匹配。
- `backend/app/routers/captions.py`：升级 `_align_token_spans` 支持“多分裂 `TimedWord` 归并至单个复合词元”与“多词元合并至单个复合时间词”双向无损对齐，保留完整 422 校验红线与点击查词复合词形，并同步写入规范化 `raw_cues.words_json`。
- 新增 `backend/tests/test_asr_word_timing_alignment.py` 通用回归测试，隔离库端到端实测通过真实无原生英文字幕的 B 站视频（`BV1jYhzekEeW`，206 句 / 1385 词轴 / `non_mono=0`）与 YouTube 俄语视频（`3T2ZO75vQ7U`）。

### 新增：B 站手机扫码一键登录与手动 F12 指引优化
- 后端新增本地直连 B 站官方 Web 扫码登录接口（`POST /api/system/bilibili-qr/generate`、`POST /api/system/bilibili-qr/poll`），不经任何第三方中转，扫码确认后自动提取 `SESSDATA` 持久化并脱敏返回最新设置与 `readiness`。
- 前端新增复用组件 `BilibiliLoginPanel.tsx`（基于纯本地 `uqr` SVG 渲染二维码），接入「设置 → 字幕」与冷启动引导条，支持实时状态轮询、过期一键刷新与扫码成功自动刷新 `readiness`；保留折叠的手动粘贴 `SESSDATA` 备选并细化 F12（`>>` / 双击或小三角展开 Cookies / Filter 筛选）操作指引。

## [2026-12-17] 永久多 Agent 协作 + 自然语义断句 + 专业俄语重音系统
### 多 Agent 协作基础设施（Antigravity + OpenAI Codex + Agent HUD）
- 实测接入本机 Agent HUD MCP，通过 `start_session` 真实唤醒 Codex Desktop（`gpt-6.3-astra`）并完成 T-02/T-03 派发、回复回收与交叉独立审查。
- 建立永久项目记忆与协作规范：`AGENTS.md`、`.agent/{PROJECT_CONTEXT,COORDINATION,OWNERSHIP,HANDOFF,QUALITY_GATES,INTEGRATION_STATUS}.md`。

### 新增：自然语义断句（`SemanticSentenceSegmenter` & `SentenceIntegrityValidator`）
- 新增纯 Python 依赖 `razdel==0.5.0` (MIT)，实现分层语义断句（Level 1 标点/时间/缩写/问答边界 + Level 2 `razdel` 与 `pymorphy3` 俄西句法完整度 + 可选 Level 3 边界 ID 钩子）。
- 支持含标点/连字符子词（如 `3,5,`、`онлайн-журнала`）的 100% 无损逐词时间戳继承与真实 YouTube 重叠时间轴平滑，100% 保留原始词序列与真实词轴。
- 新增 `POST /api/videos/{id}/upgrade-preview`、`POST /api/videos/{id}/resegment-semantic` 与前端 `UpgradePreviewModal.tsx`，支持老课程非破坏性对比预览、事务应用与一键恢复。

### 新增：词典核实俄语重音系统（`RussianStressResolver`）
- 新增 `backend/scripts/build_ru_stress_lexicon.py`，基于 OpenRussian (CC BY-SA 4.0) 编译 `data/ru_stress_lexicon.db`（822,879 条记录 / 567,594 归一化词形）。
- 实现严格词典验证 `RussianStressResolver`（`VERIFIED / MULTIPLE_ACCEPTED / AMBIGUOUS / PREDICTED / UNKNOWN`）、移动重音格位匹配、同形异音词上下文消歧、`stress_cache` 与 `stress_overrides`（`POST /api/nlp/stress/override`、`POST /api/videos/{id}/reverify-stress`）。
- 前端新增俄语 3 档重音显示（默认 `全部已核实`）、`歧义提示`、默认纯原文复制 / 可选带重音复制、词卡重音核验来源/权威外链/人工纠错；西语课程自动隐藏全部俄语专属重音控件。

### 验证
- 后端 `pytest` 41/41 通过（含 484 例金标重音基准与 16 项语义断句/回滚/升级测试）；10/10 指定同形异音句 + 5/5 指定断句样例通过；前端 `tsc`/`vitest` (14/14)/`vite build` 通过；5 视口真实 Chrome E2E 全部 0 溢出、0 `pageerror`。

## [2026-12-16] 统一运行环境 + 多级 YouTube 字幕提取 + 单词级精听 + Gemini Provider 修复
- 统一本地默认端口 `8765` 与一键启动脚本 `Open.ps1`。
- 完成 L1–L4 YouTube 字幕提取与 `faster-whisper` CPU INT8 + PyAV 解码、三语字幕自动修复、单词级精听系统与 Gemini OpenAI-compatible 接入预设。
