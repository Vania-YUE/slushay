# 开源项目定向源码调研报告（Слушай）

> 调研范围：9 个预筛选开源仓库的源码级评估（浅克隆至 `_refs/`，已加入 `.gitignore`）。
> 合规分类标准：**A** 可合规直接复用代码/模式；**B** 可作为依赖库调用；**C** 仅借鉴设计与交互（如 AGPL 强传染或技术栈不兼容，不复制源码）；**D** 不适合本项目。

---

## 一、总览矩阵

| # | 项目 | Commit SHA | License | 分类 | 核心结论 |
|---|------|-----------|---------|------|----------|
| 1 | [Glosano](https://github.com/Glosano/glosano) | `75a7a7cb` | MIT (Kaikki CC-BY-SA) | **A** (局部借鉴，不作为 Fork 底座) | 强依赖 PostgreSQL 16 + Redis + Docker + 多用户认证；`ADR-0001` 明确拒绝 Lemma，不支持俄语词元/词形分离及原生三语字幕 |
| 2 | [Lector](https://github.com/heuwels/lector) | `1fce11d3` | AGPL-3.0-only | **C** | 单文件 SQLite WAL + 统一素材模型 + 俄语 `\p{M}` 重音处理极具参考价值；AGPL 禁止代码复用 |
| 3 | [Lute v3](https://github.com/LuteOrg/lute-v3) | `933d0840` | MIT | **A** (数据模型借鉴) | `words` + `wordparents` 词形/词元关系与 `sentences` 个人语料库设计优秀；服务端 Jinja2 架构不适合视频精听 |
| 4 | [asbplayer](https://github.com/asbplayer/asbplayer) | `97e79fc5` | AGPL-3.0-or-later | **C** | 字幕区间查询、边界事件游标、自动暂停状态机、快捷键中心化设计极佳；AGPL 须净室重写 |
| 5 | [Enjoy Player](https://github.com/baizhiheizi/enjoy_player) | `7ad37a2f` | AGPL-3.0 | **C** | `PlayerEngine` 纯传输契约、`EchoEnforcer` 单飞门控 + generation 计数器防循环竞态值得净室实现 |
| 6 | [Dual Sub Replay](https://github.com/hoangkien1703/dual-sub-replay) | `36115279` | MIT (源码) | **A** (解析/合并思路) | `CaptionProvider` 分层异常（无公开字幕 vs 网络失败）、重叠字幕钳制与断句合并逻辑可借鉴 |
| 7 | [Glossa](https://github.com/amngy/glossa) | `0d3f6f05` | AGPL-3.0-or-later | **C** | 查词防焦点丢失、弹窗视口翻转、悬停暂停与查词恢复双标志位状态机、上下文窗口截取与防过时序列号极佳 |
| 8 | [pymorphy3](https://github.com/no-plagiarism/pymorphy3) | `6bb7e85a` | MIT (词典 CC-BY-SA 3.0) | **B** | PoC 3 实测 0.39 ms/句，词形还原/变格变位表/多候选输出准确，作为核心本地俄语 NLP 依赖 |
| 9 | [add-stress-to-epub](https://github.com/Vuizur/add-stress-to-epub) | `9e064c81` | AGPL-3.0 (模型 MIT / 词典 CC-BY-SA) | **C** | 保守重音策略（歧义时宁缺毋滥、保留不确定状态）值得 M4 借鉴；AGPL + Python <3.12 限制直接集成 |

---

## 二、逐项工程结论与源码路径

### 1. Glosano（候选底座评估）
- **技术栈**：Python 3.13 + FastAPI + SQLAlchemy Async (`asyncpg`) + Alembic + PostgreSQL 16 + Redis 7 + Taskiq；React 19 + TS + Vite 6 + Tailwind v4。
- **核心源码路径**：
  - `backend/src/glosano/modules/lesson_library/{models.py,youtube.py,video_segments.py,tokenization.py}`
  - `backend/src/glosano/modules/vocabulary/models.py`、`docs/adr/ADR-0001-unit-of-learning-token-level.md`
  - `backend/src/glosano/modules/ai_translation/provider.py`、`dictionary/{models.py,kaikki.py,external_templates.py}`
  - `frontend/src/features/reader/{ReaderPage.tsx,WordCard.tsx,video/VideoPlayer.tsx,video/youtubePlayer.ts}`
- **可借鉴设计（MIT）**：OpenAI-compatible `LLMProvider` 抽象、外部词典 URL 模板、YouTube IFrame Player 封装、段落与字幕 cue 区间归一化。
- **已知限制与不作为底座原因**：
  1. Windows 本地运行门槛高：硬绑定 PostgreSQL 16（`JSONB`/`UUID`/部分索引）+ Redis 7 + 多容器 Docker。
  2. 数据模型冲突：`ADR-0001` 明确拒绝 Lemma，`TokenItem` 仅按表层词形追踪，改造成俄语 Lemma↔WordForm 成本高于独立建模。
  3. 仅支持单语 AI 译文缓存，无原生三语对齐字幕及精听循环控制。

### 2. Lector
- **技术栈**：Next.js 16 + React 19 + Bun + Hono + `bun:sqlite` (WAL)。
- **核心源码路径**：`api/src/db.ts`、`languages/ru/manifest.ts`、`api/src/routes/{data.ts,anki.ts}`、`api/src/lib/transcribe-worker.ts`。
- **借鉴点（Class C）**：单文件 SQLite WAL 模式、俄语西里尔正则保留组合重音 `\p{M}`、带校验的全量 JSON 导出/恢复。

### 3. Lute v3
- **技术栈**：Python + Flask + SQLAlchemy + SQLite + Jinja2 + `ahocorapy`。
- **核心源码路径**：`lute/db/schema/baseline.sql`、`lute/models/{term.py,language.py}`、`lute/read/render/multiword_indexer.py`、`lute/term_parent_map/service.py`。
- **借鉴点（Class A）**：`words` + `wordparents` 的词形与词元映射关系、`sentences` 个人语料表、外部词典模板列表、Aho-Corasick 短语索引思路。

### 4. asbplayer
- **技术栈**：TypeScript + React + Vite + `@flatten-js/interval-tree`。
- **核心源码路径**：`common/subtitle-collection/subtitle-collection.ts`、`common/playback/{playback-engine.ts,timeline/playback-timeline-runner.ts,controllers/auto-pause-controller.ts}`、`common/key-binder/key-binder.ts`。
- **借鉴点（Class C）**：基于播放器真实时钟的边界事件步进、重叠/间隙字幕处理、输入焦点时禁用快捷键的 `KeyBinder`。

### 5. Enjoy Player
- **技术栈**：Flutter/Dart + `media_kit` + Drift (SQLite)。
- **核心源码路径**：`lib/features/player/application/{player_engine.dart,echo_enforcer.dart}`、`lib/features/player/domain/echo_window.dart`。
- **借鉴点（Class C）**：纯传输层 `PlayerAdapter` 契约；单句循环采用单飞门控 + `generation` 计数器 + `startGuard/endGuard/seekEpsilon` 防止拖动或切视频产生死循环与竞态。

### 6. Dual Sub Replay
- **技术栈**：Kotlin + Vanilla JS Chrome Extension。
- **核心源码路径**：`app/src/main/java/com/kienhoang/dualsubreplay/data/CaptionProvider.kt`、`browser-extension/data/captions.js`。
- **借鉴点（Class A）**：区分 `NoPublicCaptions` 与网络错误；滚动字幕重叠钳制 `end = min(end, next.start)` 与按时间区间对齐。

### 7. Glossa
- **技术栈**：TypeScript + Preact + Vite。
- **核心源码路径**：`apps/extension/components/overlay/{Overlay.tsx,WordCard.tsx,controller.ts}`、`packages/core/src/providers/{types.ts,prompts.ts,llm.ts}`、`packages/core/src/subtitles/context.ts`。
- **借鉴点（Class C）**：
  - `onMouseDown={e => e.preventDefault()}` 保持播放器键盘焦点；
  - 查词弹窗挂在容器内、移入弹窗不消失、空间不足自动上下翻转；
  - 单调递增 `cardSequence` 丢弃过期异步请求；
  - `pausedByHover` / `resumeAfterCard` 双标志位确保绝不误恢复用户主动暂停；
  - 上下文窗口前后 2–3 句（间隔 >10s 截断），翻译与词典/深度解析严格分离。

### 8. pymorphy3（PoC 3 已实测）
- **核心源码路径**：`pymorphy3/{analyzer.py,tagset.py}`、`pymorphy3/units/{by_lookup.py,by_analogy.py,by_hyphen.py}`。
- **实测结果**：Python 3.12 + `uv` 下 `pymorphy3 2.0.6` 运行稳定，平均 **0.39 ms/句**：
  - `человеком → человек` (`NOUN,anim,masc sing,ablt`, score=1.0)
  - `людей → человек` (`NOUN,anim,masc plur,gent`, score=0.7946)
  - `познакомился → познакомиться` (`VERB,perf,intr masc,sing,past,indc`)
  - `оказались → оказаться` (`VERB,perf,intr plur,past,indc`)
  - `плачу` 返回全部 3 个并列候选（`плач` / `плакать` / `платить`，均 `0.3333`）→ 证实必须保留多候选并在低置信/并列时标为不确定，结合上下文或 AI 消歧。
  - `parse.lexeme` 0.07–0.09 ms 生成完整变格/变位表（19–44 个词形）。
- **合规**：代码 MIT，词典基于 OpenCorpora (CC BY-SA 3.0)，作为独立外部依赖调用并署名 OpenCorpora。

### 9. Russian Stress (`add-stress-to-epub`)
- **核心源码路径**：`russian_text_stresser/{text_stresser.py,russian_dictionary.py,gpt3_WSD.py}`。
- **结论（Class C）**：AGPL-3.0 且锁定 Python `<3.12` / spaCy 3.6；其“高置信才标重音、歧义保留不确定状态”的设计原则纳入 M4 规划，M1–M2 先预留 `stressed_form` 与 `stress_confidence` 字段及三种显示模式。

---

## 三、PoC 5：YouTube 官方字幕 API 核验结论

- 官方 YouTube Data API v3 的 `captions.list` 仅返回公开视频字幕元数据；**`captions.download` 不支持 API Key，必须使用视频所有者的 OAuth 2.0（`youtube.force-ssl`）**，对第三方公开视频会返回 `403 Forbidden`。
- 因此 Слушай 的 `CaptionProvider` 不得依赖非官方抓包或假设可下载任意视频字幕，而采用合规多源输入：
  1. 本地 `.srt` / `.vtt` 文件导入（支持俄语 + 可选中文/英文轨道按时间区间对齐）
  2. 带时间戳文本或纯文本粘贴导入
  3. 未来可扩展：自有视频 OAuth 字幕接口、用户自有本地媒体的本地 Whisper ASR
  4. 无字幕降级模式：字幕缺失绝不阻塞视频播放、笔记与查词。
