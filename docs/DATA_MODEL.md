# 数据模型（DATA_MODEL.md）

SQLite 单文件 `data/slushay.db`（WAL 模式 + 外键约束），通过无损增量迁移为多语言实体补充 `language_code` / `source_lang`（既有俄语数据默认归入 `'ru'`），核心实体如下：

| 表名 | 职责 | 关键字段 |
|---|---|---|
| `videos` | 视频学习单元 | `language_code` (`ru`/`es`), `youtube_id`, `url`, `title`, `duration_ms`, `last_position_ms`, `playback_rate`, `subtitle_offset_ms`, `lead_ms`, `lag_ms`, `embed_status` |
| `raw_cues` | 原始字幕保留（永不覆写语义） | `video_id`, `track_lang`, `cue_index`, `start_ms`, `end_ms`, `raw_text`, `source_type` |
| `sentences` | 学习句子与三语对齐 | `video_id`, `seq_index`, `start_ms`, `end_ms`, `text_ru`（兼容保留源语文本字段）, `text_zh`, `text_en`, `raw_cue_ids_json`, `is_edited`, `original_*`, `bookmarked` |
| `lemmas` | 词元（词典原形） | `language_code`, `lemma`, `normalized`, `pos`, `gender`, `aspect`, `stressed_form`, `mastery_status`, `gloss_zh`, `gloss_en` |
| `word_forms` | 具体词形与多候选分析 | `language_code`, `lemma_id`, `surface`, `normalized`, `stressed_form`, `stress_confidence`, `pos/case/number/gender/tense/person/aspect`, `candidates_json`, `is_ambiguous` |
| `token_occurrences` | 句中词次出现（跨视频检索索引） | `sentence_id`, `video_id`, `token_index`, `surface`, `normalized`, `start_char`, `end_char`, `word_form_id`, `lemma_id`, `is_punctuation` |
| `senses` / `phrases` | 义项与短语扩展表 | `lemma_id`, `meaning_zh`, `meaning_en`, `register`, `collocation_note` |
| `corpus_items` | 个人语料库 | `language_code`, `item_type` (`word/phrase/expression/sentence/note`), `lemma_id`, `sentence_id`, `context_before/after`, `video_id`, `timestamp_ms`, `mastery_status` |
| `learning_records` / `review_records` | 学习状态与复习历史（M5 FSRS 预留） | `target_type`, `target_id`, `status`, `confidence`, `interval_days`, `ease_factor` |
| `translation_cache` | 持久化翻译缓存 | `cache_key` (PK, 含 `source_lang`), `source_lang`, `source_text`, `lemma`, `context_hash`, `provider_id`, `model`, `prompt_version`, `translation_type`, `result_json`, `token_usage_json` |
| `ai_providers` | OpenAI-compatible 配置 | `name`, `base_url`, `api_key`（对外脱敏）, `model`, `temperature`, `timeout_sec`, `max_concurrency`, `budget_limit_usd` |
| `dictionary_sources` | 专业词典配置 | `language_code` (`ru`/`es`), `name`, `url_template`, `kind`, `enabled` |
