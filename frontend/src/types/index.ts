export type LearningLanguage = 'ru' | 'en' | 'es';
export type SettingsTab = 'account' | 'ai' | 'dict' | 'sync' | 'prefs';
export type SourcePlatform = 'catalog' | 'youtube' | 'bilibili' | 'podcast' | 'generic' | 'direct' | 'local';
export type CefrLevel = '' | 'A1' | 'A2' | 'B1' | 'B2' | 'C1';
export type MasteryStatus = 'New' | 'Learning' | 'Reviewing' | 'Known' | 'Ignored';
export type StressMode = 'off' | 'new_only' | 'reliable';
export type DisplayMode = 'all' | 'source_zh' | 'source_en' | 'source_only' | 'blind';
export type PauseReason = 'none' | 'user' | 'auto_sentence' | 'lookup' | 'loop_gap';

export interface LanguageCapabilities {
  supportsCases: boolean;
  supportsStressAnnotation: boolean;
  supportsVerbAspect: boolean;
  supportsSubjunctive: boolean;
  supportsRegionalVariants: boolean;
  supportsVerbConjugation: boolean;
}

export interface LanguageConfig {
  language_code: LearningLanguage;
  display_name: string;
  native_name: string;
  flag: string;
  capabilities: LanguageCapabilities;
}

export interface CaptionDiagnosticEvent {
  stage: string;
  provider?: string;
  status: string;
  elapsed_ms?: number;
  language_code?: string;
  is_generated?: boolean;
  is_translated?: boolean;
  selection_reason?: string;
  body_requested?: boolean;
  http_status?: number;
  error_code?: string;
  exception_type?: string;
  tracks_count?: number;
  cues_count?: number;
  valid_text_length?: number;
  fallback_reason?: string;
  final_source?: string;
  detail?: string;
  at?: string;
}

export interface CaptionDiagnostics {
  task_id?: string;
  video_id?: string;
  language?: string;
  detected_language?: string;
  provider?: string;
  final_source?: string;
  fallback_reason?: string;
  asr_available?: boolean;
  asr_provider?: string;
  asr_model?: string;
  asr_avg_confidence?: number;
  asr_beam_size?: number;
  started_at?: string;
  elapsed_ms?: number;
  events?: CaptionDiagnosticEvent[];
}

export interface CaptionPreviewResponse {
  detected_format: string;
  has_timestamps: boolean;
  inferred_end_times: boolean;
  cue_count: number;
  sentence_count: number;
  out_of_order_count: number;
  duplicate_count: number;
  warnings: string[];
  sample_cues: Array<{
    cue_index: number;
    start_ms: number;
    end_ms: number;
    text: string;
    inferred_end?: boolean;
  }>;
  sample_sentences: Array<{
    seq_index: number;
    start_ms: number;
    end_ms: number;
    text: string;
  }>;
}

export type AsrModelSize = 'base' | 'small' | 'medium' | 'large-v3-turbo';
export type AsrProviderMode = 'local' | 'cloud' | 'auto';

export interface AsrCleanedModel {
  id: AsrModelSize;
  freed_mb: number;
}

export interface AsrModelItem {
  id: AsrModelSize;
  label: string;
  approx_size_mb: number;
  disk_size_mb: number;
  recommended_for: string;
  builtin: boolean;
  installed: boolean;
  active: boolean;
  state: 'not_installed' | 'downloading' | 'ready' | 'error';
  progress: number;
  message: string;
  cleaned_models?: AsrCleanedModel[];
}

export interface AsrCapabilitiesResponse {
  installed: boolean;
  faster_whisper: boolean;
  pyav: boolean;
  ffmpeg: boolean;
  device: string;
  compute_type: string;
  model_size: string;
  model_cached: boolean;
  cpu_count: number;
  provider_mode?: AsrProviderMode;
  beam_size?: number;
  auto_cleanup_old_models?: boolean;
  cleaned_models?: AsrCleanedModel[];
  cloud_configured?: boolean;
  cloud_provider_label?: string;
  models?: AsrModelItem[];
}

export interface WordTimingHealerStatus {
  enabled: boolean;
  running: boolean;
  pending_count: number;
  pending_video_ids: number[];
  upgraded_count: number;
  current_video_id: number | null;
  last_error_code: string;
  last_message: string;
  last_run_at: string;
  cooldown_remaining_sec: number;
}

