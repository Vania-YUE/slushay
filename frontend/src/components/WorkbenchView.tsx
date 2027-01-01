import { preferences, type Account } from '../api/session';
import { Brand } from './Brand';
import { CatalogPublishModal } from './CatalogPublishModal';
import { ModeButtons, Skeleton, Toast } from './Studio';
import { EditionBand } from '../theme/Appearance';
import { ThemeToggleButton } from './ThemeToggleButton';
import { UpdateHeaderPill } from './UpdateBanner';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import './workbench.css';
import { LocalMediaAdapter } from '../media/localMediaAdapter';
import { StreamMediaAdapter, type StreamMediaMode } from '../media/streamMediaAdapter';
import {
  StickyNote, RotateCw, SlidersHorizontal, X, MonitorPlay, BookOpenText, ArrowLeft,
  BookMarked,
  CalendarDays,
  CloudUpload,
  Headphones,
  SkipBack,
  SkipForward,
  ExternalLink,
  Download,
  EyeOff,
  FileUp,
  Languages,
  Lock,
  Pause,
  Play,
  Repeat,
  RotateCcw,
  Search,
  Settings,
  Sparkles,
  Target,
  Video,
  Volume1,
  Volume2,
  VolumeX,
  WifiOff,
  Wrench,
} from 'lucide-react';
import { api } from '../api/client';
import { trackUsageEvent, trackWordClick } from '../utils/telemetry';
import {
  YouTubeAdapter,
  youtubeWatchUrl,
  type YouTubeShelf,
  type PlayerAdapter,
  type PlayerErrorInfo,
  type PlayerState,
} from '../media/playerAdapter';
import { SentenceRow, type EditDraftState } from './SentenceRow';
import {
  computeWordSeekMs,
  findActiveTokenIndex,
  SubtitleSyncEngine,
} from '../media/subtitleSyncEngine';
import type {
  AppUpdateStatus,
  AsrCapabilitiesResponse,
  AsrModelSize,
  CatalogTopic,
  CompareTranslationItem,
  DisplayMode,
  LanguageConfig,
  LearningLanguage,
  MasteryStatus,
  MorphAnalysisResponse,
  SemanticResegmentResponse,
  SentenceItem,
  SettingsTab,
  StressDetail,
  StressMode,
  SystemReadinessStatus,
  TokenOccurrence,
  TranslationResponse,
  UpgradePreviewResponse,
  VideoItem,
} from '../types';
import {
  resolveCaptionEmptyActions,
  shouldAutoRetryAfterBiliConfigured,
} from '../utils/captionEmptyActions';
import { useTodayYmd } from '../utils/date';
import { activePreview, LiveTranscript } from './LiveTranscript';
import { formatMs, formatMsPrecise } from '../utils/time';
import {
  computeVirtualWindow,
  estimateScrollTopForIndex,
} from '../utils/virtualWindow';
import { ReadinessBanner } from './ReadinessBanner';
import { SubtitleImportModal, type ImportModalTab } from './SubtitleImportModal';
import { UpgradePreviewModal } from './UpgradePreviewModal';
import { VideoInsightsModal } from './VideoInsightsModal';
import { WordInspector } from './WordPopover';

interface WorkbenchViewProps {
  repairRef?: React.Ref<() => void>;
  youtubeShelf: YouTubeShelf;
  user?: Account;
  catalogTopics?: CatalogTopic[];
  videoId: number;
  initialSeekMs?: number;
  languages: LanguageConfig[];
  activeLanguage: LearningLanguage;
  dark: boolean;
  pauseOnLookup: boolean;
  splashDocking?: boolean;
  splashLanded?: boolean;
  readiness?: SystemReadinessStatus | null;
  onReadinessChange?: (next: SystemReadinessStatus) => void;
  updateStatus?: AppUpdateStatus | null;
  onUpdateStatusChange?: (next: AppUpdateStatus) => void;
  onRevealUpdateBanner?: () => void;
  onSyncLanguage: (lang: LearningLanguage) => void;
  onToggleDark: (e: React.MouseEvent<HTMLButtonElement>) => void;
  onBack: () => void;
  onOpenSettings: (tab?: SettingsTab) => void;
  onOpenCorpus: (tab?: 'items' | 'review' | 'history' | 'notes' | 'search' | 'stats') => void;
}

const RATES = [0.5, 0.75, 1, 1.25, 1.5, 2];

const EMPTY_EDIT_DRAFT: EditDraftState = {
  text_ru: '',
  text_zh: '',
  text_en: '',
  start_ms: 0,
  end_ms: 0,
};

const LANG_META: Record<LearningLanguage, { zhName: string; short: string; readingHeading: string }> = {
  ru: { zhName: '俄语', short: '俄', readingHeading: 'Текст' },
  en: { zhName: '英语', short: '英', readingHeading: 'Transcript' },
  es: { zhName: '西班牙语', short: '西', readingHeading: 'Texto' },
};

const ACTIVE_STAGE_SET = new Set([
  'parsing_video',
  'fetching_captions',
  'transcribing_audio',
  'verifying_captions',
  'aligning_words',
  'translating_zh',
  'translating_en',
  'FETCHING_METADATA',
  'LISTING_TRACKS',
  'SELECTING_TRACK',
  'FETCHING_TRACKS',
  'FETCHING_CAPTION_BODY',
  'DOWNLOADING_CAPTIONS',
  'PARSING',
  'PARSING_CAPTIONS',
  'VERIFYING',
  'VALIDATING_CAPTIONS',
  'SEGMENTING',
  'PROCESSING_SENTENCES',
  'SAVING',
  'SAVING_CAPTIONS',
  'TRANSCRIBING',
  'ALIGNING',
  'TRANSLATING',
]);

const TRANSLATING_STAGE_SET = new Set(['TRANSLATING', 'translating_zh', 'translating_en']);
const ENHANCING_STAGE_SET = new Set(['TRANSLATING', 'ALIGNING', 'translating_zh', 'translating_en', 'aligning_words']);

type TranslationStats = {
  total: number;
  zh: number;
  en: number;
  both: number;
  missingAny: number;
};

type GraceMode = null | 'handoff' | 'confirm';
type GraceReason = 'fetch' | 'import' | 'repair' | 'repair_force' | 'refetch' | 'initial' | 'confirm';

function computeTranslationStats(rows: SentenceItem[], lang: LearningLanguage = 'ru'): TranslationStats {
  const total = rows.length;
  let zh = 0;
  let en = 0;
  let both = 0;
  const zhOnly = lang === 'en';
  for (const s of rows) {
    const hasZh = Boolean(s.text_zh && s.text_zh.trim());
    const hasEn = Boolean(s.text_en && s.text_en.trim());
    if (hasZh) zh += 1;
    if (hasEn) en += 1;
    if (zhOnly ? hasZh : hasZh && hasEn) both += 1;
  }
  return { total, zh, en, both, missingAny: total - both };
}

function isWorkingState(state?: string | null, stage?: string | null): boolean {
  const st = state || '';
  const sg = stage || '';
  return (
    st === 'fetching' ||
    st === 'checking' ||
    (st !== 'ready' && st !== 'failed' && st !== 'cancelled' && ACTIVE_STAGE_SET.has(sg))
  );
}

function isEnhancingState(state?: string | null, stage?: string | null): boolean {
  return state === 'ready' && ENHANCING_STAGE_SET.has(stage || '');
}

function buildStatusSignature(
  stage?: string | null,
  progress?: number | null,
  message?: string | null,
  heartbeatAt?: string | null,
): string {
  return `${stage || ''}|${progress ?? ''}|${message || ''}|${heartbeatAt || ''}`;
}

function formatOffsetSec(ms: number): string {
  if (ms === 0) return '+0.0s';
  const sec = ms / 1000;
  const formatted = Math.abs(ms) % 100 === 0 ? sec.toFixed(1) : sec.toFixed(2);
  return ms > 0 ? `+${formatted}s` : `${formatted}s`;
}

export function computeEffectiveWordLeadMs(
  timingSource: string | undefined,
  wordLeadMs: number,
): number {
  return timingSource === 'estimated' && wordLeadMs > 80
    ? Math.min(wordLeadMs, 80)
    : wordLeadMs;
}

export function resolveWordSeekParams(input: {
  rawStartMs: number;
  sentenceStartMs: number;
  sentenceEndMs?: number;
  subtitleOffsetMs: number;
  wordLeadMs: number;
  timingSource?: string;
}): {
  effectiveLeadMs: number;
  sentenceFloorMs: number | undefined;
  startMs: number;
  highlightAnchorMs: number;
} {
  const { rawStartMs, sentenceStartMs, sentenceEndMs, subtitleOffsetMs, wordLeadMs, timingSource } = input;
  const effectiveLeadMs = computeEffectiveWordLeadMs(timingSource, wordLeadMs);
  const clampedRawStartMs = Math.max(
    sentenceStartMs,
    sentenceEndMs !== undefined && sentenceEndMs >= sentenceStartMs
      ? Math.min(sentenceEndMs, rawStartMs)
      : rawStartMs,
  );
  const sentenceFloorMs = Math.max(0, Math.round(sentenceStartMs + subtitleOffsetMs));
  const startMs = computeWordSeekMs(clampedRawStartMs, subtitleOffsetMs, effectiveLeadMs, sentenceFloorMs);
  const highlightAnchorMs = Math.max(startMs, Math.round(clampedRawStartMs + subtitleOffsetMs));
  return { effectiveLeadMs, sentenceFloorMs, startMs, highlightAnchorMs };
}

export function canPersistPlaybackPosition(input: {
  playerState: PlayerState;
  hasPlayerError: boolean;
  mediaReady: boolean;
}): boolean {
  if (input.hasPlayerError || !input.mediaReady) return false;
  return (
    input.playerState === 'playing' ||
    input.playerState === 'paused' ||
    input.playerState === 'buffering' ||
    input.playerState === 'ended' ||
    input.playerState === 'cued'
  );
}

export function didEnterPlayingState(
  prevState: PlayerState,
  nextState: PlayerState,
): boolean {
  return prevState !== 'playing' && nextState === 'playing';
}

export interface TranscriptRecenterDecisionInput {
  loading: boolean;
  showingPreview: boolean;
  activeSentenceId: number | null;
  autoFollow: boolean;
  userScrolledAway: boolean;
  searchText: string;
  notesOnly: boolean;
  noteId: number | null;
  editingSentenceId: number | null;
  playRecenterSeq: number;
  lastHandledPlayRecenterSeq: number;
  pendingRecenterSentenceId: number | null;
  hasMountedElement: boolean;
}

export interface TranscriptRecenterDecision {
  shouldScroll: boolean;
  mode: 'none' | 'scroll_mounted' | 'jump_virtual';
  nextHandledPlayRecenterSeq: number;
  nextPendingRecenterSentenceId: number | null;
}

export function decideTranscriptRecenter(
  input: TranscriptRecenterDecisionInput,
): TranscriptRecenterDecision {
  const {
    loading,
    showingPreview,
    activeSentenceId,
    autoFollow,
    userScrolledAway,
    searchText,
    notesOnly,
    noteId,
    editingSentenceId,
    playRecenterSeq,
    lastHandledPlayRecenterSeq,
    pendingRecenterSentenceId,
    hasMountedElement,
  } = input;

  if (loading) {
    return {
      shouldScroll: false,
      mode: 'none',
      nextHandledPlayRecenterSeq: lastHandledPlayRecenterSeq,
      nextPendingRecenterSentenceId: pendingRecenterSentenceId,
    };
  }

  const isForcedPlayRecenter = playRecenterSeq !== lastHandledPlayRecenterSeq;
  const nextHandledPlayRecenterSeq = playRecenterSeq;
  const isPendingVirtualRecenter =
    activeSentenceId !== null && pendingRecenterSentenceId === activeSentenceId;

  const blockedByUiState =
    showingPreview ||
    activeSentenceId === null ||
    Boolean(searchText) ||
    notesOnly ||
    noteId !== null ||
    editingSentenceId !== null;

  if (blockedByUiState) {
    return {
      shouldScroll: false,
      mode: 'none',
      nextHandledPlayRecenterSeq,
      nextPendingRecenterSentenceId: null,
    };
  }

  const canNormalFollow = autoFollow && !userScrolledAway;
  const canContinueVirtual = isPendingVirtualRecenter && !userScrolledAway;
  if (!isForcedPlayRecenter && !canNormalFollow && !canContinueVirtual) {
    return {
      shouldScroll: false,
      mode: 'none',
      nextHandledPlayRecenterSeq,
      nextPendingRecenterSentenceId: null,
    };
  }

  if (hasMountedElement) {
    return {
      shouldScroll: true,
      mode: 'scroll_mounted',
      nextHandledPlayRecenterSeq,
      nextPendingRecenterSentenceId: null,
    };
  }

  return {
    shouldScroll: true,
    mode: 'jump_virtual',
    nextHandledPlayRecenterSeq,
    nextPendingRecenterSentenceId: activeSentenceId,
  };
}

export function computeComfortableScrollDelta(
  dy: number,
  elHeight: number,
  viewportHeight: number,
): number | null {
  if (viewportHeight <= 0) return null;
  if (dy < viewportHeight * 0.12 || dy + elHeight > viewportHeight * 0.78) {
    return dy - Math.max(0, (viewportHeight - elHeight) * 0.34);
  }
  return null;
}

