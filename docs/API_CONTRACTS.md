# API 契约（API_CONTRACTS.md）

Base URL：`http://127.0.0.1:8765`

## 视频学习单元 (`/api/videos`)
- `GET /api/videos`：视频列表（含字幕句数与上次播放进度）
- `POST /api/videos`：`{ url, title?, channel? }` 创建学习单元
- `POST /api/videos/seed-sample`：载入内置莫斯科街头采访三语示例单元
- `GET /api/videos/{video_id}`：返回 `{ video, sentences[] }`（每句含 `tokens[]` 与词元状态）
- `PATCH /api/videos/{video_id}`：保存 `last_position_ms`、`playback_rate`、`subtitle_offset_ms`、`lead_ms`、`lag_ms`、`embed_status`
- `DELETE /api/videos/{video_id}`：删除视频及级联字幕

## 字幕与句子 (`/api`)
- `POST /api/videos/{video_id}/captions/import`：`{ content, format: "auto"|"srt"|"vtt"|"timestamped"|"plain", track_lang: "ru"|"zh"|"en", replace_existing }`
- `PATCH /api/sentences/{sentence_id}`：编辑原文/译文/起止毫秒/收藏状态
- `POST /api/sentences/{sentence_id}/restore`：恢复 `original_text_ru` 与原始时间戳
- `POST /api/sentences/{sentence_id}/merge`：`{ next_sentence_id }` 合并相邻两句并保留 `raw_cue_ids`
- `POST /api/sentences/{sentence_id}/split`：`{ split_index }` 按字符位置拆分句子
- `POST /api/videos/{video_id}/reanalyze`：刷新全视频俄语词形与可靠重音标注
- `POST /api/videos/{video_id}/resegment`：按标点与停顿智能合并碎句（保留 `raw_cue_ids` 并重对齐中/英文）
- `POST /api/videos/{video_id}/restore-raw-cues`：从 `raw_cues` 一键恢复原始切分

## 俄语形态分析与难度/表达提取 (`/api`)
- `POST /api/nlp/analyze`：`{ word, sentence?, include_paradigm? }` → 返回 `primary`, `candidates[]`, `is_ambiguous`, `disambiguation_note`, `stressed_form`, `stress_confidence`, `paradigm[]`, `db_lemma`, `dictionaries[]`
- `GET /api/videos/{video_id}/difficulty`：视频难度分析（`estimated_level`, `speech_rate_wpm`, `avg_words_per_sentence`, `lexical_diversity`, `top_unknown_lemmas[]`）
- `POST /api/videos/{video_id}/expressions`：提取俄语口语填充词、话语标记与固定搭配

## 翻译、AI Provider 与词典 (`/api`)
- `POST /api/translate`：`{ text, translation_type, mode, context_before, context_after, sentence_text, lemma, provider_id, use_cache, allow_mock }`
- `POST /api/translate/batch`：`{ video_id, sentence_ids?, mode?, provider_id? }`
- `POST /api/translate/compare`：`{ text, sentence_text?, context_before?, context_after?, provider_ids?, modes? }` 多引擎/多模式并行对比
- `GET|POST /api/providers`、`PATCH|DELETE /api/providers/{id}`、`POST /api/providers/{id}/test`
- `GET|POST /api/dictionaries`、`DELETE /api/dictionaries/{id}`

## 个人俄语语料库与备份 (`/api/corpus`, `/api/backup`)
- `GET|POST /api/corpus/items`、`PATCH|DELETE /api/corpus/items/{id}`
- `PATCH /api/corpus/lemmas/{lemma_id}`：更新词元掌握状态（New/Learning/Reviewing/Known/Ignored）
- `GET /api/corpus/search?q=<word>`：跨视频词元关联检索
- `GET /api/corpus/stats?video_id=<id>`：词汇与词元覆盖率统计
- `GET /api/backup/export`、`POST /api/backup/restore`：全量 JSON 备份与恢复