export interface YouTubeSettingsResponse {
  youtube_proxy: string;
  effective_proxy: string;
  using_env_fallback: boolean;
  auto_heal_enabled: boolean;
  healer: WordTimingHealerStatus;
}

export interface YouTubeProxyTestResponse {
  ok: boolean;
  timedtext_ok: boolean;
  words_count: number;
  probe_video_id: string;
  latency_ms: number;
  proxy_used: string;
  error_code: string;
  detail: string;
}

export interface BilibiliSettingsResponse {
  configured: boolean;
  saved_in_db: boolean;
  using_env_fallback: boolean;
  source: 'db' | 'env' | 'none';
  masked: string;
}

export interface BilibiliQrGenerateResponse {
  qrcode_url: string;
  qrcode_key: string;
  expires_in_sec: number;
}

export type BilibiliQrStatus = 'waiting' | 'scanned' | 'expired' | 'confirmed' | 'error';

export interface BilibiliQrPollResponse {
  status: BilibiliQrStatus;
  code: number;
  message: string;
  settings?: BilibiliSettingsResponse;
  readiness?: SystemReadinessStatus;
}

export interface VideoItem {
  caption_state?: string;
  caption_message?: string;
  caption_error_code?: string;
  caption_started_at?: string;
  caption_heartbeat_at?: string;
  caption_attempt_count?: number;
  caption_diagnostics?: CaptionDiagnostics;
  pipeline_stage?: string;
  pipeline_progress?: number;
  verification_level?: string;
  word_timing_source?: string;
  word_timing_coverage?: number;
  translated_count?: number;
  id: number;
  youtube_id: string;
  url: string;
  title: string;
  channel: string;
  duration_ms: number;
  thumbnail_url: string;
  last_position_ms: number;
  playback_rate: number;
  subtitle_offset_ms: number;
  lead_ms: number;
  lag_ms: number;
  embed_status: string;
  language_code: LearningLanguage;
  sentence_count?: number;
  created_at: string;
  updated_at: string;
  source_platform?: SourcePlatform;
  source_id?: string;
  source_meta_json?: string;
  visibility?: 'private' | 'catalog';
  topic_slug?: string;
  cefr_level?: CefrLevel;
  catalog_order?: number;
  published_at?: string;
  media_audio_key?: string;
  media_video_key?: string;
  cover_key?: string;
  cover_url?: string;
  in_shelf?: boolean;
  read_only_content?: boolean;
}

export interface CatalogTopic {
  id: number;
  language_code: LearningLanguage;
  slug: string;
  name: string;
  description: string;
  icon: string;
  accent_color: string;
  sort_order: number;
  is_active: boolean;
  lesson_count: number;
}

export interface CatalogLesson {
  id: number;
  title: string;
  channel: string;
  language_code: LearningLanguage;
  source_platform: SourcePlatform;
  source_id: string;
  visibility: 'catalog' | 'private';
  topic_slug: string;
  cefr_level: CefrLevel;
  catalog_order: number;
  published_at: string;
  duration_ms: number;
  thumbnail_url: string;
  cover_url: string;
  sentence_count: number;
  translated_count: number;
  media_audio_available: boolean;
  media_video_available: boolean;
  last_position_ms: number;
  playback_rate: number;
  subtitle_offset_ms: number;
  in_shelf: boolean;
}

export interface MediaResolveResponse {
  url: string;
  expires_in: number;
  mode: 'audio' | 'video' | 'cover';
  source: 's3' | 'local';
  downgraded_from?: 'audio' | 'video';
  downgrade_reason?: string;
}

export type StressConfidence = 'VERIFIED' | 'MULTIPLE_ACCEPTED' | 'AMBIGUOUS' | 'PREDICTED' | 'UNKNOWN';

export interface StressAlternative {
  stressedForm: string;
  lemma?: string;
  pos?: string;
  gramTag?: string;
  source?: string;
  sourceReference?: string;
}

export interface StressDetail {
  surface: string;
  lemma: string;
  stressedForm: string;
  stressPositions: number[];
  source: string;
  sourceReference: string;
  confidence: StressConfidence | string;
  ambiguous: boolean;
  alternatives: StressAlternative[];
  conflict?: string | null;
  yoRestored?: boolean;
}

export interface UpgradeSampleDiff {
  before: string[];
  after: string;
  start_ms: number;
  end_ms: number;
}

