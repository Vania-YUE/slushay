# 系统架构（ARCHITECTURE.md）

## 总体分层
1. **Frontend SPA (`frontend/`)**：React 19 + TypeScript + Vite 6 + Tailwind v4。
   - **Media Engine (`src/media/`)**：
     - `PlayerAdapter` 统一抽象层（当前实现 `YouTubeAdapter`，后续可扩展 `HTML5VideoAdapter` / `AudioAdapter`）。
     - `SubtitleSyncEngine` 纯毫秒级状态机：以真实播放器时钟为唯一基准，二分定位 `startMs <= time < endMs`，处理重叠字幕、间隙、单句循环防抖门控、A-B 循环、句末自动暂停与暂停原因区分（`user / auto_sentence / lookup / loop_gap`）。
   - **Workbench UI (`src/components/`)**：左右可调分栏（45%/55%），左侧固定播放器 + 精听控制 + 词汇解析面板，右侧独立滚动三语字幕区。
2. **Backend API (`backend/app/`)**：FastAPI + Uvicorn + SQLite WAL + `pymorphy3`。
   - **CaptionProvider (`services/captions.py`)**：SRT / VTT / 带时间戳文本解析、`RawCue` 原始保留、多语种按时间区间重叠度对齐。
   - **Russian NLP (`services/russian_nlp.py`)**：进程内 `pymorphy3` 形态分析、完整变格变位表生成、同形异音词多候选与语境消歧、保留 `ё` 与组合重音 `\u0301`。
   - **Translation & Dictionary (`services/translation.py`, `dictionaries.py`)**：OpenAI-compatible 统一接口、SHA-256 持久化缓存、并发同请求去重、无 Key 隔离模拟替身、外链专业词典模板。
   - **Static Hosting**：生产模式下 FastAPI 直接托管 `frontend/dist`，单端口 `8765` 运行，天然适配 Windows 本地及未来 Linux 服务器部署。
