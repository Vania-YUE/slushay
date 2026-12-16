# 任务清单与进度（TASKS.md）

## M0：源码调研与技术验证 — [DONE]
- [x] 工作区与本地环境检查（Node 26 / Python 3.12 / uv / Git）
- [x] 9 个目标开源仓库源码级调研与合规分类（`docs/OPEN_SOURCE_RESEARCH.md`）
- [x] 方案 A/B/C 加权对比与架构决策（`docs/ARCHITECTURE_DECISION.md`）
- [x] PoC 1–5 全部完成验证

## M1：真实可用的视频精听工作台 — [DONE]
- [x] 视频资料库与 YouTube URL 导入 + 内置示例单元
- [x] `PlayerAdapter` 接口与 `YouTubeAdapter`（含 101/150 禁止嵌入降级提示）
- [x] `SubtitleSyncEngine`（毫秒区间、二分定位、单句循环防死循环、A-B 循环、句末暂停、暂停原因状态机、偏移/缓冲）
- [x] SRT/VTT/带时间戳文本导入与原始 `RawCue` 保留
- [x] 可调比例左右分栏（45%/55%）、独立滚动、自动跟随、深色模式、刷新保留进度

## M2：翻译与智能查词 — [DONE]
- [x] 俄/中/英三语字幕独立开关与按时间区间对齐
- [x] OpenAI-compatible AI Provider 管理、持久化 SQLite 缓存、并发去重、批量翻译
- [x] 本地 `pymorphy3` 词形还原、六格/动词体、变格变位表、同形异音词多候选与语境消歧
- [x] 300ms 悬停本地快查（零 AI 费用）、单击词卡、拖选多词短语、AI 深度语法解析入口
- [x] 专业词典外链入口（Грамота.ру / Викисловарь / Мультитран / Reverso Context / OpenRussian / 自定义）

## M3：个人俄语语料库（核心已提前交付） — [DONE]
- [x] 单词/短语/句子收藏、词元关联、掌握状态切换与低饱和词色标记
- [x] 跨视频词元检索（`оказаться → оказались`）与原声回放入口
- [x] 词汇覆盖率统计（总词次/词形/词元/覆盖率）与全量 JSON 备份/恢复

## M4：高级俄语功能 — [DONE]
- [x] 高置信俄语重音词表与 `ё` 必重音规则（歧义保持不确定状态，不破坏原文）
- [x] 智能断句与碎句合并（保留 `raw_cue_ids` 映射，支持从 `RawCue` 一键恢复）
- [x] 口语表达与填充词提取（`ну, короче` / `если честно` / `прям` 等，支持跳句与收藏）
- [x] 视频难度分析（语速 WPM、平均句长、词汇丰富度 TTR、高频未掌握词元、ТРКИ/CEFR 预估）
- [x] 多引擎 / 多模式翻译并行对比视图（命中持久化缓存）

## V2.1：西班牙语 (`es`) 轻量增量扩展 — [DONE]
- [x] SQLite 无损增量迁移（`videos / lemmas / word_forms / corpus_items / translation_cache / dictionary_sources` 补充 `language_code` / `source_lang`）
- [x] 轻量语言适配层 `backend/app/languages/{registry.py,spanish.py}`（`LanguageCapabilities`、`RussianAdapter`、`SpanishAdapter`）
- [x] 西语字符与同形异义词严格隔离（`á é í ó ú ü ñ ¿ ¡`、`si/sí`、`el/él`、`tu/tú`、`mas/más`、`ano/año`）
- [x] 西语动词变位与词形还原（`hablar`/`tener`/`ser`/`estar`/`poder` 等）、附着代词拆解（`explicármelo → explicar + me + lo`）、虚拟式/复合时态/地区差异与常用短语检测
- [x] 前端顶部 `🇷🇺 Русский | 🇪🇸 Español` 切换器、`全部语言` 筛选、能力驱动显隐（西语自动隐藏俄语重音选择器）、独立西语专业词典（RAE / DLE、WordReference、SpanishDict、Wikcionario、Reverso Context）
- [x] 9/9 后端回归测试与真实浏览器 `ru + es` 双语端到端验收

## 后续阶段（M5） — [PENDING]
- [ ] M5：盲听/听写模式、Shadowing 跟读录音与原声对比、FSRS 间隔复习调度、Anki 导出、本地 Whisper 语音识别
