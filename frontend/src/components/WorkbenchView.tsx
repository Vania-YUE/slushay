import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import './workbench.css';
import { LocalMediaAdapter } from '../media/localMediaAdapter';
import {
  StickyNote, RotateCw, SlidersHorizontal, X, MonitorPlay, BookOpenText, ArrowLeft,
  BookMarked,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  EyeOff,
  FileUp,
  Languages,
  Lock,
  Moon,
  Pause,
  Play,
  Repeat,
  RotateCcw,
  Search,
  Settings,
  Sparkles,
  Sun,
  Target,
  Volume1,
  Volume2,
  VolumeX,
  Wrench,
} from 'lucide-react';
import { api } from '../api/client';
import {
  YouTubeAdapter,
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
  CompareTranslationItem,
  DisplayMode,
  LanguageConfig,
  LearningLanguage,
  MasteryStatus,
  MorphAnalysisResponse,
  SemanticResegmentResponse,
  SentenceItem,
  StressDetail,
  StressMode,
  TokenOccurrence,
  TranslationResponse,
  UpgradePreviewResponse,
  VideoItem,
} from '../types';
import { formatMs, formatMsPrecise } from '../utils/time';
import { SubtitleImportModal } from './SubtitleImportModal';
import { UpgradePreviewModal } from './UpgradePreviewModal';
import { VideoInsightsModal } from './VideoInsightsModal';
import { WordInspector } from './WordPopover';

interface WorkbenchViewProps {
  videoId: number;
  initialSeekMs?: number;
  languages: LanguageConfig[];
  activeLanguage: LearningLanguage;
  dark: boolean;
  pauseOnLookup: boolean;
  onSyncLanguage: (lang: LearningLanguage) => void;
  onToggleDark: () => void;
  onBack: () => void;
  onOpenSettings: () => void;
  onOpenCorpus: () => void;
}

const RATES = [0.5, 0.75, 1, 1.25, 1.5, 2];

