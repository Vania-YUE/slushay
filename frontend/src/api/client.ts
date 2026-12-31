import type {
  AIProviderItem,
  AppUpdateStatus,
  AsrCapabilitiesResponse,
  AsrModelItem,
  AsrModelSize,
  AsrProviderMode,
  BilibiliQrGenerateResponse,
  BilibiliQrPollResponse,
  BilibiliSettingsResponse,
  CaptionDiagnostics,
  CaptionPreviewResponse,
  CatalogLesson,
  CatalogTopic,
  CefrLevel,
  ColloquialExpressionItem,
  CompareTranslationItem,
  CorpusItem,
  DictionarySourceItem,
  LanguageConfig,
  LearningLanguage,
  LocalDictPackItem,
  LocalStorageInfo,
  MasteryStatus,
  MediaResolveResponse,
  MorphAnalysisResponse,
  ResolvedVideoMeta,
  ReverifyStressResponse,
  SemanticResegmentResponse,
  SentenceItem,
  StressDetail,
  StudyActivityResponse,
  SystemReadinessStatus,
  TelemetryStatus,
  TranslationResponse,
  UpgradePreviewResponse,
  VideoDifficultyResponse,
  VideoExpressionsResponse,
  VideoItem,
  VocabStats,
  WordTimingHealerStatus,
  YouTubeProxyTestResponse,
  YouTubeSettingsResponse,
} from '../types';

import { getAccessToken, request, resolveApiUrl, type Account, type AuthTokenResult, type Quota } from './session';
import { offlineCache } from '../offline/offlineCache';