export interface UpgradePreviewResponse {
  video_id: number;
  raw_cues: number;
  current_sentences: number;
  new_sentences: number;
  merged_count: number;
  split_count: number;
  verified_stress_count: number;
  multiple_accepted_count: number;
  ambiguous_stress_count: number;
  unknown_stress_count: number;
  integrity_ok: boolean;
  integrity_issues: string[];
  sample_diffs: UpgradeSampleDiff[];
}

export interface SemanticResegmentResponse {
  ok: boolean;
  raw_cues: number;
  before_sentences: number;
  after_sentences: number;
  merged_count: number;
  split_count: number;
  token_preservation_rate: number;
  word_timing_preservation_rate: number;
  retranslated_count: number;
  integrity: {
    ok: boolean;
    issues: string[];
    warnings?: string[];
  };
}

export interface ReverifyStressResponse {
  video_id: number;
  total_words: number;
  unique_forms: number;
  verified: number;
  multiple_accepted: number;
  ambiguous: number;
  unknown: number;
  elapsed_ms: number;
}

export interface TokenOccurrence {
  id: number;
  sentence_id: number;
  token_index: number;
  surface: string;
  normalized: string;
  start_char: number;
  end_char: number;
  is_punctuation: number;
  lemma_id: number | null;
  lemma: string | null;
  mastery_status: MasteryStatus | null;
  gloss_zh: string | null;
  gloss_en: string | null;
  stressed_form: string | null;
  stress_confidence: string | null;
  stress_source?: string | null;
  stress_source_ref?: string | null;
  stress_positions?: number[];
  stress_alternatives?: StressAlternative[];
  stress_conflict?: string | null;
  is_ambiguous: number | null;
  start_ms?: number | null;
  end_ms?: number | null;
  timing_source?: 'caption' | 'aligned' | 'asr' | 'estimated' | '';
  confidence?: number;
}

export interface SentenceItem {
  follow_end_ms?: number;
  source_line?: string;
  id: number;
  video_id: number;
  seq_index: number;
  start_ms: number;
  end_ms: number;
  text_ru: string;
  text_ru_stressed: string;
  text_zh: string;
  text_en: string;
  timing_source?: string;
  translation_state?: string;
  raw_cue_ids: number[];
  is_edited: number;
  original_text_ru: string;
  original_start_ms: number;
  original_end_ms: number;
  bookmarked: number;
  note: string;
  tokens: TokenOccurrence[];
}

export interface MorphCandidate {
  lemma: string;
  pos: string;
  pos_zh: string;
  case: string;
  case_zh: string;
  number: string;
  number_zh: string;
  gender: string;
  gender_zh: string;
  tense: string;
  tense_zh: string;
  person: string;
  person_zh: string;
  aspect: string;
  aspect_zh: string;
  animacy: string;
  reflexive: boolean;
  score: number;
  raw_tag: string;
  gloss_zh: string;
  gloss_en: string;
  stressed_lemma: string;
  phonetic?: string;
  ipa?: string;
}

export interface DictionaryLink {
  id: string;
  name: string;
  kind: string;
  url: string;
}

export interface MorphAnalysisResponse {
  surface: string;
  normalized: string;
  is_russian: boolean;
  is_target_word?: boolean;
  language_code?: LearningLanguage;
  primary: MorphCandidate | null;
  candidates: MorphCandidate[];
  is_ambiguous: boolean;
  disambiguation_note: string;
  stressed_form: string;
  stress_confidence: string;
  phonetic?: string;
  ipa?: string;
  usage_note?: string;
  stress_detail?: StressDetail | null;
  external_stress_links?: DictionaryLink[];
  paradigm: { form: string; label: string; raw_tag: string }[];
  paradigm_table?: Array<{ label: string; sg?: string; pl?: string; form?: string }>;
  grammar_features?: {
    mood?: string;
    tense?: string;
    enclitic_pronouns?: string[];
  };
  db_lemma: {
    id: number;
    lemma: string;
    pos: string;
    mastery_status: MasteryStatus;
    gloss_zh: string;
    gloss_en: string;
    notes: string;
  } | null;
  dictionaries: DictionaryLink[];
}

export interface TranslationResponse {
  zh: string;
  en: string;
  literal_zh: string;
  context_note: string;
  phonetic?: string;
  ipa?: string;
  senses?: Array<{ pos: string; meanings: string[] }>;
  examples?: string[];
  collocations: string[];
  register: string;
  source: string;
  is_mock: boolean;
  cache_hit: boolean;
  provider: string;
  model: string;
  fallback_status?: 'ok' | 'web_failed' | 'free_disabled' | 'offline_only';
  offline_zh_dict_installed?: boolean;
  token_usage: {
    prompt_tokens?: number;
    completion_tokens?: number;
    total_tokens?: number;
  };
}

