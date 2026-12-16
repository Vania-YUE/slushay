# 产品路线图（ROADMAP.md）

- **M0–M2 + M3 核心（已完成）**：开源调研、技术 PoC、本地优先精听工作台、三语字幕同步、本地 `pymorphy3` 俄语形态分析、OpenAI-compatible 翻译缓存、划词/短语查词、个人俄语语料库与备份恢复。
- **M4（高级俄语能力）**：
  - 引入高置信离线俄语重音词典（遵守 CC BY-SA 署名，保持不确定状态不乱标）
  - AI 口语/习语提取与智能断句（严格保留 `raw_cue_ids` 映射）
  - 视频词汇难度分析与多 AI 引擎并排对比
- **M5（完整训练闭环）**：
  - 精听 / 盲听 / 听写训练模式
  - Shadowing 16kHz 单声道跟读录音与双轨原声对比
  - FSRS 间隔复习算法与 AnkiConnect 导出
  - 面向用户自有本地音视频的 `HTML5VideoAdapter` / `AudioAdapter` 与本地 Whisper ASR