export const api = {
  me: (signal?: AbortSignal) => request<Account>('/api/auth/me', { signal }),
  login: (username: string, password: string) =>
    request<AuthTokenResult>('/api/auth/login', {
      method: 'POST', body: JSON.stringify({ username, password }),
    }),
  register: (username: string, password: string, invite_code?: string) =>
    request<Account>('/api/auth/register', {
      method: 'POST', body: JSON.stringify({ username, password, invite_code }),
    }),
  logout: (refresh_token?: string | null, all_devices = false) =>
    request<{ ok: boolean; revoked: number }>('/api/auth/logout', {
      method: 'POST', body: JSON.stringify({ refresh_token: refresh_token || null, all_devices }),
    }),
  quota: (signal?: AbortSignal) => request<Quota>('/api/quota/me', { signal }),

  // Catalog (Built-in Discover & Hosted Media)
  listCatalogTopics: (languageCode: LearningLanguage | 'all' = 'all') =>
    request<CatalogTopic[]>(`/api/catalog/topics?language_code=${encodeURIComponent(languageCode)}`),
  listCatalogLessons: (params?: {
    language_code?: LearningLanguage | 'all';
    topic?: string;
    level?: CefrLevel | 'all';
    q?: string;
    in_shelf?: boolean;
  }) => {
    const sp = new URLSearchParams();
    if (params?.language_code && params.language_code !== 'all') sp.set('language_code', params.language_code);
    if (params?.topic && params.topic !== 'all') sp.set('topic', params.topic);
    if (params?.level && params.level !== 'all') sp.set('level', params.level);
    if (params?.q?.trim()) sp.set('q', params.q.trim());
    if (typeof params?.in_shelf === 'boolean') sp.set('in_shelf', String(params.in_shelf));
    const qs = sp.toString();
    return request<CatalogLesson[]>(`/api/catalog/lessons${qs ? '?' + qs : ''}`);
  },
  toggleCatalogShelf: (videoId: number, inShelf: boolean) =>
    request<{ video_id: number; in_shelf: boolean }>(`/api/catalog/lessons/${videoId}/shelf`, {
      method: 'POST',
      body: JSON.stringify({ in_shelf: inShelf }),
    }),
  resolveVideoMedia: (videoId: number, mode: 'audio' | 'video' | 'cover' = 'audio') =>
    request<MediaResolveResponse>(`/api/videos/${videoId}/media?mode=${mode}&resolve=json`),
  publishCatalogLesson: (
    videoId: number,
    payload: {
      topic_slug: string;
      cefr_level?: CefrLevel;
      catalog_order?: number;
      max_video_height?: number;
      audio_bitrate?: string;
      video_bitrate?: string;
      include_video?: boolean;
      sync?: boolean;
    },
  ) =>
    request<Record<string, unknown>>(`/api/catalog/lessons/${videoId}/publish`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  unpublishCatalogLesson: (videoId: number, deleteMedia = false) =>
    request<{ unpublished: boolean; video_id: number }>(`/api/catalog/lessons/${videoId}/unpublish`, {
      method: 'POST',
      body: JSON.stringify({ delete_media: deleteMedia }),
    }),

  // Languages
  listLanguages: () => request<LanguageConfig[]>('/api/languages'),

  // Videos
  listVideos: async (languageCode?: LearningLanguage | 'all') => {
    const path =
      languageCode && languageCode !== 'all'
        ? `/api/videos?study=true&language_code=${encodeURIComponent(languageCode)}`
        : '/api/videos?study=true';
    try {
      const rows = await request<VideoItem[]>(path);
      if (!languageCode || languageCode === 'all') {
        void offlineCache.saveVideos(rows);
      }
      return rows;
    } catch (err) {
      if (!navigator.onLine) {
        const cached = await offlineCache.getVideos();
        if (cached) {
          return !languageCode || languageCode === 'all'
            ? cached
            : cached.filter((v) => v.language_code === languageCode);
        }
      }
      throw err;
    }
  },
  createVideo: (payload: {
    url: string;
    title?: string;
    channel?: string;
    duration_ms?: number;
    language_code?: LearningLanguage | 'auto';
    preferred_language?: LearningLanguage;
  }) =>
    request<VideoItem>('/api/videos', { method: 'POST', body: JSON.stringify(payload) }),
  resolveVideoMeta: (url: string, signal?: AbortSignal) =>
    request<ResolvedVideoMeta>(`/api/videos/resolve-meta?url=${encodeURIComponent(url)}`, { signal }),
  seedSampleVideo: (languageCode: LearningLanguage = 'ru') =>
    request<VideoItem>(`/api/videos/seed-sample?language_code=${encodeURIComponent(languageCode)}`, { method: 'POST' }),
  getVideo: async (id: number, study = true) => {
    try {
      const data = await request<{ video: VideoItem; sentences: SentenceItem[] }>(`/api/videos/${id}?study=${study}`);
      if (data?.video && data?.sentences?.length) {
        // Defer large IndexedDB structured-clone writes until after the study workbench paints.
        const persist = () => {
          void offlineCache.saveLesson(data.video, data.sentences);
        };
        if (typeof window !== 'undefined' && typeof window.requestIdleCallback === 'function') {
          window.requestIdleCallback(persist, { timeout: 2500 });
        } else {
          setTimeout(persist, 600);
        }
      }
      return data;
    } catch (err) {
      if (!navigator.onLine) {
        const cached = await offlineCache.getLesson(id);
        if (cached) {
          return { video: cached.video, sentences: cached.sentences };
        }
      }
      throw err;
    }
  },
  getPipelineStatus: (id: number, study = true) =>
    request<{
      state: string;
      message: string;
      language_code?: LearningLanguage;
      pipeline_stage: string;
      pipeline_progress: number;
      verification_level: string;
      word_timing_source: string;
      word_timing_coverage: number;
      error_code?: string;
      started_at?: string;
      heartbeat_at?: string;
      attempt_count?: number;
      diagnostics?: CaptionDiagnostics;
      sentence_count: number;
      translated_count: number;
      asr_preview?: {
        start_ms: number; end_ms: number; text: string; language?: LearningLanguage;
        text_zh?: string; text_en?: string;
      }[];
      translations?: { id: number; text_zh: string; text_en: string }[];
    }>(`/api/videos/${id}/captions/status?study=${study}`, { cache: 'no-store' }),
  cancelCaptions: (id: number) =>
    request<{ cancelled: boolean; state: string }>(`/api/videos/${id}/captions/cancel`, { method: 'POST' }),
  runPipelineAction: (
    id: number,
    action: 'auto_repair' | 'refetch_captions' | 'retranscribe' | 'retranslate' | 'align_words' | 'verify_audio',
    force = false,
    options?: { asr_model?: AsrModelSize },
  ) =>
    request<{ state: string; pipeline_stage: string; pipeline_progress: number; message?: string }>(
      `/api/videos/${id}/pipeline/run`,
      {
        method: 'POST',
        body: JSON.stringify({ action, force, ...(options?.asr_model ? { asr_model: options.asr_model } : {}) }),
      },
    ),
  updateVideo: (id: number, payload: Partial<VideoItem>) =>
    request<VideoItem>(`/api/videos/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  saveProgress: (id: number, body: string) =>
    request<VideoItem>(`/api/videos/${id}`, { method: 'PATCH', body, keepalive: true }),
  deleteVideo: (id: number) => request<{ deleted: boolean }>(`/api/videos/${id}`, { method: 'DELETE' }),
  uploadLocalMedia: async (videoId: number, file: File) => {
    const form = new FormData();
    form.append('file', file);
    return request<{
      saved: boolean;
      mode: 'video' | 'audio';
      media_video_key: string;
      media_audio_key: string;
      size_bytes: number;
    }>(`/api/videos/${videoId}/local-media`, { method: 'POST', body: form });
  },
  deleteLocalMedia: (videoId: number) =>
    request<{ cleared: boolean; media_video_key: string; media_audio_key: string }>(
      `/api/videos/${videoId}/local-media`,
      { method: 'DELETE' },
    ),

  // Captions & sentences
  previewCaptions: (
    videoId: number,
    payload: { content: string; format?: string; language_code?: LearningLanguage },
  ) =>
    request<CaptionPreviewResponse>(`/api/videos/${videoId}/captions/preview`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  importCaptions: (
    videoId: number,
    payload: {
      content: string;
      format?: string;
      track_lang?: LearningLanguage | 'zh' | 'en' | 'source';
      replace_existing?: boolean;
      semantic_segment?: boolean;
    },
  ) =>
    request<{
      format: string;
      track_lang: string;
      imported_cues: number;
      sentences?: number;
      aligned_sentences?: number;
      duration_ms?: number;
      has_timestamps?: boolean;
      inferred_end_times?: boolean;
    }>(`/api/videos/${videoId}/captions/import`, { method: 'POST', body: JSON.stringify(payload) }),
  getAsrStatus: () => request<AsrCapabilitiesResponse>('/api/system/asr-status'),
  getAsrSettings: () => request<AsrCapabilitiesResponse>('/api/system/asr-settings', { cache: 'no-store' }),
  updateAsrSettings: (payload: {
    model_size?: AsrModelSize;
    provider_mode?: AsrProviderMode;
    beam_size?: number;
    auto_cleanup_old_models?: boolean;
  }) =>
    request<AsrCapabilitiesResponse>('/api/system/asr-settings', {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  downloadAsrModel: (size: AsrModelSize, activate = true, cleanupOthers?: boolean) =>
    request<AsrModelItem>(
      `/api/system/asr-models/${encodeURIComponent(size)}/download?activate=${activate ? 'true' : 'false'}${
        typeof cleanupOthers === 'boolean' ? `&cleanup_others=${cleanupOthers ? 'true' : 'false'}` : ''
      }`,
      { method: 'POST' },
    ),
  cancelAsrModelDownload: (size: AsrModelSize) =>
    request<AsrModelItem>(`/api/system/asr-models/${encodeURIComponent(size)}/cancel`, { method: 'POST' }),
  deleteAsrModel: (size: AsrModelSize) =>
    request<AsrModelItem>(`/api/system/asr-models/${encodeURIComponent(size)}`, { method: 'DELETE' }),
  getSystemReadiness: () => request<SystemReadinessStatus>('/api/system/readiness', { cache: 'no-store' }),
  buildRuStressLexicon: () =>
    request<SystemReadinessStatus>('/api/system/readiness/build-ru-stress', { method: 'POST' }),
  setFreeTranslateEnabled: (enabled: boolean) =>
    request<SystemReadinessStatus>('/api/system/readiness/free-translate', {
      method: 'PUT',
      body: JSON.stringify({ enabled }),
    }),
  getYouTubeSettings: () => request<YouTubeSettingsResponse>('/api/system/youtube-settings', { cache: 'no-store' }),
  updateYouTubeSettings: (payload: { youtube_proxy?: string; auto_heal_enabled?: boolean }) =>
    request<YouTubeSettingsResponse>('/api/system/youtube-settings', {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  testYouTubeProxy: (payload?: { youtube_proxy?: string; probe_video_id?: string }) =>
    request<YouTubeProxyTestResponse>('/api/system/youtube-proxy/test', {
      method: 'POST',
      body: JSON.stringify(payload || {}),
    }),
  getBilibiliSettings: () => request<BilibiliSettingsResponse>('/api/system/bilibili-settings', { cache: 'no-store' }),
  updateBilibiliSettings: (payload: { sessdata: string }) =>
    request<BilibiliSettingsResponse>('/api/system/bilibili-settings', {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  generateBilibiliQr: () =>
    request<BilibiliQrGenerateResponse>('/api/system/bilibili-qr/generate', {
      method: 'POST',
    }),
  pollBilibiliQr: (qrcodeKey: string) =>
    request<BilibiliQrPollResponse>('/api/system/bilibili-qr/poll', {
      method: 'POST',
      body: JSON.stringify({ qrcode_key: qrcodeKey }),
    }),
  getAppUpdate: (force = false) =>
    request<AppUpdateStatus>(`/api/system/update${force ? '?force=1' : ''}`, { cache: 'no-store' }),
  ignoreAppUpdate: (version: string) =>
    request<AppUpdateStatus>('/api/system/update/ignore', {
      method: 'POST',
      body: JSON.stringify({ version }),
    }),
  applyAppUpdate: (restart = false) =>
    request<AppUpdateStatus>(restart ? '/api/system/update/apply?restart=true' : '/api/system/update/apply', {
      method: 'POST',
    }),
  importLocalPatchUpdate: async (file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<AppUpdateStatus>('/api/system/update/import-patch', {
      method: 'POST',
      body: fd,
    });
  },
  batchAlignWords: (videoIds?: number[]) =>
    request<{ queued: number; video_ids: number[]; healer: WordTimingHealerStatus }>('/api/videos/align-words/batch', {
      method: 'POST',
      body: JSON.stringify({ video_ids: videoIds || [] }),
    }),
  alignLocalAudio: async (videoId: number, file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<{ state: string; pipeline_stage: string; job_id: string; device: string }>(`/api/videos/${videoId}/captions/align-local-audio`, {
      method: 'POST', body: fd,
    });
  },
  transcribeLocalAudio: async (videoId: number, file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<{ state: string; pipeline_stage: string; job_id: string; device: string }>(`/api/videos/${videoId}/captions/transcribe-local`, {
      method: 'POST', body: fd,
    });
  },
  updateSentence: (id: number, payload: Partial<SentenceItem>) =>
    request<SentenceItem>(`/api/sentences/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  restoreSentence: (id: number) => request<SentenceItem>(`/api/sentences/${id}/restore`, { method: 'POST' }),
  mergeSentences: (id: number, nextSentenceId: number) =>
    request<{ merged_id: number }>(`/api/sentences/${id}/merge`, {
      method: 'POST',
      body: JSON.stringify({ next_sentence_id: nextSentenceId }),
    }),
  splitSentence: (id: number, splitIndex: number) =>
    request<{ first_id: number; second_id: number }>(`/api/sentences/${id}/split`, {
      method: 'POST',
      body: JSON.stringify({ split_index: splitIndex }),
    }),

  // Language Morphology / NLP
  analyzeWord: (
    word: string,
    sentence = '',
    includeParadigm = true,
    languageCode: LearningLanguage = 'ru',
    signal?: AbortSignal,
  ) =>
    request<MorphAnalysisResponse>('/api/nlp/analyze', {
      method: 'POST',
      body: JSON.stringify({ word, sentence, include_paradigm: includeParadigm, language_code: languageCode }),
      signal,
    }),

  // Translation & Providers
  translate: (
    payload: {
      text: string;
      source_lang?: LearningLanguage;
      translation_type?: 'word' | 'phrase' | 'sentence' | 'deep_explain';
      mode?: 'natural' | 'literal' | 'word_order' | 'word_by_word' | 'context';
      context_before?: string;
      context_after?: string;
      sentence_text?: string;
      lemma?: string;
      provider_id?: number | null;
      use_cache?: boolean;
      allow_mock?: boolean;
      builtin_only?: boolean;
    },
    signal?: AbortSignal,
  ) =>
    request<TranslationResponse>('/api/translate', {
      method: 'POST',
      body: JSON.stringify(payload),
      signal,
    }),
  translateBatch: (payload: { video_id: number; sentence_ids?: number[]; mode?: string; provider_id?: number | null }) =>
    request<{ translated: number; cache_hits: number; total_tokens: number; items: Array<{ sentence_id: number } & TranslationResponse> }>(
      '/api/translate/batch',
      { method: 'POST', body: JSON.stringify(payload) },
    ),

  listProviders: () => request<AIProviderItem[]>('/api/providers'),
  createProvider: (payload: Record<string, unknown>) =>
    request<AIProviderItem>('/api/providers', { method: 'POST', body: JSON.stringify(payload) }),
  updateProvider: (id: number, payload: Record<string, unknown>) =>
    request<AIProviderItem>(`/api/providers/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  deleteProvider: (id: number) => request<{ deleted: boolean }>(`/api/providers/${id}`, { method: 'DELETE' }),
  testProvider: (id: number) =>
    request<{ ok: boolean; error?: string; sample?: unknown }>(`/api/providers/${id}/test`, { method: 'POST' }),

  listDictionaries: (languageCode?: LearningLanguage | 'all') =>
    request<DictionarySourceItem[]>(
      languageCode && languageCode !== 'all'
        ? `/api/dictionaries?language_code=${encodeURIComponent(languageCode)}`
        : '/api/dictionaries',
    ),
  createDictionary: (payload: {
    name: string;
    url_template: string;
    kind?: string;
    enabled?: boolean;
    language_code?: LearningLanguage;
  }) =>
    request<DictionarySourceItem>('/api/dictionaries', { method: 'POST', body: JSON.stringify(payload) }),
  deleteDictionary: (id: number) => request<{ deleted: boolean }>(`/api/dictionaries/${id}`, { method: 'DELETE' }),

  listLocalDictPacks: (languageCode?: LearningLanguage | 'all') =>
    request<LocalDictPackItem[]>(
      languageCode && languageCode !== 'all'
        ? `/api/dictionaries/packs?language_code=${encodeURIComponent(languageCode)}`
        : '/api/dictionaries/packs',
    ),
  downloadLocalDictPack: (packId: string) =>
    request<LocalDictPackItem>(`/api/dictionaries/packs/${encodeURIComponent(packId)}/download`, {
      method: 'POST',
    }),
  toggleLocalDictPack: (packId: string, enabled: boolean) =>
    request<LocalDictPackItem>(`/api/dictionaries/packs/${encodeURIComponent(packId)}`, {
      method: 'PATCH',
      body: JSON.stringify({ enabled }),
    }),
  deleteLocalDictPack: (packId: string) =>
    request<LocalDictPackItem>(`/api/dictionaries/packs/${encodeURIComponent(packId)}`, {
      method: 'DELETE',
    }),

  // Corpus & stats
  sentenceNotes: (language: LearningLanguage | 'all') =>
    request<
      Array<
        Pick<SentenceItem, 'id' | 'video_id' | 'start_ms' | 'text_ru' | 'note'> & {
          video_title: string;
          language_code?: LearningLanguage;
        }
      >
    >(`/api/corpus/notes?language_code=${encodeURIComponent(language)}`),
  reviewQueue: async (language: LearningLanguage | 'all') => {
    try {
      const rows = await request<CorpusItem[]>(`/api/corpus/review?language_code=${encodeURIComponent(language)}`);
      return rows;
    } catch (err) {
      if (!navigator.onLine) {
        const cached = await offlineCache.getCorpusItems(language);
        if (cached) return cached;
      }
      throw err;
    }
  },
  rateItem: (id: number, language: LearningLanguage, rating: number) =>
    request<{interval_days: number}>(`/api/corpus/review/${id}?language_code=${encodeURIComponent(language)}&rating=${rating}`, {method:'POST'}),
  getStudyActivity: (params?: { days?: number; language_code?: LearningLanguage | 'all'; date?: string }) => {
    const usp = new URLSearchParams();
    if (params?.days) usp.set('days', String(params.days));
    if (params?.language_code) usp.set('language_code', params.language_code);
    if (params?.date) usp.set('date', params.date);
    const qs = usp.toString();
    return request<StudyActivityResponse>(`/api/corpus/activity${qs ? `?${qs}` : ''}`, { cache: 'no-store' });
  },
  listCorpus: async (params?: { item_type?: string; status?: string; q?: string; language_code?: LearningLanguage | 'all' }) => {
    const usp = new URLSearchParams();
    if (params?.item_type) usp.set('item_type', params.item_type);
    if (params?.status) usp.set('status', params.status);
    if (params?.q) usp.set('q', params.q);
    if (params?.language_code) usp.set('language_code', params.language_code);
    const qs = usp.toString();
    const cacheLang = params?.language_code || 'all';
    try {
      const rows = await request<CorpusItem[]>(`/api/corpus/items${qs ? `?${qs}` : ''}`);
      if (!params?.q && !params?.item_type && !params?.status) {
        void offlineCache.saveCorpusItems(cacheLang, rows);
      }
      return rows;
    } catch (err) {
      if (!navigator.onLine) {
        const cached = await offlineCache.getCorpusItems(cacheLang);
        if (cached) return cached;
      }
      throw err;
    }
  },
  createCorpusItem: (payload: Partial<CorpusItem> & { text_ru: string }) =>
    request<CorpusItem>('/api/corpus/items', { method: 'POST', body: JSON.stringify(payload) }),
  updateCorpusItem: (id: number, payload: Partial<CorpusItem>) =>
    request<CorpusItem>(`/api/corpus/items/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  deleteCorpusItem: (id: number) => request<{ deleted: boolean }>(`/api/corpus/items/${id}`, { method: 'DELETE' }),
  updateLemmaStatus: (lemmaId: number, mastery_status: MasteryStatus, gloss_zh?: string, gloss_en?: string) =>
    request(`/api/corpus/lemmas/${lemmaId}`, {
      method: 'PATCH',
      body: JSON.stringify({ mastery_status, gloss_zh, gloss_en }),
    }),
  searchCorpusAcrossVideos: (q: string, languageCode: LearningLanguage | 'all' = 'ru') =>
    request<{
      query: string;
      language_code: LearningLanguage | 'all';
      resolved_lemmas: string[];
      matches: Array<{
        sentence_id: number;
        video_id: number;
        video_title: string;
        youtube_id: string;
        language_code: LearningLanguage;
        start_ms: number;
        end_ms: number;
        text_ru: string;
        text_zh: string;
        text_en: string;
        matched_form: string;
        matched_lemma: string;
      }>;
    }>(`/api/corpus/search?q=${encodeURIComponent(q)}&language_code=${encodeURIComponent(languageCode)}`),
  getVocabStats: (videoId?: number, languageCode?: LearningLanguage | 'all') => {
    const usp = new URLSearchParams();
    if (videoId) usp.set('video_id', String(videoId));
    if (languageCode && languageCode !== 'all') usp.set('language_code', languageCode);
    const qs = usp.toString();
    return request<VocabStats>(`/api/corpus/stats${qs ? `?${qs}` : ''}`);
  },

  // Backup & Subtitle Export
  getStorageInfo: () => request<LocalStorageInfo>('/api/backup/storage'),
  mergeLocalDb: (sourcePath: string) =>
    request<{ imported_videos: number; skipped_videos: number; imported_corpus: number; backup_path: string }>(
      '/api/backup/merge-local',
      { method: 'POST', body: JSON.stringify({ source_path: sourcePath }) },
    ),
  createSnapshot: () =>
    request<{ created: boolean; path: string; filename: string; size_bytes: number; created_at: string }>(
      '/api/backup/snapshot',
      { method: 'POST' },
    ),
  exportBackup: () => request<Record<string, unknown>>('/api/backup/export'),
  exportCaptions: async (
    videoId: number,
    format: 'srt' | 'vtt' | 'txt' = 'srt',
    mode: 'bilingual' | 'source' | 'zh' | 'en' = 'bilingual',
  ): Promise<{ blob: Blob; filename: string }> => {
    const usp = new URLSearchParams({ format, mode });
    const url = resolveApiUrl(`/api/videos/${videoId}/captions/export?${usp.toString()}`);
    const headers: Record<string, string> = {};
    const token = getAccessToken();
    if (token) headers.Authorization = `Bearer ${token}`;
    const res = await fetch(url, { headers });
    if (!res.ok) {
      let detail = `导出字幕失败（HTTP ${res.status}）`;
      try {
        const body = await res.json();
        if (body && typeof body.detail === 'string' && body.detail) detail = body.detail;
      } catch {
        // Keep HTTP fallback message
      }
      throw new Error(detail);
    }
    const cd = res.headers.get('content-disposition') || '';
    const utf8Match = cd.match(/filename\*=UTF-8''([^;]+)/i);
    const asciiMatch = cd.match(/filename="([^"]+)"/i);
    let filename = `slushay-${videoId}-${mode}.${format}`;
    if (utf8Match?.[1]) {
      try {
        filename = decodeURIComponent(utf8Match[1].trim());
      } catch {
        // Fallback to default filename
      }
    } else if (asciiMatch?.[1]) {
      filename = asciiMatch[1].trim();
    }
    const blob = await res.blob();
    return { blob, filename };
  },
  restoreBackup: (payload: Record<string, unknown>) =>
    request<{ restored: boolean; counts: Record<string, number> }>('/api/backup/restore', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // M4: Advanced Russian features
  reanalyzeVideo: (videoId: number) =>
    request<{ reanalyzed_sentences: number }>(`/api/videos/${videoId}/reanalyze`, { method: 'POST' }),
  resegmentVideo: (videoId: number) =>
    request<{ raw_cues: number; sentences: number }>(`/api/videos/${videoId}/resegment`, { method: 'POST' }),
  upgradePreview: (videoId: number) =>
    request<UpgradePreviewResponse>(`/api/videos/${videoId}/upgrade-preview`, { method: 'POST' }),
  resegmentSemantic: (
    videoId: number,
    payload?: {
      use_ai?: boolean;
      retranslate?: boolean;
      min_sec?: number;
      max_sec?: number;
      hard_max_sec?: number;
    },
  ) =>
    request<SemanticResegmentResponse>(`/api/videos/${videoId}/resegment-semantic`, {
      method: 'POST',
      body: JSON.stringify(payload || {}),
    }),
  reverifyStress: (videoId: number) =>
    request<ReverifyStressResponse>(`/api/videos/${videoId}/reverify-stress`, { method: 'POST' }),
  overrideStress: (payload: {
    surface: string;
    lemma?: string;
    sentence?: string;
    stressed_form?: string;
    note?: string;
    action: 'override' | 'reverify' | 'clear';
  }) =>
    request<StressDetail>('/api/nlp/stress/override', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  restoreRawCues: (videoId: number) =>
    request<{ restored_sentences: number }>(`/api/videos/${videoId}/restore-raw-cues`, { method: 'POST' }),
  getVideoDifficulty: (videoId: number) =>
    request<VideoDifficultyResponse>(`/api/videos/${videoId}/difficulty`),
  extractExpressions: (
    videoId: number,
    options?: { mode?: 'auto' | 'local' | 'ai'; force_refresh?: boolean },
  ) =>
    request<VideoExpressionsResponse>(
      `/api/videos/${videoId}/expressions`,
      {
        method: 'POST',
        ...(options ? { body: JSON.stringify(options) } : {}),
      },
    ),
  compareTranslations: (payload: {
    text: string;
    source_lang?: LearningLanguage;
    sentence_text?: string;
    context_before?: string;
    context_after?: string;
    lemma?: string;
  }) =>
    request<{ strategy: string; comparisons: CompareTranslationItem[] }>('/api/translate/compare', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // Opt-in anonymous usage statistics (strict allowlist, no PII)
  getTelemetryStatus: () => request<TelemetryStatus>('/api/system/telemetry'),
  setTelemetryConsent: (payload: {
    consent: 'accepted' | 'declined';
    language?: string;
    theme?: string;
  }) =>
    request<TelemetryStatus>('/api/system/telemetry/consent', {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  recordTelemetryEvent: (payload: {
    event?: string;
    delta?: number;
    error_code?: string;
    language?: string;
    theme?: string;
  }) =>
    request<{ recorded: boolean }>('/api/system/telemetry/event', {
      method: 'POST',
      body: JSON.stringify(payload),
      keepalive: true,
    }),
  flushTelemetry: () =>
    request<{ sent: boolean; reason: string; status: TelemetryStatus }>('/api/system/telemetry/flush', {
      method: 'POST',
    }),
};