export interface AIProviderItem {
  service?: 'translation' | 'asr';
  id: number;
  name: string;
  base_url: string;
  has_api_key: boolean;
  api_key_masked: string;
  model: string;
  temperature: number;
  system_prompt: string;
  timeout_sec: number;
  max_concurrency: number;
  budget_limit_usd: number;
  is_default: number;
}

export interface DictionarySourceItem {
  id: number;
  name: string;
  url_template: string;
  kind: 'external' | 'local';
  enabled: number;
  sort_order: number;
  language_code: LearningLanguage;
}

export interface LocalDictPackItem {
  id: string;
  name: string;
  language_code: LearningLanguage;
  direction: string;
  description: string;
  source_label: string;
  approx_size_mb: number;
  disk_size_mb: number;
  license: string;
  builtin: boolean;
  installed: boolean;
  enabled: boolean;
  entry_count: number;
  version: string;
  installed_at: string;
  state: 'not_installed' | 'downloading' | 'indexing' | 'ready' | 'error';
  progress: number;
  message: string;
}

export interface CorpusItem {
  id: number;
  language_code: LearningLanguage;
  item_type: 'word' | 'phrase' | 'expression' | 'sentence' | 'note';
  text_ru: string;
  normalized: string;
  lemma_id: number | null;
  lemma_text: string;
  word_form_text: string;
  meaning_zh: string;
  meaning_en: string;
  sentence_id: number | null;
  sentence_text: string;
  context_before: string;
  context_after: string;
  video_id: number | null;
  video_title: string;
  timestamp_ms: number;
  mastery_status: MasteryStatus;
  note: string;
  created_at: string;
  updated_at: string;
}

export interface VocabStats {
  total_tokens: number;
  unique_word_forms: number;
  unique_lemmas: number;
  known_lemmas: number;
  learning_lemmas: number;
  new_lemmas: number;
  ignored_lemmas: number;
  lemma_coverage: number;
  token_coverage: number;
}

export interface VideoKeyChunk {
  chunk: string;
  chunk_type: string;
  count: number;
  meaning_zh: string;
  meaning_en: string;
  sentence_id: number;
  start_ms: number;
  sentence_text: string;
  occurrences?: Array<{
    sentence_id: number;
    start_ms: number;
    matched_text: string;
  }>;
  dict_verified?: boolean;
}

export interface VideoDifficultyResponse {
  video_id: number;
  language_code?: LearningLanguage;
  total_tokens: number;
  unique_word_forms: number;
  unique_lemmas: number;
  content_lemmas?: number;
  sentence_count: number;
  avg_words_per_sentence: number;
  speech_rate_wpm: number;
  lexical_diversity: number;
  known_ratio: number;
  learning_ratio: number;
  new_ratio: number;
  estimated_level: string;
  key_chunks?: VideoKeyChunk[];
  top_unknown_lemmas: Array<{
    lemma_id: number;
    lemma: string;
    pos: string;
    pos_zh?: string;
    count: number;
    sentence_count?: number;
    gloss_zh: string;
    gloss_en: string;
    sample_chunks?: string[];
    first_start_ms?: number;
    sample_sentence?: string;
  }>;
}

export interface ExpressionOccurrence {
  sentence_id: number;
  start_ms: number;
  matched_text: string;
}

export interface ColloquialExpressionItem {
  sentence_id: number;
  start_ms: number;
  sentence_text: string;
  expression: string;
  matched_text: string;
  category: string;
  register: string;
  pattern?: string;
  meaning_zh: string;
  meaning_en: string;
  note: string;
  source: string;
  occurrence_count?: number;
  occurrences?: ExpressionOccurrence[];
}

export interface VideoExpressionsResponse {
  video_id: number;
  language_code?: LearningLanguage;
  mode?: 'local' | 'ai';
  ai_available?: boolean;
  cache_hit?: boolean;
  summary?: string;
  count: number;
  categories?: Array<{ name: string; count: number }>;
  expressions: ColloquialExpressionItem[];
}

export interface CompareTranslationItem extends TranslationResponse {
  label: string;
  mode: string;
}

export type AppUpdateJobState =
  | 'idle'
  | 'downloading'
  | 'verifying'
  | 'installing'
  | 'ready'
  | 'restarting'
  | 'done'
  | 'error';