export const WorkbenchView: React.FC<WorkbenchViewProps> = ({
  youtubeShelf,
  user,
  catalogTopics = [],
  videoId,
  initialSeekMs,
  languages,
  activeLanguage,
  dark,
  pauseOnLookup,
  splashDocking = false,
  splashLanded = false,
  readiness = null,
  onReadinessChange,
  updateStatus = null,
  onUpdateStatusChange,
  onRevealUpdateBanner,
  onSyncLanguage,
  onToggleDark,
  onBack,
  repairRef,
  onOpenSettings,
  onOpenCorpus,
}) => {
  const todayYmd = useTodayYmd();
  const [video, setVideo] = useState<VideoItem | null>(null);
  const [sentences, setSentences] = useState<SentenceItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  // Split pane width (default 45% left / 55% right)
  const [leftPct, setLeftPct] = useState(42);
  const draggingSplitRef = useRef(false);

  // Player & Sync state
  const playerContainerRef = useRef<HTMLDivElement>(null);
  const parkedAdapter = useRef<PlayerAdapter | null>(null);
  const adapterRef = useRef<PlayerAdapter | null>(null);
  const engineRef = useRef<SubtitleSyncEngine>(new SubtitleSyncEngine());
  const loopResumeTimerRef = useRef<number | null>(null);
  const [localFile, setLocalFile] = useState<File | null>(null);
  const [streamMode, setStreamMode] = useState<StreamMediaMode>('audio');
  const [streamSwitching, setStreamSwitching] = useState(false);
  const [showPublishModal, setShowPublishModal] = useState(false);
  const [isOffline, setIsOffline] = useState(() => typeof navigator !== 'undefined' && !navigator.onLine);
  const [rates, setRates] = useState(RATES);
  const [attempt, setAttempt] = useState(0);
  const [showSavedTranscript, setShowSavedTranscript] = useState(false);
  const [asrPreview, setAsrPreview] = useState<Awaited<ReturnType<typeof api.getPipelineStatus>>['asr_preview']>();
  const [rawLines, setRawLines] = useState(false);
  const rawLinesRef = useRef(false);
  const [readingOptions, setReadingOptions] = useState(false);
  const [drillOptions, setDrillOptions] = useState(false);
  const [success, setSuccess] = useState<{text:string} | null>(null);
  const [notice, setNotice] = useState('');
  const [noteId, setNoteId] = useState<number | null>(null);
  const [noteDraft, setNoteDraft] = useState('');
  const [noteBusy, setNoteBusy] = useState(false);
  const pendingSave = useRef('');
  const loadedId = useRef(0);
  const dataSeq = useRef(0);
  const [lineHeight, setLineHeight] = useState(() => Number(preferences.getItem('slushay_leading')) || 1.6);
  const [notesOnly, setNotesOnly] = useState(false);
  const inspectRef = useRef<HTMLDivElement>(null);
  const [savingFailed, setSavingFailed] = useState(false);

  const [playerState, setPlayerState] = useState<PlayerState>('unstarted');
  const [playerError, setPlayerError] = useState<PlayerErrorInfo | null>(null);
  const [currentTimeMs, setCurrentTimeMs] = useState(0);
  const [durationMs, setDurationMs] = useState(0);
  const [playbackRate, setPlaybackRate] = useState(1);
  const [volume, setVolume] = useState<number>(() => {
    const raw = Number(preferences.getItem('slushay_volume') ?? '80');
    return Number.isFinite(raw) && raw >= 0 && raw <= 100 ? raw : 100;
  });
  const [muted, setMuted] = useState<boolean>(false);
  const [ytReportsMuted, setYtReportsMuted] = useState<boolean>(false);
  const [activeSentenceId, setActiveSentenceId] = useState<number | null>(null);
  const [activeTokenIdx, setActiveTokenIdx] = useState<number>(-1);

  // Listening controls
  const [singleLoop, setSingleLoop] = useState(false);
  const [autoPause, setAutoPause] = useState(false);
  const [repeatTarget, setRepeatTarget] = useState(0); // 0 = ∞
  const [repeatGapMs, setRepeatGapMs] = useState(0);
  const [subtitleOffsetMs, setSubtitleOffsetMs] = useState(0);
  const [leadMs, setLeadMs] = useState(0);
  const [lagMs, setLagMs] = useState(0);
  const [abStartMs, setAbStartMs] = useState<number | null>(null);
  const [abEndMs, setAbEndMs] = useState<number | null>(null);

  // High-frequency sync refs (avoid 60fps whole-page re-renders and stale closures)
  const sentencesById = useMemo(() => new Map(sentences.map((s) => [s.id, s])), [sentences]);
  const sentencesByIdRef = useRef<Map<number, SentenceItem>>(sentencesById);
  sentencesByIdRef.current = sentencesById;
  const playerStateRef = useRef<PlayerState>(playerState);
  playerStateRef.current = playerState;
  const playerErrorRef = useRef<PlayerErrorInfo | null>(playerError);
  playerErrorRef.current = playerError;
  const persistedPositionMsRef = useRef(0);
  const activeSentenceIdRef = useRef<number | null>(activeSentenceId);
  activeSentenceIdRef.current = activeSentenceId;
  const activeTokenIdxRef = useRef<number>(activeTokenIdx);
  activeTokenIdxRef.current = activeTokenIdx;
  const subtitleOffsetMsRef = useRef<number>(subtitleOffsetMs);
  subtitleOffsetMsRef.current = subtitleOffsetMs;
  const liveTimeMsRef = useRef<number>(0);
  const lastUiTimeUpdateRef = useRef<number>(0);
  const durationMsRef = useRef<number>(durationMs);
  durationMsRef.current = durationMs;
  const playbackRateRef = useRef<number>(playbackRate);
  playbackRateRef.current = playbackRate;
  const volumeRef = useRef<number>(volume);
  volumeRef.current = volume;
  const mutedRef = useRef<boolean>(muted);
  mutedRef.current = muted;
  const ytReportsMutedRef = useRef<boolean>(ytReportsMuted);
  ytReportsMutedRef.current = ytReportsMuted;
  const volumeDraggingRef = useRef<boolean>(false);
  const lastVolumeWriteAtRef = useRef<number>(-Infinity);

  // Right pane display settings (5 trilingual/blind modes persisted in localStorage)
  const [searchText, setSearchText] = useState('');
  const [displayMode, setDisplayMode] = useState<DisplayMode>(() => {
    const saved = preferences.getItem('slushay_display_mode');
    if (saved && ['all', 'source_zh', 'source_en', 'source_only', 'blind'].includes(saved)) {
      return saved as DisplayMode;
    }
    return 'all';
  });
  const previousMode = useRef<DisplayMode>(displayMode === 'blind' ? 'source_only' : displayMode);
  useEffect(() => {
    if (displayMode !== 'blind') previousMode.current = displayMode;
  }, [displayMode]);
  const [revealedSentences, setRevealedSentences] = useState<Set<number>>(() => new Set());
  const [collapsedTransIds, setCollapsedTransIds] = useState<Set<number>>(() => new Set());
  const [wordLeadMs, setWordLeadMs] = useState<number>(() => {
    const raw = Number(preferences.getItem('slushay_word_lead_ms') ?? '140');
    return Number.isFinite(raw) && raw >= 0 && raw <= 400 ? raw : 140;
  });
  const [stressMode, setStressMode] = useState<StressMode>(() => {
    const saved = preferences.getItem('slushay_stress_mode');
    return saved === 'off' || saved === 'new_only' || saved === 'reliable' ? saved : 'reliable';
  });
  const [showAmbiguousHint, setShowAmbiguousHint] = useState(() => preferences.getItem('slushay_stress_hint') === '1');
  const [copyWithStress, setCopyWithStress] = useState(() => preferences.getItem('slushay_copy_stress') === '1');
  const [autoFollow, setAutoFollow] = useState(() => preferences.getItem('slushay_follow') !== 'off');
  useEffect(() => { preferences.setItem('slushay_follow', autoFollow ? 'on' : 'off'); }, [autoFollow]);
  const [userScrolledAway, setUserScrolledAway] = useState(false);
  const [playRecenterSeq, setPlayRecenterSeq] = useState(0);
  const lastHandledPlayRecenterSeqRef = useRef(0);
  const pendingRecenterSentenceIdRef = useRef<number | null>(null);
  const [ruFontSize, setRuFontSize] = useState(() => Number(preferences.getItem("slushay_font")) || 21);
  const [showMasteryColors, setShowMasteryColors] = useState(() => preferences.getItem('slushay_word_color') === '1');
  useEffect(() => {
    preferences.setItem('slushay_font', String(ruFontSize));
    preferences.setItem('slushay_leading', String(lineHeight));
    preferences.setItem('slushay_word_color', showMasteryColors ? '1' : '0');
    preferences.setItem('slushay_display_mode', displayMode);
    preferences.setItem('slushay_word_lead_ms', String(wordLeadMs));
    preferences.setItem('slushay_stress_mode', stressMode);
    preferences.setItem('slushay_stress_hint', showAmbiguousHint ? '1' : '0');
    preferences.setItem('slushay_copy_stress', copyWithStress ? '1' : '0');
  }, [ruFontSize, lineHeight, showMasteryColors, displayMode, wordLeadMs, stressMode, showAmbiguousHint, copyWithStress]);

  // Modals & batch translate & pipeline repair menu
  const [showImport, setShowImport] = useState(false);
  const [importTab, setImportTab] = useState<ImportModalTab>('file');
  const openImportModal = useCallback((tab: ImportModalTab = 'file') => {
    setReadingOptions(false);
    setImportTab(tab);
    setShowImport(true);
  }, []);
  const [showInsights, setShowInsights] = useState(false);
  const [showRepairMenu, setShowRepairMenu] = useState(false);
  const [showModelSwitchMenu, setShowModelSwitchMenu] = useState(false);
  const [asrSwitchStatus, setAsrSwitchStatus] = useState<AsrCapabilitiesResponse | null>(null);
  const [switchingModel, setSwitchingModel] = useState(false);
  const modelSwitchMenuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!showModelSwitchMenu) return;
    const onPointerDown = (e: MouseEvent) => {
      if (modelSwitchMenuRef.current && !modelSwitchMenuRef.current.contains(e.target as Node)) {
        setShowModelSwitchMenu(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setShowModelSwitchMenu(false);
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [showModelSwitchMenu]);

  const toggleModelSwitchMenu = useCallback(() => {
    setShowModelSwitchMenu((prev) => {
      const next = !prev;
      if (next) {
        api.getAsrSettings().then(setAsrSwitchStatus).catch(() => {});
      }
      return next;
    });
  }, []);
  const [showUpgradeModal, setShowUpgradeModal] = useState(false);
  const [upgradePreview, setUpgradePreview] = useState<UpgradePreviewResponse | null>(null);
  const [upgradeLoading, setUpgradeLoading] = useState(false);
  const [upgradeApplying, setUpgradeApplying] = useState(false);
  const [upgradeError, setUpgradeError] = useState('');
  const [upgradeResult, setUpgradeResult] = useState<SemanticResegmentResponse | null>(null);
  const [stressReverifying, setStressReverifying] = useState(false);
  const [batchBusy, setBatchBusy] = useState(false);
  const [batchStatus, setBatchStatus] = useState('');
  const [showExportMenu, setShowExportMenu] = useState(false);
  const [exportBusy, setExportBusy] = useState(false);
  const exportMenuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!showExportMenu) return;
    const onPointerDown = (e: MouseEvent) => {
      if (exportMenuRef.current && !exportMenuRef.current.contains(e.target as Node)) {
        setShowExportMenu(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setShowExportMenu(false);
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [showExportMenu]);

  const handleExportCaptions = useCallback(
    async (
      format: 'srt' | 'vtt' | 'txt',
      mode: 'bilingual' | 'source' | 'zh' | 'en',
      label: string,
    ) => {
      if (!video || exportBusy) return;
      setExportBusy(true);
      setShowExportMenu(false);
      try {
        const { blob, filename } = await api.exportCaptions(video.id, format, mode);
        const href = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = href;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
        window.setTimeout(() => URL.revokeObjectURL(href), 1500);
        setNotice(`已导出 ${label}：${filename}`);
      } catch (err) {
        setNotice(err instanceof Error ? err.message : '导出字幕失败，请稍后重试');
      } finally {
        setExportBusy(false);
      }
    },
    [video, exportBusy],
  );

  // Word-level intensive listening drill state & right-click menu
  const [focusedWord, setFocusedWord] = useState<{
    sentenceId: number;
    token: TokenOccurrence;
    sentence: SentenceItem;
  } | null>(null);
  const [wordLoopWindow, setWordLoopWindow] = useState<{
    mode: 'once' | 'loop' | 'context';
    startMs: number;
    endMs: number;
    sentenceId: number;
    tokenId: number;
  } | null>(null);
  const wordLoopRef = useRef<typeof wordLoopWindow>(null);
  wordLoopRef.current = wordLoopWindow;
  const wordSeekCooldownRef = useRef(0);
  const [contextMenu, setContextMenu] = useState<{
    x: number;
    y: number;
    sentence: SentenceItem;
    token: TokenOccurrence;
  } | null>(null);
  const autoRepairedVideoRef = useRef<number>(0);
  const autoRetriedBiliVideoRef = useRef<number | null>(null);
  const prevBiliConfiguredRef = useRef<{ videoId: number | null; configured: boolean | null }>({
    videoId: null,
    configured: null,
  });
  const runRepairRef = useRef<
    ((action: 'auto_repair' | 'refetch_captions' | 'retranscribe' | 'retranslate' | 'align_words' | 'verify_audio', force?: boolean) => Promise<void>) | null
  >(null);
  const [graceMode, setGraceMode] = useState<GraceMode>(null);
  const graceRef = useRef<{
    mode: GraceMode;
    deadline: number;
    enteredAt: number;
    reason: GraceReason;
    initialHeartbeat: string;
  }>({
    mode: null,
    deadline: 0,
    enteredAt: 0,
    reason: 'fetch',
    initialHeartbeat: '',
  });
  const translationStatsRef = useRef<TranslationStats>({ total: 0, zh: 0, en: 0, both: 0, missingAny: 0 });
  const latestVideoRef = useRef<VideoItem | null>(null);
  const lastFullLoadAtRef = useRef(0);
  const lastLoadedStatusSigRef = useRef('');
  const lastCueTimelineSigRef = useRef('');
  const lastSeenTranslatedRef = useRef(-1);
  const prevPhaseRef = useRef<'idle' | 'working' | 'enhancing'>('idle');

  const armGrace = useCallback(
    (mode: Exclude<GraceMode, null>, windowMs: number, reason: GraceReason, initialHeartbeat = '') => {
      const now = Date.now();
      graceRef.current = {
        mode,
        deadline: now + windowMs,
        enteredAt: now,
        reason,
        initialHeartbeat,
      };
      setGraceMode(mode);
    },
    [],
  );

  const clearGrace = useCallback(() => {
    if (graceRef.current.mode !== null) {
      graceRef.current = {
        mode: null,
        deadline: 0,
        enteredAt: 0,
        reason: 'fetch',
        initialHeartbeat: '',
      };
    }
    setGraceMode(null);
  }, []);

  // Inline sentence editor
  const [editingSentenceId, setEditingSentenceId] = useState<number | null>(null);
  const [editDraft, setEditDraft] = useState<EditDraftState>({ text_ru: '', text_zh: '', text_en: '', start_ms: 0, end_ms: 0 });

  // Word / Phrase Inspector & Hover Tooltip
  const [selectedLookup, setSelectedLookup] = useState<{
    mode: 'word' | 'phrase';
    text: string;
    sentence: SentenceItem;
  } | null>(null);
  const [analysis, setAnalysis] = useState<MorphAnalysisResponse | null>(null);
  const [lookupTrans, setLookupTrans] = useState<TranslationResponse | null>(null);
  const [deepExplain, setDeepExplain] = useState<TranslationResponse | null>(null);
  const [compareItems, setCompareItems] = useState<CompareTranslationItem[] | null>(null);
  const [lookupLoading, setLookupLoading] = useState(false);
  const [deepLoading, setDeepLoading] = useState(false);
  const [compareLoading, setCompareLoading] = useState(false);
  const [savedNotice, setSavedNotice] = useState('');
  const lookupSeqRef = useRef(0);

  // Hover quick tooltip (300ms debounce, local/free cached dictionary — zero paid AI)
  const hoverTimerRef = useRef<number | null>(null);
  const hoverSeqRef = useRef(0);
  const hoverGlossCacheRef = useRef<Map<string, { zh: string; en: string }>>(new Map());
  const [hoverTip, setHoverTip] = useState<{
    word: string;
    lemma: string;
    zh: string;
    en: string;
    loading?: boolean;
    startMs?: number | null;
    timingSource?: string;
    x: number;
    y: number;
    above: boolean;
  } | null>(null);

  const subtitleListRef = useRef<HTMLDivElement>(null);
  const sentenceElMap = useRef<Map<number, HTMLDivElement>>(new Map());
  const rowHeightsRef = useRef<Map<number, number>>(new Map());
  const rowHeightTimerRef = useRef<number | null>(null);
  const scrollRafRef = useRef<number | null>(null);
  const [rowHeightVersion, setRowHeightVersion] = useState(0);
  const [transcriptScrollTop, setTranscriptScrollTop] = useState(0);
  const [transcriptViewportH, setTranscriptViewportH] = useState(720);
  const transcriptViewportHRef = useRef(720);
  transcriptViewportHRef.current = transcriptViewportH;
  const dismissHover = useCallback(() => {
    if (hoverTimerRef.current) window.clearTimeout(hoverTimerRef.current);
    hoverSeqRef.current += 1;
    setHoverTip(null);
  }, []);
  useEffect(() => () => {
    if (hoverTimerRef.current) window.clearTimeout(hoverTimerRef.current);
    if (rowHeightTimerRef.current) window.clearTimeout(rowHeightTimerRef.current);
    if (scrollRafRef.current !== null) window.cancelAnimationFrame(scrollRafRef.current);
    hoverSeqRef.current += 1;
  }, []);

  const commitActiveHighlight = useCallback((cueId: number | null, tMs: number, offsetMs: number) => {
    if (activeSentenceIdRef.current !== cueId) {
      activeSentenceIdRef.current = cueId;
      setActiveSentenceId(cueId);
    }
    let nextTokIdx = -1;
    if (cueId !== null) {
      const s = sentencesByIdRef.current.get(cueId);
      if (s) {
        nextTokIdx = findActiveTokenIndex(s.tokens, tMs - offsetMs, {
          startMs: s.start_ms,
          endMs: s.end_ms,
        });
      }
    }
    if (activeTokenIdxRef.current !== nextTokIdx) {
      activeTokenIdxRef.current = nextTokIdx;
      setActiveTokenIdx(nextTokIdx);
    }
  }, []);

  const loadData = useCallback(async (silent = false) => {
    const seq = ++dataSeq.current;
    if (!silent) setLoading(true);
    setError('');
    try {
      const data = await api.getVideo(videoId, !rawLinesRef.current);
      if (seq !== dataSeq.current) return;
      const resolvedLang: LearningLanguage = data.video.language_code || activeLanguage;
      const stats = computeTranslationStats(data.sentences, resolvedLang);
      translationStatsRef.current = stats;
      latestVideoRef.current = data.video;
      lastFullLoadAtRef.current = Date.now();
      lastLoadedStatusSigRef.current = buildStatusSignature(
        data.video.pipeline_stage,
        data.video.pipeline_progress,
        data.video.caption_message,
        data.video.caption_heartbeat_at,
      );
      setVideo(data.video);
      setSentences(data.sentences);
      if (data.video.language_code) {
        onSyncLanguage(data.video.language_code);
      }
      const inferredDur = data.video.duration_ms || data.sentences.at(-1)?.end_ms || 0;
      if (silent && inferredDur > 0) setDurationMs(prev => prev || inferredDur);
      if (!silent) {
        loadedId.current = data.video.id;
        const initOffset = data.video.subtitle_offset_ms || 0;
        const initRate = data.video.playback_rate || 1;
        const initDur = inferredDur;
        const initPos = initialSeekMs ?? data.video.last_position_ms ?? 0;
        persistedPositionMsRef.current = Math.max(0, Math.round(data.video.last_position_ms ?? 0));
        subtitleOffsetMsRef.current = initOffset;
        playbackRateRef.current = initRate;
        durationMsRef.current = initDur;
        liveTimeMsRef.current = initPos;
        setSubtitleOffsetMs(initOffset);
        setLeadMs(data.video.lead_ms || 0);
        setLagMs(data.video.lag_ms || 0);
        setPlaybackRate(initRate);
        setDurationMs(initDur);
        setCurrentTimeMs(initPos);

        lastSeenTranslatedRef.current = stats.both;
        if (isWorkingState(data.video.caption_state, data.video.pipeline_stage)) {
          prevPhaseRef.current = 'working';
          autoRepairedVideoRef.current = data.video.id;
          clearGrace();
        } else if (isEnhancingState(data.video.caption_state, data.video.pipeline_stage)) {
          prevPhaseRef.current = 'enhancing';
          autoRepairedVideoRef.current = data.video.id;
          clearGrace();
        } else {
          prevPhaseRef.current = 'idle';
          const stageVal = data.video.pipeline_stage || '';
          const recentTs = Date.parse(data.video.caption_heartbeat_at || data.video.caption_started_at || '');
          const isVeryRecent = Number.isFinite(recentTs) && Date.now() - recentTs >= -5000 && Date.now() - recentTs <= 20000;
          if (
            data.video.channel !== 'Слушай Built-in Fixture' &&
            data.video.caption_state === 'ready' &&
            (stageVal === 'READY' || !stageVal) &&
            stats.total > 0 &&
            stats.missingAny > 0 &&
            isVeryRecent
          ) {
            armGrace('handoff', 6000, 'initial', data.video.caption_heartbeat_at || '');
          } else {
            clearGrace();
          }
        }
      } else if (isWorkingState(data.video.caption_state, data.video.pipeline_stage)) {
        prevPhaseRef.current = 'working';
        autoRepairedVideoRef.current = data.video.id;
      } else if (isEnhancingState(data.video.caption_state, data.video.pipeline_stage)) {
        prevPhaseRef.current = 'enhancing';
        autoRepairedVideoRef.current = data.video.id;
      } else if (
        graceRef.current.mode === null &&
        data.video.caption_state === 'ready' &&
        stats.total > 0 &&
        stats.missingAny > 0
      ) {
        // Guard against silent reload catching a brief READY transition right after fetching or translating.
        if (prevPhaseRef.current === 'working') {
          armGrace('handoff', 10000, 'fetch', data.video.caption_heartbeat_at || '');
          prevPhaseRef.current = 'idle';
        } else if (prevPhaseRef.current === 'enhancing') {
          armGrace('confirm', 4000, 'confirm', data.video.caption_heartbeat_at || '');
          prevPhaseRef.current = 'idle';
        }
      }
      sentencesByIdRef.current = new Map(data.sentences.map((s) => [s.id, s]));
      const nextTimelineSig = data.sentences
        .map((s) => `${s.id}:${s.start_ms}:${s.end_ms}:${s.follow_end_ms ?? ''}`)
        .join('|');
      if (!silent || nextTimelineSig !== lastCueTimelineSigRef.current) {
        lastCueTimelineSigRef.current = nextTimelineSig;
        engineRef.current.setCues(
          data.sentences.map((s) => ({ id: s.id, start_ms: s.start_ms, end_ms: s.end_ms, follow_end_ms: s.follow_end_ms })),
        );
      }
      const loadedTick = engineRef.current.tick(liveTimeMsRef.current, false, Date.now());
      commitActiveHighlight(loadedTick.activeCueId, liveTimeMsRef.current, subtitleOffsetMsRef.current);
    } catch (err) {
      if (seq !== dataSeq.current) return;
      (silent ? setNotice : setError)(err instanceof Error ? err.message : '加载视频失败');
    } finally {
      if (seq === dataSeq.current) setLoading(false);
    }
  }, [videoId, initialSeekMs, armGrace, clearGrace, commitActiveHighlight]);

  useEffect(() => {
    setAsrPreview(undefined);
    setShowSavedTranscript(false);
    rawLinesRef.current = false;
    setRawLines(false);
    rowHeightsRef.current.clear();
    pendingRecenterSentenceIdRef.current = null;
    setTranscriptScrollTop(0);
    setRowHeightVersion((v) => v + 1);
    clearGrace();
    prevPhaseRef.current = 'idle';
    lastSeenTranslatedRef.current = -1;
    lastFullLoadAtRef.current = 0;
    lastLoadedStatusSigRef.current = '';
    loadData();
    const refresh = () => { void loadData(true); };
    window.addEventListener('slushay:notes', refresh);
    return () => {
      dataSeq.current++;
      window.removeEventListener('slushay:notes', refresh);
    };
  }, [loadData, clearGrace]);

  const syncFrame = useCallback(
    (opts?: {
      forceUiTime?: boolean;
      overrideTimeMs?: number;
      overrideOffsetMs?: number;
      resetAnchor?: boolean;
    }) => {
      const adapter = adapterRef.current;
      const nowPerf = typeof performance !== 'undefined' ? performance.now() : Date.now();
      const nowWall = Date.now();
      const isPlaying = playerStateRef.current === 'playing';
      const offsetMs = opts?.overrideOffsetMs ?? subtitleOffsetMsRef.current;

      if (opts?.resetAnchor) {
        adapter?.resetClockAnchor?.();
      }

      const tMs =
        opts?.overrideTimeMs !== undefined
          ? opts.overrideTimeMs
          : adapter && !['unstarted', 'error'].includes(playerStateRef.current)
            ? adapter.getCurrentTime()
            : liveTimeMsRef.current;
      liveTimeMsRef.current = tMs;

      if (opts?.forceUiTime || !isPlaying || nowPerf - lastUiTimeUpdateRef.current >= 100) {
        lastUiTimeUpdateRef.current = nowPerf;
        setCurrentTimeMs((prev) => (prev === tMs ? prev : tMs));
      }

      if (adapter) {
        const dMs = adapter.getDuration();
        if (dMs > 0 && dMs !== durationMsRef.current) {
          durationMsRef.current = dMs;
          setDurationMs(dMs);
        }

        if (isPlaying) {
          const volumeSettled = !volumeDraggingRef.current && nowPerf - lastVolumeWriteAtRef.current >= 700;
          if (volumeSettled) {
            const nextMuted = adapter.isMuted();
            if (nextMuted !== ytReportsMutedRef.current) {
              ytReportsMutedRef.current = nextMuted;
              setYtReportsMuted(nextMuted);
            }
            if (nextMuted !== mutedRef.current) {
              mutedRef.current = nextMuted;
              setMuted(nextMuted);
            }
            const nextVol = adapter.getVolume();
            if (nextVol !== volumeRef.current) {
              volumeRef.current = nextVol;
              setVolume(nextVol);
            }
          }
          const nextRate = adapter.getPlaybackRate();
          if (Number.isFinite(nextRate) && nextRate > 0 && nextRate !== playbackRateRef.current) {
            playbackRateRef.current = nextRate;
            setPlaybackRate(nextRate);
          }
        }
      }

      // Word-level bounded playback / loop guard
      const wl = wordLoopRef.current;
      if (wl && isPlaying && adapter) {
        if (tMs >= wl.endMs - 30 && nowWall - wordSeekCooldownRef.current > 240) {
          wordSeekCooldownRef.current = nowWall;
          if (wl.mode === 'loop') {
            adapter.seek(wl.startMs);
            liveTimeMsRef.current = wl.startMs;
            lastUiTimeUpdateRef.current = nowPerf;
            setCurrentTimeMs(wl.startMs);
            commitActiveHighlight(wl.sentenceId, wl.startMs, offsetMs);
            return;
          } else {
            engineRef.current.markPaused('auto_sentence');
            adapter.pause();
            setWordLoopWindow(null);
            commitActiveHighlight(wl.sentenceId, tMs, offsetMs);
            return;
          }
        }
      }

      const action = engineRef.current.tick(tMs, isPlaying, nowWall);
      commitActiveHighlight(action.activeCueId, tMs, offsetMs);

      if (adapter) {
        if (action.command === 'seek' && action.seekToMs !== undefined) {
          adapter.seek(action.seekToMs);
          adapter.resetClockAnchor?.();
          liveTimeMsRef.current = action.seekToMs;
          lastUiTimeUpdateRef.current = nowPerf;
          setCurrentTimeMs(action.seekToMs);
          const settled = engineRef.current.tick(action.seekToMs, false, nowWall);
          commitActiveHighlight(settled.activeCueId, action.seekToMs, offsetMs);
        } else if (action.command === 'pause') {
          adapter.pause();
          if (action.delayResumeMs && action.seekToMs !== undefined) {
            const gen = engineRef.current.getGeneration();
            const seekTarget = action.seekToMs;
            if (loopResumeTimerRef.current) window.clearTimeout(loopResumeTimerRef.current);
            loopResumeTimerRef.current = window.setTimeout(() => {
              if (
                engineRef.current.getGeneration() === gen &&
                engineRef.current.canAutoResumeFrom('loop_gap')
              ) {
                adapter.seek(seekTarget);
                adapter.play();
              }
            }, action.delayResumeMs);
          }
        }
      }
    },
    [commitActiveHighlight],
  );
  const syncFrameRef = useRef(syncFrame);
  syncFrameRef.current = syncFrame;

  const recenterTranscriptOnPlay = useCallback(() => {
    setUserScrolledAway(false);
    if (activeSentenceIdRef.current === null) {
      syncFrameRef.current({ forceUiTime: true, resetAnchor: true });
    }
    setPlayRecenterSeq((seq) => seq + 1);
  }, []);
  const recenterTranscriptOnPlayRef = useRef(recenterTranscriptOnPlay);
  recenterTranscriptOnPlayRef.current = recenterTranscriptOnPlay;

  const adjustSubtitleOffset = useCallback(
    (nextOffsetMs: number) => {
      const rounded = Math.round(nextOffsetMs);
      subtitleOffsetMsRef.current = rounded;
      setSubtitleOffsetMs(rounded);
      engineRef.current.updateConfig({ subtitleOffsetMs: rounded });
      syncFrame({ forceUiTime: true, overrideOffsetMs: rounded, resetAnchor: true });
    },
    [syncFrame],
  );

  const handleChangePlaybackRate = useCallback(
    (nextRate: number) => {
      if (!Number.isFinite(nextRate) || nextRate <= 0) return;
      playbackRateRef.current = nextRate;
      setPlaybackRate(nextRate);
      adapterRef.current?.setPlaybackRate(nextRate);
      syncFrame({ forceUiTime: true, resetAnchor: true });
    },
    [syncFrame],
  );

  // Sync engine config updates & immediately re-evaluate active sentence/token
  useEffect(() => {
    engineRef.current.updateConfig({
      subtitleOffsetMs,
      leadMs,
      lagMs,
      loopTailMs: 150,
      singleLoop,
      autoPause,
      repeatTarget,
      repeatGapMs,
      abStartMs,
      abEndMs,
    });
    const tMs =
      adapterRef.current && !['unstarted', 'error'].includes(playerStateRef.current)
        ? adapterRef.current.getCurrentTime()
        : liveTimeMsRef.current;
    const action = engineRef.current.tick(tMs, false, Date.now());
    commitActiveHighlight(action.activeCueId, tMs, subtitleOffsetMs);
  }, [
    subtitleOffsetMs,
    leadMs,
    lagMs,
    singleLoop,
    autoPause,
    repeatTarget,
    repeatGapMs,
    abStartMs,
    abEndMs,
    sentences,
    commitActiveHighlight,
  ]);

  useEffect(() => {
    const goOnline = () => setIsOffline(false);
    const goOffline = () => setIsOffline(true);
    window.addEventListener('online', goOnline);
    window.addEventListener('offline', goOffline);
    return () => {
      window.removeEventListener('online', goOnline);
      window.removeEventListener('offline', goOffline);
    };
  }, []);

  const [ytStreamFallbackVideoId, setYtStreamFallbackVideoId] = useState<number | null>(null);
  const ytStreamFallbackRef = useRef<number | null>(null);
  ytStreamFallbackRef.current = ytStreamFallbackVideoId;

  useEffect(() => {
    setYtStreamFallbackVideoId(null);
  }, [videoId]);

  const isYouTubeFallbackStream = Boolean(
    video &&
      (!video.source_platform || video.source_platform === 'youtube') &&
      ytStreamFallbackVideoId === video.id,
  );
  const isStreamHosted = Boolean(
    video &&
      video.channel !== 'Слушай Built-in Fixture' &&
      (video.media_audio_key ||
        video.media_video_key ||
        isYouTubeFallbackStream ||
        (video.source_platform && video.source_platform !== 'youtube')),
  );
  const isReadOnlyContent = Boolean(video?.read_only_content);
  const isAdmin = user?.role === 'admin';
  const canSwitchAudioVideo = Boolean(
    isStreamHosted &&
      !localFile &&
      (Boolean(video?.media_audio_key && video?.media_video_key) ||
        isYouTubeFallbackStream ||
        ['bilibili', 'podcast', 'generic', 'direct'].includes(video?.source_platform || '')),
  );

  const handleSwitchStreamMode = useCallback(async () => {
    const adapter = adapterRef.current;
    if (!(adapter instanceof StreamMediaAdapter) || streamSwitching) return;
    const nextMode: StreamMediaMode = streamMode === 'video' ? 'audio' : 'video';
    setStreamSwitching(true);
    try {
      await adapter.switchMode(nextMode);
      const actualMode = adapter.getMode();
      setStreamMode(actualMode);
      if (nextMode === 'video' && actualMode !== 'video') {
        setNotice('当前课程暂无可用视频画面，已保持省流音频模式');
      }
    } catch {
      setStreamMode(adapter.getMode());
      setNotice(nextMode === 'video' ? '当前课程暂无视频画面，已保持省流音频模式' : '切换音画模式失败，请稍后重试');
    } finally {
      setStreamSwitching(false);
    }
  }, [streamMode, streamSwitching]);

  // Mount YouTubeAdapter / LocalMediaAdapter / StreamMediaAdapter when video loads
  useEffect(() => {
    if (!video || !playerContainerRef.current) return;
    const useStream = !localFile && isStreamHosted;
    const preferVideo = Boolean(
      video.media_video_key ||
        isYouTubeFallbackStream ||
        video.source_platform === 'bilibili',
    );
    const initialMode: StreamMediaMode = preferVideo ? 'video' : 'audio';
    if (useStream) setStreamMode(initialMode);

    const source = localFile ? URL.createObjectURL(localFile) : video.youtube_id;
    if (localFile || useStream) youtubeShelf.clear();
    const restored = !localFile && !useStream
      ? youtubeShelf.take(`${video.id}:${source}`, playerContainerRef.current)
      : undefined;
    const adapter: PlayerAdapter = localFile
      ? new LocalMediaAdapter(playerContainerRef.current)
      : useStream
        ? new StreamMediaAdapter(playerContainerRef.current, {
            videoId: video.id,
            title: video.title,
            channel: video.channel,
            coverUrl: video.cover_url || video.thumbnail_url,
            initialMode,
            resolveMedia: (mode) => api.resolveVideoMedia(video.id, mode),
            onModeChange: (m) => setStreamMode(m),
            onDowngrade: (reason) => setNotice(reason),
          })
        : restored ?? new YouTubeAdapter(playerContainerRef.current);
    playerStateRef.current = 'unstarted';
    setPlayerState('unstarted');
    engineRef.current.onUserSeek();
    adapterRef.current = adapter;
    setPlayerError(null);

    const unsub = adapter.onStateChange((st, err) => {
      const prevPlayerState = playerStateRef.current;
      playerStateRef.current = st;
      setPlayerState(st);
      if (st === 'playing' || st === 'cued') setPlayerError(null);
      if (st === 'playing') {
        engineRef.current.markPlaying();
        if (!useStream && !localFile && video.embed_status === 'blocked') {
          api.updateVideo(video.id, { embed_status: 'ok' }).catch(() => {});
          setVideo((prev) => (prev && prev.id === video.id ? { ...prev, embed_status: 'ok' } : prev));
        }
      } else if (st === 'paused') {
        if (engineRef.current.getPauseReason() === 'none') {
          engineRef.current.markPaused('user');
        }
      }
      if (err) {
        const isYtPlatform = !video.source_platform || video.source_platform === 'youtube';
        if (useStream && isYtPlatform) youtubeShelf.noteRestriction(err.message);
        const shouldAutoFallbackToStream =
          !useStream &&
          !localFile &&
          isYtPlatform &&
          video.channel !== 'Слушай Built-in Fixture' &&
          ytStreamFallbackRef.current !== video.id &&
          youtubeShelf.canAutoFallback(err.code, latestVideoRef.current?.caption_error_code ?? video.caption_error_code);
        // The same iframe code can represent a session challenge or a video
        // restriction. Do not persist a session error as a property of the lesson.
        if (shouldAutoFallbackToStream) {
          setNotice('YouTube 播放器连接失败，正在尝试本地直连播放…');
          ytStreamFallbackRef.current = video.id;
          setYtStreamFallbackVideoId(video.id);
          return;
        }
        setPlayerError(err);
      }
      if (st === 'playing' || st === 'paused' || st === 'buffering' || st === 'ended' || st === 'cued') {
        syncFrameRef.current({ forceUiTime: true, resetAnchor: true });
      }
      if (didEnterPlayingState(prevPlayerState, st)) {
        recenterTranscriptOnPlayRef.current();
      }
    });

    const unsubRate = adapter.onRateChange?.((nextRate) => {
      if (Number.isFinite(nextRate) && nextRate > 0) {
        if (playbackRateRef.current !== nextRate) {
          playbackRateRef.current = nextRate;
          setPlaybackRate(nextRate);
        }
        syncFrameRef.current({ forceUiTime: true, resetAnchor: true });
      }
    });

    const unsubSeek = adapter.onSeek?.((seekMs) => {
      engineRef.current.onUserSeek();
      syncFrameRef.current({ forceUiTime: true, overrideTimeMs: seekMs, resetAnchor: true });
    });

    const startPos = liveTimeMsRef.current || currentTimeMs;
    const loading = restored ? Promise.resolve(restored.resumePaused(startPos)) : adapter.load(source, startPos);
    loading.then(() => {
      if (adapterRef.current !== adapter || playerStateRef.current === 'error') return;
      setRates(adapter.getAvailablePlaybackRates());
      if (adapter.getDuration() > 0) setDurationMs(adapter.getDuration());
      if (restored || playbackRateRef.current !== 1) adapter.setPlaybackRate(playbackRateRef.current);
      adapter.setVolume(volumeRef.current);
      if (mutedRef.current || volumeRef.current === 0) adapter.mute();
      else adapter.unMute();
      syncFrameRef.current({ forceUiTime: true, resetAnchor: true });
    }).catch((err: unknown) => {
      if (adapterRef.current === adapter) {
        const detail = err instanceof Error && err.message && err.message !== 'media load error'
          ? err.message
          : '媒体加载失败，请检查文件或网络。';
        setPlayerError({code: -1, message: detail, embedBlocked: false});
        playerStateRef.current = 'error';
        setPlayerState('error');
      }
    });

    return () => {
      unsub();
      unsubRate?.();
      unsubSeek?.();
      if (parkedAdapter.current !== adapter) adapter.destroy();
      if (localFile) URL.revokeObjectURL(source);
      adapterRef.current = null;
      if (loopResumeTimerRef.current) window.clearTimeout(loopResumeTimerRef.current);
    };
  }, [video?.id, video?.youtube_id, video?.media_audio_key, video?.media_video_key, video?.source_platform, localFile, isStreamHosted, isYouTubeFallbackStream, attempt, youtubeShelf]);

  // 60fps requestAnimationFrame sync while playing; low-frequency fallback when paused/buffering/ended
  useEffect(() => {
    if (['unstarted', 'error'].includes(playerState) || (playerState === 'cued' && !localFile && !isStreamHosted)) return;

    if (playerState === 'playing') {
      let rafId = 0;
      let alive = true;
      const loop = () => {
        if (!alive) return;
        syncFrame();
        rafId = window.requestAnimationFrame(loop);
      };
      syncFrame({ forceUiTime: true });
      rafId = window.requestAnimationFrame(loop);
      return () => {
        alive = false;
        window.cancelAnimationFrame(rafId);
      };
    }

    syncFrame({ forceUiTime: true });
    const timer = window.setInterval(() => {
      syncFrame();
    }, 250);
    return () => window.clearInterval(timer);
  }, [playerState, localFile, isStreamHosted, syncFrame]);

  // Maintain a small pending patch and flush even when the clock never stops advancing.
  const flush = useCallback(async () => {
    const body = pendingSave.current;
    if (!body || loadedId.current !== videoId) return;
    pendingSave.current = '';
    try {
      await api.saveProgress(videoId, body);
      setSavingFailed(false);
    } catch {
      if (!pendingSave.current) pendingSave.current = body;
      setSavingFailed(true);
    }
  }, [videoId]);

  const returnToLibrary = async () => {
    await flush();
    const adapter = adapterRef.current;
    if (video && adapter instanceof YouTubeAdapter &&
        youtubeShelf.store(`${video.id}:${video.youtube_id}`, adapter)) {
      parkedAdapter.current = adapter;
    }
    onBack();
  };

  const isMediaPlayable = useCallback(() => {
    return canPersistPlaybackPosition({
      playerState: playerStateRef.current,
      hasPlayerError: Boolean(playerErrorRef.current),
      mediaReady: adapterRef.current?.isMediaReady?.() ?? false,
    });
  }, []);

  useEffect(() => {
    if (!video?.id || loadedId.current !== videoId) return;
    if (
      canPersistPlaybackPosition({
        playerState,
        hasPlayerError: Boolean(playerError),
        mediaReady: adapterRef.current?.isMediaReady?.() ?? false,
      })
    ) {
      persistedPositionMsRef.current = Math.max(0, Math.round(currentTimeMs));
    }
    pendingSave.current = JSON.stringify({
      last_position_ms: persistedPositionMsRef.current, subtitle_offset_ms: subtitleOffsetMs,
      playback_rate: playbackRate, lead_ms: leadMs, lag_ms: lagMs,
      ...(durationMs > 0 ? { duration_ms: Math.round(durationMs) } : {}),
    });
  }, [video?.id, videoId, currentTimeMs, durationMs, subtitleOffsetMs, playbackRate, leadMs, lagMs, playerState, playerError]);

  useEffect(() => {
    const timer = window.setInterval(flush, 4000);
    const onHide = () => { if (document.hidden) void flush(); };
    document.addEventListener('visibilitychange', onHide);
    window.addEventListener('pagehide', flush);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', onHide);
      window.removeEventListener('pagehide', flush);
      void flush();
    };
  }, [flush]);
  useEffect(() => {
    if (playerState === 'paused' || playerState === 'ended') void flush();
  }, [playerState, flush]);

  useEffect(() => {
    if (['unstarted', 'cued', 'error'].includes(playerState)) {
      const tMs = liveTimeMsRef.current;
      const cueId = engineRef.current.tick(tMs, false).activeCueId;
      commitActiveHighlight(cueId, tMs, subtitleOffsetMs);
    }
  }, [currentTimeMs, sentences, subtitleOffsetMs, playerState, commitActiveHighlight]);

  useEffect(() => {
    if (loading) return;
    const el = subtitleListRef.current;
    if (!el) return;
    const updateH = () => {
      const h = el.clientHeight;
      if (h > 0 && Math.abs(h - transcriptViewportHRef.current) >= 16) {
        transcriptViewportHRef.current = h;
        setTranscriptViewportH(h);
      }
    };
    updateH();
    if (typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(updateH);
    ro.observe(el);
    return () => ro.disconnect();
  }, [loading]);

  useEffect(() => {
    setTranscriptScrollTop(0);
    if (subtitleListRef.current) {
      subtitleListRef.current.scrollTop = 0;
    }
  }, [searchText, notesOnly]);

  // Resizable split pane drag handlers
  useEffect(() => {
    const onMove = (e: MouseEvent) => {
      if (!draggingSplitRef.current) return;
      const fromRight = document.documentElement.dataset.edition === 'print';
      const pct = (fromRight ? 1 - e.clientX / window.innerWidth : e.clientX / window.innerWidth) * 100;
      setLeftPct(Math.max(28, Math.min(65, pct)));
    };
    const onUp = () => {
      draggingSplitRef.current = false;
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
    return () => {
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
  }, []);

  // Transport helpers
  const togglePlay = useCallback(() => {
    const adapter = adapterRef.current;
    if (!adapter) return;
    if (playerState === 'playing') {
      engineRef.current.markPaused('user');
      adapter.pause();
    } else {
      engineRef.current.markPlaying();
      adapter.play();
      recenterTranscriptOnPlay();
    }
  }, [playerState, localFile, recenterTranscriptOnPlay]);

  const seekToSentence = useCallback(
    (s: SentenceItem, playImmediately = true) => {
      const adapter = adapterRef.current;
      const { startMs } = engineRef.current.getCueWindow(s);
      const playable = isMediaPlayable();
      engineRef.current.onUserSeek();
      engineRef.current.lockCue(s.id);
      if (playable) {
        liveTimeMsRef.current = startMs;
        persistedPositionMsRef.current = Math.max(0, Math.round(startMs));
        lastUiTimeUpdateRef.current = typeof performance !== 'undefined' ? performance.now() : Date.now();
        setCurrentTimeMs(startMs);
      }
      commitActiveHighlight(s.id, startMs, subtitleOffsetMsRef.current);
      if (adapter && !playerErrorRef.current && (playable || playerStateRef.current === 'unstarted' || playerStateRef.current === 'cued')) {
        adapter.seek(startMs);
        if (playImmediately) {
          engineRef.current.markPlaying();
          adapter.play();
        }
      }
    },
    [commitActiveHighlight, isMediaPlayable],
  );

  const seekToMs = useCallback(
    (time: number) => {
      const ms = Math.max(0, Math.min(durationMsRef.current || Infinity, Math.round(time)));
      const playable = isMediaPlayable();
      engineRef.current.onUserSeek();
      if (!playable) {
        if (adapterRef.current && !playerErrorRef.current && (playerStateRef.current === 'unstarted' || playerStateRef.current === 'cued')) {
          adapterRef.current.seek(ms);
        }
        return;
      }
      persistedPositionMsRef.current = ms;
      adapterRef.current?.seek(ms);
      syncFrame({ forceUiTime: true, overrideTimeMs: ms });
    },
    [syncFrame, isMediaPlayable],
  );

  const activeIndex = useMemo(
    () => sentences.findIndex((s) => s.id === activeSentenceId),
    [sentences, activeSentenceId],
  );

  const playPrev = useCallback(() => {
    if (sentences.length === 0) return;
    const idx = activeIndex > 0 ? activeIndex - 1 : 0;
    seekToSentence(sentences[idx], true);
  }, [sentences, activeIndex, seekToSentence]);

  const playNext = useCallback(() => {
    if (sentences.length === 0) return;
    const idx = Math.min(activeIndex + 1, sentences.length - 1);
    seekToSentence(sentences[idx], true);
  }, [sentences, activeIndex, seekToSentence]);

  const replayCurrent = useCallback(() => {
    if (sentences.length === 0) return;
    const target = sentences[activeIndex >= 0 ? activeIndex : 0];
    seekToSentence(target, true);
  }, [sentences, activeIndex, seekToSentence]);

  const handleVolumeChange = useCallback((nextVol: number) => {
    const clamped = Math.max(0, Math.min(100, Math.round(nextVol)));
    const isZero = clamped === 0;
    lastVolumeWriteAtRef.current = performance.now();
    volumeRef.current = clamped;
    mutedRef.current = isZero;
    ytReportsMutedRef.current = isZero;
    setVolume(clamped);
    preferences.setItem('slushay_volume', String(clamped));
    setMuted(isZero);
    setYtReportsMuted(isZero);
    adapterRef.current?.setVolume(clamped);
  }, []);

  const toggleMute = useCallback(() => {
    lastVolumeWriteAtRef.current = performance.now();
    const currentlyMuted = mutedRef.current || volumeRef.current === 0;
    if (currentlyMuted) {
      const restoreVol = volumeRef.current > 0 ? volumeRef.current : 80;
      volumeRef.current = restoreVol;
      mutedRef.current = false;
      ytReportsMutedRef.current = false;
      setVolume(restoreVol);
      preferences.setItem('slushay_volume', String(restoreVol));
      setMuted(false);
      setYtReportsMuted(false);
      adapterRef.current?.setVolume(restoreVol);
      adapterRef.current?.unMute();
    } else {
      mutedRef.current = true;
      ytReportsMutedRef.current = true;
      setMuted(true);
      setYtReportsMuted(true);
      adapterRef.current?.mute();
    }
  }, []);

  // Keyboard shortcuts (disabled when typing in inputs)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (e.altKey || e.metaKey || e.ctrlKey || e.defaultPrevented ||
          document.querySelector('dialog[open], [role="dialog"], [aria-modal="true"]') ||
          (e.target as HTMLElement)?.isContentEditable || ((tag === 'BUTTON' || tag === 'SUMMARY') && e.code === 'Space')) return;
      if (tag === 'VIDEO' || tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      if (e.code === 'Space') {
        e.preventDefault();
        togglePlay();
      } else if (e.key === 'a' || e.key === 'ArrowLeft') {
        e.preventDefault();
        playPrev();
      } else if (e.key === 'd' || e.key === 'ArrowRight') {
        e.preventDefault();
        playNext();
      } else if (e.key === 'r' || e.key === 'R') {
        e.preventDefault();
        replayCurrent();
      } else if (e.key === 'l' || e.key === 'L') {
        setSingleLoop((v) => !v);
      } else if (e.key === 'p' || e.key === 'P') {
        setAutoPause((v) => !v);
      } else if (e.key === 'm' || e.key === 'M') {
        toggleMute();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [togglePlay, playPrev, playNext, replayCurrent, toggleMute]);

  // Word click & phrase selection lookup
  const openLookup = useCallback(
    async (mode: 'word' | 'phrase', text: string, sentence: SentenceItem, silentPlay = false) => {
      const trimmed = text.replace(/\u0301/g, '').trim();
      if (!trimmed) return;

      dismissHover();
      setAnalysis(null);
      setLookupTrans(null);
      setDeepLoading(false);
      setCompareLoading(false);
      if (!silentPlay && pauseOnLookup && playerState === 'playing' && adapterRef.current) {
        engineRef.current.markPaused('lookup');
        adapterRef.current.pause();
      }

      const seq = ++lookupSeqRef.current;
      setSelectedLookup({ mode, text: trimmed, sentence });
      setDeepExplain(null);
      setCompareItems(null);
      setSavedNotice('');
      setLookupLoading(true);

      const idx = sentences.findIndex((s) => s.id === sentence.id);
      const before = idx > 0 ? sentences[idx - 1].text_ru : '';
      const after = idx >= 0 && idx + 1 < sentences.length ? sentences[idx + 1].text_ru : '';

      try {
        const vLang = video?.language_code || activeLanguage;
        // Decouple local morphology analysis (~10ms) from translation so headword, stress,
        // grammar tags, paradigm table, and local dictionary glosses render immediately.
        const morphPromise =
          mode === 'word'
            ? api
                .analyzeWord(trimmed, sentence.text_ru, true, vLang)
                .then((val) => {
                  if (lookupSeqRef.current === seq) setAnalysis(val);
                  return val;
                })
                .catch(() => null)
            : Promise.resolve(null);

        const transPromise = api
          .translate({
            text: trimmed,
            source_lang: vLang,
            translation_type: mode,
            context_before: before,
            context_after: after,
            sentence_text: sentence.text_ru,
            allow_mock: true,
          })
          .then((val) => {
            if (lookupSeqRef.current === seq) setLookupTrans(val);
            return val;
          })
          .catch(() => {
            if (lookupSeqRef.current === seq) {
              setNotice('翻译服务不可用，已保留本地分析结果');
            }
            return null;
          });

        await Promise.all([morphPromise, transPromise]);
      } catch {
        if (lookupSeqRef.current !== seq) return;
        setNotice("查询失败，请检查网络或设置");
      } finally {
        if (lookupSeqRef.current === seq) setLookupLoading(false);
      }
    },
    [pauseOnLookup, playerState, sentences, video?.language_code, activeLanguage],
  );

  useEffect(() => {
    if (selectedLookup && inspectRef.current) inspectRef.current.scrollTop = 0;
  }, [selectedLookup]);
  const closeLookup = () => {
    ++lookupSeqRef.current;
    setSelectedLookup(null);
    if (pauseOnLookup && engineRef.current.canAutoResumeFrom('lookup')) {
      engineRef.current.markPlaying();
      adapterRef.current?.play();
    }
  };

  const handleRequestDeepExplain = async () => {
    if (!selectedLookup) return;
    const seq = lookupSeqRef.current;
    setDeepLoading(true);
    try {
      const vLang = video?.language_code || activeLanguage;
      const res = await api.translate({
        text: selectedLookup.text,
        source_lang: vLang,
        translation_type: 'deep_explain',
        sentence_text: selectedLookup.sentence.text_ru,
        lemma: analysis?.primary?.lemma || '',
        allow_mock: true,
      });
      if (seq === lookupSeqRef.current) setDeepExplain(res);
    } catch {
      if (seq === lookupSeqRef.current) setNotice('查询失败，请检查翻译服务设置');
    } finally {
      if (seq === lookupSeqRef.current) setDeepLoading(false);
    }
  };

  const handleRequestCompare = async () => {
    if (!selectedLookup) return;
    const seq = lookupSeqRef.current;
    setCompareLoading(true);
    try {
      const vLang = video?.language_code || activeLanguage;
      const idx = sentences.findIndex((s) => s.id === selectedLookup.sentence.id);
      const res = await api.compareTranslations({
        text: selectedLookup.text,
        source_lang: vLang,
        sentence_text: selectedLookup.sentence.text_ru,
        context_before: idx > 0 ? sentences[idx - 1].text_ru : '',
        context_after: idx >= 0 && idx + 1 < sentences.length ? sentences[idx + 1].text_ru : '',
        lemma: analysis?.primary?.lemma || '',
      });
      if (seq === lookupSeqRef.current) setCompareItems(res.comparisons);
    } catch {
      if (seq === lookupSeqRef.current) setNotice('查询失败，请检查翻译服务设置');
    } finally {
      if (seq === lookupSeqRef.current) setCompareLoading(false);
    }
  };

  const handleSaveToCorpus = async () => {
    if (!selectedLookup || !video) return;
    const seq = lookupSeqRef.current;
    const idx = sentences.findIndex((s) => s.id === selectedLookup.sentence.id);
    await api.createCorpusItem({
      language_code: video.language_code || activeLanguage,
      item_type: selectedLookup.mode === 'phrase' ? 'phrase' : 'word',
      text_ru: selectedLookup.text,
      lemma_text: analysis?.primary?.lemma || '',
      word_form_text: selectedLookup.text,
      meaning_zh: lookupTrans?.zh || analysis?.primary?.gloss_zh || '',
      meaning_en: lookupTrans?.en || analysis?.primary?.gloss_en || '',
      sentence_id: selectedLookup.sentence.id,
      sentence_text: selectedLookup.sentence.text_ru,
      context_before: idx > 0 ? sentences[idx - 1].text_ru : '',
      context_after: idx >= 0 && idx + 1 < sentences.length ? sentences[idx + 1].text_ru : '',
      video_id: video.id,
      video_title: video.title,
      timestamp_ms: selectedLookup.sentence.start_ms,
      mastery_status: 'Learning',
    });
    if (seq === lookupSeqRef.current) {
      setSavedNotice('已保存到个人语料库');
    }
    await loadData(true);
  };

  const handleUpdateMastery = async (status: MasteryStatus) => {
    if (!analysis?.db_lemma) return;
    const seq = lookupSeqRef.current;
    await api.updateLemmaStatus(
      analysis.db_lemma.id,
      status,
      lookupTrans?.zh || analysis.primary?.gloss_zh || '',
      lookupTrans?.en || analysis.primary?.gloss_en || '',
    );
    if (seq === lookupSeqRef.current) setAnalysis((prev) =>
      prev && prev.db_lemma
        ? { ...prev, db_lemma: { ...prev.db_lemma, mastery_status: status } }
        : prev,
    );
    await loadData(true);
  };

  const seekToWordAt = useCallback(
    (tok: TokenOccurrence, sentence: SentenceItem, windowMode: 'continuous' | 'once' | 'loop' | 'context' = 'continuous') => {
      const adapter = adapterRef.current;
      const rawStart = tok.start_ms ?? sentence.start_ms;
      const rawEnd = tok.end_ms ?? Math.min(sentence.end_ms, rawStart + 420);
      const clampedRawStart = Math.max(sentence.start_ms, Math.min(sentence.end_ms, rawStart));
      const clampedRawEnd = Math.max(clampedRawStart, Math.min(sentence.end_ms, rawEnd));
      const { startMs, highlightAnchorMs } = resolveWordSeekParams({
        rawStartMs: rawStart,
        sentenceStartMs: sentence.start_ms,
        sentenceEndMs: sentence.end_ms,
        subtitleOffsetMs,
        wordLeadMs,
        timingSource: tok.timing_source,
      });
      const contextBaseStartMs = computeWordSeekMs(clampedRawStart, subtitleOffsetMs, wordLeadMs);
      const ctxStartMs = Math.max(0, Math.min(sentence.start_ms + subtitleOffsetMs, contextBaseStartMs), clampedRawStart + subtitleOffsetMs - 1800);
      const ctxEndMs = Math.min(durationMs || Infinity, Math.max(sentence.end_ms + subtitleOffsetMs, clampedRawEnd + subtitleOffsetMs + 1800));

      const playable = isMediaPlayable();
      const canWakeAdapter = Boolean(
        adapter && !playerErrorRef.current && (playable || playerStateRef.current === 'unstarted' || playerStateRef.current === 'cued'),
      );
      const nowPerf = typeof performance !== 'undefined' ? performance.now() : Date.now();
      setContextMenu(null);
      setFocusedWord({ sentenceId: sentence.id, token: tok, sentence });
      engineRef.current.onUserSeek();

      if (windowMode === 'continuous') {
        engineRef.current.lockCue(sentence.id);
        setWordLoopWindow(null);
        if (playable) {
          liveTimeMsRef.current = startMs;
          persistedPositionMsRef.current = Math.max(0, Math.round(startMs));
          lastUiTimeUpdateRef.current = nowPerf;
          setCurrentTimeMs(startMs);
        }
        commitActiveHighlight(sentence.id, highlightAnchorMs, subtitleOffsetMs);
        if (canWakeAdapter && adapter) {
          adapter.seek(startMs);
          engineRef.current.markPlaying();
          adapter.play();
        }
        return;
      }

      if (windowMode === 'once') {
        engineRef.current.lockCue(sentence.id);
        const endMs = Math.max(startMs + 380, clampedRawEnd + subtitleOffsetMs + 90);
        setWordLoopWindow({ mode: 'once', startMs, endMs, sentenceId: sentence.id, tokenId: tok.id });
        if (playable) {
          liveTimeMsRef.current = startMs;
          persistedPositionMsRef.current = Math.max(0, Math.round(startMs));
          lastUiTimeUpdateRef.current = nowPerf;
          setCurrentTimeMs(startMs);
        }
        commitActiveHighlight(sentence.id, highlightAnchorMs, subtitleOffsetMs);
        wordSeekCooldownRef.current = Date.now();
        if (canWakeAdapter && adapter) {
          adapter.seek(startMs);
          engineRef.current.markPlaying();
          adapter.play();
        }
        return;
      }

      if (windowMode === 'loop') {
        if (wordLoopWindow && wordLoopWindow.mode === 'loop' && wordLoopWindow.tokenId === tok.id) {
          setWordLoopWindow(null);
          return;
        }
        engineRef.current.lockCue(sentence.id);
        const endMs = Math.max(startMs + 480, clampedRawEnd + subtitleOffsetMs + 110);
        setWordLoopWindow({ mode: 'loop', startMs, endMs, sentenceId: sentence.id, tokenId: tok.id });
        if (playable) {
          liveTimeMsRef.current = startMs;
          persistedPositionMsRef.current = Math.max(0, Math.round(startMs));
          lastUiTimeUpdateRef.current = nowPerf;
          setCurrentTimeMs(startMs);
        }
        commitActiveHighlight(sentence.id, highlightAnchorMs, subtitleOffsetMs);
        wordSeekCooldownRef.current = Date.now();
        if (canWakeAdapter && adapter) {
          adapter.seek(startMs);
          engineRef.current.markPlaying();
          adapter.play();
        }
        return;
      }

      // context mode
      setWordLoopWindow({ mode: 'context', startMs: ctxStartMs, endMs: ctxEndMs, sentenceId: sentence.id, tokenId: tok.id });
      if (playable) {
        liveTimeMsRef.current = ctxStartMs;
        persistedPositionMsRef.current = Math.max(0, Math.round(ctxStartMs));
        lastUiTimeUpdateRef.current = nowPerf;
        setCurrentTimeMs(ctxStartMs);
      }
      commitActiveHighlight(sentence.id, ctxStartMs, subtitleOffsetMs);
      wordSeekCooldownRef.current = Date.now();
      if (canWakeAdapter && adapter) {
        adapter.seek(ctxStartMs);
        engineRef.current.markPlaying();
        adapter.play();
      }
    },
    [subtitleOffsetMs, wordLeadMs, durationMs, wordLoopWindow, commitActiveHighlight, isMediaPlayable],
  );

  const handleClickWord = useCallback(
    (tok: TokenOccurrence, s: SentenceItem) => {
      // A direct word click is an explicit playback request. Lookup must not pause it.
      seekToWordAt(tok, s, 'continuous');
      void openLookup('word', tok.surface, s, true);
      trackWordClick();
    },
    [seekToWordAt, openLookup],
  );

  const handleQuickSaveWord = useCallback(
    async (tok: TokenOccurrence, s: SentenceItem) => {
      if (!video) return;
      const idx = sentences.findIndex((x) => x.id === s.id);
      await api.createCorpusItem({
        language_code: video.language_code || activeLanguage,
        item_type: 'word',
        text_ru: tok.surface,
        lemma_text: tok.lemma || '',
        word_form_text: tok.surface,
        meaning_zh: tok.gloss_zh || '',
        meaning_en: tok.gloss_en || '',
        sentence_id: s.id,
        sentence_text: s.text_ru,
        context_before: idx > 0 ? sentences[idx - 1].text_ru : '',
        context_after: idx >= 0 && idx + 1 < sentences.length ? sentences[idx + 1].text_ru : '',
        video_id: video.id,
        video_title: video.title,
        timestamp_ms: tok.start_ms ?? s.start_ms,
        mastery_status: 'Learning',
      });
      setSuccess({text:`已收藏单词「${tok.surface}」到个人语料库`});
      void loadData(true);
    },
    [video, sentences, activeLanguage, loadData],
  );

  // Hover 300ms debounce (offline lexicon + free cached dictionary lookup — zero paid AI!)
  const handleTokenHoverStart = useCallback((e: React.MouseEvent, tok: TokenOccurrence) => {
    if (e.buttons || matchMedia('(hover: none)').matches) return;
    if (tok.is_punctuation || (!tok.gloss_zh && !tok.gloss_en && !tok.lemma && tok.start_ms == null)) return;
    const rect = (e.currentTarget as HTMLElement).getBoundingClientRect();
    const curLang = latestVideoRef.current?.language_code || activeLanguage;
    const isEn = curLang === 'en';
    const rawSurface = tok.surface.replace(/\u0301/g, '').trim();
    const isAcronymSurface = /^[A-ZА-ЯЁÁÉÍÓÚÜÑ][A-Z0-9А-ЯЁÁÉÍÓÚÜÑ]{1,5}s?$/.test(rawSurface);
    const lemma = (tok.lemma || tok.normalized || rawSurface).replace(/\u0301/g, '').trim();
    const cacheKey = isAcronymSurface
      ? `${curLang}:${rawSurface}`
      : `${curLang}:${(lemma || rawSurface).toLowerCase()}`;
    const cached = hoverGlossCacheRef.current.get(cacheKey);
    const cleanGlossEn = (val: string) =>
      val && (!isEn || val.trim().toLowerCase() !== rawSurface.toLowerCase()) ? val.trim() : '';
    const initZh = (tok.gloss_zh || cached?.zh || '').trim();
    const initEn = cleanGlossEn(tok.gloss_en || cached?.en || '');
    const needsFetch = !initZh || (!isEn && !initEn);
    const seq = ++hoverSeqRef.current;

    if (hoverTimerRef.current) window.clearTimeout(hoverTimerRef.current);
    hoverTimerRef.current = window.setTimeout(() => {
      if (hoverSeqRef.current !== seq) return;
      setHoverTip({
        word: curLang === 'ru' ? (tok.stressed_form || tok.surface) : tok.surface,
        lemma: isAcronymSurface && lemma.toLowerCase() === rawSurface.toLowerCase() ? rawSurface : lemma,
        zh: initZh,
        en: initEn,
        loading: needsFetch,
        startMs: tok.start_ms,
        timingSource: tok.timing_source,
        x: Math.max(8, Math.min(rect.left, window.innerWidth - 348)),
        y: rect.top > 180 ? rect.top - 8 : rect.bottom + 8, above: rect.top > 180,
      });

      if (!needsFetch) return;
      const queryWord = (isAcronymSurface ? rawSurface : (lemma || rawSurface)).trim();
      if (!queryWord) return;
      void api
        .translate({
          text: queryWord,
          source_lang: curLang,
          translation_type: 'word',
          lemma,
          sentence_text: '',
          allow_mock: true,
          builtin_only: true,
        })
        .then((res) => {
          if (hoverSeqRef.current !== seq) return;
          const nextZh = (initZh || res.zh || '').trim();
          const nextEn = cleanGlossEn(initEn || res.en || '');
          if (nextZh || nextEn) {
            hoverGlossCacheRef.current.set(cacheKey, { zh: nextZh, en: nextEn });
          }
          setHoverTip((prev) =>
            prev ? { ...prev, zh: nextZh, en: nextEn, loading: false } : prev,
          );
        })
        .catch(() => {
          if (hoverSeqRef.current !== seq) return;
          setHoverTip((prev) => (prev ? { ...prev, loading: false } : prev));
        });
    }, 300);
  }, [activeLanguage]);

  const handleTokenHoverEnd = useCallback(() => {
    if (hoverTimerRef.current) window.clearTimeout(hoverTimerRef.current);
    hoverTimerRef.current = window.setTimeout(() => {
      hoverSeqRef.current += 1;
      setHoverTip(null);
    }, 150);
  }, []);

  // Multi-word drag selection (never triggers seek!)
  const handleSentenceMouseUp = useCallback((sentence: SentenceItem, el: HTMLElement) => {
    const sel = window.getSelection();
    const text = sel?.toString().trim() || '';
    if (sel && el.contains(sel.anchorNode) && el.contains(sel.focusNode) && text.includes(' ') && text.length <= 320) {
      openLookup('phrase', video?.language_code === 'ru' ? text.replace(/\u0301/g, '') : text, sentence);
    }
  }, [openLookup, video?.language_code]);

  const filteredSentences = useMemo(() => {
    const q = searchText.trim().toLowerCase();
    const rows = notesOnly ? sentences.filter(s => s.note) : sentences;
    if (!q) return rows;
    return rows.filter(
      (s) =>
        s.note?.toLowerCase().includes(q) ||
        s.text_ru.toLowerCase().includes(q) ||
        s.text_zh.toLowerCase().includes(q) ||
        s.text_en.toLowerCase().includes(q),
    );
  }, [sentences, searchText, notesOnly]);

  const filteredSentenceIds = useMemo(
    () => filteredSentences.map((s) => s.id),
    [filteredSentences],
  );
  const filteredSentenceIdsRef = useRef<number[]>(filteredSentenceIds);
  filteredSentenceIdsRef.current = filteredSentenceIds;

  const virtualWindow = useMemo(
    () =>
      computeVirtualWindow({
        ids: filteredSentenceIds,
        heights: rowHeightsRef.current,
        scrollTop: transcriptScrollTop,
        viewportHeight: transcriptViewportH,
      }),
    [filteredSentenceIds, rowHeightVersion, transcriptScrollTop, transcriptViewportH],
  );
  const virtualWindowRef = useRef(virtualWindow);
  virtualWindowRef.current = virtualWindow;

  const handleTranscriptScroll = useCallback(() => {
    dismissHover();
    if (scrollRafRef.current !== null) return;
    scrollRafRef.current = window.requestAnimationFrame(() => {
      scrollRafRef.current = null;
      const list = subtitleListRef.current;
      if (!list) return;
      const cur = virtualWindowRef.current;
      if (!cur.virtualized) return;
      const nextTop = list.scrollTop;
      const probe = computeVirtualWindow({
        ids: filteredSentenceIdsRef.current,
        heights: rowHeightsRef.current,
        scrollTop: nextTop,
        viewportHeight: list.clientHeight || transcriptViewportHRef.current,
      });
      if (probe.startIndex !== cur.startIndex || probe.endIndex !== cur.endIndex) {
        setTranscriptScrollTop(nextTop);
      }
    });
  }, [dismissHover]);

  const working = isWorkingState(video?.caption_state, video?.pipeline_stage);
  const previewAvailable = working && !!asrPreview?.length;
  const showingPreview = previewAvailable && (!sentences.length || !showSavedTranscript);
  useEffect(() => {
    if (!working) {
      setAsrPreview(undefined);
      setShowSavedTranscript(false);
    }
  }, [working]);

  // Scroll just the transcript, even on short screens (and jump cleanly into virtualized windows).
  useEffect(() => {
    const list = subtitleListRef.current;
    const el = activeSentenceId !== null ? sentenceElMap.current.get(activeSentenceId) : undefined;
    const decision = decideTranscriptRecenter({
      loading,
      showingPreview,
      activeSentenceId,
      autoFollow,
      userScrolledAway,
      searchText,
      notesOnly,
      noteId,
      editingSentenceId,
      playRecenterSeq,
      lastHandledPlayRecenterSeq: lastHandledPlayRecenterSeqRef.current,
      pendingRecenterSentenceId: pendingRecenterSentenceIdRef.current,
      hasMountedElement: Boolean(el),
    });
    lastHandledPlayRecenterSeqRef.current = decision.nextHandledPlayRecenterSeq;
    pendingRecenterSentenceIdRef.current = decision.nextPendingRecenterSentenceId;
    if (!decision.shouldScroll || !list || activeSentenceId === null) return;
    if (decision.mode === 'scroll_mounted' && el) {
      const dy = el.getBoundingClientRect().top - list.getBoundingClientRect().top;
      const delta = computeComfortableScrollDelta(dy, el.offsetHeight, list.clientHeight);
      if (delta !== null) {
        list.scrollBy({
          top: delta,
          behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth',
        });
      }
      return;
    }
    const idx = filteredSentences.findIndex((s) => s.id === activeSentenceId);
    if (idx < 0) {
      pendingRecenterSentenceIdRef.current = null;
      return;
    }
    const targetTop = estimateScrollTopForIndex(
      virtualWindowRef.current.offsets,
      idx,
      list.clientHeight || transcriptViewportHRef.current,
    );
    list.scrollTop = targetTop;
    setTranscriptScrollTop(targetTop);
  }, [
    loading,
    showingPreview,
    activeSentenceId,
    autoFollow,
    userScrolledAway,
    playRecenterSeq,
    searchText,
    notesOnly,
    noteId,
    editingSentenceId,
    displayMode,
    ruFontSize,
    lineHeight,
    filteredSentences,
    virtualWindow.startIndex,
    virtualWindow.endIndex,
  ]);

  const rawVideoLang = video?.language_code as string | undefined;
  const videoLang: LearningLanguage =
    rawVideoLang === 'ru' || rawVideoLang === 'en' || rawVideoLang === 'es' ? rawVideoLang : activeLanguage;
  const videoLangMeta = LANG_META[videoLang] || LANG_META.ru;
  const isEnglish = videoLang === 'en';
  const langCaps = languages.find((l) => l.language_code === videoLang)?.capabilities;
  const supportsStress = videoLang === 'ru' && (langCaps ? langCaps.supportsStressAnnotation : true);

  const translationStats = useMemo(
    () => computeTranslationStats(sentences, videoLang),
    [sentences, videoLang],
  );
  useEffect(() => {
    translationStatsRef.current = translationStats;
  }, [translationStats]);
  useEffect(() => {
    latestVideoRef.current = video;
  }, [video]);

  // Pipeline polling with progressive sentence reload as translations stream in
  const status = video?.caption_state || '';
  const stage = video?.pipeline_stage || '';
  const enhancing = isEnhancingState(status, stage);
  const isTranslating = enhancing && TRANSLATING_STAGE_SET.has(stage);
  const transitionWatching = !working && !enhancing && graceMode !== null;
  const pollingActive = working || enhancing || graceMode !== null;
  const stageLabelMap: Record<string, string> = {
    FETCHING_METADATA: '正在读取视频信息',
    LISTING_TRACKS: `正在查找${videoLangMeta.zhName}字幕`,
    SELECTING_TRACK: '已选定原语言字幕轨道',
    FETCHING_CAPTION_BODY: '正在获取字幕正文',
    PARSING_CAPTIONS: '正在解析字幕',
    VALIDATING_CAPTIONS: '正在校验字幕',
    PROCESSING_SENTENCES: '正在整理完整句子',
    SAVING_CAPTIONS: '正在保存字幕',
    TRANSCRIBING: '正在本地语音转写',
    TRANSLATING: '正在后台生成翻译',
    translating_zh: '正在后台生成中文翻译',
    translating_en: '正在后台生成英文翻译',
    ALIGNING: '正在后台对齐词级时间戳',
    aligning_words: '正在后台对齐词级时间戳',
    READY: '字幕已就绪',
  };
  const [pollError, setPollError] = useState(false);
  const [starting, setStarting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [showDiag, setShowDiag] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0);

  const handleBatchTranslate = async () => {
    if (!video || sentences.length === 0 || batchBusy || starting || pollingActive) return;
    setBatchBusy(true);
    setBatchStatus(
      isEnglish
        ? '正在补全中文翻译（优先命中缓存与免费翻译）...'
        : '正在补全中英文翻译（优先命中缓存与免费翻译）...',
    );
    try {
      const res = await api.translateBatch({ video_id: video.id });
      setBatchStatus(`完成 ${res.translated} 句（缓存命中 ${res.cache_hits}${res.total_tokens ? ` · Token ${res.total_tokens}` : ''}）`);
      await loadData(true);
    } catch (err) {
      setBatchStatus(err instanceof Error ? err.message : '批量翻译失败');
    } finally {
      setBatchBusy(false);
    }
  };

  useEffect(() => {
    if (!pollingActive) {
      setElapsedSec(0);
      return;
    }
    const now = Date.now();
    const parsed = video?.caption_started_at ? Date.parse(video.caption_started_at) : NaN;
    const startedMs = Number.isFinite(parsed) && now - parsed >= 0 && now - parsed < 30 * 60 * 1000 ? parsed : now;
    const tick = () => {
      const diff = Math.max(0, Math.floor((Date.now() - startedMs) / 1000));
      setElapsedSec(diff);
    };
    tick();
    const id = window.setInterval(tick, 1000);
    return () => window.clearInterval(id);
  }, [pollingActive, video?.caption_started_at]);

  useEffect(() => {
    if (!pollingActive) return;
    let live = true;
    let timer = 0;

    const patchVideo = (data: Awaited<ReturnType<typeof api.getPipelineStatus>>) => {
      if (latestVideoRef.current?.source_platform === 'youtube') youtubeShelf.noteRestriction(data.error_code);
      setAsrPreview(data.asr_preview);
      if (data.language_code) {
        onSyncLanguage(data.language_code);
      }
      setVideo((v) =>
        v
          ? {
              ...v,
              ...(data.language_code ? { language_code: data.language_code } : {}),
              caption_state: data.state,
              caption_message: data.message,
              caption_error_code: data.error_code,
              caption_started_at: data.started_at,
              caption_heartbeat_at: data.heartbeat_at,
              caption_attempt_count: data.attempt_count,
              caption_diagnostics: data.diagnostics,
              pipeline_stage: data.pipeline_stage,
              pipeline_progress: data.pipeline_progress,
              verification_level: data.verification_level,
              word_timing_source: data.word_timing_source,
              word_timing_coverage: data.word_timing_coverage,
            }
          : v,
      );
    };

    const poll = async () => {
      let nextDelay = 1200;
      let continuePolling = true;
      try {
        const data = await api.getPipelineStatus(videoId, !rawLinesRef.current);
        if (!live) return;
        setPollError(false);

        const serverWorking = isWorkingState(data.state, data.pipeline_stage);
        const serverTranslating = data.state === 'ready' && TRANSLATING_STAGE_SET.has(data.pipeline_stage || '');
        const serverEnhancing = isEnhancingState(data.state, data.pipeline_stage);
        const serverTerminalError = data.state === 'failed' || data.state === 'cancelled';
        const serverIncomplete =
          data.state === 'ready' &&
          data.sentence_count > 0 &&
          data.translated_count < data.sentence_count;
        const statusSig = buildStatusSignature(
          data.pipeline_stage,
          data.pipeline_progress,
          data.message,
          data.heartbeat_at,
        );
        const now = Date.now();
        const grace = graceRef.current;

        const staleRepairError =
          serverTerminalError &&
          grace.mode === 'handoff' &&
          (grace.reason === 'repair' || grace.reason === 'repair_force' || grace.reason === 'refetch') &&
          now - grace.enteredAt < 2500 &&
          (data.heartbeat_at || '') === grace.initialHeartbeat;

        if (staleRepairError) {
          nextDelay = 1100;
        } else if (serverTerminalError) {
          clearGrace();
          prevPhaseRef.current = 'idle';
          lastSeenTranslatedRef.current = data.translated_count;
          await loadData(true);
          continuePolling = false;
        } else if (serverWorking) {
          clearGrace();
          prevPhaseRef.current = 'working';
          autoRepairedVideoRef.current = videoId;
          patchVideo(data);
          if (data.sentence_count > 0 && translationStatsRef.current.total === 0) {
            await loadData(true);
            if (!live) return;
            lastSeenTranslatedRef.current = data.translated_count;
          }
          nextDelay = 1200;
        } else if (serverEnhancing) {
          clearGrace();
          const replacedTranscript = prevPhaseRef.current === 'working' && video?.source_platform === 'bilibili';
          prevPhaseRef.current = 'enhancing';
          autoRepairedVideoRef.current = videoId;
          patchVideo(data);

          const stats = translationStatsRef.current;
          if (replacedTranscript || stats.total !== data.sentence_count || (!data.translations && data.translated_count !== stats.both)) {
            await loadData(true);
            if (!live) return;
          } else if (serverTranslating && data.translations?.length) {
            const listEl = subtitleListRef.current;
            const anchorId = activeSentenceIdRef.current;
            const anchorEl = anchorId !== null ? sentenceElMap.current.get(anchorId) ?? null : null;
            const beforeTop = listEl && anchorEl ? anchorEl.getBoundingClientRect().top : null;
            const patches = new Map(data.translations.map(row => [row.id, row]));
            setSentences(previous => {
              let changed = false;
              const updated = previous.map(row => {
                const patch = patches.get(row.id);
                if (!patch || (row.text_zh === patch.text_zh && row.text_en === patch.text_en)) return row;
                changed = true;
                return { ...row, text_zh: patch.text_zh, text_en: patch.text_en };
              });
              if (changed && listEl && anchorEl && beforeTop !== null) {
                window.requestAnimationFrame(() => {
                  const delta = anchorEl.getBoundingClientRect().top - beforeTop;
                  if (Math.abs(delta) >= 2 && Math.abs(delta) < 600) {
                    listEl.scrollTop += delta;
                  }
                });
              }
              return changed ? updated : previous;
            });
          }
          lastSeenTranslatedRef.current = data.translated_count;
          nextDelay = 1300;
        } else if (serverIncomplete) {
          if (grace.mode === null && prevPhaseRef.current === 'working') {
            armGrace('handoff', 10000, 'fetch', data.heartbeat_at || '');
            prevPhaseRef.current = 'idle';
            patchVideo(data);
            await loadData(true);
            if (!live) return;
            lastSeenTranslatedRef.current = data.translated_count;
            nextDelay = 1200;
          } else if (grace.mode === null && prevPhaseRef.current === 'enhancing') {
            armGrace('confirm', 4000, 'confirm', data.heartbeat_at || '');
            prevPhaseRef.current = 'idle';
            patchVideo(data);
            await loadData(true);
            if (!live) return;
            lastSeenTranslatedRef.current = data.translated_count;
            nextDelay = 1300;
          } else if (grace.mode !== null) {
            patchVideo(data);
            const stats = translationStatsRef.current;
            const needInitialSentences = data.sentence_count > 0 && stats.total === 0;
            const trIncreased =
              lastSeenTranslatedRef.current >= 0 &&
              data.translated_count > lastSeenTranslatedRef.current;
            const statusMetaChanged = statusSig !== lastLoadedStatusSigRef.current;

            if (needInitialSentences || trIncreased) {
              graceRef.current.deadline = Math.max(graceRef.current.deadline, now + 4500);
              await loadData(true);
              if (!live) return;
              lastSeenTranslatedRef.current = data.translated_count;
            } else if (
              grace.mode === 'handoff' &&
              statusMetaChanged &&
              now - lastFullLoadAtRef.current >= 3000
            ) {
              await loadData(true);
              if (!live) return;
              lastSeenTranslatedRef.current = data.translated_count;
            }

            if (Date.now() >= graceRef.current.deadline) {
              const needsFinalLoad =
                lastFullLoadAtRef.current < graceRef.current.enteredAt + 1000 ||
                statusSig !== lastLoadedStatusSigRef.current ||
                data.translated_count !== translationStatsRef.current.both;
              if (needsFinalLoad) {
                await loadData(true);
                if (!live) return;
              }
              clearGrace();
              prevPhaseRef.current = 'idle';
              lastSeenTranslatedRef.current = data.translated_count;
              continuePolling = false;
            } else {
              nextDelay = 1300;
            }
          } else {
            prevPhaseRef.current = 'idle';
            lastSeenTranslatedRef.current = data.translated_count;
            await loadData(true);
            continuePolling = false;
          }
        } else {
          const waitingForceOrRefetch =
            grace.mode === 'handoff' &&
            (grace.reason === 'refetch' || grace.reason === 'repair_force') &&
            now < Math.min(grace.deadline, grace.enteredAt + (grace.reason === 'repair_force' ? 5000 : 10000));
          if (waitingForceOrRefetch) {
            patchVideo(data);
            nextDelay = 1200;
          } else {
            clearGrace();
            prevPhaseRef.current = 'idle';
            lastSeenTranslatedRef.current = data.translated_count;
            const stats = translationStatsRef.current;
            if (
              stats.total !== data.sentence_count ||
              stats.both !== data.translated_count ||
              statusSig !== lastLoadedStatusSigRef.current
            ) {
              await loadData(true);
            } else {
              patchVideo(data);
            }
            continuePolling = false;
          }
        }
      } catch {
        if (live) setPollError(true);
        nextDelay = 1800;
      }
      if (live && continuePolling) {
        timer = window.setTimeout(poll, nextDelay);
      }
    };

    timer = window.setTimeout(poll, 450);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [pollingActive, videoId, loadData, armGrace, clearGrace]);

  // One automatic fill per visit. Never refetch YouTube just to repair translations.
  useEffect(() => {
    if (
      !video ||
      pollingActive ||
      starting ||
      rawLines ||
      status === 'failed' ||
      status === 'cancelled' ||
      video.channel === 'Слушай Built-in Fixture'
    ) return;
    if (autoRepairedVideoRef.current === video.id) return;
    if (sentences.length > 0) {
      const needsFill =
        video.language_code === 'en'
          ? sentences.some((s) => !s.text_zh?.trim())
          : sentences.some((s) => !s.text_zh?.trim() || !s.text_en?.trim());
      const lastUpdate = Date.parse(video.caption_heartbeat_at || '');
      const cooledDown = !Number.isFinite(lastUpdate) || Date.now() - lastUpdate >= 60_000;
      if (
        needsFill &&
        cooledDown &&
        video.caption_error_code !== 'TASK_INTERRUPTED' &&
        video.caption_error_code !== 'FREE_TRANSLATE_DISABLED' &&
        video.caption_error_code !== 'FREE_TRANSLATE_UNAVAILABLE' &&
        readiness?.translation.mode !== 'disabled'
      ) {
        autoRepairedVideoRef.current = video.id;
        api
          .runPipelineAction(video.id, 'retranslate', false)
          .then(async () => {
            await loadData(true);
            const latest = latestVideoRef.current;
            const alreadyActive = latest
              ? isWorkingState(latest.caption_state, latest.pipeline_stage) ||
                isEnhancingState(latest.caption_state, latest.pipeline_stage)
              : false;
            if (!alreadyActive && translationStatsRef.current.missingAny > 0) {
              armGrace('handoff', 8000, 'repair', video.caption_heartbeat_at || '');
            }
          })
          .catch(() => {});
      }
    }
  }, [video, sentences, rawLines, pollingActive, starting, status, loadData, armGrace]);

  // Dismiss right-click word menu on outside click / Escape
  useEffect(() => {
    if (!contextMenu) return;
    const onDown = () => setContextMenu(null);
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setContextMenu(null); };
    window.addEventListener('click', onDown);
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('click', onDown);
      window.removeEventListener('keydown', onKey);
    };
  }, [contextMenu]);

  const handleEnableFreeTranslateAndRetranslate = async () => {
    try {
      const next = await api.setFreeTranslateEnabled(true);
      onReadinessChange?.(next);
      await runRepair('retranslate', false);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : '启用免费翻译兜底失败');
    }
  };

  const handleEnableFreeTranslateAndRetryLookup = async () => {
    try {
      const next = await api.setFreeTranslateEnabled(true);
      onReadinessChange?.(next);
      if (selectedLookup) {
        void openLookup(selectedLookup.mode, selectedLookup.text, selectedLookup.sentence, false);
      }
    } catch (err) {
      setNotice(err instanceof Error ? err.message : '启用在线兜底释义失败');
    }
  };

  const openUpgradePreview = async () => {
    if (!video) return;
    setShowRepairMenu(false);
    setShowUpgradeModal(true);
    setUpgradeLoading(true);
    setUpgradeError('');
    setUpgradeResult(null);
    setUpgradePreview(null);
    try {
      const data = await api.upgradePreview(video.id);
      setUpgradePreview(data);
    } catch (err) {
      setUpgradeError(err instanceof Error ? err.message : '生成升级预览失败');
    } finally {
      setUpgradeLoading(false);
    }
  };

  const applySemanticUpgrade = async (opts: { retranslate: boolean }) => {
    if (!video || upgradeApplying) return;
    setUpgradeApplying(true);
    setUpgradeError('');
    try {
      const res = await api.resegmentSemantic(video.id, { retranslate: opts.retranslate });
      setUpgradeResult(res);
      await loadData(true);
      setNotice(`语义断句升级完成：${res.before_sentences} → ${res.after_sentences} 句（原词保留 ${Math.round(res.token_preservation_rate * 100)}%）`);
    } catch (err) {
      setUpgradeError(err instanceof Error ? err.message : '语义断句升级失败，原课程数据未变更');
    } finally {
      setUpgradeApplying(false);
    }
  };

  const handleReverifyStress = async () => {
    if (!video || stressReverifying) return;
    setShowRepairMenu(false);
    setStressReverifying(true);
    try {
      const res = await api.reverifyStress(video.id);
      await loadData(true);
      setNotice(`俄语重音核验完成：已核实 ${res.verified} · 多规范 ${res.multiple_accepted} · 歧义 ${res.ambiguous} · 未收录 ${res.unknown} (${res.elapsed_ms}ms)`);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : '重音核验失败');
    } finally {
      setStressReverifying(false);
    }
  };

  const handleRestoreRawCues = async () => {
    if (!video) return;
    if (!window.confirm('将恢复为导入时的原始字幕分段（原始语料完整保留）。继续？')) return;
    setShowRepairMenu(false);
    try {
      const res = await api.restoreRawCues(video.id);
      await loadData(true);
      setNotice(`已恢复原始字幕分段（${res.restored_sentences} 句）`);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : '恢复原始字幕失败');
    }
  };

  const handleCopySentence = useCallback((s: SentenceItem, withStress: boolean) => {
    let textToCopy = s.text_ru.replace(/\u0301/g, '');
    if (withStress && s.tokens && s.tokens.length > 0) {
      const parts: string[] = [];
      s.tokens.forEach((tok, i) => {
        const prev = i > 0 ? s.tokens[i - 1] : null;
        if (prev && tok.start_char > prev.end_char) parts.push(' ');
        const conf = (tok.stress_confidence || '').toLowerCase();
        const verified = !tok.is_punctuation && tok.stressed_form && (conf === 'verified' || conf === 'high' || conf === 'context');
        parts.push(verified ? (tok.stressed_form || tok.surface) : tok.surface);
      });
      textToCopy = parts.join('');
    }
    if (navigator.clipboard?.writeText) {
      const copyMsg = withStress
        ? '已复制带重音原文'
        : videoLang === 'ru'
          ? '已复制纯原文（不含重音符号）'
          : '已复制原句';
      navigator.clipboard.writeText(textToCopy).then(
        () => setSuccess({ text: copyMsg }),
        () => setNotice('复制失败，请手动选中复制'),
      );
    }
  }, [videoLang]);

  const handleStressUpdated = useCallback((detail: StressDetail) => {
    setAnalysis((prev) =>
      prev
        ? {
            ...prev,
            stressed_form: detail.stressedForm,
            stress_confidence: detail.confidence.toLowerCase(),
            stress_detail: detail,
          }
        : prev,
    );
    void loadData(true);
  }, [loadData]);

  const handleCancelCaptions = async () => {
    if (!video || cancelling) return;
    setCancelling(true);
    try {
      await api.cancelCaptions(video.id);
      await loadData(true);
    } catch {
      setNotice('取消任务失败，请稍后重试');
    } finally {
      setCancelling(false);
    }
  };

  const detectedMismatchLang: LearningLanguage | null = useMemo(() => {
    if (!video || sentences.length > 0 || video.caption_error_code !== 'LANGUAGE_NOT_FOUND') {
      return null;
    }
    const raw = (video.caption_diagnostics?.detected_language || '').toLowerCase();
    if ((raw === 'ru' || raw === 'en' || raw === 'es') && raw !== videoLang) {
      return raw;
    }
    return null;
  }, [video, sentences.length, videoLang]);

  const handleSwitchLanguageAndRefetch = async (targetLang: LearningLanguage) => {
    if (!video || starting || pollingActive) return;
    setStarting(true);
    setBatchStatus('');
    try {
      await api.updateVideo(video.id, { language_code: targetLang });
      onSyncLanguage(targetLang);
      await api.runPipelineAction(video.id, 'refetch_captions', true);
      lastSeenTranslatedRef.current = -1;
      await loadData(true);
      setSuccess({ text: `已切换为${LANG_META[targetLang].zhName}并开始获取字幕` });
    } catch (err) {
      setNotice(err instanceof Error ? err.message : '切换课程语言失败，请稍后重试');
    } finally {
      setStarting(false);
    }
  };

  const localAlignInputRef = useRef<HTMLInputElement>(null);

  const handleAlignLocalAudioFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file || !video || starting) return;
    setShowRepairMenu(false);
    setStarting(true);
    setNotice('');
    try {
      await api.alignLocalAudio(video.id, file);
      await loadData(true);
      armGrace('handoff', 10000, 'repair_force', video.caption_heartbeat_at || '');
      setSuccess({ text: '已启动本地音频离线逐词对齐（保留原字幕、译文与笔记）' });
    } catch (err) {
      setNotice(err instanceof Error ? err.message : '启动本地音频对齐失败');
    } finally {
      setStarting(false);
    }
  };

  const handleSwitchAsrModelMidRun = async (targetModel: AsrModelSize) => {
    if (!video || switchingModel) return;
    setShowModelSwitchMenu(false);
    setSwitchingModel(true);
    const prevHeartbeat = video.caption_heartbeat_at || '';
    try {
      await api.runPipelineAction(video.id, 'retranscribe', true, { asr_model: targetModel });
      const updated = await api.updateAsrSettings({ model_size: targetModel });
      setAsrSwitchStatus(updated);
      lastSeenTranslatedRef.current = -1;
      await loadData(true);
      armGrace('handoff', 10000, 'refetch', prevHeartbeat);
      const cleaned = updated.cleaned_models || [];
      const freedMb = cleaned.reduce((acc, c) => acc + (c.freed_mb || 0), 0);
      const cleanNote = cleaned.length
        ? `（已清理旧模型 ${cleaned.map((c) => c.id).join('、')}${freedMb > 0 ? `，释放 ${freedMb.toFixed(1)} MB` : ''}）`
        : '';
      setSuccess({ text: `已中止原转写并改用 ${targetModel} 重新识别${cleanNote}` });
    } catch (err) {
      setNotice(err instanceof Error ? err.message : '切换转写模型失败');
    } finally {
      setSwitchingModel(false);
    }
  };

  const runRepair = async (action: 'auto_repair' | 'refetch_captions' | 'retranscribe' | 'retranslate' | 'align_words' | 'verify_audio', force = false) => {
    if (!video || starting) return;
    if (pollingActive && action !== 'retranscribe') {
      setNotice('后台任务正在进行中，请稍候完成后再操作');
      return;
    }
    if (action === 'refetch_captions' && sentences.length && !confirm('重新获取成功后将替换当前原文（保留笔记和收藏）。失败时保留现有字幕。继续？')) {
      return;
    }
    if (action === 'retranscribe' && sentences.length && !confirm('将使用当前语音识别模型重新转写音轨并替换当前原文（保留笔记和收藏）。失败时保留现有字幕。继续？')) {
      return;
    }
    setShowRepairMenu(false);
    setStarting(true);
    setBatchStatus('');
    autoRepairedVideoRef.current = video.id;
    const prevHeartbeat = video.caption_heartbeat_at || '';
    try {
      await api.runPipelineAction(video.id, action, force);
      lastSeenTranslatedRef.current = -1;
      await loadData(true);
      const latest = latestVideoRef.current;
      const alreadyActive = latest
        ? isWorkingState(latest.caption_state, latest.pipeline_stage) ||
          isEnhancingState(latest.caption_state, latest.pipeline_stage)
        : false;
      const alreadyFilled =
        action === 'retranslate' &&
        !force &&
        translationStatsRef.current.total > 0 &&
        translationStatsRef.current.missingAny === 0;
      if (!alreadyActive && !alreadyFilled) {
        const reason: GraceReason =
          action === 'refetch_captions' || action === 'retranscribe' ? 'refetch' : force ? 'repair_force' : 'repair';
        armGrace('handoff', 10000, reason, prevHeartbeat);
      }
    } catch {
      setNotice('未能启动课程处理任务，请检查本地服务');
    } finally {
      setStarting(false);
    }
  };

  const handleImported = useCallback(async () => {
    autoRepairedVideoRef.current = videoId;
    lastSeenTranslatedRef.current = -1;
    setBatchStatus('');
    await loadData(true);
    const latest = latestVideoRef.current;
    const alreadyActive = latest
      ? isWorkingState(latest.caption_state, latest.pipeline_stage) ||
        isEnhancingState(latest.caption_state, latest.pipeline_stage)
      : false;
    if (!alreadyActive && translationStatsRef.current.total > 0 && translationStatsRef.current.missingAny > 0) {
      armGrace('handoff', 10000, 'import', latest?.caption_heartbeat_at || '');
    }
  }, [videoId, loadData, armGrace]);

  const toggleSentenceTranslation = useCallback((sentenceId: number) => {
    if (displayMode === 'blind' || displayMode === 'source_only') {
      setRevealedSentences((prev) => {
        const next = new Set(prev);
        if (next.has(sentenceId)) next.delete(sentenceId);
        else next.add(sentenceId);
        return next;
      });
    } else {
      setCollapsedTransIds((prev) => {
        const next = new Set(prev);
        if (next.has(sentenceId)) next.delete(sentenceId);
        else next.add(sentenceId);
        return next;
      });
    }
  }, [displayMode]);

  const handleToggleBookmark = useCallback(async (s: SentenceItem) => {
    const bookmarked = s.bookmarked ? 0 : 1;
    try {
      await api.updateSentence(s.id, { bookmarked });
      setSentences((rows) => rows.map((row) => (row.id === s.id ? { ...row, bookmarked } : row)));
    } catch {
      setNotice('收藏未保存，请检查本地服务后重试。');
    }
  }, []);

  const handleSaveNote = useCallback(async (s: SentenceItem) => {
    if (noteBusy) return;
    const note = noteDraft.trim();
    setNoteBusy(true);
    try {
      await api.updateSentence(s.id, { note });
      setSentences((rows) => rows.map((row) => (row.id === s.id ? { ...row, note } : row)));
      setNoteId((id) => (id === s.id ? null : id));
    } catch {
      setNotice('笔记保存失败，请重试。');
    } finally {
      setNoteBusy(false);
    }
  }, [noteBusy, noteDraft]);

  const handleSaveEdit = useCallback(async (s: SentenceItem) => {
    try {
      if (!editDraft.text_ru.trim()) throw new Error('请填写原文');
      await api.updateSentence(s.id, editDraft);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : '修改未保存');
      return;
    }
    setEditingSentenceId(null);
    await loadData(true);
  }, [editDraft, loadData]);

  const handleMergeNext = useCallback(async (s: SentenceItem, next: SentenceItem) => {
    if (next.note || next.bookmarked) {
      setNotice('下一句已有笔记或收藏，请先保留独立句子。');
      return;
    }
    if (!window.confirm('合并后将移除下一句，是否继续？')) return;
    try {
      await api.mergeSentences(s.id, next.id);
    } catch {
      setNotice('合并失败');
      return;
    }
    setEditingSentenceId(null);
    await loadData(true);
  }, [loadData]);

  const handleRestoreOriginal = useCallback(async (s: SentenceItem) => {
    try {
      await api.restoreSentence(s.id);
    } catch {
      setNotice('恢复失败');
      return;
    }
    setEditingSentenceId(null);
    await loadData(true);
  }, [loadData]);

  const setRowRef = useCallback((id: number, el: HTMLDivElement | null) => {
    if (el) {
      sentenceElMap.current.set(id, el);
      const h = Math.round(el.offsetHeight);
      if (h > 0) {
        const prev = rowHeightsRef.current.get(id);
        if (prev === undefined || Math.abs(prev - h) >= 8) {
          rowHeightsRef.current.set(id, h);
          if (rowHeightTimerRef.current === null) {
            rowHeightTimerRef.current = window.setTimeout(() => {
              rowHeightTimerRef.current = null;
              setRowHeightVersion((v) => v + 1);
            }, 120);
          }
        }
      }
    } else {
      sentenceElMap.current.delete(id);
    }
  }, []);

  const handlePlaySentenceRow = useCallback((row: SentenceItem) => {
    seekToSentence(row, true);
  }, [seekToSentence]);

  const handleOpenWordContextMenu = useCallback((e: React.MouseEvent, tok: TokenOccurrence, row: SentenceItem) => {
    setContextMenu({
      x: Math.min(e.clientX, window.innerWidth - 196),
      y: Math.min(e.clientY, window.innerHeight - 250),
      sentence: row,
      token: tok,
    });
  }, []);

  const handlePlayWordOnly = useCallback((tok: TokenOccurrence, row: SentenceItem) => {
    seekToWordAt(tok, row, 'once');
  }, [seekToWordAt]);

  const handleToggleWordLoop = useCallback((tok: TokenOccurrence, row: SentenceItem) => {
    seekToWordAt(tok, row, 'loop');
  }, [seekToWordAt]);

  const handlePlayWordContext = useCallback((tok: TokenOccurrence, row: SentenceItem) => {
    seekToWordAt(tok, row, 'context');
  }, [seekToWordAt]);

  const handleToggleSentenceLoopRow = useCallback((sentenceId: number) => {
    setWordLoopWindow(null);
    setSingleLoop((v) => {
      const next = !v;
      if (next) {
        engineRef.current.lockCue(sentenceId);
      }
      return next;
    });
  }, []);

  const handleOpenWordInspectorRow = useCallback((tok: TokenOccurrence, row: SentenceItem) => {
    void openLookup('word', tok.surface, row, true);
    inspectRef.current?.scrollIntoView({
      behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth',
      block: 'nearest',
    });
  }, [openLookup]);

  const handleDismissFocusedWord = useCallback(() => {
    setFocusedWord(null);
    setWordLoopWindow(null);
  }, []);

  const handleOpenNoteRow = useCallback((row: SentenceItem) => {
    setNoteId(row.id);
    setNoteDraft(row.note || '');
  }, []);

  const handleCloseNoteRow = useCallback(() => {
    setNoteId(null);
  }, []);

  const handleStartEditRow = useCallback((row: SentenceItem) => {
    setEditingSentenceId((prev) => {
      if (prev === row.id) return null;
      setEditDraft({
        text_ru: row.source_line ?? row.text_ru,
        text_zh: row.text_zh,
        text_en: row.text_en,
        start_ms: row.start_ms,
        end_ms: row.end_ms,
      });
      return row.id;
    });
  }, []);

  const biliConfigured = Boolean(readiness?.bilibili?.configured);
  const biliConfiguredState: boolean | null =
    readiness && typeof readiness.bilibili?.configured === 'boolean'
      ? readiness.bilibili.configured
      : null;

  runRepairRef.current = runRepair;

  const repairCourse = () => {
    if (playerError) setAttempt(a => a + 1);
    if (starting || pollingActive) {
      setNotice('字幕任务正在运行，已保留当前进度');
      return;
    }
    if (!video) {
      void loadData(true);
      return;
    }
    setNotice('正在检查字幕、词轴和缺失译文…');
    void runRepair('auto_repair');
  };
  React.useImperativeHandle(repairRef, () => repairCourse);

  // When a user saves Bilibili SESSDATA and returns to an empty failed/cancelled Bilibili lesson,
  // automatically trigger a single caption refetch so they don't get stuck staring at the old failure state.
  useEffect(() => {
    const currentVideoId = video?.id ?? null;
    const prev = prevBiliConfiguredRef.current;
    const prevConfigured = prev.videoId === currentVideoId ? prev.configured : null;
    prevBiliConfiguredRef.current = { videoId: currentVideoId, configured: biliConfiguredState };

    if (
      shouldAutoRetryAfterBiliConfigured({
        videoId: currentVideoId,
        sourcePlatform: video?.source_platform,
        status,
        sentenceCount: sentences.length,
        pollingActive,
        starting,
        prevConfigured,
        currConfigured: biliConfiguredState,
        alreadyAutoRetriedVideoId: autoRetriedBiliVideoRef.current,
      })
    ) {
      autoRetriedBiliVideoRef.current = currentVideoId;
      setNotice('已检测到 B 站凭据，正在自动重试获取字幕…');
      void runRepairRef.current?.('refetch_captions', true);
    }
  }, [video?.id, video?.source_platform, status, sentences.length, pollingActive, starting, biliConfiguredState]);

  const liveCues = showingPreview ? asrPreview : undefined;
  const liveIndex = activePreview(liveCues, currentTimeMs - subtitleOffsetMs);
  const transcript = useMemo(() => video && (<>
            {!showingPreview && !filteredSentences.length && sentences.length > 0 ? (
              <div className="py-12 text-center text-sm">
                {notesOnly ? '没有匹配的笔记' : '没有匹配的字幕'}
                <button className="ml-3 underline" onClick={() => {setSearchText('');setNotesOnly(false);}}>清除筛选</button>
              </div>
            ) : liveCues?.length ? (
              displayMode !== 'blind' && <LiveTranscript cues={liveCues} active={liveIndex}
                follow={autoFollow && !userScrolledAway} language={videoLang} display={displayMode}
                fontSize={ruFontSize} seek={seekToMs} offset={subtitleOffsetMs} />
            ) : filteredSentences.length === 0 ? (
              <section className="caption-empty" aria-busy={pollingActive}>
                <BookOpenText size={25}/>
                <h3>{pollingActive ? (enhancing ? '正在显示精听原文' : '正在准备精听原文') : status === 'cancelled' ? '已取消获取' : '暂时没有字幕'}</h3>
                {pollingActive ? <>
                  <progress aria-label="字幕获取进度" value={video.pipeline_progress || 5} max={100}/>
                </> : <>
                  {video.caption_message && <p>{video.caption_message}</p>}
                  {(() => {
                    const actions = resolveCaptionEmptyActions({
                      sourcePlatform: video.source_platform,
                      errorCode: video.caption_error_code,
                      fallbackReason: video.caption_diagnostics?.fallback_reason,
                      captionMessage: video.caption_message,
                      detectedMismatchLang,
                      bilibiliConfigured: biliConfigured,
                    });
                    const { isBili, isYouTube, isBlockedOrRestricted, primaryAction, biliSettingsLabel } = actions;
                    const canLocalAsr = video.caption_diagnostics?.asr_available !== false;
                    const primaryBtnCls =
                      'px-3 py-1.5 rounded text-xs font-medium text-white flex items-center gap-1.5 cursor-pointer disabled:opacity-50';
                    const secondaryBtnCls =
                      'px-3 py-1.5 rounded border text-xs flex items-center gap-1.5 cursor-pointer disabled:opacity-50';
                    const retryButton = (
                      <button
                        key="retry-captions"
                        type="button"
                        disabled={starting || pollingActive}
                        onClick={() => void runRepair('refetch_captions', true)}
                        className={primaryAction === 'retry_captions' ? primaryBtnCls : secondaryBtnCls}
                        style={
                          primaryAction === 'retry_captions'
                            ? { backgroundColor: 'var(--accent)' }
                            : { borderColor: 'var(--border-subtle)' }
                        }
                      >
                        <RotateCw size={13} />
                        {starting ? '正在重试…' : '重试获取字幕'}
                      </button>
                    );
                    const biliSettingsButton = (
                      <button
                        key="bili-settings"
                        type="button"
                        onClick={() => onOpenSettings('sync')}
                        className={primaryAction === 'configure_bilibili' ? primaryBtnCls : secondaryBtnCls}
                        style={
                          primaryAction === 'configure_bilibili'
                            ? { backgroundColor: 'var(--accent)' }
                            : { borderColor: 'var(--border-subtle)' }
                        }
                      >
                        <Settings size={13} />
                        {biliSettingsLabel}
                      </button>
                    );
                    return (
                      <>
                        {isYouTube && isBlockedOrRestricted && (
                          <div
                            className="w-full max-w-md text-left p-3 rounded-md border text-xs space-y-1.5 mt-1"
                            style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)', color: 'var(--text-secondary)' }}
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-medium" style={{ color: 'var(--text-primary)' }}>
                                节点受限时 5 秒手动恢复
                              </span>
                              {video.url && /^https?:\/\//i.test(video.url) && (
                                <a
                                  href={video.url}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="inline-flex items-center gap-1 underline font-medium"
                                  style={{ color: 'var(--accent)' }}
                                >
                                  打开原视频 <ExternalLink size={11} />
                                </a>
                              )}
                            </div>
                            <ol className="space-y-0.5 list-none pl-0 m-0">
                              <li>① 打开原视频 → 展开简介点「显示转录稿」</li>
                              <li>② 全选并复制文字记录</li>
                              <li>③ 点下方「粘贴文字记录」自动识别（支持非标准 SRT 格式）</li>
                            </ol>
                          </div>
                        )}
                        <div className="flex flex-wrap items-center justify-center gap-2 mt-2">
                          {detectedMismatchLang && (
                            <button
                              type="button"
                              disabled={starting || pollingActive}
                              onClick={() => void handleSwitchLanguageAndRefetch(detectedMismatchLang)}
                              className={primaryBtnCls}
                              style={{ backgroundColor: 'var(--accent)' }}
                            >
                              <Languages size={13} />
                              {starting ? '正在切换…' : `切换为${LANG_META[detectedMismatchLang].zhName}并获取`}
                            </button>
                          )}
                          {isBili ? (
                            biliConfigured ? (
                              <>
                                {retryButton}
                                {canLocalAsr && (
                                  <button
                                    type="button"
                                    onClick={() => openImportModal('local_asr')}
                                    className="px-3 py-1.5 rounded border text-xs cursor-pointer"
                                    style={{ borderColor: 'var(--border-subtle)' }}
                                  >
                                    尝试本地 ASR 转写
                                  </button>
                                )}
                                <button
                                  type="button"
                                  onClick={() => openImportModal('file')}
                                  className="px-3 py-1.5 rounded border text-xs cursor-pointer"
                                  style={{ borderColor: 'var(--border-subtle)' }}
                                >
                                  导入字幕 / 粘贴文本
                                </button>
                                {biliSettingsButton}
                              </>
                            ) : (
                              <>
                                {biliSettingsButton}
                                <button
                                  type="button"
                                  onClick={() => openImportModal('file')}
                                  className="px-3 py-1.5 rounded border text-xs cursor-pointer"
                                  style={{ borderColor: 'var(--accent)', color: 'var(--accent)' }}
                                >
                                  导入字幕 / 粘贴文本
                                </button>
                                {retryButton}
                                {canLocalAsr && (
                                  <button
                                    type="button"
                                    onClick={() => openImportModal('local_asr')}
                                    className="px-3 py-1.5 rounded border text-xs cursor-pointer"
                                    style={{ borderColor: 'var(--border-subtle)' }}
                                  >
                                    尝试本地 ASR 转写
                                  </button>
                                )}
                              </>
                            )
                          ) : (
                            <>
                              {isYouTube ? (
                                <button
                                  type="button"
                                  onClick={() => openImportModal('youtube_transcript')}
                                  className={primaryAction === 'paste_youtube_transcript'
                                    ? 'px-3 py-1.5 rounded text-xs font-medium text-white cursor-pointer'
                                    : 'px-3 py-1.5 rounded border text-xs cursor-pointer'}
                                  style={primaryAction === 'paste_youtube_transcript'
                                    ? { backgroundColor: 'var(--accent)' }
                                    : { borderColor: 'var(--border-subtle)' }}
                                >
                                  {isBlockedOrRestricted ? '粘贴文字记录（5 秒恢复）' : '粘贴 YouTube 文字记录'}
                                </button>
                              ) : (
                                <button
                                  type="button"
                                  onClick={() => openImportModal('file')}
                                  className="px-3 py-1.5 rounded border text-xs cursor-pointer"
                                  style={{ borderColor: 'var(--border-subtle)' }}
                                >
                                  导入字幕 / 粘贴文本
                                </button>
                              )}
                              {retryButton}
                              {canLocalAsr && (
                                <button
                                  type="button"
                                  onClick={() => openImportModal('local_asr')}
                                  className="px-3 py-1.5 rounded border text-xs cursor-pointer"
                                  style={{ borderColor: 'var(--border-subtle)' }}
                                >
                                  尝试本地 ASR 转写
                                </button>
                              )}
                            </>
                          )}
                        </div>
                      </>
                    );
                  })()}
                  <details>
                    <summary>其他导入方式</summary>
                    <button onClick={() => openImportModal('file')}>导入 SRT / VTT</button>
                    <button onClick={() => openImportModal('local_asr')}>本地音视频转写</button>
                  </details>
                </>}
              </section>
            ) : (
              <>
                {virtualWindow.topPadPx > 0 && (
                  <div aria-hidden="true" style={{ height: virtualWindow.topPadPx }} />
                )}
                {filteredSentences
                  .slice(virtualWindow.startIndex, virtualWindow.endIndex)
                  .map((s, relIdx) => {
                    const idx = virtualWindow.startIndex + relIdx;
                    const isActive = s.id === activeSentenceId;
                    const isFocusedSentence = focusedWord?.sentenceId === s.id;
                    const isEditingRow = editingSentenceId === s.id;
                    const isNoteOpenRow = noteId === s.id;
                    const nextSentence = !searchText && !notesOnly ? sentences[idx + 1] ?? null : null;
                    return (
                      <SentenceRow
                        key={s.id}
                        sentence={s}
                        nextSentence={nextSentence?.seq_index === s.seq_index + 1 ? nextSentence : null}
                        videoLang={videoLang}
                        isActive={isActive}
                        activeTokenIndex={isActive ? activeTokenIdx : -1}
                        focusedTokenId={isFocusedSentence ? focusedWord.token.id : null}
                        wordLoopActive={Boolean(wordLoopWindow && wordLoopWindow.mode === 'loop' && wordLoopWindow.sentenceId === s.id)}
                        singleLoopActive={isFocusedSentence ? singleLoop : false}
                        playbackRate={isFocusedSentence ? playbackRate : 1}
                        isEditing={isEditingRow}
                        editDraft={isEditingRow ? editDraft : EMPTY_EDIT_DRAFT}
                        isNoteOpen={isNoteOpenRow}
                        noteDraft={isNoteOpenRow ? noteDraft : ''}
                        noteBusy={isNoteOpenRow ? noteBusy : false}
                        displayMode={displayMode}
                        isRevealed={revealedSentences.has(s.id)}
                        isTranslationCollapsed={collapsedTransIds.has(s.id)}
                        stressMode={stressMode}
                        showAmbiguousHint={showAmbiguousHint}
                        copyWithStress={copyWithStress}
                        showMasteryColors={showMasteryColors}
                        ruFontSize={ruFontSize}
                        setElRef={setRowRef}
                        onPlaySentence={handlePlaySentenceRow}
                        onCopySentence={handleCopySentence}
                        onClickWord={handleClickWord}
                        onOpenWordContextMenu={handleOpenWordContextMenu}
                        onPlayWordOnly={handlePlayWordOnly}
                        onToggleWordLoop={handleToggleWordLoop}
                        onPlayWordContext={handlePlayWordContext}
                        onToggleSentenceLoop={handleToggleSentenceLoopRow}
                        onChangeDrillRate={handleChangePlaybackRate}
                        onQuickSaveWord={handleQuickSaveWord}
                        onOpenWordInspector={handleOpenWordInspectorRow}
                        onDismissFocusedWord={handleDismissFocusedWord}
                        onHoverStart={handleTokenHoverStart}
                        onHoverEnd={handleTokenHoverEnd}
                        onDismissHover={dismissHover}
                        onPhraseMouseUp={handleSentenceMouseUp}
                        onToggleBookmark={handleToggleBookmark}
                        onToggleSentenceTranslation={toggleSentenceTranslation}
                        onOpenNote={handleOpenNoteRow}
                        onCloseNote={handleCloseNoteRow}
                        onChangeNoteDraft={setNoteDraft}
                        onSaveNote={handleSaveNote}
                        onStartEdit={handleStartEditRow}
                        onChangeEditDraft={setEditDraft}
                        onSaveEdit={handleSaveEdit}
                        onMergeNext={handleMergeNext}
                        onRestoreOriginal={handleRestoreOriginal}
                      />
                    );
                  })}
                {virtualWindow.bottomPadPx > 0 && (
                  <div aria-hidden="true" style={{ height: virtualWindow.bottomPadPx }} />
                )}
              </>
            )}
  </>), [video, showingPreview, liveCues, liveIndex, autoFollow, userScrolledAway, subtitleOffsetMs, seekToMs, pollingActive, enhancing, status, detectedMismatchLang, biliConfigured, starting, openImportModal, filteredSentences, virtualWindow.startIndex, virtualWindow.endIndex, virtualWindow.topPadPx, virtualWindow.bottomPadPx, sentences, notesOnly, searchText, videoLang, activeSentenceId, activeTokenIdx,
    focusedWord, wordLoopWindow, singleLoop, playbackRate, editingSentenceId, editDraft, noteId, noteDraft, noteBusy,
    displayMode, revealedSentences, collapsedTransIds, stressMode, showAmbiguousHint, copyWithStress, showMasteryColors, ruFontSize,
    setRowRef, handlePlaySentenceRow, handleCopySentence, handleClickWord, handleOpenWordContextMenu, handlePlayWordOnly, handleToggleWordLoop, handlePlayWordContext, handleToggleSentenceLoopRow, handleChangePlaybackRate, handleQuickSaveWord, handleOpenWordInspectorRow, handleDismissFocusedWord,
    handleTokenHoverStart, handleTokenHoverEnd, dismissHover, handleSentenceMouseUp, handleToggleBookmark,
    toggleSentenceTranslation, handleOpenNoteRow, handleCloseNoteRow, handleSaveNote, handleStartEditRow, handleSaveEdit, handleMergeNext, handleRestoreOriginal]);

  useEffect(()=>{
    if (!success) return;
    const id = setTimeout(()=>setSuccess(null), 2600);
    return ()=>clearTimeout(id);
  },[success]);
  const [focusMode, setFocusMode] = useState(false);
  useEffect(() => {
    function dismiss(event: KeyboardEvent | PointerEvent) {
      if (document.querySelector('dialog[open], [role="dialog"]') || contextMenu) return;
      if (event instanceof KeyboardEvent) {
        if (event.key !== 'Escape' || document.fullscreenElement) return;
        if (selectedLookup) closeLookup();
        else if (readingOptions || drillOptions) {
          setReadingOptions(false);
          setDrillOptions(false);
        } else setFocusMode(false);
      } else if (event.target instanceof Element) {
        if (selectedLookup && matchMedia('(max-width:850px), (max-height:680px)').matches &&
            event.target.closest('.study-transcript') &&
            !event.target.closest('button, input, textarea, .word-token, .word-drill-bar')) closeLookup();
      }
    }
    // Collapsing the toolbar on pointerdown moves the intended target before click.
    function dismissReading(event: MouseEvent) {
      if (event.target instanceof Element && !event.target.closest('.study-tools,dialog,[role=dialog]')) {
        setReadingOptions(false);
      }
    }
    document.addEventListener('click',dismissReading);
    document.addEventListener('keydown',dismiss);
    document.addEventListener('pointerdown',dismiss);
    return () => {
      document.removeEventListener('click',dismissReading);
      document.removeEventListener('keydown',dismiss);
      document.removeEventListener('pointerdown',dismiss);
    };
  }, [selectedLookup, contextMenu, readingOptions, drillOptions, pauseOnLookup]);

  if (loading) {
    return (
      <div className="study h-screen flex flex-col overflow-hidden" style={{ backgroundColor: 'var(--bg-page)' }}>
        <header
          className="h-11 px-4 border-b flex items-center justify-between shrink-0 gap-3"
          style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
        >
          <div className="flex items-center gap-2.5 min-w-0">
            <button
              type="button"
              aria-label="Слушай 返回资料库"
              onClick={onBack}
              className="study-brand-home shrink-0"
            >
              <Brand compact as="span" anchorId="workbench" dockHidden={splashDocking} dockLanded={splashLanded} />
            </button>
            <button
              aria-label="返回资料库" onClick={onBack}
              className="px-2 py-1 rounded text-xs flex items-center gap-1 border cursor-pointer hover:opacity-85 shrink-0"
              style={{ borderColor: 'var(--border-subtle)' }}
            >
              <ArrowLeft size={14} />
              资料库
            </button>
          </div>
        </header>
        <Skeleton study/>
      </div>
    );
  }
  const scrubMax = Math.max(1000, durationMs || sentences.at(-1)?.end_ms || 0, currentTimeMs);

  if (error || !video) {
    return (
      <div className="h-screen flex flex-col items-center justify-center gap-3 text-sm">
        <p className="text-red-500">{error || '未找到该学习单元'}</p>
        <button onClick={onBack} className="px-3 py-1.5 rounded border cursor-pointer">返回资料库</button>
      </div>
    );
  }

  return (
    <div data-focus={focusMode} className="study h-screen flex flex-col overflow-hidden" style={{ backgroundColor: 'var(--bg-page)' }}>
      {playerState === 'ended' ? <Toast key="ended" message="本次播放已完成"/> :
        success && <Toast message={success.text}/>}
      <EditionBand time={formatMs(currentTimeMs)} />
      {/* Slim Top Bar */}
      <header
        className="h-11 px-4 border-b flex items-center justify-between shrink-0 gap-3"
        style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
      >
        <div className="flex items-center gap-2.5 min-w-0">
          <button
            type="button"
            aria-label="Слушай 返回资料库"
            onClick={returnToLibrary}
            className="study-brand-home shrink-0"
          >
            <Brand compact as="span" anchorId="workbench" dockHidden={splashDocking} dockLanded={splashLanded} />
          </button>
          <button
            aria-label="返回资料库" onClick={returnToLibrary}
            className="px-2 py-1 rounded text-xs flex items-center gap-1 border cursor-pointer hover:opacity-85 shrink-0"
            style={{ borderColor: 'var(--border-subtle)' }}
          >
            <ArrowLeft size={14} />
            资料库
          </button>
          <h1 className="font-medium text-sm truncate" lang={videoLang}>
            {video.channel==='Слушай Built-in Fixture' ? video.title.split('（')[0] : video.title}
          </h1>
          <a
            href={video.url}
            target="_blank"
            rel="noreferrer"
            className="text-xs flex items-center gap-0.5 shrink-0 hover:underline"
            style={{ color: 'var(--text-muted)' }}
          >
            {video.source_platform === 'bilibili'
              ? 'B 站原视频'
              : (!video.source_platform || video.source_platform === 'youtube')
                ? 'YouTube'
                : '原链接'} <ExternalLink size={11} />
          </a>
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          {onUpdateStatusChange && (
            <UpdateHeaderPill
              compact
              status={updateStatus}
              onStatusChange={onUpdateStatusChange}
              onRevealBanner={onRevealUpdateBanner}
            />
          )}
          <button
            type="button"
            aria-label={`今日日期 ${todayYmd}，查看学习足迹与观看记录`}
            data-tip="查看学习日历、观看历史与错题记录"
            onClick={() => onOpenCorpus('history')}
            className="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border text-xs font-mono font-semibold cursor-pointer hover:opacity-90"
            style={{
              borderColor: 'var(--border-subtle)',
              backgroundColor: 'var(--bg-page)',
              color: 'var(--text-primary)',
              fontVariantNumeric: 'tabular-nums',
            }}
          >
            <CalendarDays size={13} style={{ color: 'var(--accent)' }} />
            <time dateTime={todayYmd}>{todayYmd}</time>
          </button>
          <ModeButtons focus={focusMode} toggle={()=>setFocusMode(v=>!v)}/>
          {isAdmin && !isReadOnlyContent && video.channel !== 'Слушай Built-in Fixture' && (
            <button
              aria-label={video.visibility === 'catalog' ? '管理精选设置' : '发布到精选库'}
              data-tip={video.visibility === 'catalog' ? '管理精选设置' : '发布到精选库'}
              onClick={() => setShowPublishModal(true)}
              className="px-2.5 py-1 rounded text-xs flex items-center gap-1 border cursor-pointer"
              style={{ borderColor: video.visibility === 'catalog' ? 'var(--accent)' : 'var(--border-subtle)', color: video.visibility === 'catalog' ? 'var(--accent)' : undefined }}
            >
              <CloudUpload size={13} />
              {video.visibility === 'catalog' ? '已精选' : '发布精选'}
            </button>
          )}
          <button
            aria-label="深度分析" data-tip="深度分析" onClick={() => setShowInsights(true)}
            className="px-2.5 py-1 rounded text-xs flex items-center gap-1 border cursor-pointer"
          >
            <Sparkles size={13} />
            深度分析
          </button>
          <button
            data-tour="corpus-entry"
            aria-label="语料库" data-tip="语料库" onClick={() => onOpenCorpus('items')}
            className="px-2.5 py-1 rounded text-xs flex items-center gap-1 border cursor-pointer"
            style={{ borderColor: 'var(--border-subtle)' }}
          >
            <BookMarked size={13} />
            语料库
          </button>
          <ThemeToggleButton
            dark={dark}
            onToggle={onToggleDark}
            ariaLabel="切换主题"
            size={16}
            className="study-theme-switch"
          />
          <button
            data-tour="settings-entry"
            aria-label="设置" data-tip="设置" onClick={() => onOpenSettings('account')}
            className="px-2.5 py-1 rounded text-xs flex items-center gap-1 border cursor-pointer"
            style={{ borderColor: 'var(--border-subtle)' }}
          >
            <Settings size={13} />
            设置
          </button>
        </div>
      </header>

      {/* Main Resizable Split Pane (45% / 55% default) */}
      {isOffline && (
        <div className="study-offline-bar" role="status">
          <WifiOff size={14} />
          <span>离线只读模式 · 已加载本地缓存字幕与词卡</span>
        </div>
      )}
      {(notice || savingFailed) && <div className="study-warning" role="alert">
        {notice || '进度尚未保存，正在重试连接…'}
        {notice && <button onClick={() => setNotice('')} aria-label="关闭提示"><X size={16}/></button>}
      </div>}
      <div className="study-layout flex-1 flex min-h-0 overflow-hidden">
        {/* LEFT PANE: Video + Controls + Word Inspector */}
        <section
          aria-label="精听播放器"
          className="study-media h-full flex flex-col border-r"
          style={{
            '--left': `${leftPct}%`,
            backgroundColor: 'var(--bg-panel)',
            borderColor: 'var(--border-subtle)',
          } as React.CSSProperties}
        >
          {/* YouTube Player Area */}
          <div className="study-screen relative w-full aspect-video bg-black shrink-0">
            <div ref={playerContainerRef} className="w-full h-full" />
            {playerError && (
              <div role="alert" className="absolute inset-0 bg-black text-white p-5 flex flex-col items-center justify-center text-center gap-2 text-xs">
                <Lock size={22} className="text-amber-400" />
                <p className="max-w-md opacity-85 leading-relaxed">{playerError.message}</p>
                <div className="mt-1 flex flex-wrap items-center justify-center gap-2">
                  <button className="underline cursor-pointer" onClick={() => setAttempt(a => a + 1)}>
                    {playerError.embedBlocked ? '重试 YouTube 嵌入' : '重新加载'}
                  </button>
                  {(!video.source_platform || video.source_platform === 'youtube') && isYouTubeFallbackStream && (
                    <button
                      className="px-3 py-1 rounded bg-white/15 hover:bg-white/25 cursor-pointer"
                      onClick={() => {
                        setPlayerError(null);
                        setYtStreamFallbackVideoId(null);
                        setAttempt(a => a + 1);
                      }}
                    >
                      重试 YouTube 嵌入
                    </button>
                  )}
                  {(!video.source_platform || video.source_platform === 'youtube') && !isYouTubeFallbackStream && !playerError.embedBlocked && (
                    <button
                      className="px-3 py-1 rounded bg-white/15 hover:bg-white/25 cursor-pointer"
                      onClick={() => {
                        setPlayerError(null);
                        setYtStreamFallbackVideoId(video.id);
                      }}
                    >
                      改用本地直连播放
                    </button>
                  )}
                  <button
                    className="px-3 py-1 rounded bg-white/15 hover:bg-white/25 cursor-pointer"
                    onClick={() => document.getElementById('study-file')?.click()}
                  >
                    选择本地音视频
                  </button>
                  <a
                    href={(!video.source_platform || video.source_platform === 'youtube')
                      ? youtubeWatchUrl(video.youtube_id, currentTimeMs)
                      : video.url}
                    target="_blank"
                    rel="noreferrer"
                    className="px-3 py-1 rounded bg-white/15 hover:bg-white/25"
                  >
                    {video.source_platform === 'bilibili'
                      ? '在 B 站打开原视频'
                      : (!video.source_platform || video.source_platform === 'youtube')
                        ? '在 YouTube 打开原视频'
                        : '打开原视频'}
                  </a>
                </div>
              </div>
            )}
          </div>

          {/* Slim Progress Scrub Bar directly under Video */}
          <div className="px-3.5 pt-2 pb-1 border-b flex items-center gap-2 shrink-0" style={{ borderColor: 'var(--border-subtle)' }}>
            <input
              type="range"
              aria-label="视频播放进度"
              min={0}
              max={scrubMax}
              aria-valuetext={formatMs(currentTimeMs)}
              style={{'--played': (currentTimeMs / scrubMax * 100) + '%'} as React.CSSProperties}
              value={currentTimeMs}
              onChange={(e) => seekToMs(Number(e.target.value))}
              className="w-full h-1.5 accent-[var(--accent)] cursor-pointer"
            />
            <span className="text-xs font-mono whitespace-nowrap" style={{ color: 'var(--text-secondary)' }}>
              {formatMs(currentTimeMs)} / {formatMs(durationMs)}
            </span>
          </div>

          {/* Primary Transport Bar (with horizontal draggable volume control below video) */}
          {drillOptions && <button className="portrait-only drill-dismiss" aria-label="关闭练习面板" onClick={() => setDrillOptions(false)} />}
          <div data-expanded={drillOptions} className="study-transport px-3.5 py-2 border-b space-y-2 shrink-0" style={{ borderColor: 'var(--border-subtle)' }}>
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <div className="portrait-only drill-heading">
                <strong>练习与播放设置</strong>
                <button type="button" aria-label="收起练习设置" onClick={() => setDrillOptions(false)}><X size={18}/></button>
              </div>
              <div className="study-play flex items-center gap-1.5">
                <button
                  onClick={togglePlay}
                  className="px-3 py-1.5 rounded text-xs font-medium text-white flex items-center gap-1 cursor-pointer"
                  style={{ backgroundColor: 'var(--accent)' }}
                  aria-label="播放/暂停" aria-pressed={playerState === 'playing'} aria-keyshortcuts="Space" data-tip="播放/暂停 (Space)"
                >
                  {playerState === 'playing' ? <Pause size={14} /> : <Play size={14} />}
                  {playerState === 'playing' ? '暂停' : '播放'}
                </button>
                <button
                  onClick={playPrev}
                  className="p-1.5 rounded border cursor-pointer"
                  style={{ borderColor: 'var(--border-subtle)' }}
                  aria-label="上一句" aria-keyshortcuts="ArrowLeft A" data-tip="上一句 (A / ←)"
                >
                  <SkipBack size={15} />
                </button>
                <button
                  onClick={replayCurrent}
                  className="p-1.5 rounded border cursor-pointer"
                  style={{ borderColor: 'var(--border-subtle)' }}
                  aria-label="重播当前句" aria-keyshortcuts="R" data-tip="重播当前句 (R)"
                >
                  <RotateCcw size={14} />
                </button>
                <button
                  onClick={playNext}
                  className="p-1.5 rounded border cursor-pointer"
                  style={{ borderColor: 'var(--border-subtle)' }}
                  aria-label="下一句" aria-keyshortcuts="ArrowRight D" data-tip="下一句 (D / →)"
                >
                  <SkipForward size={15} />
                </button>
                <button aria-label="快退 5 秒" data-tip="快退 5 秒" onClick={() => seekToMs(liveTimeMsRef.current - 5000)}><RotateCcw size={13}/>5</button>
                <button aria-label="快进 5 秒" data-tip="快进 5 秒" onClick={() => seekToMs(liveTimeMsRef.current + 5000)}>5<RotateCw size={13}/></button>

              </div>

              <div className="study-volume flex items-center gap-2">
                {/* Horizontal Draggable Volume Capsule directly below video */}
                <div className="study-volume-pill" data-muted={muted || volume === 0 ? 'true' : 'false'}>
                  <button
                    type="button"
                    aria-keyshortcuts="M"
                    onClick={toggleMute}
                    className="study-volume-mute"
                    title={muted || volume === 0 ? '取消静音 (M)' : '静音 (M)'}
                    aria-label={muted || volume === 0 ? '取消静音' : '静音'}
                    aria-pressed={muted || volume === 0}
                  >
                    {muted || volume === 0 ? (
                      <VolumeX size={15} />
                    ) : volume <= 50 ? (
                      <Volume1 size={15} />
                    ) : (
                      <Volume2 size={15} />
                    )}
                  </button>
                  <input
                    type="range"
                    aria-label="音量调节"
                    aria-valuetext={`${muted ? 0 : volume}%`}
                    min={0}
                    max={100}
                    step={1}
                    value={muted ? 0 : volume}
                    style={{ '--vol': `${muted ? 0 : volume}%` } as React.CSSProperties}
                    onPointerDown={() => { volumeDraggingRef.current = true; }}
                    onPointerUp={() => { volumeDraggingRef.current = false; }}
                    onPointerCancel={() => { volumeDraggingRef.current = false; }}
                    onBlur={() => { volumeDraggingRef.current = false; }}
                    onInput={(e) => handleVolumeChange(Number((e.target as HTMLInputElement).value))}
                    onChange={(e) => handleVolumeChange(Number(e.target.value))}
                    className="study-volume-slider"
                    title={`音量 ${muted ? 0 : volume}%`}
                  />
                  <span className="study-volume-pct">
                    {muted ? 0 : volume}%
                  </span>
                </div>

                <select
                  value={playbackRate}
                  onChange={(e) => handleChangePlaybackRate(Number(e.target.value))}
                  className="text-xs px-2 py-1 rounded border"
                  style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                  aria-label="播放倍速" title="播放倍速"
                >
                  {rates.map((r) => (
                    <option key={r} value={r}>{r}x</option>
                  ))}
                </select>
              </div>
            </div>

            {playerState === 'playing' && (muted || ytReportsMuted) && (
              <div className="flex items-center justify-between px-2.5 py-1 rounded text-xs" style={{ backgroundColor: 'var(--status-learning)' }}>
                <span>已静音</span>
                <button
                  type="button"
                  onClick={() => {
                    const v = volume > 0 ? volume : 80;
                    handleVolumeChange(v);
                    adapterRef.current?.unMute();
                  }}
                  className="font-medium underline cursor-pointer"
                  style={{ color: 'var(--accent)' }}
                >
                  恢复声音
                </button>
              </div>
            )}

            <div role="group" aria-label="精听练习" className="study-drills flex items-center gap-1.5 flex-wrap text-xs">
              <button
                aria-pressed={singleLoop} onClick={() => setSingleLoop((v) => !v)}
                className="px-2 py-1 rounded border flex items-center gap-1 cursor-pointer"
                style={{
                  borderColor: singleLoop ? 'var(--accent)' : 'var(--border-subtle)',
                  backgroundColor: singleLoop ? 'var(--accent-soft)' : 'transparent',
                  color: singleLoop ? 'var(--accent)' : 'var(--text-secondary)',
                }}
                aria-label="单句循环" aria-keyshortcuts="L" data-tip="单句循环 (L)"
              >
                <Repeat size={12} />
                {singleLoop ? `复读 ×${repeatTarget || '∞'}` : '单句循环'}
              </button>

              <button
                aria-pressed={autoPause} onClick={() => setAutoPause((v) => !v)}
                className="px-2 py-1 rounded border cursor-pointer"
                style={{
                  borderColor: autoPause ? 'var(--accent)' : 'var(--border-subtle)',
                  backgroundColor: autoPause ? 'var(--accent-soft)' : 'transparent',
                  color: autoPause ? 'var(--accent)' : 'var(--text-secondary)',
                }}
                aria-label="每句结束自动暂停" aria-keyshortcuts="P" data-tip="每句结束自动暂停 (P)"
              >
                句末暂停
              </button>

              <button
                aria-pressed={abStartMs !== null} onClick={() => {
                  const nowMs = liveTimeMsRef.current;
                  if (abStartMs === null) setAbStartMs(nowMs);
                  else if (abEndMs === null) setAbEndMs(Math.max(nowMs, abStartMs + 500));
                  else {
                    setAbStartMs(null);
                    setAbEndMs(null);
                  }
                }}
                className="px-2 py-1 rounded border cursor-pointer"
                style={{
                  borderColor: abStartMs !== null ? 'var(--accent)' : 'var(--border-subtle)',
                  backgroundColor: abStartMs !== null ? 'var(--accent-soft)' : 'transparent',
                  color: abStartMs !== null ? 'var(--accent)' : 'var(--text-secondary)',
                }}
              >
                {abStartMs === null
                  ? 'A-B 循环'
                  : abEndMs === null
                    ? `A=${formatMs(abStartMs)} · 设B`
                    : `A-B ${formatMs(abStartMs)}-${formatMs(abEndMs)} ✕`}
              </button>

              <button className="study-options" aria-label="练习设置及音量" data-tip="练习设置及音量" onClick={() => setDrillOptions(v => !v)} aria-expanded={drillOptions}><SlidersHorizontal size={14}/>练习设置</button>
              {canSwitchAudioVideo && (
                <button
                  type="button"
                  className="study-options"
                  aria-label={streamMode === 'video' ? '切到省流音频模式' : '切到视频画面模式'}
                  aria-busy={streamSwitching}
                  disabled={streamSwitching}
                  data-tip={streamMode === 'video' ? '省流音频模式' : '视频画面模式'}
                  onClick={() => void handleSwitchStreamMode()}
                >
                  {streamMode === 'video' ? <Headphones size={14} /> : <Video size={14} />}
                  <span>{streamSwitching ? '切换中…' : streamMode === 'video' ? '切音频' : '看视频'}</span>
                </button>
              )}
              {(() => {
                const hasSavedLocalMedia = Boolean(
                  video.media_video_key?.startsWith(`local/${video.id}/`) ||
                    video.media_audio_key?.startsWith(`local/${video.id}/`),
                );
                const usingLocalMedia = Boolean(localFile || hasSavedLocalMedia);
                return (
                  <>
                    <button
                      className="study-local"
                      aria-label={usingLocalMedia ? (isStreamHosted && !hasSavedLocalMedia ? '切回托管媒体' : '切回原在线源') : '本地播放'}
                      title={localFile?.name || (hasSavedLocalMedia ? '已持久保存本地音视频，点击切回原在线源' : '选择本地音视频播放并保存到本地数据目录')}
                      onClick={() => {
                        if (localFile) {
                          setLocalFile(null);
                        } else if (hasSavedLocalMedia) {
                          api
                            .deleteLocalMedia(video.id)
                            .then((res) => {
                              setVideo((prev) =>
                                prev
                                  ? { ...prev, media_video_key: res.media_video_key, media_audio_key: res.media_audio_key }
                                  : prev,
                              );
                              setNotice('已切回原在线媒体源');
                            })
                            .catch(() => setNotice('切回在线源失败，请稍后重试'));
                        } else {
                          document.getElementById('study-file')?.click();
                        }
                      }}
                    >
                      <MonitorPlay size={14} />
                      <span>
                        {usingLocalMedia
                          ? isStreamHosted && !hasSavedLocalMedia
                            ? '切回托管媒体'
                            : '切回在线源'
                          : '本地播放'}
                      </span>
                    </button>
                    <input
                      id="study-file"
                      type="file"
                      hidden
                      accept="audio/*,video/*"
                      onChange={(e) => {
                        const picked = e.target.files?.[0];
                        e.target.value = '';
                        if (!picked) return;
                        setLocalFile(picked);
                        if (!isReadOnlyContent) {
                          api
                            .uploadLocalMedia(video.id, picked)
                            .then((res) => {
                              setVideo((prev) =>
                                prev
                                  ? { ...prev, media_video_key: res.media_video_key, media_audio_key: res.media_audio_key }
                                  : prev,
                              );
                              setNotice('已保存到本地库，下次重新打开也会自动保留');
                            })
                            .catch(() => {});
                        }
                      }}
                    />
                  </>
                );
              })()}
              {drillOptions && <>
              <select
                value={repeatTarget}
                onChange={(e) => setRepeatTarget(Number(e.target.value))}
                className="px-1.5 py-1 rounded border text-xs"
                style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                aria-label="单句循环次数" title="单句循环次数"
              >
                <option value={0}>重复: ∞</option>
                <option value={2}>重复: 2次</option>
                <option value={3}>重复: 3次</option>
                <option value={5}>重复: 5次</option>
              </select>

              <select
                value={repeatGapMs}
                onChange={(e) => setRepeatGapMs(Number(e.target.value))}
                className="px-1.5 py-1 rounded border text-xs"
                style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                aria-label="重复间隔" title="每次重复间隔停顿"
              >
                <option value={0}>间隔: 0s</option>
                <option value={500}>间隔: 0.5s</option>
                <option value={1000}>间隔: 1s</option>
                <option value={2000}>间隔: 2s</option>
              </select>

              <select
                value={leadMs}
                onChange={(e) => {
                  const v = Number(e.target.value);
                  setLeadMs(v);
                  setLagMs(v);
                }}
                className="px-1.5 py-1 rounded border text-xs"
                style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                aria-label="句缓冲" title="句前提前量与句后延后量"
              >
                <option value={0}>句缓冲: 0ms</option>
                <option value={150}>句缓冲: ±150ms</option>
                <option value={300}>句缓冲: ±300ms</option>
                <option value={500}>句缓冲: ±500ms</option>
              </select>

              <select
                aria-label="词前提前量"
                value={wordLeadMs}
                onChange={(e) => setWordLeadMs(Number(e.target.value))}
                className="px-1.5 py-1 rounded border text-xs"
                style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                title="词前提前量"
              >
                <option value={0}>词提前: 0ms</option>
                <option value={100}>词提前: 100ms</option>
                <option value={140}>词提前: 140ms</option>
                <option value={200}>词提前: 200ms</option>
                <option value={250}>词提前: 250ms</option>
              </select>
              </>}
            </div>
          </div>

          {/* Selected Word / Phrase Inspector */}
          <div ref={inspectRef} className={'study-inspector ' + (selectedLookup ? 'is-open' : '')}>
            {selectedLookup ? (
              <WordInspector
                key={selectedLookup.sentence.id + ':' + selectedLookup.text}
                language={videoLang}
                mode={selectedLookup.mode}
                text={selectedLookup.text}
                sentenceText={selectedLookup.sentence.text_ru}
                analysis={analysis}
                translation={lookupTrans}
                deepExplain={deepExplain}
                compareItems={compareItems}
                loading={lookupLoading}
                deepLoading={deepLoading}
                compareLoading={compareLoading}
                onRequestDeepExplain={handleRequestDeepExplain}
                onRequestCompare={handleRequestCompare}
                onReplaySentence={() => seekToSentence(selectedLookup.sentence, true)}
                onSaveToCorpus={handleSaveToCorpus}
                onUpdateMastery={handleUpdateMastery}
                onStressUpdated={handleStressUpdated}
                readiness={readiness}
                onOpenSettings={(tab) => onOpenSettings(tab)}
                onEnableFreeTranslateAndRetry={() => void handleEnableFreeTranslateAndRetryLookup()}
                onRetryLookup={() => {
                  if (selectedLookup) {
                    void openLookup(selectedLookup.mode, selectedLookup.text, selectedLookup.sentence, false);
                  }
                }}
                savedNotice={savedNotice}
                onClose={closeLookup}
              />
            ) : (
              <details className="study-keys">
                <summary>键盘快捷键</summary>
                <div><kbd>Space</kbd>播放 / 暂停 <kbd>←</kbd><kbd>→</kbd>切换句子 <kbd>R</kbd>重听 <kbd>L</kbd>循环 <kbd>P</kbd>句末暂停 <kbd>M</kbd>静音</div>
              </details>
            )}
          </div>
        </section>

        {/* Draggable Split Handle */}
        <div
          onMouseDown={() => {
            draggingSplitRef.current = true;
          }}
          className="w-1.5 cursor-col-resize hover:bg-[var(--accent)]/40 transition-colors shrink-0"
          title="拖动调整左右分栏比例"
        />

        {/* RIGHT PANE: Transcript Toolbar + Independent Scrolling Sentences */}
        <section aria-label="字幕阅读区" className="reader flex-1 h-full flex flex-col min-w-0 min-h-0 relative" style={{ backgroundColor: 'var(--bg-page)' }}>
          {sentences.length>0 && <div className="reading-position" aria-label="字幕位置">
            <progress aria-label="当前句位置" max={sentences.length} value={activeIndex+1}/>
            <span>{activeIndex<0?'–':activeIndex+1} / {sentences.length}</span>
          </div>}
          {/* Transcript Toolbar */}
          <div
            data-tour="reader-toolbar"
            role="group" aria-label="字幕工具"
            className="study-tools px-4 py-2 border-b flex flex-wrap items-center gap-2 text-xs shrink-0"
            style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
          >
            <div className="relative flex-1 min-w-[140px] max-w-[220px]">
              <Search size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2" style={{ color: 'var(--text-muted)' }} />
              <input
                value={searchText}
                onChange={(e) => setSearchText(e.target.value)}
                placeholder="搜索字幕和笔记" aria-label="搜索字幕和笔记" type="search"
                className="w-full pl-7 pr-2 py-1 rounded border text-xs outline-none"
                style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
              />
            </div>

            <button type="button" onClick={repairCourse} disabled={starting}
              aria-label="一键修复" title="一键修复 · 检查字幕、词轴和缺失译文，重试出错的播放器"
              className="course-repair shrink-0 px-2 py-1 rounded border cursor-pointer disabled:opacity-50"
              style={{ color: 'var(--accent)', borderColor: 'var(--border-subtle)' }}>
              一键修复
            </button>
            <select aria-label="字幕显示模式"
              value={isEnglish && displayMode === 'all' ? 'source_zh' : isEnglish && displayMode === 'source_en' ? 'source_only' : displayMode}
              onChange={e=>setDisplayMode(e.target.value as DisplayMode)}
              className="px-2 py-1 rounded border text-xs"
              style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}>
              {!isEnglish && <option value="all">{videoLangMeta.short} + 中 + 英</option>}
              <option value="source_zh">{isEnglish ? '英 + 中' : '原文 + 中文'}</option>
              {!isEnglish && <option value="source_en">原文 + 英文</option>}
              <option value="source_only">{isEnglish ? '仅英文' : '仅原文'}</option>
              <option value="blind">盲听</option>
            </select>
            <button
              aria-pressed={displayMode === 'blind'}
              onClick={() => {
                setDisplayMode((m) => (m === 'blind' ? previousMode.current : 'blind'));
                trackUsageEvent('blind_mode_toggle');
              }}
              className="px-2 py-1 rounded border cursor-pointer flex items-center gap-1"
              style={{
                borderColor: displayMode === 'blind' ? 'var(--accent)' : 'var(--border-subtle)',
                backgroundColor: displayMode === 'blind' ? 'var(--accent-soft)' : 'transparent',
                color: displayMode === 'blind' ? 'var(--accent)' : 'var(--text-muted)',
              }}
              aria-label="盲听" data-tip="盲听"
            >
              <EyeOff size={12} />
              <span>{displayMode === 'blind' ? '看原文' : '盲听'}</span>
            </button>

            <button className="study-options follow-toggle" aria-pressed={autoFollow && !userScrolledAway}
              aria-label="自动跟随当前句" onClick={() => {
                setAutoFollow(!autoFollow || userScrolledAway);
                setUserScrolledAway(false);
              }}><Target size={14}/><span>{userScrolledAway ? '恢复跟随' : '跟随'}</span></button>
            <button className="study-options" aria-label="阅读设置" data-tip="阅读设置" onClick={() => setReadingOptions(v=>!v)} aria-expanded={readingOptions}><SlidersHorizontal size={14}/>阅读</button>
            <button aria-label="只看笔记" data-tip="只看笔记" aria-pressed={notesOnly} className="study-options" onClick={() => setNotesOnly(v=>!v)}><StickyNote size={14}/></button>
            {/* Permanent compact subtitle sync offset fine-tuning */}
            <div
              role="group"
              aria-label="字幕偏移微调"
              title="字幕时间偏移微调（点击中间归零；负值提前，正值延后）"
              className="inline-flex items-center border rounded-md overflow-hidden shrink-0 whitespace-nowrap"
              style={{
                borderColor: subtitleOffsetMs !== 0 ? 'var(--accent)' : 'var(--border-subtle)',
                backgroundColor: 'var(--bg-page)',
              }}
            >
              <button
                type="button"
                aria-label="字幕提前 0.2 秒"
                onClick={() => adjustSubtitleOffset(subtitleOffsetMs - 200)}
                className="px-1.5 py-0.5 text-[11px] font-mono cursor-pointer hover:bg-[var(--bg-subtle)]"
                style={{ color: 'var(--text-secondary)', borderRadius: 0 }}
              >
                -0.2s
              </button>
              <button
                type="button"
                aria-label="重置字幕偏移为 0"
                title={subtitleOffsetMs === 0 ? '字幕时间偏移 0.0s（点击归零）' : `当前字幕偏移 ${formatOffsetSec(subtitleOffsetMs)}（点击归零）`}
                onClick={() => adjustSubtitleOffset(0)}
                className="px-1.5 py-0.5 text-[11px] font-mono border-x cursor-pointer hover:bg-[var(--bg-subtle)] min-w-[46px] text-center"
                style={{
                  borderColor: 'var(--border-subtle)',
                  color: subtitleOffsetMs !== 0 ? 'var(--accent)' : 'var(--text-muted)',
                  backgroundColor: subtitleOffsetMs !== 0 ? 'var(--accent-soft)' : 'transparent',
                  borderRadius: 0,
                }}
              >
                {formatOffsetSec(subtitleOffsetMs)}
              </button>
              <button
                type="button"
                aria-label="字幕延后 0.2 秒"
                onClick={() => adjustSubtitleOffset(subtitleOffsetMs + 200)}
                className="px-1.5 py-0.5 text-[11px] font-mono cursor-pointer hover:bg-[var(--bg-subtle)]"
                style={{ color: 'var(--text-secondary)', borderRadius: 0 }}
              >
                +0.2s
              </button>
            </div>
            {readingOptions && <div className="study-menu" role="group" aria-label="阅读设置">
            <button type="button" className="course-repair study-options" disabled={starting}
              onClick={() => { setReadingOptions(false); repairCourse(); }}>一键修复</button>
            <button type="button" className="study-options" aria-pressed={displayMode === 'all' || displayMode === 'source_zh'}
              onClick={() => setDisplayMode(m => m === 'all' && !isEnglish ? 'source_en' : m === 'source_zh' || m === 'all' ? 'source_only' : m === 'source_en' && !isEnglish ? 'all' : 'source_zh')}>
              中文翻译
            </button>
            {!isEnglish && <button type="button" className="study-options" aria-pressed={displayMode === 'all' || displayMode === 'source_en'}
              onClick={() => setDisplayMode(m => m === 'all' ? 'source_zh' : m === 'source_en' ? 'source_only' : m === 'source_zh' ? 'all' : 'source_en')}>
              英文翻译
            </button>}
            {videoLang === 'ru' && (
              <button type="button" className="study-options" aria-pressed={rawLines} disabled={pollingActive}
                onClick={() => {
                  rawLinesRef.current = !rawLines;
                  setRawLines(!rawLines);
                  setEditingSentenceId(null);
                  setReadingOptions(false);
                  void loadData(true);
                }}>
                {rawLines ? '按俄语原句显示' : '查看原始分行'}
              </button>
            )}
            {supportsStress && (
              <>
                <select
                  aria-label="重音显示模式"
                  value={stressMode}
                  onChange={(e) => setStressMode(e.target.value as StressMode)}
                  className="px-1.5 py-1 rounded border"
                  style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                  title="俄语词典重音显示模式（仅展示已词典核实重音）"
                >
                  <option value="reliable">重音: 全部已核实</option>
                  <option value="new_only">重音: 仅未掌握词</option>
                  <option value="off">重音: 隐藏</option>
                </select>
                <button
                  type="button"
                  aria-pressed={showAmbiguousHint}
                  onClick={() => setShowAmbiguousHint((v) => !v)}
                  className="px-2 py-1 rounded border cursor-pointer"
                  style={{
                    borderColor: showAmbiguousHint ? 'var(--accent)' : 'var(--border-subtle)',
                    color: showAmbiguousHint ? 'var(--accent)' : 'var(--text-muted)',
                  }}
                  title="对多规范变体或语境歧义词显示轻量虚线下划线提示（不强行标唯一重音）"
                >
                  歧义提示
                </button>
                <button
                  type="button"
                  aria-pressed={copyWithStress}
                  onClick={() => setCopyWithStress((v) => !v)}
                  className="px-2 py-1 rounded border cursor-pointer"
                  style={{
                    borderColor: copyWithStress ? 'var(--accent)' : 'var(--border-subtle)',
                    color: copyWithStress ? 'var(--accent)' : 'var(--text-muted)',
                  }}
                  title="默认复制纯原文（自动去掉重音符号），开启后复制带重音俄语文本"
                >
                  {copyWithStress ? '复制: 带重音' : '复制: 纯原文'}
                </button>
              </>
            )}

            <button
              aria-pressed={showMasteryColors} onClick={() => setShowMasteryColors((v) => !v)}
              className="px-2 py-1 rounded border cursor-pointer"
              style={{
                borderColor: showMasteryColors ? 'var(--accent)' : 'var(--border-subtle)',
                color: showMasteryColors ? 'var(--accent)' : 'var(--text-muted)',
              }}
              title="切换生词低饱和度颜色标记"
            >
              词色
            </button>

            {/* Font size */}
            <div className="flex items-center border rounded overflow-hidden" style={{ borderColor: 'var(--border-subtle)' }}>
              <button aria-label="减小字号" onClick={() => setRuFontSize((s) => Math.max(18, s - 1))} className="px-1.5 py-1 cursor-pointer hover:bg-[var(--bg-subtle)]">A-</button>
              <span className="px-1.5" style={{ color: 'var(--text-muted)' }}>{ruFontSize}</span>
              <button aria-label="增大字号" onClick={() => setRuFontSize((s) => Math.min(28, s + 1))} className="px-1.5 py-1 cursor-pointer hover:bg-[var(--bg-subtle)]">A+</button>
            </div>

            <select aria-label="字幕行距" value={lineHeight} onChange={e => setLineHeight(Number(e.target.value))}>
              {[1.6,1.8,2.0,2.2].map(v => <option key={v} value={v}>行距 {v}</option>)}
            </select>

            {/* Subtitle offset fine calibration (±0.1s) */}
            <div className="flex items-center border rounded overflow-hidden" style={{ borderColor: 'var(--border-subtle)' }} title="全局字幕时间偏移细调（±0.1s，点击中间归零）">
              <button type="button" onClick={() => adjustSubtitleOffset(subtitleOffsetMs - 100)} className="px-1.5 py-1 cursor-pointer hover:bg-[var(--bg-subtle)]">-0.1s</button>
              <button type="button" onClick={() => adjustSubtitleOffset(0)} className="px-1.5 py-1 cursor-pointer font-mono" style={{ color: subtitleOffsetMs !== 0 ? 'var(--accent)' : 'var(--text-muted)' }}>
                {subtitleOffsetMs >= 0 ? `+${subtitleOffsetMs}` : subtitleOffsetMs}ms
              </button>
              <button type="button" onClick={() => adjustSubtitleOffset(subtitleOffsetMs + 100)} className="px-1.5 py-1 cursor-pointer hover:bg-[var(--bg-subtle)]">+0.1s</button>
            </div>

            </div>}
            {sentences.length > 0 && <div className="caption-actions" role="group" aria-label="字幕管理">
            {!isReadOnlyContent && readingOptions && <button
              onClick={() => openImportModal(video.source_platform && video.source_platform !== 'youtube' ? 'file' : 'youtube_transcript')} data-tip="手动添加字幕" aria-label="导入字幕"
              className="px-2.5 py-1 rounded border flex items-center gap-1 cursor-pointer"
              style={{ borderColor: 'var(--border-subtle)' }}
            >
              <FileUp size={13} />导入字幕
            </button>}
            {!isReadOnlyContent && <button
              onClick={handleBatchTranslate} data-tip="批量翻译" aria-label="批量翻译"
              aria-busy={batchBusy || isTranslating} disabled={batchBusy || starting || pollingActive || sentences.length === 0}
              className="px-2.5 py-1 rounded border flex items-center gap-1 cursor-pointer disabled:opacity-50"
              style={{ borderColor: 'var(--border-subtle)' }}
            >
              <Languages size={13} />
              {batchBusy || isTranslating ? '翻译中...' : '批量翻译'}
            </button>}
            <div ref={exportMenuRef} className="relative inline-flex">
              <button
                type="button"
                onClick={() => setShowExportMenu((v) => !v)}
                data-tip="导出字幕文件（SRT / VTT / 双语文本）"
                aria-label="导出字幕"
                aria-expanded={showExportMenu}
                aria-haspopup="menu"
                disabled={exportBusy || sentences.length === 0}
                className="px-2.5 py-1 rounded border flex items-center gap-1 cursor-pointer disabled:opacity-50"
                style={{ borderColor: 'var(--border-subtle)' }}
              >
                <Download size={13} />
                {exportBusy ? '导出中...' : '导出字幕'}
              </button>
              {showExportMenu && (
                <div
                  role="menu"
                  aria-label="导出字幕格式"
                  className="absolute right-0 top-full mt-1 z-40 min-w-[178px] rounded-md border py-1 shadow-lg text-xs"
                  style={{
                    backgroundColor: 'var(--bg-elevated, var(--bg-page))',
                    borderColor: 'var(--border-subtle)',
                    color: 'var(--text-primary)',
                  }}
                >
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => void handleExportCaptions('srt', 'bilingual', 'SRT 双语字幕')}
                    className="w-full px-3 py-1.5 text-left cursor-pointer hover:bg-[var(--bg-subtle)]"
                  >
                    SRT 双语字幕（.srt）
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => void handleExportCaptions('srt', 'source', 'SRT 仅原文')}
                    className="w-full px-3 py-1.5 text-left cursor-pointer hover:bg-[var(--bg-subtle)]"
                  >
                    SRT 仅原文（.srt）
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => void handleExportCaptions('srt', 'zh', 'SRT 仅中文')}
                    className="w-full px-3 py-1.5 text-left cursor-pointer hover:bg-[var(--bg-subtle)]"
                  >
                    SRT 仅中文（.srt）
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => void handleExportCaptions('vtt', 'bilingual', 'WebVTT 双语字幕')}
                    className="w-full px-3 py-1.5 text-left cursor-pointer hover:bg-[var(--bg-subtle)]"
                  >
                    WebVTT 双语（.vtt）
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => void handleExportCaptions('txt', 'bilingual', '双语文本讲义')}
                    className="w-full px-3 py-1.5 text-left cursor-pointer hover:bg-[var(--bg-subtle)]"
                  >
                    双语精读文本（.txt）
                  </button>
                </div>
              )}
            </div>

            </div>}
            {batchStatus && (
              <span className="text-[11px]" style={{ color: 'var(--accent)' }}>
                {batchStatus}
              </span>
            )}
          </div>

          {readiness && onReadinessChange && (
            <ReadinessBanner
              readiness={readiness}
              activeLanguage={videoLang}
              compact
              onReadinessChange={onReadinessChange}
              onOpenSettings={(tab) => onOpenSettings(tab)}
            />
          )}
          {video.channel === 'Слушай Built-in Fixture' && !localFile && (
            <div className="study-fixture sample-help flex items-center justify-between gap-2">
              <span>示例字幕与视频原声不同步。</span>
              {sentences.length > 0 && (
                <div className="flex items-center gap-3 shrink-0">
                  <button type="button" className="underline cursor-pointer" onClick={() => void openUpgradePreview()}>
                    智能断句预览
                  </button>
                  {supportsStress && (
                    <button type="button" aria-busy={stressReverifying} disabled={stressReverifying} className="underline cursor-pointer" onClick={() => void handleReverifyStress()}>
                      {stressReverifying ? '核验中…' : '核验重音'}
                    </button>
                  )}
                </div>
              )}
            </div>
          )}
          {video.channel !== 'Слушай Built-in Fixture' && (() => {
            const hasMissingTranslation =
              !working && !enhancing && !transitionWatching && translationStats.total > 0 && translationStats.missingAny > 0;
            const translationPct =
              translationStats.total > 0
                ? isEnglish
                  ? Math.round((translationStats.zh / translationStats.total) * 100)
                  : Math.round(((translationStats.zh + translationStats.en) / (translationStats.total * 2)) * 100)
                : 0;
            const pipelineBarPct = isTranslating && translationStats.total > 0
              ? Math.max(8, Math.min(100, translationPct))
              : transitionWatching
                ? Math.max(8, Math.min(100, translationPct || 12))
                : Math.max(8, video.pipeline_progress || 12);
            const progressPair = isEnglish
              ? `中译 ${translationStats.zh}/${translationStats.total}`
              : `中 ${translationStats.zh}/${translationStats.total} · 英 ${translationStats.en}/${translationStats.total}`;
            const statusText = working
              ? pollError
                ? '服务连接中断，正在重连…'
                : liveCues?.length
                  ? `后台转写中 · 已识别至 ${formatMs(liveCues[liveCues.length - 1].end_ms)}${
                      video.caption_message && (video.caption_message.includes('复核') || video.caption_message.includes('重试'))
                        ? ` · ${video.caption_message}`
                        : ''
                    }${elapsedSec > 0 ? ` · ${elapsedSec}s` : ''}`
                  : `${video.caption_message || stageLabelMap[stage] || '正在自动处理课程…'}${elapsedSec > 0 ? ` · 已等待 ${elapsedSec}s` : ''}`
              : enhancing
                ? pollError
                  ? '服务连接中断，正在重连…'
                  : isTranslating && translationStats.total > 0
                    ? `后台翻译中 · ${progressPair}${elapsedSec > 0 ? ` · ${elapsedSec}s` : ''}`
                    : `${video.caption_message || stageLabelMap[stage] || '字幕已就绪 · 正在后台生成翻译…'}${elapsedSec > 0 ? ` · ${elapsedSec}s` : ''}`
                : transitionWatching
                  ? pollError
                    ? '服务连接中断，正在重连…'
                    : translationStats.total > 0
                      ? `${graceMode === 'handoff' ? '正在启动后台翻译' : '正在同步翻译进度'} · ${progressPair}`
                      : '正在准备后台处理…'
                  : (status === 'failed' || status === 'cancelled') && sentences.length === 0
                    ? (video.caption_message || ({
                        NO_CAPTIONS: '该视频未提供可用字幕轨道 · 可手动导入字幕',
                        LANGUAGE_NOT_FOUND: '未找到对应语言字幕轨道 · 可手动导入字幕',
                        RATE_LIMITED: '平台接口暂时限流 · 请稍后重试或粘贴文字记录',
                        REQUEST_BLOCKED: '平台访问受限 · 请检查网络或手动导入字幕',
                        LOGIN_REQUIRED: '需要平台登录凭据 · 请检查配置或手动导入字幕',
                        AUDIO_UNAVAILABLE: '无法读取媒体音轨 · 请确认链接可公开访问或手动导入字幕',
                        NETWORK_TIMEOUT: '字幕抓取超时 · 可点击重试',
                        TASK_INTERRUPTED: '字幕获取已取消',
                      }[video.caption_error_code || ''] || '自动获取未完成 · 可点击重试'))
                    : hasMissingTranslation
                      ? (video.caption_error_code === 'FREE_TRANSLATE_DISABLED' || readiness?.translation.mode === 'disabled')
                        ? `未启用免费翻译兜底 · ${progressPair}`
                        : (video.caption_error_code === 'FREE_TRANSLATE_UNAVAILABLE' || (video.caption_message || '').includes('内置免费翻译暂不可用'))
                          ? `内置免费翻译暂不可用，请配置翻译模型，或导入中英文字幕 · ${progressPair}`
                          : `${status === 'failed' || status === 'cancelled'
                              ? '已保留原字幕'
                              : (isEnglish ? translationStats.zh > 0 : translationStats.zh > 0 || translationStats.en > 0)
                                ? '部分翻译未完成'
                                : readiness?.translation.has_ai_provider
                                  ? '原文已就绪 · 待补全翻译'
                                  : '原文已就绪 · 可用内置免费翻译补全'} · ${progressPair}`
                      : status === 'failed' || status === 'cancelled'
                        ? '已保留原字幕'
                        : sentences.length
                          ? [
                              progressPair,
                              (() => {
                                const src = video.caption_diagnostics?.final_source || '';
                                const asrModel = video.caption_diagnostics?.asr_model || '';
                                if (src.startsWith('caption_cache')) return '本地字幕缓存';
                                if (src.startsWith('youtube_panel')) return '公开文字记录';
                                if (src.includes('asr')) {
                                  const prefix = video.caption_diagnostics?.asr_provider === 'cloud' ? '云端转写' : '语音转写';
                                  return asrModel ? `${prefix} (${asrModel})` : prefix;
                                }
                                return '原文已就绪';
                              })(),
                              video.word_timing_coverage ? `词级对齐 ${Math.round(video.word_timing_coverage * 100)}%` :
                                video.word_timing_source === 'unaligned' ? '无精确时间同步' :
                                video.caption_diagnostics?.final_source?.startsWith('youtube_panel')
                                  ? ((video.caption_message || '').includes('毫秒级') ? '毫秒级段首锚点 · 词轴估算' : '整秒起点 · 结束时间估算')
                                  : '句级时间轴',
                            ].join(' · ')
                          : '尚未获取原文';
            const finalSourceName = video.caption_diagnostics?.final_source || '';
            const asrModelUsed = video.caption_diagnostics?.asr_model || '';
            const asrAvgConf = video.caption_diagnostics?.asr_avg_confidence;
            const isAsrCaption = finalSourceName.includes('asr') || Boolean(asrModelUsed);
            const isLowPrecisionAsr =
              isAsrCaption &&
              (asrModelUsed === 'base' ||
                (!asrModelUsed && finalSourceName.includes('local_asr')) ||
                (typeof asrAvgConf === 'number' && asrAvgConf < 0.72));
            const statusTitle = [
              video.caption_message || '',
              asrModelUsed ? `转写模型 ${asrModelUsed}` : '',
              typeof asrAvgConf === 'number' ? `平均置信度 ${Math.round(asrAvgConf * 100)}%` : '',
              translationStats.total > 0 && (isTranslating || transitionWatching || hasMissingTranslation)
                ? isEnglish
                  ? `中文 ${translationStats.zh}/${translationStats.total}`
                  : `中文 ${translationStats.zh}/${translationStats.total}，英文 ${translationStats.en}/${translationStats.total}`
                : '',
            ].filter(Boolean).join(' · ');

            return (
            <>
              <div role="status" data-idle={!working && !enhancing && !transitionWatching && !hasMissingTranslation} className="study-fixture flex items-center gap-2 justify-between relative">
                <span className="truncate" title={statusTitle}>
                  {statusText}
                </span>
                {working ? (
                  <div ref={modelSwitchMenuRef} className="relative shrink-0 flex items-center gap-3">
                    {previewAvailable && sentences.length > 0 && (
                      <button type="button" className="underline text-xs font-medium"
                        onClick={() => setShowSavedTranscript(saved => !saved)}>
                        {showSavedTranscript ? '看新稿' : '看旧稿'}
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={switchingModel || cancelling}
                      aria-expanded={showModelSwitchMenu}
                      onClick={toggleModelSwitchMenu}
                      className="underline shrink-0 cursor-pointer text-xs font-medium disabled:opacity-50"
                      style={{ color: 'var(--accent)' }}
                    >
                      {switchingModel ? '正在切换…' : '切换模型'}
                    </button>
                    {showModelSwitchMenu && (
                      <div className="word-context-menu" style={{ position: 'absolute', right: 0, top: '100%', marginTop: 4, minWidth: 230 }}>
                        {(asrSwitchStatus?.models || []).map((m) => (
                          <button
                            key={m.id}
                            type="button"
                            disabled={switchingModel || m.state === 'downloading'}
                            onClick={() => {
                              if (m.installed) {
                                void handleSwitchAsrModelMidRun(m.id);
                              } else {
                                setShowModelSwitchMenu(false);
                                onOpenSettings('sync');
                              }
                            }}
                          >
                            {m.label}
                            {m.active ? '（当前）' : m.state === 'downloading' ? `（下载中 ${Math.round(m.progress || 0)}%）` : m.installed ? ' · 立即切换' : `（未下载 · 约 ${m.approx_size_mb} MB）`}
                          </button>
                        ))}
                        <button
                          type="button"
                          onClick={() => {
                            setShowModelSwitchMenu(false);
                            onOpenSettings('sync');
                          }}
                        >
                          管理 / 下载更多模型…
                        </button>
                      </div>
                    )}
                    <button
                      type="button"
                      disabled={cancelling || switchingModel}
                      onClick={() => void handleCancelCaptions()}
                      className="underline shrink-0 cursor-pointer text-xs disabled:opacity-50"
                      style={{ color: 'var(--text-secondary)' }}
                    >
                      {cancelling ? '取消中…' : '取消任务'}
                    </button>
                  </div>
                ) : (
                  <div className="relative shrink-0 flex items-center gap-3">
                    {(status === 'failed' || status === 'cancelled') && sentences.length === 0 ? (
                      <>
                        {detectedMismatchLang && (
                          <button
                            type="button"
                            disabled={starting || pollingActive}
                            className="underline flex items-center gap-1 cursor-pointer font-medium"
                            style={{ color: 'var(--accent)' }}
                            onClick={() => void handleSwitchLanguageAndRefetch(detectedMismatchLang)}
                          >
                            <Languages size={12} />
                            {starting ? '正在切换…' : `切换为${LANG_META[detectedMismatchLang].zhName}并获取`}
                          </button>
                        )}
                        {(() => {
                          const statusActions = resolveCaptionEmptyActions({
                            sourcePlatform: video.source_platform,
                            errorCode: video.caption_error_code,
                            fallbackReason: video.caption_diagnostics?.fallback_reason,
                            captionMessage: video.caption_message,
                            detectedMismatchLang,
                            bilibiliConfigured: biliConfigured,
                          });
                          const retryLink = (
                            <button
                              type="button"
                              disabled={starting || pollingActive}
                              className="underline flex items-center gap-1 cursor-pointer font-medium"
                              style={{
                                color: statusActions.primaryAction === 'retry_captions'
                                  ? 'var(--accent)'
                                  : 'var(--text-secondary)',
                              }}
                              onClick={() => void runRepair('refetch_captions', true)}
                            >
                              <RotateCw size={12} />
                              {starting ? '正在重试…' : '重试获取字幕'}
                            </button>
                          );
                          return (
                            <>
                              {statusActions.showBiliSettingsInStatusBar && !biliConfigured && (
                                <>
                                  <button
                                    type="button"
                                    className="underline flex items-center gap-1 cursor-pointer font-medium"
                                    style={{ color: 'var(--accent)' }}
                                    onClick={() => onOpenSettings('sync')}
                                  >
                                    <Settings size={12} />
                                    {statusActions.biliSettingsLabel}
                                  </button>
                                  <button
                                    type="button"
                                    className="underline cursor-pointer"
                                    style={{ color: 'var(--text-secondary)' }}
                                    onClick={() => openImportModal('file')}
                                  >
                                    上传字幕文件
                                  </button>
                                </>
                              )}
                              {statusActions.isYouTube &&
                                (video.caption_error_code === 'REQUEST_BLOCKED' || video.caption_error_code === 'LOGIN_REQUIRED') && (
                                  <button
                                    type="button"
                                    className="underline cursor-pointer font-medium"
                                    style={{ color: 'var(--accent)' }}
                                    onClick={() => openImportModal('youtube_transcript')}
                                  >
                                    3 步粘贴转录稿
                                  </button>
                                )}
                              {retryLink}
                              {statusActions.showBiliSettingsInStatusBar && biliConfigured && (
                                <button
                                  type="button"
                                  className="underline flex items-center gap-1 cursor-pointer"
                                  style={{ color: 'var(--text-secondary)' }}
                                  onClick={() => onOpenSettings('sync')}
                                >
                                  <Settings size={12} />
                                  {statusActions.biliSettingsLabel}
                                </button>
                              )}
                            </>
                          );
                        })()}
                        {isLowPrecisionAsr && sentences.length > 0 && (
                          <button
                            type="button"
                            className="underline cursor-pointer font-medium"
                            style={{ color: 'var(--accent)' }}
                            title="当前字幕由基础语音模型转写，可在设置中升级 small / large-v3-turbo 或云端 Whisper 后重新转写"
                            onClick={() => onOpenSettings('sync')}
                          >
                            提升转写精度
                          </button>
                        )}
                        {video.caption_diagnostics?.events && video.caption_diagnostics.events.length > 0 && (
                          <button
                            type="button"
                            className="underline cursor-pointer"
                            style={{ color: 'var(--text-muted)' }}
                            onClick={() => setShowDiag((v) => !v)}
                          >
                            {showDiag ? '收起诊断' : '诊断详情'}
                          </button>
                        )}
                      </>
                    ) : (
                      <>
                        {hasMissingTranslation && (
                          <>
                            {(video.caption_error_code === 'FREE_TRANSLATE_DISABLED' || readiness?.translation.mode === 'disabled') ? (
                              <>
                                <button
                                  type="button"
                                  disabled={starting || batchBusy || pollingActive}
                                  className="underline flex items-center gap-1 cursor-pointer font-medium disabled:opacity-50"
                                  style={{ color: 'var(--accent)' }}
                                  onClick={() => void handleEnableFreeTranslateAndRetranslate()}
                                >
                                  <Languages size={12} />
                                  {starting ? '启动中…' : '一键启用免费翻译'}
                                </button>
                                <button
                                  type="button"
                                  className="underline cursor-pointer"
                                  style={{ color: 'var(--text-secondary)' }}
                                  onClick={() => onOpenSettings('ai')}
                                >
                                  配置翻译模型
                                </button>
                              </>
                            ) : (video.caption_error_code === 'FREE_TRANSLATE_UNAVAILABLE' || (video.caption_message || '').includes('内置免费翻译暂不可用')) ? (
                              <>
                                <button
                                  type="button"
                                  disabled={starting || batchBusy || pollingActive}
                                  className="underline flex items-center gap-1 cursor-pointer font-medium disabled:opacity-50"
                                  style={{ color: 'var(--accent)' }}
                                  onClick={() => void runRepair('retranslate', false)}
                                >
                                  <RotateCw size={12} />
                                  {starting ? '重试中…' : '重试免费翻译'}
                                </button>
                                <button
                                  type="button"
                                  className="underline cursor-pointer"
                                  style={{ color: 'var(--text-secondary)' }}
                                  onClick={() => onOpenSettings('ai')}
                                >
                                  配置翻译模型
                                </button>
                                <button
                                  type="button"
                                  className="underline cursor-pointer"
                                  style={{ color: 'var(--text-secondary)' }}
                                  onClick={() => openImportModal('file')}
                                >
                                  导入译文字幕
                                </button>
                              </>
                            ) : (
                              <button
                                type="button"
                                disabled={starting || batchBusy || pollingActive}
                                className="underline flex items-center gap-1 cursor-pointer font-medium disabled:opacity-50"
                                style={{ color: 'var(--accent)' }}
                                title={isEnglish ? '仅补全缺失的中文翻译，保留已有译文' : '仅补全缺失的中文或英文翻译，保留已有译文'}
                                onClick={() => void runRepair('retranslate', false)}
                              >
                                <Languages size={12} />
                                {starting ? '启动中…' : readiness?.translation.has_ai_provider ? '补全缺失翻译' : '免费补全中文翻译'}
                              </button>
                            )}
                          </>
                        )}
                        {isLowPrecisionAsr && sentences.length > 0 && (
                          <button
                            type="button"
                            className="underline cursor-pointer font-medium"
                            style={{ color: 'var(--accent)' }}
                            title="当前字幕由基础语音模型转写，可在设置中升级 small / large-v3-turbo 或云端 Whisper 后重新转写"
                            onClick={() => onOpenSettings('sync')}
                          >
                            提升转写精度
                          </button>
                        )}
                        {video.caption_diagnostics?.events && video.caption_diagnostics.events.length > 0 && (
                          <button
                            type="button"
                            className="underline cursor-pointer"
                            style={{ color: 'var(--text-muted)' }}
                            onClick={() => setShowDiag((v) => !v)}
                          >
                            {showDiag ? '收起诊断' : '诊断详情'}
                          </button>
                        )}
                        <button
                          type="button"
                          disabled={starting || pollingActive}
                          className="underline flex items-center gap-1 cursor-pointer disabled:opacity-50"
                          aria-expanded={showRepairMenu} onClick={() => setShowRepairMenu((v) => !v)}
                        >
                          <Wrench size={12} />
                          {status === 'failed' ? '重试/修复' : '课程修复'}
                        </button>
                        {showRepairMenu && !pollingActive && (
                          <div className="word-context-menu" style={{ position: 'absolute', right: 0, top: '100%', marginTop: 4 }}>
                            <button type="button" onClick={() => void openUpgradePreview()}>
                              智能断句{supportsStress ? '与重音' : ''}升级预览
                            </button>
                            {supportsStress && (
                              <button type="button" disabled={stressReverifying} onClick={() => void handleReverifyStress()}>
                                {stressReverifying ? '正在核验全课重音…' : '重新核验全课俄语重音'}
                              </button>
                            )}
                            <button type="button" onClick={() => void handleRestoreRawCues()}>
                              恢复原始字幕分段
                            </button>
                            <button type="button" onClick={() => void runRepair('auto_repair', false)}>
                              自动补全缺失项（词轴/翻译）
                            </button>
                            <button type="button" onClick={() => void runRepair('align_words', true)}>
                              补全精确单词时间戳
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setShowRepairMenu(false);
                                localAlignInputRef.current?.click();
                              }}
                            >
                              用本地音频对齐当前字幕
                            </button>
                            <button type="button" onClick={() => void runRepair('verify_audio', true)}>
                              音频抽样三级复验
                            </button>
                            {translationStats.missingAny > 0 && (
                              <button type="button" onClick={() => void runRepair('retranslate', false)}>
                                {isEnglish ? '补全缺失中文翻译（保留已有）' : '补全缺失中英翻译（保留已有）'}
                              </button>
                            )}
                            <button type="button" onClick={() => void runRepair('retranslate', true)}>
                              {isEnglish ? '重新生成中文翻译' : '重新生成中英翻译'}
                            </button>
                            <button type="button" onClick={() => void runRepair('retranscribe', true)}>
                              重新高精度转写（当前模型）
                            </button>
                            {isLowPrecisionAsr && (
                              <button
                                type="button"
                                onClick={() => {
                                  setShowRepairMenu(false);
                                  onOpenSettings('sync');
                                }}
                              >
                                切换更高精度语音模型…
                              </button>
                            )}
                            <button type="button" onClick={() => void runRepair('refetch_captions', true)}>
                              重新获取原文字幕
                            </button>
                          </div>
                        )}
                      </>
                    )}
                    <input
                      ref={localAlignInputRef}
                      type="file"
                      accept=".mp3,.m4a,.wav,.ogg,.flac,.aac,.opus,.mp4,.webm,.mkv,.mov,audio/*,video/*"
                      hidden
                      onChange={(e) => void handleAlignLocalAudioFile(e)}
                    />
                  </div>
                )}
              </div>
              {showDiag && video.caption_diagnostics?.events && video.caption_diagnostics.events.length > 0 && (
                <div
                  className="px-4 py-2 border-b text-[11px] font-mono space-y-1 max-h-48 overflow-y-auto"
                  style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}
                >
                  <div>
                    任务 {video.caption_diagnostics.task_id?.slice(0, 8)} · 耗时 {video.caption_diagnostics.elapsed_ms ?? 0}ms · 最终来源 {video.caption_diagnostics.final_source || video.caption_diagnostics.provider || '—'}
                    {video.caption_diagnostics.asr_model ? ` · 模型 ${video.caption_diagnostics.asr_model}` : ''}
                    {typeof video.caption_diagnostics.asr_avg_confidence === 'number' ? ` · 置信度 ${Math.round(video.caption_diagnostics.asr_avg_confidence * 100)}%` : ''}
                    {video.caption_diagnostics.fallback_reason ? ` · fallback: ${video.caption_diagnostics.fallback_reason}` : ''}
                  </div>
                  {video.caption_diagnostics.events.map((ev, i) => (
                    <div key={i}>
                      [{ev.elapsed_ms ?? 0}ms] {ev.stage} ({ev.provider || '-'}) → {ev.status}
                      {ev.language_code ? ` lang=${ev.language_code}` : ''}
                      {ev.is_generated != null ? (ev.is_generated ? ' [auto]' : ' [manual]') : ''}
                      {ev.http_status != null ? ` http=${ev.http_status}` : ''}
                      {ev.error_code ? ` [${ev.error_code}]` : ''}
                      {ev.exception_type ? ` (${ev.exception_type})` : ''}
                      {ev.tracks_count != null ? ` tracks=${ev.tracks_count}` : ''}
                      {ev.cues_count != null ? ` cues=${ev.cues_count}` : ''}
                      {ev.valid_text_length != null ? ` chars=${ev.valid_text_length}` : ''}
                      {ev.selection_reason ? ` · ${ev.selection_reason}` : ''}
                      {ev.detail ? ` · ${ev.detail}` : ''}
                    </div>
                  ))}
                </div>
              )}
              {(working || enhancing || transitionWatching) && (
                <div className="study-pipeline-bar" aria-hidden="true">
                  <div style={{ width: `${pipelineBarPct}%` }} />
                </div>
              )}
            </>
            );
          })()}
          {/* Subtitle List (Editorial typography-first, independent scroll) */}
          <div
            ref={subtitleListRef}
            onWheel={() => { if (autoFollow) setUserScrolledAway(true); }}
            onTouchMove={() => { if (autoFollow) setUserScrolledAway(true); }}
            onPointerDown={e => { if (autoFollow && e.target === e.currentTarget) setUserScrolledAway(true); }}
            onKeyDown={e => { if (autoFollow && ['PageUp','PageDown','Home','End','ArrowDown','ArrowUp'].includes(e.key)) setUserScrolledAway(true); }}
            onScroll={handleTranscriptScroll}
            tabIndex={0}
            style={{'--reading-leading':lineHeight} as React.CSSProperties}
            className="study-transcript flex-1 overflow-y-auto px-6 py-4 space-y-1"
          >
            {transcript}
          </div>

          {/* Floating "Return to current playback position" button when manually scrolled */}
          {userScrolledAway && !notesOnly && !searchText && (activeSentenceId !== null || liveIndex >= 0) && (
            <button
              onClick={() => {
                setUserScrolledAway(false);
                setAutoFollow(true);
              }}
              className="study-return absolute bottom-5 right-6 px-3 py-1.5 rounded-full shadow-md text-xs text-white flex items-center gap-1.5 cursor-pointer"
              style={{ backgroundColor: 'var(--accent)' }}
            >
              <Target size={13} />
              回到第 {(liveCues ? liveIndex : activeIndex) + 1} 句
            </button>
          )}
        </section>
      </div>

      {/* Hover Quick Tooltip (stays open when pointer moves into tooltip) */}
      {hoverTip && (
        <div
          onMouseEnter={() => {
            if (hoverTimerRef.current) window.clearTimeout(hoverTimerRef.current);
          }}
          onMouseLeave={() => setHoverTip(null)}
          className="study-hover fixed z-40 rounded-md border shadow-md pointer-events-auto"
          style={{
            left: hoverTip.x,
            top: hoverTip.y,
            translate: hoverTip.above ? '0 -100%' : undefined,
            maxHeight: hoverTip.above ? hoverTip.y - 12 : window.innerHeight - hoverTip.y - 12,
          }}
        >
          <div className="study-hover-head">
            <span className="study-hover-word ru-text" lang={videoLang}>{hoverTip.word}</span>
            {hoverTip.lemma && hoverTip.lemma.toLowerCase() !== hoverTip.word.replace(/\u0301/g, '').toLowerCase() && (
              <span className="study-hover-lemma" lang={videoLang}>→ {hoverTip.lemma}</span>
            )}
          </div>
          {hoverTip.zh && (
            <div className="study-hover-zh" lang="zh-CN">
              {hoverTip.zh}
            </div>
          )}
          {hoverTip.en && (
            <div className="study-hover-en" lang="en">
              {hoverTip.en}
            </div>
          )}
          {hoverTip.loading && !hoverTip.zh && !hoverTip.en && (
            <div className="study-hover-loading">释义加载中…</div>
          )}
          {hoverTip.startMs != null && (
            <div className="study-hover-meta">
              <span>{formatMsPrecise(hoverTip.startMs)}</span>
              <span>{hoverTip.timingSource === 'caption' || hoverTip.timingSource === 'asr' ? '精确词轴' : '估算'}</span>
            </div>
          )}
        </div>
      )}

      {/* Right-click Word Intensive-Listening Quick Menu */}
      {contextMenu && (
        <div
          className="word-context-menu"
          style={{ left: contextMenu.x, top: contextMenu.y }}
          onClick={(e) => e.stopPropagation()}
        >
          <button type="button" onClick={() => handleClickWord(contextMenu.token, contextMenu.sentence)}>
            <span>▶ 从此词起播</span>
          </button>
          <button type="button" onClick={() => seekToWordAt(contextMenu.token, contextMenu.sentence, 'once')}>
            <span>仅听当前单词</span>
          </button>
          <button type="button" onClick={() => seekToWordAt(contextMenu.token, contextMenu.sentence, 'loop')}>
            <span>{wordLoopWindow?.tokenId === contextMenu.token.id && wordLoopWindow.mode === 'loop' ? '✓ 停止单词循环' : '循环播放该单词'}</span>
          </button>
          <button type="button" onClick={() => seekToWordAt(contextMenu.token, contextMenu.sentence, 'context')}>
            <span>播放词+前后语境</span>
          </button>
          <button type="button" onClick={() => { setContextMenu(null); setSingleLoop((v) => !v); seekToSentence(contextMenu.sentence, true); }}>
            <span>循环当前句子</span>
          </button>
          <button type="button" onClick={() => { void handleQuickSaveWord(contextMenu.token, contextMenu.sentence); setContextMenu(null); }}>
            <span>收藏到个人语料库</span>
          </button>
          <button type="button" onClick={() => { void openLookup('word', contextMenu.token.surface, contextMenu.sentence, true); setContextMenu(null); }}>
            <span>{isEnglish ? '查看释义与词典' : '查看完整词形/语法'}</span>
          </button>
        </div>
      )}

      {showImport && (
        <SubtitleImportModal
          videoId={video.id}
          hasContent={sentences.length > 0}
          languageCode={videoLang}
          videoUrl={video.url}
          sourcePlatform={video.source_platform}
          initialTab={importTab}
          onClose={() => setShowImport(false)}
          onImported={handleImported}
        />
      )}

      {showUpgradeModal && (
        <UpgradePreviewModal
          languageCode={videoLang}
          preview={upgradePreview}
          loading={upgradeLoading}
          applying={upgradeApplying}
          error={upgradeError}
          applyResult={upgradeResult}
          onApply={applySemanticUpgrade}
          onClose={() => setShowUpgradeModal(false)}
        />
      )}

      {/* Mobile One-Hand Intensive Listening Bar (<= 760px) */}
      <nav className="study-mobile-bar" aria-label="移动端精听控制">
        <button type="button" aria-label="上一句" onClick={playPrev}>
          <SkipBack size={18} />
        </button>
        <button type="button" aria-label="重播当前句" onClick={replayCurrent}>
          <RotateCcw size={17} />
        </button>
        <button
          type="button"
          className="mobile-play-btn"
          aria-label="播放/暂停"
          aria-pressed={playerState === 'playing'}
          onClick={togglePlay}
        >
          {playerState === 'playing' ? <Pause size={18} /> : <Play size={18} />}
        </button>
        <button type="button" className="portrait-only" aria-label="下一句" onClick={playNext}>
          <SkipForward size={18} />
        </button>
        <button
          type="button"
          aria-label="单句循环"
          aria-pressed={singleLoop}
          onClick={() => setSingleLoop((v) => !v)}
        >
          <Repeat size={17} />
        </button>
        <button
          type="button"
          aria-label="切换倍速"
          onClick={() => {
            const mobileRates = [0.75, 1, 1.25, 1.5];
            const idx = mobileRates.indexOf(playbackRate);
            const next = mobileRates[(idx + 1) % mobileRates.length];
            handleChangePlaybackRate(next);
          }}
        >
          {playbackRate}x
        </button>
        <button
          type="button"
          aria-label="偏移微调"
          onClick={() => adjustSubtitleOffset(subtitleOffsetMs === 0 ? -200 : subtitleOffsetMs < 0 ? 200 : 0)}
        >
          {subtitleOffsetMs === 0 ? '0s' : formatOffsetSec(subtitleOffsetMs)}
        </button>
        <button type="button" className="portrait-only" aria-label="练习与播放设置"
          aria-expanded={drillOptions} onClick={() => setDrillOptions(v => !v)}>
          <SlidersHorizontal size={18} />
        </button>
      </nav>

      {showPublishModal && video && (
        <CatalogPublishModal
          video={video}
          topics={catalogTopics}
          onClose={() => setShowPublishModal(false)}
          onUpdated={() => loadData(true)}
        />
      )}

      {showInsights && (
        <VideoInsightsModal
          videoId={video.id}
          videoTitle={video.title}
          languageCode={videoLang}
          onJumpToMs={(ms) => {
            const target = sentences.find((s) => s.start_ms === ms) || sentences[0];
            if (target) seekToSentence(target, true);
          }}
          onDataUpdated={() => loadData(true)}
          onClose={() => setShowInsights(false)}
        />
      )}
    </div>
  );
};