export const WorkbenchView: React.FC<WorkbenchViewProps> = ({
  videoId,
  initialSeekMs,
  languages,
  activeLanguage,
  dark,
  pauseOnLookup,
  onSyncLanguage,
  onToggleDark,
  onBack,
  onOpenSettings,
  onOpenCorpus,
}) => {
  const [video, setVideo] = useState<VideoItem | null>(null);
  const [sentences, setSentences] = useState<SentenceItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  // Split pane width (default 45% left / 55% right)
  const [leftPct, setLeftPct] = useState(45);
  const draggingSplitRef = useRef(false);

  // Player & Sync state
  const playerContainerRef = useRef<HTMLDivElement>(null);
  const adapterRef = useRef<PlayerAdapter | null>(null);
  const engineRef = useRef<SubtitleSyncEngine>(new SubtitleSyncEngine());
  const loopResumeTimerRef = useRef<number | null>(null);
  const [localFile, setLocalFile] = useState<File | null>(null);
  const [rates, setRates] = useState(RATES);
  const [attempt, setAttempt] = useState(0);
  const [readingOptions, setReadingOptions] = useState(false);
  const [drillOptions, setDrillOptions] = useState(false);
  const [notice, setNotice] = useState('');
  const [noteId, setNoteId] = useState<number | null>(null);
  const [noteDraft, setNoteDraft] = useState('');
  const [noteBusy, setNoteBusy] = useState(false);
  const pendingSave = useRef('');
  const loadedId = useRef(0);
  const dataSeq = useRef(0);
  const [lineHeight, setLineHeight] = useState(() => Number(localStorage.getItem('slushay_leading')) || 1.6);
  const [notesOnly, setNotesOnly] = useState(false);
  const inspectRef = useRef<HTMLDivElement>(null);
  const [savingFailed, setSavingFailed] = useState(false);

  const [playerState, setPlayerState] = useState<PlayerState>('unstarted');
  const [playerError, setPlayerError] = useState<PlayerErrorInfo | null>(null);
  const [currentTimeMs, setCurrentTimeMs] = useState(0);
  const [durationMs, setDurationMs] = useState(0);
  const [playbackRate, setPlaybackRate] = useState(1);
  const [volume, setVolume] = useState<number>(() => {
    const raw = Number(localStorage.getItem('slushay_volume') ?? '80');
    return Number.isFinite(raw) && raw >= 0 && raw <= 100 ? raw : 100;
  });
  const [muted, setMuted] = useState<boolean>(false);
  const [ytReportsMuted, setYtReportsMuted] = useState<boolean>(false);
  const [activeSentenceId, setActiveSentenceId] = useState<number | null>(null);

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

  // Right pane display settings (5 trilingual/blind modes persisted in localStorage)
  const [searchText, setSearchText] = useState('');
  const [displayMode, setDisplayMode] = useState<DisplayMode>(() => {
    const saved = localStorage.getItem('slushay_display_mode');
    if (saved && ['all', 'source_zh', 'source_en', 'source_only', 'blind'].includes(saved)) {
      return saved as DisplayMode;
    }
    return 'all';
  });
  const [revealedSentences, setRevealedSentences] = useState<Set<number>>(() => new Set());
  const [collapsedTransIds, setCollapsedTransIds] = useState<Set<number>>(() => new Set());
  const [wordLeadMs, setWordLeadMs] = useState<number>(() => {
    const raw = Number(localStorage.getItem('slushay_word_lead_ms') ?? '140');
    return Number.isFinite(raw) && raw >= 0 && raw <= 400 ? raw : 140;
  });
  const [stressMode, setStressMode] = useState<StressMode>(() => {
    const saved = localStorage.getItem('slushay_stress_mode');
    return saved === 'off' || saved === 'new_only' || saved === 'reliable' ? saved : 'reliable';
  });
  const [showAmbiguousHint, setShowAmbiguousHint] = useState(() => localStorage.getItem('slushay_stress_hint') === '1');
  const [copyWithStress, setCopyWithStress] = useState(() => localStorage.getItem('slushay_copy_stress') === '1');
  const [autoFollow, setAutoFollow] = useState(true);
  const [userScrolledAway, setUserScrolledAway] = useState(false);
  const [ruFontSize, setRuFontSize] = useState(() => Number(localStorage.getItem("slushay_font")) || 21);
  const [showMasteryColors, setShowMasteryColors] = useState(() => localStorage.getItem('slushay_word_color') === '1');
  useEffect(() => {
    localStorage.setItem('slushay_font', String(ruFontSize));
    localStorage.setItem('slushay_leading', String(lineHeight));
    localStorage.setItem('slushay_word_color', showMasteryColors ? '1' : '0');
    localStorage.setItem('slushay_display_mode', displayMode);
    localStorage.setItem('slushay_word_lead_ms', String(wordLeadMs));
    localStorage.setItem('slushay_stress_mode', stressMode);
    localStorage.setItem('slushay_stress_hint', showAmbiguousHint ? '1' : '0');
    localStorage.setItem('slushay_copy_stress', copyWithStress ? '1' : '0');
  }, [ruFontSize, lineHeight, showMasteryColors, displayMode, wordLeadMs, stressMode, showAmbiguousHint, copyWithStress]);

  // Modals & batch translate & pipeline repair menu
  const [showImport, setShowImport] = useState(false);
  const [showInsights, setShowInsights] = useState(false);
  const [showRepairMenu, setShowRepairMenu] = useState(false);
  const [showUpgradeModal, setShowUpgradeModal] = useState(false);
  const [upgradePreview, setUpgradePreview] = useState<UpgradePreviewResponse | null>(null);
  const [upgradeLoading, setUpgradeLoading] = useState(false);
  const [upgradeApplying, setUpgradeApplying] = useState(false);
  const [upgradeError, setUpgradeError] = useState('');
  const [upgradeResult, setUpgradeResult] = useState<SemanticResegmentResponse | null>(null);
  const [stressReverifying, setStressReverifying] = useState(false);
  const [batchBusy, setBatchBusy] = useState(false);
  const [batchStatus, setBatchStatus] = useState('');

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

  // Hover quick tooltip (300ms debounce, local/cache only)
  const hoverTimerRef = useRef<number | null>(null);
  const [hoverTip, setHoverTip] = useState<{
    word: string;
    lemma: string;
    zh: string;
    en: string;
    startMs?: number | null;
    timingSource?: string;
    x: number;
    y: number;
    above: boolean;
  } | null>(null);

  const subtitleListRef = useRef<HTMLDivElement>(null);
  const sentenceElMap = useRef<Map<number, HTMLDivElement>>(new Map());
  const dismissHover = () => {
    if (hoverTimerRef.current) window.clearTimeout(hoverTimerRef.current);
    setHoverTip(null);
  };
  useEffect(() => () => {
    if (hoverTimerRef.current) window.clearTimeout(hoverTimerRef.current);
  }, []);

  const loadData = useCallback(async (silent = false) => {
    const seq = ++dataSeq.current;
    if (!silent) setLoading(true);
    setError('');
    try {
      const data = await api.getVideo(videoId);
      if (seq !== dataSeq.current) return;
      setVideo(data.video);
      setSentences(data.sentences);
      if (data.video.language_code) {
        onSyncLanguage(data.video.language_code);
      }
      if (!silent) {
        loadedId.current = data.video.id;
        setSubtitleOffsetMs(data.video.subtitle_offset_ms || 0);
        setLeadMs(data.video.lead_ms || 0);
        setLagMs(data.video.lag_ms || 0);
        setPlaybackRate(data.video.playback_rate || 1);
        setDurationMs(data.video.duration_ms || 0);
        setCurrentTimeMs(initialSeekMs ?? data.video.last_position_ms ?? 0);
      }
      engineRef.current.setCues(
        data.sentences.map((s) => ({ id: s.id, start_ms: s.start_ms, end_ms: s.end_ms })),
      );
    } catch (err) {
      if (seq !== dataSeq.current) return;
      (silent ? setNotice : setError)(err instanceof Error ? err.message : '加载视频失败');
    } finally {
      if (!silent && seq === dataSeq.current) setLoading(false);
    }
  }, [videoId, initialSeekMs]);

  useEffect(() => {
    loadData();
    const refresh = () => { void loadData(true); };
    window.addEventListener('slushay:notes', refresh);
    return () => {
      dataSeq.current++;
      window.removeEventListener('slushay:notes', refresh);
    };
  }, [loadData]);

  // Sync engine config updates
  useEffect(() => {
    engineRef.current.updateConfig({
      subtitleOffsetMs,
      leadMs,
      lagMs,
      singleLoop,
      autoPause,
      repeatTarget,
      repeatGapMs,
      abStartMs,
      abEndMs,
    });
  }, [subtitleOffsetMs, leadMs, lagMs, singleLoop, autoPause, repeatTarget, repeatGapMs, abStartMs, abEndMs]);

  // Mount YouTubeAdapter when video loads
  useEffect(() => {
    if (!video || !playerContainerRef.current) return;
    const source = localFile ? URL.createObjectURL(localFile) : video.youtube_id;
    const adapter: PlayerAdapter = localFile
      ? new LocalMediaAdapter(playerContainerRef.current)
      : new YouTubeAdapter(playerContainerRef.current);
    setPlayerState('unstarted');
    engineRef.current.onUserSeek();
    adapterRef.current = adapter;
    setPlayerError(null);

    const unsub = adapter.onStateChange((st, err) => {
      setPlayerState(st);
      if (st === 'playing' || st === 'cued') setPlayerError(null);
      if (st === 'playing') {
        engineRef.current.markPlaying();
      } else if (st === 'paused') {
        if (engineRef.current.getPauseReason() === 'none') {
          engineRef.current.markPaused('user');
        }
      }
      if (err) {
        setPlayerError(err);
        if (err.embedBlocked) {
          api.updateVideo(video.id, { embed_status: 'blocked' }).catch(() => {});
        }
      }
    });

    const startPos = currentTimeMs;
    adapter.load(source, startPos).then(() => {
      if (adapterRef.current !== adapter) return;
      setRates(adapter.getAvailablePlaybackRates());
      if (adapter.getDuration() > 0) setDurationMs(adapter.getDuration());
      if (playbackRate !== 1) adapter.setPlaybackRate(playbackRate);
      adapter.setVolume(volume);
      if (muted || volume === 0) adapter.mute();
      else adapter.unMute();
    }).catch(() => {
      if (adapterRef.current === adapter) {
        setPlayerError({code: -1, message: '媒体加载失败，请检查文件或网络。', embedBlocked: false});
        setPlayerState('error');
      }
    });

    return () => {
      unsub();
      adapter.destroy();
      if (localFile) URL.revokeObjectURL(source);
      adapterRef.current = null;
      if (loopResumeTimerRef.current) window.clearTimeout(loopResumeTimerRef.current);
    };
  }, [video?.id, video?.youtube_id, localFile, attempt]);

  // Real-clock polling loop (queries YouTubeAdapter.getCurrentTime — never guesses time with an incrementing counter)
  useEffect(() => {
    if (['unstarted', 'error'].includes(playerState) || (playerState === 'cued' && !localFile)) return;
    const timer = window.setInterval(() => {
      const adapter = adapterRef.current;
      if (!adapter) return;
      const tMs = adapter.getCurrentTime();
      const dMs = adapter.getDuration();
      setCurrentTimeMs(tMs);
      if (dMs > 0) setDurationMs(dMs);

      const isPlaying = playerState === 'playing';
      if (isPlaying) {
        setYtReportsMuted(adapter.isMuted());
        setVolume(adapter.getVolume());
        setMuted(adapter.isMuted());
        setPlaybackRate(adapter.getPlaybackRate());
      }

      // Word-level bounded playback / loop guard
      const wl = wordLoopRef.current;
      if (wl && isPlaying) {
        const nowWall = Date.now();
        if (tMs >= wl.endMs - 30 && nowWall - wordSeekCooldownRef.current > 240) {
          wordSeekCooldownRef.current = nowWall;
          if (wl.mode === 'loop') {
            adapter.seek(wl.startMs);
            setActiveSentenceId(wl.sentenceId);
            return;
          } else {
            engineRef.current.markPaused('auto_sentence');
            adapter.pause();
            setWordLoopWindow(null);
            return;
          }
        }
      }

      const action = engineRef.current.tick(tMs, isPlaying, Date.now());
      setActiveSentenceId(action.activeCueId);

      if (action.command === 'seek' && action.seekToMs !== undefined) {
        adapter.seek(action.seekToMs);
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
    }, 80);

    return () => window.clearInterval(timer);
  }, [playerState, localFile]);

  // Maintain a small pending patch and flush even when the clock never stops advancing.
  const flush = useCallback(async () => {
    const body = pendingSave.current;
    if (!body || loadedId.current !== videoId) return;
    pendingSave.current = '';
    try {
      const res = await fetch('/api/videos/' + videoId, {
        method: 'PATCH', body, keepalive: true, headers: { 'Content-Type': 'application/json' },
      });
      if (!res.ok) throw new Error();
      setSavingFailed(false);
    } catch {
      if (!pendingSave.current) pendingSave.current = body;
      setSavingFailed(true);
    }
  }, [videoId]);

  useEffect(() => {
    if (!video?.id || loadedId.current !== videoId) return;
    pendingSave.current = JSON.stringify({
      last_position_ms: Math.round(currentTimeMs), subtitle_offset_ms: subtitleOffsetMs,
      playback_rate: playbackRate, lead_ms: leadMs, lag_ms: lagMs,
      ...(durationMs > 0 ? { duration_ms: Math.round(durationMs) } : {}),
    });
  }, [video?.id, videoId, currentTimeMs, durationMs, subtitleOffsetMs, playbackRate, leadMs, lagMs]);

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
      setActiveSentenceId(engineRef.current.tick(currentTimeMs, false).activeCueId);
    }
  }, [currentTimeMs, sentences, subtitleOffsetMs, playerState]);

  // Scroll just the transcript, even on short screens.
  useEffect(() => {
    if (!autoFollow || userScrolledAway || activeSentenceId === null || searchText || notesOnly || noteId || editingSentenceId) return;
    const el = sentenceElMap.current.get(activeSentenceId);
    const list = subtitleListRef.current;
    if (el && list) {
      const dy = el.getBoundingClientRect().top - list.getBoundingClientRect().top;
      const h = list.clientHeight;
      if (dy < 0 || dy + el.offsetHeight > h * .85) {
        list.scrollBy({ top: dy - Math.max(0, (h - el.offsetHeight) * .34),
          behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' });
      }
    }
  }, [activeSentenceId, autoFollow, userScrolledAway, searchText, notesOnly, noteId, editingSentenceId]);

  // Resizable split pane drag handlers
  useEffect(() => {
    const onMove = (e: MouseEvent) => {
      if (!draggingSplitRef.current) return;
      const pct = (e.clientX / window.innerWidth) * 100;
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
    }
  }, [playerState, localFile]);

  const seekToSentence = useCallback(
    (s: SentenceItem, playImmediately = true) => {
      const adapter = adapterRef.current;
      const { startMs } = engineRef.current.getCueWindow(s);
      engineRef.current.onUserSeek();
      engineRef.current.lockCue(s.id);
      setActiveSentenceId(s.id);
      setCurrentTimeMs(startMs);
      if (adapter) {
        adapter.seek(startMs);
        if (playImmediately) {
          engineRef.current.markPlaying();
          adapter.play();
        }
      }
    },
    [],
  );

  const seekToMs = (time: number) => {
    const ms = Math.max(0, Math.min(durationMs || Infinity, time));
    engineRef.current.onUserSeek();
    setCurrentTimeMs(ms);
    adapterRef.current?.seek(ms);
  };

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
    setVolume(clamped);
    localStorage.setItem('slushay_volume', String(clamped));
    setMuted(clamped === 0);
    setYtReportsMuted(clamped === 0);
    adapterRef.current?.setVolume(clamped);
  }, []);

  const toggleMute = useCallback(() => {
    const currentlyMuted = muted || volume === 0;
    if (currentlyMuted) {
      const restoreVol = volume > 0 ? volume : 80;
      setVolume(restoreVol);
      localStorage.setItem('slushay_volume', String(restoreVol));
      setMuted(false);
      setYtReportsMuted(false);
      adapterRef.current?.setVolume(restoreVol);
      adapterRef.current?.unMute();
    } else {
      setMuted(true);
      setYtReportsMuted(true);
      adapterRef.current?.mute();
    }
  }, [muted, volume]);

  // Keyboard shortcuts (disabled when typing in inputs)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (e.altKey || e.metaKey || e.ctrlKey || e.defaultPrevented ||
          document.querySelector('dialog[open], [role="dialog"], [aria-modal="true"]') ||
          (e.target as HTMLElement)?.isContentEditable || (tag === 'BUTTON' && e.code === 'Space')) return;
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
        const [morphRes, transRes] = await Promise.allSettled([
          mode === 'word'
            ? api.analyzeWord(trimmed, sentence.text_ru, true, vLang)
            : Promise.resolve(null),
          api.translate({
            text: trimmed,
            source_lang: vLang,
            translation_type: mode,
            context_before: before,
            context_after: after,
            sentence_text: sentence.text_ru,
            allow_mock: true,
          }),
        ]);
        if (lookupSeqRef.current !== seq) return;
        if (morphRes.status === "fulfilled") setAnalysis(morphRes.value);
        if (transRes.status === "fulfilled") setLookupTrans(transRes.value);
        else setNotice("翻译服务不可用，已保留本地分析结果");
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
    if (seq === lookupSeqRef.current) setSavedNotice('已保存到个人语料库');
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
      const startMs = computeWordSeekMs(rawStart, subtitleOffsetMs, wordLeadMs);
      const ctxStartMs = Math.max(0, Math.min(sentence.start_ms + subtitleOffsetMs, startMs), rawStart + subtitleOffsetMs - 1800);
      const ctxEndMs = Math.min(durationMs || Infinity, Math.max(sentence.end_ms + subtitleOffsetMs, rawEnd + subtitleOffsetMs + 1800));

      setContextMenu(null);
      setFocusedWord({ sentenceId: sentence.id, token: tok, sentence });
      engineRef.current.onUserSeek();
      setActiveSentenceId(sentence.id);

      if (windowMode === 'continuous') {
        setWordLoopWindow(null);
        setCurrentTimeMs(startMs);
        if (adapter) {
          adapter.seek(startMs);
          engineRef.current.markPlaying();
          adapter.play();
        }
        return;
      }

      if (windowMode === 'once') {
        const endMs = Math.max(startMs + 380, rawEnd + subtitleOffsetMs + 90);
        setWordLoopWindow({ mode: 'once', startMs, endMs, sentenceId: sentence.id, tokenId: tok.id });
        setCurrentTimeMs(startMs);
        wordSeekCooldownRef.current = Date.now();
        if (adapter) {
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
        const endMs = Math.max(startMs + 480, rawEnd + subtitleOffsetMs + 110);
        setWordLoopWindow({ mode: 'loop', startMs, endMs, sentenceId: sentence.id, tokenId: tok.id });
        setCurrentTimeMs(startMs);
        wordSeekCooldownRef.current = Date.now();
        if (adapter) {
          adapter.seek(startMs);
          engineRef.current.markPlaying();
          adapter.play();
        }
        return;
      }

      // context mode
      setWordLoopWindow({ mode: 'context', startMs: ctxStartMs, endMs: ctxEndMs, sentenceId: sentence.id, tokenId: tok.id });
      setCurrentTimeMs(ctxStartMs);
      wordSeekCooldownRef.current = Date.now();
      if (adapter) {
        adapter.seek(ctxStartMs);
        engineRef.current.markPlaying();
        adapter.play();
      }
    },
    [subtitleOffsetMs, wordLeadMs, durationMs, wordLoopWindow],
  );

  const handleClickWord = useCallback(
    (tok: TokenOccurrence, s: SentenceItem) => {
      seekToWordAt(tok, s, 'continuous');
      void openLookup('word', tok.surface, s, true);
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
      setNotice(`已收藏单词「${tok.surface}」到个人语料库`);
      void loadData(true);
    },
    [video, sentences, activeLanguage, loadData],
  );

  // Hover 300ms debounce (local offline glossary/token DB only — zero paid AI!)
  const handleTokenHoverStart = useCallback((e: React.MouseEvent, tok: TokenOccurrence) => {
    if (e.buttons || matchMedia('(hover: none)').matches) return;
    if (tok.is_punctuation || (!tok.gloss_zh && !tok.gloss_en && !tok.lemma && tok.start_ms == null)) return;
    const rect = (e.currentTarget as HTMLElement).getBoundingClientRect();
    if (hoverTimerRef.current) window.clearTimeout(hoverTimerRef.current);
    hoverTimerRef.current = window.setTimeout(() => {
      setHoverTip({
        word: tok.stressed_form || tok.surface,
        lemma: tok.lemma || tok.normalized,
        zh: tok.gloss_zh || '点击单词精听并查看完整词形分析',
        en: tok.gloss_en || '',
        startMs: tok.start_ms,
        timingSource: tok.timing_source,
        x: Math.max(8, Math.min(rect.left, window.innerWidth - 308)),
        y: rect.top > 180 ? rect.top - 8 : rect.bottom + 8, above: rect.top > 180,
      });
    }, 300);
  }, []);

  const handleTokenHoverEnd = useCallback(() => {
    if (hoverTimerRef.current) window.clearTimeout(hoverTimerRef.current);
    hoverTimerRef.current = window.setTimeout(() => {
      setHoverTip(null);
    }, 150);
  }, []);

  // Multi-word drag selection (never triggers seek!)
  const handleSentenceMouseUp = useCallback((sentence: SentenceItem, el: HTMLElement) => {
    const sel = window.getSelection();
    const text = sel?.toString().trim() || '';
    if (sel && el.contains(sel.anchorNode) && el.contains(sel.focusNode) && text.includes(' ') && text.length <= 120) {
      openLookup('phrase', video?.language_code === 'ru' ? text.replace(/\u0301/g, '') : text, sentence);
    }
  }, [openLookup, video?.language_code]);

  const handleBatchTranslate = async () => {
    if (!video || sentences.length === 0) return;
    setBatchBusy(true);
    setBatchStatus('正在补全中英文翻译（优先命中缓存与免费翻译）...');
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

  const activeTokenIdx = useMemo(() => {
    if (activeSentenceId === null) return -1;
    const s = sentences.find((x) => x.id === activeSentenceId);
    if (!s) return -1;
    return findActiveTokenIndex(s.tokens, currentTimeMs - subtitleOffsetMs);
  }, [sentences, activeSentenceId, currentTimeMs, subtitleOffsetMs]);

  const videoLang: LearningLanguage = video?.language_code || activeLanguage;
  const langCaps = languages.find((l) => l.language_code === videoLang)?.capabilities;
  const supportsStress = langCaps ? langCaps.supportsStressAnnotation : videoLang === 'ru';

  // Pipeline polling with progressive sentence reload as translations stream in
  const status = video?.caption_state || '';
  const stage = video?.pipeline_stage || '';
  const working =
    status === 'fetching' ||
    status === 'checking' ||
    [
      'parsing_video',
      'fetching_captions',
      'transcribing_audio',
      'verifying_captions',
      'aligning_words',
      'translating_zh',
      'translating_en',
      'FETCHING_METADATA',
      'FETCHING_TRACKS',
      'DOWNLOADING_CAPTIONS',
      'PARSING',
      'VERIFYING',
      'SEGMENTING',
      'TRANSCRIBING',
      'ALIGNING',
      'TRANSLATING',
      'SAVING',
    ].includes(stage);
  const [pollError, setPollError] = useState(false);
  const [starting, setStarting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [showDiag, setShowDiag] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0);
  const lastSeenTranslatedRef = useRef(-1);

  useEffect(() => {
    if (!working) {
      setElapsedSec(0);
      return;
    }
    const startedMs = video?.caption_started_at ? Date.parse(video.caption_started_at) : Date.now();
    const tick = () => {
      const diff = Math.max(0, Math.floor((Date.now() - (Number.isFinite(startedMs) ? startedMs : Date.now())) / 1000));
      setElapsedSec(diff);
    };
    tick();
    const id = window.setInterval(tick, 1000);
    return () => window.clearInterval(id);
  }, [working, video?.caption_started_at]);

  useEffect(() => {
    if (!working) return;
    let live = true;
    let timer = 0;
    const poll = async () => {
      try {
        const data = await api.getPipelineStatus(videoId);
        if (!live) return;
        setPollError(false);
        const stillWorking = data.state === 'checking' || data.state === 'fetching';
        const trChanged = data.translated_count !== lastSeenTranslatedRef.current;
        if (!stillWorking) {
          lastSeenTranslatedRef.current = data.translated_count;
          await loadData(true);
        } else {
          setVideo((v) =>
            v
              ? {
                  ...v,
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
          if (trChanged || (data.sentence_count > 0 && sentences.length === 0)) {
            lastSeenTranslatedRef.current = data.translated_count;
            await loadData(true);
          }
        }
      } catch {
        if (live) setPollError(true);
      }
      if (live) timer = window.setTimeout(poll, 1100);
    };
    timer = window.setTimeout(poll, 450);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [working, videoId, loadData, sentences.length]);

  // Automatic backfill when opening an untranslated historical real YouTube lesson
  useEffect(() => {
    if (!video || working || video.channel === 'Слушай Built-in Fixture') return;
    if (autoRepairedVideoRef.current === video.id) return;
    if (sentences.length > 0) {
      const missingAll = sentences.every((s) => !s.text_zh || !s.text_en);
      if (missingAll && video.pipeline_stage !== 'completed') {
        autoRepairedVideoRef.current = video.id;
        api.runPipelineAction(video.id, 'auto_repair').then(() => loadData(true)).catch(() => {});
      }
    }
  }, [video, sentences, working, loadData]);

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
      navigator.clipboard.writeText(textToCopy).then(
        () => setNotice(withStress ? '已复制带重音原文' : '已复制纯原文（不含重音符号）'),
        () => setNotice('复制失败，请手动选中复制'),
      );
    }
  }, []);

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

  const runRepair = async (action: 'auto_repair' | 'refetch_captions' | 'retranslate' | 'align_words' | 'verify_audio', force = false) => {
    if (!video) return;
    if (action === 'refetch_captions' && sentences.length && !confirm('重新获取成功后将替换当前原文（保留笔记和收藏）。失败时保留现有字幕。继续？')) {
      return;
    }
    setShowRepairMenu(false);
    setStarting(true);
    try {
      await api.runPipelineAction(video.id, action, force);
      await loadData(true);
    } catch {
      setNotice('未能启动课程处理任务，请检查本地服务');
    } finally {
      setStarting(false);
    }
  };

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
    if (el) sentenceElMap.current.set(id, el);
    else sentenceElMap.current.delete(id);
  }, []);

  const transcript = useMemo(() => video && (<>
            {!filteredSentences.length && sentences.length > 0 ? (
              <div className="py-12 text-center text-sm">
                {notesOnly ? '没有匹配的笔记' : '没有匹配的字幕'}
                <button className="ml-3 underline" onClick={() => {setSearchText('');setNotesOnly(false);}}>清除筛选</button>
              </div>
            ) : filteredSentences.length === 0 ? (
              <div className="py-16 text-center space-y-3" style={{ color: 'var(--text-muted)' }}>
                <p className="text-sm">也可使用本地字幕文件。</p>
                <button
                  onClick={() => setShowImport(true)}
                  className="px-4 py-2 rounded text-sm text-white cursor-pointer"
                  style={{ backgroundColor: 'var(--accent)' }}
                >
                  导入{videoLang === 'ru' ? '俄语' : '西班牙语'}字幕（SRT / VTT）
                </button>
              </div>
            ) : (
              filteredSentences.map((s, idx) => {
                const isActive = s.id === activeSentenceId;
                const nextSentence = !searchText && !notesOnly ? sentences[idx + 1] ?? null : null;
                return (
                  <SentenceRow
                    key={s.id}
                    sentence={s}
                    nextSentence={nextSentence}
                    videoLang={videoLang}
                    isActive={isActive}
                    activeTokenIndex={isActive ? activeTokenIdx : -1}
                    focusedTokenId={focusedWord?.sentenceId === s.id ? focusedWord.token.id : null}
                    wordLoopActive={Boolean(wordLoopWindow && wordLoopWindow.mode === 'loop' && wordLoopWindow.sentenceId === s.id)}
                    singleLoopActive={singleLoop}
                    playbackRate={playbackRate}
                    isEditing={editingSentenceId === s.id}
                    editDraft={editDraft}
                    isNoteOpen={noteId === s.id}
                    noteDraft={noteDraft}
                    noteBusy={noteBusy}
                    displayMode={displayMode}
                    isRevealed={revealedSentences.has(s.id)}
                    isTranslationCollapsed={collapsedTransIds.has(s.id)}
                    stressMode={stressMode}
                    showAmbiguousHint={showAmbiguousHint}
                    copyWithStress={copyWithStress}
                    showMasteryColors={showMasteryColors}
                    ruFontSize={ruFontSize}
                    setElRef={setRowRef}
                    onPlaySentence={(row) => seekToSentence(row, true)}
                    onCopySentence={handleCopySentence}
                    onClickWord={handleClickWord}
                    onOpenWordContextMenu={(e, tok, row) => setContextMenu({
                      x: Math.min(e.clientX, window.innerWidth - 196),
                      y: Math.min(e.clientY, window.innerHeight - 250),
                      sentence: row,
                      token: tok,
                    })}
                    onPlayWordOnly={(tok, row) => seekToWordAt(tok, row, 'once')}
                    onToggleWordLoop={(tok, row) => seekToWordAt(tok, row, 'loop')}
                    onPlayWordContext={(tok, row) => seekToWordAt(tok, row, 'context')}
                    onToggleSentenceLoop={() => setSingleLoop((v) => !v)}
                    onChangeDrillRate={(r) => {
                      setPlaybackRate(r);
                      adapterRef.current?.setPlaybackRate(r);
                    }}
                    onQuickSaveWord={handleQuickSaveWord}
                    onOpenWordInspector={(tok, row) => {
                      void openLookup('word', tok.surface, row, true);
                      inspectRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
                    }}
                    onDismissFocusedWord={() => {
                      setFocusedWord(null);
                      setWordLoopWindow(null);
                    }}
                    onHoverStart={handleTokenHoverStart}
                    onHoverEnd={handleTokenHoverEnd}
                    onDismissHover={dismissHover}
                    onPhraseMouseUp={handleSentenceMouseUp}
                    onToggleBookmark={handleToggleBookmark}
                    onToggleSentenceTranslation={toggleSentenceTranslation}
                    onOpenNote={(row) => { setNoteId(row.id); setNoteDraft(row.note || ''); }}
                    onCloseNote={() => setNoteId(null)}
                    onChangeNoteDraft={setNoteDraft}
                    onSaveNote={handleSaveNote}
                    onStartEdit={(row) => {
                      if (editingSentenceId === row.id) {
                        setEditingSentenceId(null);
                      } else {
                        setEditingSentenceId(row.id);
                        setEditDraft({
                          text_ru: row.text_ru,
                          text_zh: row.text_zh,
                          text_en: row.text_en,
                          start_ms: row.start_ms,
                          end_ms: row.end_ms,
                        });
                      }
                    }}
                    onChangeEditDraft={setEditDraft}
                    onSaveEdit={handleSaveEdit}
                    onMergeNext={handleMergeNext}
                    onRestoreOriginal={handleRestoreOriginal}
                  />
                );
              })
            )}
  </>), [video, filteredSentences, sentences, notesOnly, searchText, videoLang, activeSentenceId, activeTokenIdx,
    focusedWord, wordLoopWindow, singleLoop, playbackRate, editingSentenceId, editDraft, noteId, noteDraft, noteBusy,
    displayMode, revealedSentences, collapsedTransIds, stressMode, showAmbiguousHint, copyWithStress, showMasteryColors, ruFontSize,
    setRowRef, seekToSentence, handleCopySentence, handleClickWord, seekToWordAt, handleQuickSaveWord, openLookup,
    handleTokenHoverStart, handleTokenHoverEnd, handleSentenceMouseUp, handleToggleBookmark,
    toggleSentenceTranslation, handleSaveNote, handleSaveEdit, handleMergeNext, handleRestoreOriginal]);

  if (loading) {
    return (
      <div className="h-screen flex items-center justify-center text-sm" style={{ color: 'var(--text-muted)' }}>
        正在加载学习工作台...
      </div>
    );
  }

  if (error || !video) {
    return (
      <div className="h-screen flex flex-col items-center justify-center gap-3 text-sm">
        <p className="text-red-500">{error || '未找到该学习单元'}</p>
        <button onClick={onBack} className="px-3 py-1.5 rounded border cursor-pointer">返回资料库</button>
      </div>
    );
  }

  return (
    <div className="study h-screen flex flex-col overflow-hidden" style={{ backgroundColor: 'var(--bg-page)' }}>
      {/* Slim Top Bar */}
      <header
        className="h-11 px-4 border-b flex items-center justify-between shrink-0 gap-3"
        style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
      >
        <div className="flex items-center gap-2.5 min-w-0">
          <button
            onClick={async () => { await flush(); onBack(); }}
            className="px-2 py-1 rounded text-xs flex items-center gap-1 border cursor-pointer hover:opacity-85 shrink-0"
            style={{ borderColor: 'var(--border-subtle)' }}
          >
            <ArrowLeft size={14} />
            资料库
          </button>
          <span className="text-xs px-1.5 py-0.5 rounded shrink-0" style={{ backgroundColor: 'var(--bg-subtle)', color: 'var(--text-secondary)' }}>
            {videoLang.toUpperCase()}
          </span>
          <span className="font-medium text-sm truncate">{video.channel==='Слушай Built-in Fixture' ? video.title.split('（')[0] : video.title}</span>
          <a
            href={video.url}
            target="_blank"
            rel="noreferrer"
            className="text-xs flex items-center gap-0.5 shrink-0 hover:underline"
            style={{ color: 'var(--text-muted)' }}
          >
            YouTube <ExternalLink size={11} />
          </a>
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          <button
            aria-label="深度分析" title="深度分析" onClick={() => setShowInsights(true)}
            className="px-2.5 py-1 rounded text-xs flex items-center gap-1 border cursor-pointer"
            style={{ borderColor: 'var(--accent)', color: 'var(--accent)', backgroundColor: 'var(--accent-soft)' }}
          >
            <Sparkles size={13} />
            深度分析
          </button>
          <button
            aria-label="语料库" title="语料库" onClick={onOpenCorpus}
            className="px-2.5 py-1 rounded text-xs flex items-center gap-1 border cursor-pointer"
            style={{ borderColor: 'var(--border-subtle)' }}
          >
            <BookMarked size={13} />
            语料库
          </button>
          <button
            aria-label="设置" title="设置" onClick={onOpenSettings}
            className="px-2.5 py-1 rounded text-xs flex items-center gap-1 border cursor-pointer"
            style={{ borderColor: 'var(--border-subtle)' }}
          >
            <Settings size={13} />
            设置
          </button>
          <button
            aria-label="切换主题" title="切换主题" onClick={onToggleDark}
            className="p-1.5 rounded border cursor-pointer"
            style={{ borderColor: 'var(--border-subtle)' }}
          >
            {dark ? <Sun size={14} /> : <Moon size={14} />}
          </button>
        </div>
      </header>

      {/* Main Resizable Split Pane (45% / 55% default) */}
      {(notice || savingFailed) && <div className="study-warning" role="alert">
        {notice || '进度尚未保存，正在重试连接…'}
        {notice && <button onClick={() => setNotice('')} aria-label="关闭提示"><X size={16}/></button>}
      </div>}
      <div className="study-layout flex-1 flex min-h-0 overflow-hidden">
        {/* LEFT PANE: Video + Controls + Word Inspector */}
        <section
          className="study-media h-full flex flex-col border-r"
          style={{
            width: `${leftPct}%`,
            backgroundColor: 'var(--bg-panel)',
            borderColor: 'var(--border-subtle)',
          }}
        >
          {/* YouTube Player Area */}
          <div className="study-screen relative w-full aspect-video bg-black shrink-0">
            <div ref={playerContainerRef} className="w-full h-full" />
            {playerError && (
              <div className="absolute inset-0 bg-black/85 text-white p-5 flex flex-col items-center justify-center text-center gap-2 text-xs">
                <Lock size={22} className="text-amber-400" />
                <div className="font-medium text-sm">
                  {playerError.embedBlocked ? '该视频禁止第三方嵌入播放' : '播放器状态提示'}
                </div>
                <p className="max-w-md opacity-85 leading-relaxed">{playerError.message}</p>
                <button className="underline" onClick={() => setAttempt(a => a+1)}>重新加载</button>
                <a
                  href={video.url}
                  target="_blank"
                  rel="noreferrer"
                  className="mt-1 px-3 py-1 rounded bg-white/15 hover:bg-white/25"
                >
                  在 YouTube 打开原视频
                </a>
              </div>
            )}
          </div>

          {/* Slim Progress Scrub Bar directly under Video */}
          <div className="px-3.5 pt-2 pb-1 border-b flex items-center gap-2 shrink-0" style={{ borderColor: 'var(--border-subtle)' }}>
            <input
              type="range"
              aria-label="视频播放进度"
              min={0}
              max={Math.max(1000, durationMs || sentences.at(-1)?.end_ms || 0, currentTimeMs)}
              value={currentTimeMs}
              onChange={(e) => seekToMs(Number(e.target.value))}
              className="w-full h-1.5 accent-[var(--accent)] cursor-pointer"
            />
          </div>

          {/* Primary Transport Bar (with horizontal draggable volume control below video) */}
          <div className="study-transport px-3.5 py-2 border-b space-y-2 shrink-0" style={{ borderColor: 'var(--border-subtle)' }}>
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <div className="study-play flex items-center gap-1.5">
                <button
                  onClick={togglePlay}
                  className="px-3 py-1.5 rounded text-xs font-medium text-white flex items-center gap-1 cursor-pointer"
                  style={{ backgroundColor: 'var(--accent)' }}
                  title="播放/暂停 (Space)"
                >
                  {playerState === 'playing' ? <Pause size={14} /> : <Play size={14} />}
                  {playerState === 'playing' ? '暂停' : '播放'}
                </button>
                <button
                  onClick={playPrev}
                  className="p-1.5 rounded border cursor-pointer"
                  style={{ borderColor: 'var(--border-subtle)' }}
                  title="上一句 (A / ←)"
                >
                  <ChevronLeft size={15} />
                </button>
                <button
                  onClick={replayCurrent}
                  className="p-1.5 rounded border cursor-pointer"
                  style={{ borderColor: 'var(--border-subtle)' }}
                  title="重播当前句 (R)"
                >
                  <RotateCcw size={14} />
                </button>
                <button
                  onClick={playNext}
                  className="p-1.5 rounded border cursor-pointer"
                  style={{ borderColor: 'var(--border-subtle)' }}
                  title="下一句 (D / →)"
                >
                  <ChevronRight size={15} />
                </button>
                <button title="快退 5 秒" onClick={() => seekToMs(currentTimeMs - 5000)}><RotateCcw size={13}/>5</button>
                <button title="快进 5 秒" onClick={() => seekToMs(currentTimeMs + 5000)}>5<RotateCw size={13}/></button>
                <span className="text-xs font-mono ml-1" style={{ color: 'var(--text-secondary)' }}>
                  {formatMs(currentTimeMs)} / {formatMs(durationMs)}
                </span>
              </div>

              <div className="study-volume flex items-center gap-2">
                {/* Horizontal Draggable Volume Control directly below video */}
                <div className="flex items-center gap-1.5 px-2 py-1 rounded border" style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-page)' }}>
                  <button
                    type="button"
                    onClick={toggleMute}
                    className="cursor-pointer flex items-center"
                    style={{ color: muted || volume === 0 ? '#d97706' : 'var(--text-secondary)' }}
                    title={muted || volume === 0 ? '取消静音 (M)' : '静音 (M)'}
                    aria-label={muted || volume === 0 ? '取消静音' : '静音'}
                  >
                    {muted || volume === 0 ? (
                      <VolumeX size={14} />
                    ) : volume <= 50 ? (
                      <Volume1 size={14} />
                    ) : (
                      <Volume2 size={14} />
                    )}
                  </button>
                  <input
                    type="range"
                    aria-label="音量调节"
                    min={0}
                    max={100}
                    value={muted ? 0 : volume}
                    onChange={(e) => handleVolumeChange(Number(e.target.value))}
                    className="w-20 sm:w-24 h-1.5 accent-[var(--accent)] cursor-pointer"
                    title={`音量 ${muted ? 0 : volume}%`}
                  />
                  <span className="text-[11px] font-mono w-8 text-right" style={{ color: 'var(--text-muted)' }}>
                    {muted ? 0 : volume}%
                  </span>
                </div>

                <select
                  value={playbackRate}
                  onChange={(e) => {
                    const r = Number(e.target.value);
                    setPlaybackRate(r);
                    adapterRef.current?.setPlaybackRate(r);
                  }}
                  className="text-xs px-2 py-1 rounded border"
                  style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                  title="播放倍速"
                >
                  {rates.map((r) => (
                    <option key={r} value={r}>{r}x</option>
                  ))}
                </select>
              </div>
            </div>

            {playerState === 'playing' && (muted || ytReportsMuted) && (
              <div className="flex items-center justify-between px-2.5 py-1 rounded text-xs" style={{ backgroundColor: 'var(--status-learning)' }}>
                <span>检测到播放器当前处于静音状态</span>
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
                  点此恢复声音
                </button>
              </div>
            )}

            {/* Listening Drill Controls */}
            <div className="flex items-center gap-1.5 flex-wrap text-xs">
              <button
                onClick={() => setSingleLoop((v) => !v)}
                className="px-2 py-1 rounded border flex items-center gap-1 cursor-pointer"
                style={{
                  borderColor: singleLoop ? 'var(--accent)' : 'var(--border-subtle)',
                  backgroundColor: singleLoop ? 'var(--accent-soft)' : 'transparent',
                  color: singleLoop ? 'var(--accent)' : 'var(--text-secondary)',
                }}
                title="单句循环 (L)"
              >
                <Repeat size={12} />
                单句循环
              </button>

              <button
                onClick={() => setAutoPause((v) => !v)}
                className="px-2 py-1 rounded border cursor-pointer"
                style={{
                  borderColor: autoPause ? 'var(--accent)' : 'var(--border-subtle)',
                  backgroundColor: autoPause ? 'var(--accent-soft)' : 'transparent',
                  color: autoPause ? 'var(--accent)' : 'var(--text-secondary)',
                }}
                title="每句结束自动暂停 (P)"
              >
                句末暂停
              </button>

              <button
                onClick={() => {
                  if (abStartMs === null) setAbStartMs(currentTimeMs);
                  else if (abEndMs === null) setAbEndMs(Math.max(currentTimeMs, abStartMs + 500));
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

              <button className="study-options" onClick={() => setDrillOptions(v => !v)} aria-expanded={drillOptions}><SlidersHorizontal size={14}/>练习设置</button>
              <button className="study-local" title={localFile?.name || "临时播放本地音视频，仅在本机读取"} onClick={() => {
                if (localFile) setLocalFile(null);
                else document.getElementById('study-file')?.click();
              }}><MonitorPlay size={14}/>{localFile ? "切回 YouTube" : "本地播放"}</button>
              <input id="study-file" type="file" hidden accept="audio/*,video/*" onChange={e => {
                if (e.target.files?.[0]) setLocalFile(e.target.files[0]); e.target.value='';
              }}/>
              {drillOptions && <>
              <select
                value={repeatTarget}
                onChange={(e) => setRepeatTarget(Number(e.target.value))}
                className="px-1.5 py-1 rounded border text-xs"
                style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                title="单句循环次数"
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
                title="每次重复间隔停顿"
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
                title="句前提前量与句后延后量"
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
                title="点击单词起播前提前量（防吞辅音）"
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
                savedNotice={savedNotice}
                onClose={closeLookup}
              />
            ) : (
              <div className="study-hints">
                <strong><BookOpenText size={17}/> 单词精听 & 随文查词</strong>
                <p>单击任意单词立即定位原声重听（悬停看释义，拖动划选译词组，右键或下方精听条可单听/循环/调速）。</p>
                <div><kbd>Space</kbd>播放 / 暂停 <kbd>←</kbd><kbd>→</kbd>切换句子 <kbd>R</kbd>重听 <kbd>L</kbd>循环</div>
              </div>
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
        <section className="flex-1 h-full flex flex-col min-w-0 relative" style={{ backgroundColor: 'var(--bg-page)' }}>
          {/* Transcript Toolbar */}
          <div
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

            {/* 5 Trilingual Display Modes + quick toggles */}
            <select
              aria-label="字幕显示模式"
              value={displayMode}
              onChange={(e) => setDisplayMode(e.target.value as DisplayMode)}
              className="px-2 py-1 rounded border text-xs"
              style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
              title="切换字幕显示模式（自动记忆）"
            >
              <option value="all">{videoLang === 'es' ? '西' : '俄'} + 中 + 英</option>
              <option value="source_zh">原文 + 中文</option>
              <option value="source_en">原文 + 英文</option>
              <option value="source_only">仅原文</option>
              <option value="blind">盲听隐藏</option>
            </select>

            <button
              aria-pressed={displayMode === 'all' || displayMode === 'source_zh'}
              onClick={() =>
                setDisplayMode((m) =>
                  m === 'all' ? 'source_en' : m === 'source_zh' ? 'source_only' : m === 'source_en' ? 'all' : 'source_zh',
                )
              }
              className="px-2 py-1 rounded border cursor-pointer font-medium"
              style={{
                borderColor: displayMode === 'all' || displayMode === 'source_zh' ? 'var(--accent)' : 'var(--border-subtle)',
                backgroundColor: displayMode === 'all' || displayMode === 'source_zh' ? 'var(--accent-soft)' : 'transparent',
                color: displayMode === 'all' || displayMode === 'source_zh' ? 'var(--accent)' : 'var(--text-muted)',
              }}
            >
              中
            </button>
            <button
              aria-pressed={displayMode === 'all' || displayMode === 'source_en'}
              onClick={() =>
                setDisplayMode((m) =>
                  m === 'all' ? 'source_zh' : m === 'source_en' ? 'source_only' : m === 'source_zh' ? 'all' : 'source_en',
                )
              }
              className="px-2 py-1 rounded border cursor-pointer font-medium"
              style={{
                borderColor: displayMode === 'all' || displayMode === 'source_en' ? 'var(--accent)' : 'var(--border-subtle)',
                backgroundColor: displayMode === 'all' || displayMode === 'source_en' ? 'var(--accent-soft)' : 'transparent',
                color: displayMode === 'all' || displayMode === 'source_en' ? 'var(--accent)' : 'var(--text-muted)',
              }}
            >
              EN
            </button>
            <button
              aria-pressed={displayMode === 'blind'}
              onClick={() => setDisplayMode((m) => (m === 'blind' ? 'all' : 'blind'))}
              className="px-2 py-1 rounded border cursor-pointer flex items-center gap-1"
              style={{
                borderColor: displayMode === 'blind' ? 'var(--accent)' : 'var(--border-subtle)',
                backgroundColor: displayMode === 'blind' ? 'var(--accent-soft)' : 'transparent',
                color: displayMode === 'blind' ? 'var(--accent)' : 'var(--text-muted)',
              }}
              title="盲听模式：隐藏字幕文本"
            >
              <EyeOff size={12} />
              盲听
            </button>

            <button className="study-options" onClick={() => setReadingOptions(v=>!v)} aria-expanded={readingOptions}><SlidersHorizontal size={14}/>阅读</button>
            <button title="只看笔记" aria-pressed={notesOnly} className="study-options" onClick={() => setNotesOnly(v=>!v)}><StickyNote size={14}/></button>
            {readingOptions && <div className="study-menu">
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
              onClick={() => setShowMasteryColors((v) => !v)}
              className="px-2 py-1 rounded border cursor-pointer"
              style={{
                borderColor: showMasteryColors ? 'var(--accent)' : 'var(--border-subtle)',
                color: showMasteryColors ? 'var(--accent)' : 'var(--text-muted)',
              }}
              title="切换生词低饱和度颜色标记"
            >
              词色
            </button>

            <button
              onClick={() => {
                setAutoFollow((v) => !v);
                setUserScrolledAway(false);
              }}
              className="px-2 py-1 rounded border cursor-pointer"
              style={{
                borderColor: autoFollow ? 'var(--accent)' : 'var(--border-subtle)',
                color: autoFollow ? 'var(--accent)' : 'var(--text-muted)',
              }}
            >
              跟随
            </button>

            {/* Font size */}
            <div className="flex items-center border rounded overflow-hidden" style={{ borderColor: 'var(--border-subtle)' }}>
              <button onClick={() => setRuFontSize((s) => Math.max(18, s - 1))} className="px-1.5 py-1 cursor-pointer hover:bg-[var(--bg-subtle)]">A-</button>
              <span className="px-1.5" style={{ color: 'var(--text-muted)' }}>{ruFontSize}</span>
              <button onClick={() => setRuFontSize((s) => Math.min(28, s + 1))} className="px-1.5 py-1 cursor-pointer hover:bg-[var(--bg-subtle)]">A+</button>
            </div>

            <select aria-label="字幕行距" value={lineHeight} onChange={e => setLineHeight(Number(e.target.value))}>
              {[1.35,1.6,1.9,2.2].map(v => <option key={v} value={v}>行距 {v}</option>)}
            </select>

            {/* Subtitle offset calibration */}
            <div className="flex items-center border rounded overflow-hidden" style={{ borderColor: 'var(--border-subtle)' }} title="全局字幕时间偏移校准">
              <button onClick={() => setSubtitleOffsetMs((o) => o - 100)} className="px-1.5 py-1 cursor-pointer hover:bg-[var(--bg-subtle)]">-0.1s</button>
              <button onClick={() => setSubtitleOffsetMs(0)} className="px-1.5 py-1 cursor-pointer font-mono" style={{ color: subtitleOffsetMs !== 0 ? 'var(--accent)' : 'var(--text-muted)' }}>
                {subtitleOffsetMs >= 0 ? `+${subtitleOffsetMs}` : subtitleOffsetMs}ms
              </button>
              <button onClick={() => setSubtitleOffsetMs((o) => o + 100)} className="px-1.5 py-1 cursor-pointer hover:bg-[var(--bg-subtle)]">+0.1s</button>
            </div>

            </div>}
            <button
              onClick={() => setShowImport(true)} title="导入字幕" aria-label="导入字幕"
              className="px-2.5 py-1 rounded border flex items-center gap-1 cursor-pointer"
              style={{ borderColor: 'var(--accent)', color: 'var(--accent)', backgroundColor: 'var(--accent-soft)' }}
            >
              <FileUp size={13} />
              导入字幕
            </button>

            <button
              onClick={handleBatchTranslate} title="批量翻译" aria-label="批量翻译"
              disabled={batchBusy || sentences.length === 0}
              className="px-2.5 py-1 rounded border flex items-center gap-1 cursor-pointer disabled:opacity-50"
              style={{ borderColor: 'var(--border-subtle)' }}
            >
              <Languages size={13} />
              {batchBusy ? '翻译中...' : '批量翻译'}
            </button>

            {batchStatus && (
              <span className="text-[11px]" style={{ color: 'var(--accent)' }}>
                {batchStatus}
              </span>
            )}
          </div>

          {video.channel === 'Слушай Built-in Fixture' && !localFile && (
            <div className="study-fixture flex items-center justify-between gap-2">
              <span>练习字幕示例 · 与 YouTube 演示视频的原声无关</span>
              {sentences.length > 0 && (
                <div className="flex items-center gap-3 shrink-0">
                  <button type="button" className="underline cursor-pointer" onClick={() => void openUpgradePreview()}>
                    智能断句预览
                  </button>
                  {supportsStress && (
                    <button type="button" disabled={stressReverifying} className="underline cursor-pointer" onClick={() => void handleReverifyStress()}>
                      {stressReverifying ? '核验中…' : '核验重音'}
                    </button>
                  )}
                </div>
              )}
            </div>
          )}
          {video.channel !== 'Слушай Built-in Fixture' && (
            <>
              <div role="status" className="study-fixture flex items-center gap-2 justify-between relative">
                <span className="truncate">
                  {working
                    ? pollError
                      ? '服务连接中断，正在重连…'
                      : `${video.caption_message || '正在自动处理课程…'}${elapsedSec > 0 ? ` · 已等待 ${elapsedSec}s` : ''}`
                    : status === 'failed' || status === 'cancelled'
                      ? `${video.caption_message || '字幕获取未完成'}${video.caption_error_code ? ` [${video.caption_error_code}]` : ''}${sentences.length ? ' · 已保留原字幕' : ''}`
                      : sentences.length
                        ? `${video.caption_message || '字幕已就绪'}${
                            video.word_timing_coverage
                              ? ` · 词轴 ${Math.round(video.word_timing_coverage * 100)}%`
                              : ' · 句内估算词位'
                          }`
                        : '尚未获取原文'}
                </span>
                {working ? (
                  <button
                    type="button"
                    disabled={cancelling}
                    onClick={() => void handleCancelCaptions()}
                    className="underline shrink-0 cursor-pointer text-xs"
                    style={{ color: 'var(--text-secondary)' }}
                  >
                    {cancelling ? '取消中…' : '取消任务'}
                  </button>
                ) : (
                  <div className="relative shrink-0 flex items-center gap-3">
                    {(status === 'failed' || status === 'cancelled') && sentences.length === 0 ? (
                      <>
                        <button
                          type="button"
                          disabled={starting}
                          className="underline flex items-center gap-1 cursor-pointer font-medium"
                          style={{ color: 'var(--accent)' }}
                          onClick={() => void runRepair('refetch_captions', true)}
                        >
                          <RotateCw size={12} />
                          {starting ? '正在重试…' : '重试获取字幕'}
                        </button>
                        <button
                          type="button"
                          className="underline cursor-pointer"
                          onClick={() => setShowImport(true)}
                        >
                          手动导入字幕
                        </button>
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
                        <button
                          type="button"
                          disabled={starting}
                          className="underline flex items-center gap-1 cursor-pointer"
                          onClick={() => setShowRepairMenu((v) => !v)}
                        >
                          <Wrench size={12} />
                          {status === 'failed' ? '重试/修复' : '课程修复'}
                        </button>
                        {showRepairMenu && (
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
                            <button type="button" onClick={() => void runRepair('verify_audio', true)}>
                              音频抽样三级复验
                            </button>
                            <button type="button" onClick={() => void runRepair('retranslate', true)}>
                              重新生成中英翻译
                            </button>
                            <button type="button" onClick={() => void runRepair('refetch_captions', true)}>
                              重新获取原文字幕
                            </button>
                          </div>
                        )}
                      </>
                    )}
                  </div>
                )}
              </div>
              {showDiag && video.caption_diagnostics?.events && video.caption_diagnostics.events.length > 0 && (
                <div
                  className="px-4 py-2 border-b text-[11px] font-mono space-y-1 max-h-36 overflow-y-auto"
                  style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}
                >
                  <div>
                    任务 {video.caption_diagnostics.task_id?.slice(0, 8)} · 耗时 {video.caption_diagnostics.elapsed_ms ?? 0}ms · 来源 {video.caption_diagnostics.provider || '—'}
                  </div>
                  {video.caption_diagnostics.events.map((ev, i) => (
                    <div key={i}>
                      [{ev.elapsed_ms ?? 0}ms] {ev.stage} ({ev.provider || '-'}) → {ev.status}
                      {ev.error_code ? ` [${ev.error_code}]` : ''}
                      {ev.tracks_count != null ? ` tracks=${ev.tracks_count}` : ''}
                      {ev.cues_count != null ? ` cues=${ev.cues_count}` : ''}
                      {ev.detail ? ` · ${ev.detail}` : ''}
                    </div>
                  ))}
                </div>
              )}
              {working && (
                <div className="study-pipeline-bar" aria-hidden="true">
                  <div style={{ width: `${Math.max(8, video.pipeline_progress || 15)}%` }} />
                </div>
              )}
            </>
          )}
          {/* Subtitle List (Editorial typography-first, independent scroll) */}
          <div
            ref={subtitleListRef}
            onWheel={() => { if (autoFollow) setUserScrolledAway(true); }}
            onTouchMove={() => { if (autoFollow) setUserScrolledAway(true); }}
            onPointerDown={e => { if (autoFollow && e.target === e.currentTarget) setUserScrolledAway(true); }}
            onKeyDown={e => { if (autoFollow && ['PageUp','PageDown','Home','End','ArrowDown','ArrowUp'].includes(e.key)) setUserScrolledAway(true); }}
            onScroll={dismissHover}
            tabIndex={0}
            style={{'--reading-leading':lineHeight} as React.CSSProperties}
            className="study-transcript flex-1 overflow-y-auto px-6 py-4 space-y-1"
          >
            {transcript}
          </div>

          {/* Floating "Return to current playback position" button when manually scrolled */}
          {userScrolledAway && !notesOnly && !searchText && activeSentenceId !== null && (
            <button
              onClick={() => {
                setUserScrolledAway(false);
                setAutoFollow(true);
              }}
              className="absolute bottom-5 right-6 px-3 py-1.5 rounded-full shadow-md text-xs text-white flex items-center gap-1.5 cursor-pointer"
              style={{ backgroundColor: 'var(--accent)' }}
            >
              <Target size={13} />
              回到当前播放位置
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
          className="study-hover fixed z-40 max-w-xs px-3 py-2 rounded-md border shadow-md text-xs pointer-events-auto"
          style={{
            left: hoverTip.x,
            top: hoverTip.y,
            translate: hoverTip.above ? '0 -100%' : undefined,
            width: 'min(300px, 100vw - 16px)', maxHeight: hoverTip.above ? hoverTip.y - 12 : window.innerHeight - hoverTip.y - 12,
            overflow: 'auto', overflowWrap: 'anywhere',
            backgroundColor: 'var(--bg-panel)',
            borderColor: 'var(--border-subtle)',
          }}
        >
          <div className="flex items-baseline justify-between gap-2">
            <div className="flex items-baseline gap-1.5">
              <span className="ru-text font-semibold text-sm">{hoverTip.word}</span>
              {hoverTip.lemma && hoverTip.lemma !== hoverTip.word.toLowerCase() && (
                <span style={{ color: 'var(--accent)' }}>→ {hoverTip.lemma}</span>
              )}
            </div>
            {hoverTip.startMs != null && (
              <span className="text-[10px] font-mono" style={{ color: 'var(--text-muted)' }}>
                {formatMsPrecise(hoverTip.startMs)} · {hoverTip.timingSource === 'caption' || hoverTip.timingSource === 'asr' ? '精确词轴' : '估算'}
              </span>
            )}
          </div>
          <div className="mt-0.5">{hoverTip.zh}</div>
          {hoverTip.en && <div style={{ color: 'var(--text-muted)' }}>{hoverTip.en}</div>}
        </div>
      )}

      {/* Right-click Word Intensive-Listening Quick Menu */}
      {contextMenu && (
        <div
          className="word-context-menu"
          style={{ left: contextMenu.x, top: contextMenu.y }}
          onClick={(e) => e.stopPropagation()}
        >
          <button type="button" onClick={() => { seekToWordAt(contextMenu.token, contextMenu.sentence, 'continuous'); void openLookup('word', contextMenu.token.surface, contextMenu.sentence, true); }}>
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
            <span>查看完整词形/语法</span>
          </button>
        </div>
      )}

      {showImport && (
        <SubtitleImportModal
          videoId={video.id}
          hasContent={sentences.length > 0}
          languageCode={videoLang}
          onClose={() => setShowImport(false)}
          onImported={() => loadData(true)}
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