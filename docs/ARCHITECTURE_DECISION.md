# 架构与二次开发决策记录（ADR-001）

## 一、候选方案加权对比

评估维度与权重：核心需求覆盖率 25% | 视频字幕同步 20% | 俄语 NLP 扩展 15% | 代码质量与可维护性 15% | 许可证兼容性 10% | 本地部署复杂度 10% | 长期运行成本 5%。

| 维度 (权重) | 方案 A：基于 Glosano 二次开发 | 方案 B：基于 Lector / Lute v3 二次开发 | 方案 C：独立开发核心工作台 + 复用成熟依赖 (选定) |
|---|---|---|---|
| 核心需求覆盖率 (25%) | 65 (缺三语字幕、缺 Lemma、缺精听循环) | 55 (Lector 缺 Lemma/三语; Lute 缺视频) | **95** (按 Слушай 数据模型与工作台精准建模) |
| 视频字幕同步能力 (20%) | 60 (基础 IFrame 播放，无单句循环/偏移/缓冲状态机) | 40 (Lector 无精听同步引擎; Lute 无播放器) | **95** (独立 `PlayerAdapter` + `SubtitleSyncEngine`) |
| 俄语 NLP 扩展能力 (15%) | 45 (`ADR-0001` 拒绝 Lemma，重写词表代价比新建高) | 65 (Lute 有 parent/child，但无俄语形态引擎) | **95** (Python 进程内直连 `pymorphy3`，0.4ms/句) |
| 代码质量及可维护性 (15%) | 60 (剥离 Postgres/Redis/Auth/Taskiq 改造面过大) | 50 (Lector AGPL+双运行时; Lute Jinja2 难做现代工作台) | **90** (前后端契约清晰、模块低耦合、无历史包袱) |
| 许可证兼容性 (10%) | 90 (MIT) | 20 (Lector AGPL-3.0 强传染) / 90 (Lute MIT) | **100** (自研 MIT + 仅调用 MIT/Apache/CC-BY-SA 外部库) |
| 本地部署复杂度 (10%) | 25 (Windows 需 Docker + Postgres 16 + Redis 7) | 60 (Lector 需 Bun+Node; Lute 简单但缺功能) | **95** (单文件 SQLite WAL + 单 Python 后端 + Vite 前端) |
| 长期运行成本 (5%) | 75 (常驻数据库与队列开销) | 80 | **95** (零外部数据库、持久化翻译缓存、本地 NLP 零 API 费) |
| **加权总分** | **58.5** | **50.0 (Lector) / 52.5 (Lute)** | **94.5** |

## 二、6 项关键准入核查（针对 Glosano）

1. **当前 Windows 环境能否零门槛启动？** 否。本机无 Docker/PostgreSQL/Redis，Glosano 强依赖 PostgreSQL `JSONB`/partial indexes 与 Redis/Taskiq。
2. **是否具备适合扩展的播放器模块？** 仅有基础 YouTube IFrame 嵌入与 3 种翻页模式，缺少 `PlayerAdapter` 抽象、毫秒级单句循环、A-B 循环、偏移校准和暂停原因状态机。
3. **数据模型能否支持三语字幕和时间轴？** 否。译文表仅面向单目标语言缓存，缺少 RawCue → Sentence → RU/ZH/EN 多轨道映射与单句时间修正。
4. **能否实现俄语词元与词形分离？** 否。`ADR-0001` 明确选择表层 token，改造核心词汇与复习模型几乎等于重写后端。
5. **改造成本是否低于独立开发？** 否，明显高于独立开发。
6. **是否存在付费依赖？** 无强制付费依赖（AI 可选），但本地基础设施依赖过重。

## 三、最终决策：采用方案 C

- **前端**：React 19 + TypeScript + Vite 6 + Tailwind CSS v4（单页工作台，左右可调分栏 45%/55%，浅色/深色主题，桌面优先）。
- **后端**：Python 3.12 + FastAPI + Uvicorn + 标准库 `sqlite3` (WAL 模式) + `pymorphy3`（进程内直连，零跨语言 RPC，零 Docker/Postgres/Redis）。
- **数据持久化**：单文件 `data/slushay.db`（WAL + 外键约束），完整 JSON 导出与恢复。
- **合规复用策略**：
  - **直接作为依赖（Class B）**：`pymorphy3` + `pymorphy3-dicts-ru`（署名 OpenCorpora CC BY-SA 3.0）、`fastapi`、`uvicorn`、`httpx`、`pydantic`、`react`、`lucide-react`。
  - **借鉴 MIT 工程模式（Class A）**：Glosano 的 OpenAI-compatible Provider 与外部词典模板；Lute v3 的 `Lemma` ↔ `WordForm` ↔ `TokenOccurrence` ↔ `Sentence` 关系设计；Dual Sub Replay 的 `CaptionProvider` 错误分类与重叠字幕钳制。
  - **净室设计参考（Class C，不复制代码）**：asbplayer/Enjoy Player 的 `PlayerAdapter`、`SubtitleSyncEngine`（单飞门控 + generation 计数器 + 暂停原因区分）；Glossa 的查词弹窗视口定位、防焦点丢失、`cardSequence` 与悬停暂停恢复状态机。
- **未来服务器部署能力**：FastAPI 可直接托管 `frontend/dist` 静态产物，后端无 Windows 专属依赖，未来迁移 Linux 服务器或增加多设备同步平滑无阻。