export interface AppUpdateStatus {
  current_version: string;
  latest_version: string;
  update_available: boolean;
  ignored: boolean;
  ignored_version: string;
  install_mode: 'windows_installer' | 'macos_app' | 'git_source' | 'docker' | 'other';
  variant: string;
  can_auto_update: boolean;
  manual_update_command?: string;
  release_name: string;
  release_notes: string;
  release_url: string;
  published_at: string;
  asset_name: string;
  asset_size: number;
  update_kind?: 'patch' | 'full' | '';
  full_asset_size?: number;
  checked: boolean;
  state: AppUpdateJobState;
  progress: number;
  target_version: string;
  message: string;
  error: string;
}

export interface RuStressLexiconStatus {
  installed: boolean;
  path_hint: string;
  entry_count: number;
  disk_size_mb: number;
  state: 'not_installed' | 'downloading' | 'indexing' | 'ready' | 'error';
  progress: number;
  message: string;
}

export interface TranslationEngineStatus {
  mode: 'ai_provider' | 'builtin_free' | 'disabled';
  has_ai_provider: boolean;
  provider_name: string;
  model: string;
  builtin_free_enabled: boolean;
  label: string;
}

export interface SystemReadinessStatus {
  ru_stress_lexicon: RuStressLexiconStatus;
  offline_dicts: {
    openrussian: LocalDictPackItem;
    dabruks: LocalDictPackItem;
    any_zh_by_lang: Record<LearningLanguage, boolean>;
    any_installed_by_lang: Record<LearningLanguage, boolean>;
  };
  translation: TranslationEngineStatus;
  bilibili?: {
    configured: boolean;
    masked: string;
    source: 'db' | 'env' | 'none';
  };
  needs_attention: boolean;
}

export interface ResolvedVideoMeta {
  platform: SourcePlatform;
  source_id: string;
  canonical_url: string;
  title: string;
  channel: string;
  duration_ms: number;
  thumbnail_url: string;
}

export interface StudyActivityDaySummary {
  date: string;
  videos_count: number;
  corpus_count: number;
  reviews_count: number;
  mistakes_count: number;
  total_actions: number;
}

export interface StudyActivityVideoEntry {
  video_id: number;
  title: string;
  language_code: LearningLanguage;
  source_platform: SourcePlatform;
  last_position_ms: number;
  duration_ms: number;
  study_date: string;
  hit_count: number;
}

export interface StudyActivityCorpusEntry {
  id: number;
  text_ru: string;
  meaning_zh: string;
  item_type: CorpusItem['item_type'];
  mastery_status: MasteryStatus;
  language_code: LearningLanguage;
  video_id: number | null;
  video_title: string;
  timestamp_ms: number;
  is_mistake: boolean;
  action: 'mistake' | 'review' | 'saved';
  study_date: string;
}

export interface StudyActivityResponse {
  today: string;
  start_date: string;
  streak_days: number;
  total_active_days: number;
  days: StudyActivityDaySummary[];
  selected_date: string;
  selected_videos: StudyActivityVideoEntry[];
  selected_corpus: StudyActivityCorpusEntry[];
  recent_videos: StudyActivityVideoEntry[];
}

export interface AlternateLocalDb {
  path: string;
  video_count: number;
  non_fixture_video_count: number;
  missing_video_count: number;
  corpus_count: number;
  size_bytes: number;
  updated_at: string;
}

export interface LocalStorageInfo {
  local_mode: boolean;
  video_count: number;
  sentence_count: number;
  corpus_count: number;
  lemma_count: number;
  storage_mode?: 'env' | 'repo_local' | 'user_data';
  db_path?: string;
  data_dir?: string;
  backup_dir?: string;
  db_size_bytes?: number;
  wal_size_bytes?: number;
  alternate_dbs?: AlternateLocalDb[];
}

export type TelemetryConsentState = 'undecided' | 'accepted' | 'declined';

export interface TelemetryPayloadPreview {
  schema_version: number;
  date: string;
  env: {
    app_version: string;
    os: string;
    install_mode: string;
  };
  preferences: {
    language: string;
    theme: string;
  };
  counts: Record<string, number>;
  errors: Record<string, number>;
}

export interface TelemetryStatus {
  consent: TelemetryConsentState;
  enabled: boolean;
  endpoint_configured: boolean;
  endpoint_host: string;
  last_sent_at: string | null;
  last_error: string | null;
  pending_events: number;
  preview_payload: TelemetryPayloadPreview;
}
