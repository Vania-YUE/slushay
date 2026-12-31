import { ApiError, preferences, resolveApiUrl, type Account } from '../api/session';
import './library.css';
import { Brand, Matryoshka, Moscow } from './Brand';
import { CatalogPublishModal } from './CatalogPublishModal';
import { ReadinessBanner } from './ReadinessBanner';
import { StudioTabs, Toast } from './Studio';
import { ThemeToggleButton } from './ThemeToggleButton';
import { UpdateHeaderPill } from './UpdateBanner';
import { RailLiteraryCompanion } from './railCompanion/RailLiteraryCompanion';
import { PosterRotation } from '../theme/PosterRotation';
import { Appearance, EditionBand, PaperLetters } from '../theme/Appearance';
import { FilmProjectorButton } from '../theme/FilmProjectorModal';
import { HorizonPixelFrieze } from './horizonFrieze/HorizonPixelFrieze';
import React, { useContext, useEffect, useMemo, useRef, useState } from 'react';
import {
  AudioLines,
  Bookmark,
  BookmarkCheck,
  BookMarked,
  BookOpen,
  CalendarDays,
  Check,
  CloudUpload,
  Compass,
  Download,
  Ellipsis,
  Headphones,
  Library,
  Link2,
  PanelLeft,
  Play,
  Plus,
  Search,
  Settings,
  SlidersHorizontal,
  Trash2,
  Upload,
  Video,
} from 'lucide-react';
import { api } from '../api/client';
import type {
  AlternateLocalDb,
  AppUpdateStatus,
  CatalogLesson,
  CatalogTopic,
  CefrLevel,
  LanguageConfig,
  LearningLanguage,
  ResolvedVideoMeta,
  SettingsTab,
  SystemReadinessStatus,
  VideoItem,
} from '../types';
import { formatIsoToYmd, useTodayYmd } from '../utils/date';
import { parseMediaInput } from '../utils/mediaUrl';
import { formatMs } from '../utils/time';

type HomeTab = 'discover' | 'shelf';

interface LibraryViewProps {
  user: Account;
  incomingShare?: { id: number; text: string } | null;
  onConsumeShare?: () => void;
  onOpenProxy?: () => void;
  videos: VideoItem[];
  catalogTopics: CatalogTopic[];
  catalogLessons: CatalogLesson[];
  activeLanguage: LearningLanguage;
  languages: LanguageConfig[];
  dark: boolean;
  onSelectLanguage: (lang: LearningLanguage) => void;
  onToggleDark: (e: React.MouseEvent<HTMLButtonElement>) => void;
  onOpenVideo: (videoId: number) => void;
  onRefresh: () => Promise<void>;
  readiness?: SystemReadinessStatus | null;
  onReadinessChange?: (next: SystemReadinessStatus) => void;
  updateStatus?: AppUpdateStatus | null;
  onUpdateStatusChange?: (next: AppUpdateStatus) => void;
  onRevealUpdateBanner?: () => void;
  forceShelfSignal?: number;
  onStartTour?: () => void;
  onOpenSettings: (tab?: SettingsTab) => void;
  onOpenCorpus: (tab?: 'items' | 'review' | 'history' | 'notes' | 'search' | 'stats') => void;
}

const SWITCHER_LANGS: Array<{ code: LearningLanguage; native: string }> = [
  { code: 'ru', native: 'Русский' },
  { code: 'en', native: 'English' },
  { code: 'es', native: 'Español' },
];

const LIBRARY_FILTERS: Array<{ code: LearningLanguage | 'all'; label: string }> = [
  { code: 'all', label: '全部' },
  { code: 'en', label: '英语' },
  { code: 'ru', label: '俄语' },
  { code: 'es', label: '西语' },
];

const CEFR_FILTERS: Array<{ code: CefrLevel | 'all'; label: string }> = [
  { code: 'all', label: '全部难度' },
  { code: 'A1', label: 'A1' },
  { code: 'A2', label: 'A2' },
  { code: 'B1', label: 'B1' },
  { code: 'B2', label: 'B2' },
  { code: 'C1', label: 'C1' },
];

const SAMPLES = {
  ru: '莫斯科街头采访',
  en: '伦敦播客访谈',
  es: '马德里日常对话',
};

const PLATFORM_LABELS: Record<string, string> = {
  bilibili: 'B站',
  podcast: '播客',
  generic: '网络',
  direct: '直链',
  local: '本地',
  catalog: '精选',
};

export const LibraryView: React.FC<LibraryViewProps> = ({
  user,
  incomingShare,
  onConsumeShare,
  onOpenProxy,
  videos,
  catalogTopics,
  catalogLessons,
  activeLanguage,
  dark,
  onSelectLanguage,
  onToggleDark,
  onOpenVideo,
  onRefresh,
  readiness = null,
  onReadinessChange,
  updateStatus = null,
  onUpdateStatusChange,
  onRevealUpdateBanner,
  forceShelfSignal = 0,
  onStartTour,
  onOpenSettings,
  onOpenCorpus,
}) => {
  const isAdmin = user.role === 'admin';
  const savedTab = preferences.getItem('slushay_home_tab');
  const [activeTab, setActiveTab] = useState<HomeTab>(() => {
    if (savedTab === 'discover' || savedTab === 'shelf') return savedTab;
    return catalogLessons.length > 0 ? 'discover' : 'shelf';
  });
  const tabManuallyPicked = useRef(savedTab === 'discover' || savedTab === 'shelf');

  useEffect(() => {
    if (!tabManuallyPicked.current && catalogLessons.length > 0 && videos.length === 0) {
      setActiveTab('discover');
    }
  }, [catalogLessons.length, videos.length]);

  useEffect(() => {
    if (forceShelfSignal > 0) {
      setActiveTab('shelf');
    }
  }, [forceShelfSignal]);

  const switchHomeTab = (next: HomeTab) => {
    tabManuallyPicked.current = true;
    setActiveTab(next);
    preferences.setItem('slushay_home_tab', next);
  };

  // Discover filters
  const [selectedTopic, setSelectedTopic] = useState<string>('all');
  const [selectedLevel, setSelectedLevel] = useState<CefrLevel | 'all'>('all');
  const [discoverQuery, setDiscoverQuery] = useState('');
  const [shelfBusyId, setShelfBusyId] = useState<number | null>(null);
  const [publishTarget, setPublishTarget] = useState<VideoItem | null>(null);

  // Reset topic filter when language changes if current topic doesn't exist
  const langTopics = useMemo(
    () => catalogTopics.filter((t) => t.language_code === activeLanguage),
    [catalogTopics, activeLanguage],
  );
  useEffect(() => {
    if (selectedTopic !== 'all' && !langTopics.some((t) => t.slug === selectedTopic)) {
      setSelectedTopic('all');
    }
  }, [langTopics, selectedTopic]);

  const filteredCatalog = useMemo(() => {
    const q = discoverQuery.trim().toLowerCase();
    return catalogLessons.filter((l) => {
      if (l.language_code !== activeLanguage) return false;
      if (selectedTopic !== 'all' && l.topic_slug !== selectedTopic) return false;
      if (selectedLevel !== 'all' && (l.cefr_level || '') !== selectedLevel) return false;
      if (q && ![l.title, l.channel, l.topic_slug, l.cefr_level].join(' ').toLowerCase().includes(q)) return false;
      return true;
    });
  }, [catalogLessons, activeLanguage, selectedTopic, selectedLevel, discoverQuery]);

  // Shelf state
  const [url, setUrl] = useState('');
  const [title, setTitle] = useState('');
  const [newVideoLang, setNewVideoLang] = useState<LearningLanguage | 'auto'>('auto');
  const [busy, setBusy] = useState(false);
  const [batchAligning, setBatchAligning] = useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [alternateDbs, setAlternateDbs] = useState<AlternateLocalDb[]>([]);
  const [mergingDbPath, setMergingDbPath] = useState<string | null>(null);
  const restoreInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!isAdmin) return;
    let alive = true;
    api
      .getStorageInfo()
      .then((info) => {
        if (!alive) return;
        const missing = (info.alternate_dbs || []).filter((d) => d.missing_video_count > 0);
        setAlternateDbs(missing);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [isAdmin, videos.length]);

  const handleMergeAlternateDb = async (alt: AlternateLocalDb) => {
    if (mergingDbPath) return;
    setMergingDbPath(alt.path);
    setError('');
    try {
      const res = await api.mergeLocalDb(alt.path);
      await onRefresh();
      const info = await api.getStorageInfo().catch(() => null);
      if (info) {
        setAlternateDbs((info.alternate_dbs || []).filter((d) => d.missing_video_count > 0));
      } else {
        setAlternateDbs((prev) => prev.filter((d) => d.path !== alt.path));
      }
      setNotice(
        `已安全合并 ${res.imported_videos} 个视频、${res.imported_corpus} 条语料（合并前已自动备份）`,
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : '合并本地数据库失败');
    } finally {
      setMergingDbPath(null);
    }
  };

  const lowPrecisionVideos = videos.filter(
    (v) =>
      v.language_code === activeLanguage &&
      !fixture(v) &&
      v.caption_state === 'ready' &&
      (v.sentence_count || 0) > 0 &&
      ((v.word_timing_source !== 'caption' && v.word_timing_source !== 'asr') || (v.word_timing_coverage || 0) < 0.85),
  );

  const handleBatchAlignAll = async () => {
    if (batchAligning) return;
    setBatchAligning(true);
    setError('');
    try {
      const res = await api.batchAlignWords(lowPrecisionVideos.map((v) => v.id));
      setNotice(
        res.queued > 0
          ? `已加入逐词升级队列 · ${res.queued} 门`
          : '全部课程均已达到高精度逐词同步',
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : '启动批量升级失败');
    } finally {
      setBatchAligning(false);
    }
  };

  const handleToggleShelf = async (e: React.MouseEvent, lessonId: number, nextInShelf: boolean) => {
    e.stopPropagation();
    if (shelfBusyId !== null) return;
    setShelfBusyId(lessonId);
    setError('');
    try {
      await api.toggleCatalogShelf(lessonId, nextInShelf);
      await onRefresh();
      setNotice(nextInShelf ? '已加入我的书架' : '已移出我的书架');
    } catch (err) {
      setError(err instanceof Error ? err.message : '更新书架状态失败');
    } finally {
      setShelfBusyId(null);
    }
  };

  const sampleLang: LearningLanguage = activeLanguage;

  const [importOptions, setImportOptions] = useState(false);
  const parsedInput = url.trim() ? parseMediaInput(url) : null;
  const youtubeError = parsedInput?.platform === 'youtube' && !parsedInput.ok ? parsedInput.reason : '';
  const [resolvedMeta, setResolvedMeta] = useState<ResolvedVideoMeta | null>(null);
  const [resolvingMeta, setResolvingMeta] = useState(false);
  const handledShareIdRef = useRef<number>(0);

  // Auto-resolve lightweight metadata (title, channel, cover) when pasting a YouTube or Bilibili link
  useEffect(() => {
    const canPreview = parsedInput?.platform === 'youtube' || parsedInput?.platform === 'bilibili';
    if (!parsedInput?.ok || !canPreview || !parsedInput.canonicalInput) {
      setResolvedMeta(null);
      setResolvingMeta(false);
      return;
    }
    const targetUrl = parsedInput.canonicalInput;
    const ctrl = new AbortController();
    setResolvingMeta(true);
    const timer = window.setTimeout(() => {
      api
        .resolveVideoMeta(targetUrl, ctrl.signal)
        .then((meta) => {
          if (!ctrl.signal.aborted) {
            setResolvedMeta(meta);
          }
        })
        .catch((err) => {
          if (ctrl.signal.aborted) return;
          setResolvedMeta(null);
          if (parsedInput.platform === 'bilibili' && err instanceof ApiError && err.status === 400) {
            setError(err.message);
          }
        })
        .finally(() => {
          if (!ctrl.signal.aborted) setResolvingMeta(false);
        });
    }, 260);
    return () => {
      window.clearTimeout(timer);
      ctrl.abort();
    };
  }, [parsedInput?.ok, parsedInput?.platform, parsedInput?.canonicalInput]);

  // Auto-handle Android ACTION_SEND shares (Bilibili / YouTube / Podcast)
  useEffect(() => {
    if (!incomingShare || incomingShare.id === handledShareIdRef.current) return;
    handledShareIdRef.current = incomingShare.id;
    onConsumeShare?.();
    switchHomeTab('shelf');
    const normalized = parseMediaInput(incomingShare.text);
    setUrl(incomingShare.text);
    if (/^av\d{9}$/i.test(incomingShare.text.trim())) return;
    if (!normalized.ok || !normalized.canonicalInput) {
      setError(normalized.platform === 'youtube' ? '' : normalized.reason || '收到的分享内容未包含可识别的视频链接');
      return;
    }
    setBusy(true);
    setError('');
    setNotice(`已接收分享（${normalized.label}），正在创建精听课程…`);
    api
      .createVideo({
        url: normalized.importUrl ?? normalized.canonicalInput,
        title: '',
        language_code: 'auto',
        preferred_language: activeLanguage,
      })
      .then(async (created) => {
        setUrl('');
        await onRefresh();
        onOpenVideo(created.id);
      })
      .catch((err) => {
        setError(err instanceof Error ? err.message : '导入分享链接失败');
      })
      .finally(() => {
        setBusy(false);
      });
  }, [incomingShare]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy || !url.trim()) return;
    const normalized = parseMediaInput(url);
    if (!normalized.ok || !normalized.canonicalInput) {
      if (normalized.platform !== 'youtube') setError(normalized.reason || '链接无效');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const metaMatches = resolvedMeta && resolvedMeta.canonical_url === normalized.canonicalInput;
      const created = await api.createVideo({
        url: normalized.importUrl ?? normalized.canonicalInput,
        title: title.trim() || (metaMatches ? resolvedMeta.title : ''),
        channel: metaMatches ? resolvedMeta.channel : '',
        duration_ms: metaMatches && resolvedMeta.duration_ms > 0 ? resolvedMeta.duration_ms : 0,
        language_code: newVideoLang,
        preferred_language: newVideoLang === 'auto' ? activeLanguage : newVideoLang,
      });
      setUrl('');
      setTitle('');
      setResolvedMeta(null);
      await onRefresh();
      onOpenVideo(created.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : '创建失败');
    } finally {
      setBusy(false);
    }
  };

  const handleSeedSample = async () => {
    setBusy(true);
    setError('');
    try {
      const sample = await api.seedSampleVideo(sampleLang);
      await onRefresh();
      onOpenVideo(sample.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载示例失败');
    } finally {
      setBusy(false);
    }
  };

  const handleRequestDelete = (e: React.MouseEvent, id: number) => {
    e.stopPropagation();
    if (deletingId !== null) return;
    setError('');
    setConfirmDeleteId((prev) => (prev === id ? null : id));
  };

  const handleConfirmDelete = async (e: React.MouseEvent, id: number) => {
    e.stopPropagation();
    if (deletingId !== null) return;
    setDeletingId(id);
    setError('');
    try {
      await api.deleteVideo(id);
      setConfirmDeleteId(null);
      await onRefresh();
      setNotice('已删除学习单元');
    } catch (err) {
      setError(err instanceof Error ? err.message : '删除失败，请稍后重试');
    } finally {
      setDeletingId(null);
    }
  };

  const handleExport = async () => {
    const data = await api.exportBackup();
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `slushay-backup-${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
    URL.revokeObjectURL(a.href);
    setNotice('已导出学习数据（不含 AI 服务配置和密钥）');
  };

  const handleRestoreFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (!confirm('恢复会覆盖本地学习记录。已导出当前备份并确认继续？')) {
      e.target.value = '';
      return;
    }
    try {
      const text = await file.text();
      const parsed = JSON.parse(text);
      await api.restoreBackup(parsed);
      await onRefresh();
      setNotice('数据备份已恢复');
    } catch (err) {
      setError(err instanceof Error ? err.message : '恢复备份失败');
    } finally {
      if (restoreInputRef.current) restoreInputRef.current.value = '';
    }
  };

  const [search, setSearch] = useState('');
  const todayYmd = useTodayYmd();
  const [menu, setMenu] = useState(false);
  const searchInput = useRef<HTMLInputElement>(null);

  // Merge owned lessons with catalog lessons saved to shelf
  const ownedIds = useMemo(() => new Set(videos.map((v) => v.id)), [videos]);
  const shelfCatalogItems: VideoItem[] = useMemo(
    () =>
      catalogLessons
        .filter((l) => l.in_shelf && !ownedIds.has(l.id))
        .map((l) => ({
          id: l.id,
          youtube_id: l.source_id,
          url: '',
          title: l.title,
          channel: l.channel,
          duration_ms: l.duration_ms,
          thumbnail_url: l.cover_url || l.thumbnail_url,
          cover_url: l.cover_url,
          last_position_ms: l.last_position_ms,
          playback_rate: l.playback_rate,
          subtitle_offset_ms: l.subtitle_offset_ms,
          lead_ms: 0,
          lag_ms: 0,
          embed_status: 'ok',
          language_code: l.language_code,
          sentence_count: l.sentence_count,
          translated_count: l.translated_count,
          caption_state: 'ready',
          created_at: l.published_at,
          updated_at: l.published_at,
          source_platform: l.source_platform,
          source_id: l.source_id,
          visibility: 'catalog',
          topic_slug: l.topic_slug,
          cefr_level: l.cefr_level,
          in_shelf: true,
          read_only_content: true,
        })),
    [catalogLessons, ownedIds],
  );

  const combinedShelf = useMemo(() => [...videos, ...shelfCatalogItems], [videos, shelfCatalogItems]);
  const items = combinedShelf.filter((v) => v.language_code === activeLanguage || (v.language_code as string) === 'auto');
  const filtered = items.filter((v) =>
    [v.title, v.channel, v.youtube_id, v.source_id || ''].join(' ').toLowerCase().includes(search.trim().toLowerCase()),
  );
  const recent = items.find((v) => v.last_position_ms > 0 && v.sentence_count);
  const sampleInList = items.some((v) => fixture(v) && v.language_code === sampleLang);
  const lessons = recent && !search.trim() ? [recent, ...filtered.filter((v) => v !== recent)] : filtered;
  const inputRef = useRef<HTMLInputElement>(null);
  const message = (reason: unknown) => setError(reason instanceof Error ? reason.message : '请求失败，请检查本地服务');

  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (e.key === 'Escape') {
        setMenu(false);
        setConfirmDeleteId(null);
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k' && !document.querySelector('[aria-modal="true"]')) {
        e.preventDefault();
        searchInput.current?.focus();
      }
    }
    window.addEventListener('keydown', key);
    return () => window.removeEventListener('keydown', key);
  }, []);

  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => setNotice(''), 2600);
    return () => clearTimeout(timer);
  }, [notice]);

  const { edition } = useContext(Appearance);
  const [railPinned, setRailPinned] = useState(() => preferences.getItem('studio_rail_pinned') === '1');
  const [railPeeking, setRailPeeking] = useState(false);
  const railTimerRef = useRef<number | null>(null);

  const clearRailTimer = () => {
    if (railTimerRef.current !== null) {
      window.clearTimeout(railTimerRef.current);
      railTimerRef.current = null;
    }
  };

  useEffect(() => () => clearRailTimer(), []);

  const handleRailMouseEnter = () => {
    clearRailTimer();
    if (railPinned || railPeeking) return;
    railTimerRef.current = window.setTimeout(() => {
      railTimerRef.current = null;
      setRailPeeking(true);
    }, 65);
  };

  const handleRailMouseLeave = () => {
    clearRailTimer();
    if (railPinned) return;
    railTimerRef.current = window.setTimeout(() => {
      railTimerRef.current = null;
      setRailPeeking(false);
    }, 220);
  };

  const handleRailFocus = () => {
    clearRailTimer();
    if (!railPinned) setRailPeeking(true);
  };

  const handleRailBlur = (e: React.FocusEvent<HTMLElement>) => {
    if (railPinned) return;
    if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
      clearRailTimer();
      setRailPeeking(false);
    }
  };

  const railExpanded = railPinned || railPeeking;
  const railMode = railPinned ? 'pinned' : railPeeking ? 'drawn' : 'shelved';

  const captionLabel = (v: VideoItem) => {
    if (v.sentence_count) {
      const readyTag =
        v.translated_count === v.sentence_count
          ? v.language_code === 'en'
            ? ' · 中英就绪'
            : ' · 三语就绪'
          : '';
      return `${v.sentence_count} 句${readyTag}`;
    }
    if (v.caption_state === 'failed') {
      const isBili = v.source_platform === 'bilibili';
      switch (v.caption_error_code) {
        case 'REQUEST_BLOCKED':
          return isBili ? 'B 站风控拦截 · 点入配置 SESSDATA 或上传字幕' : '平台访问受限 · 点入 3 步粘贴转录稿或上传字幕';
        case 'LOGIN_REQUIRED':
          return isBili ? 'B 站需登录凭据 · 点入配置 SESSDATA 或上传字幕' : '需要登录凭据 · 点入 3 步粘贴转录稿或配置代理';
        case 'AUDIO_UNAVAILABLE':
          return '媒体不可读取 · 请检查链接或上传字幕';
        case 'TRANSCRIPTION_UNAVAILABLE':
          return '无 CC 字幕 · 需 Full 版离线转写或导入字幕';
        case 'NO_CAPTIONS':
        case 'LANGUAGE_NOT_FOUND':
          return '暂无匹配字幕 · 可手动导入字幕';
        case 'PRIVATE_VIDEO':
        case 'VIDEO_UNAVAILABLE':
          return '视频不可访问 · 请更换公开链接';
        default:
          return '字幕未就绪 · 可重试';
      }
    }
    if (v.caption_state === 'cancelled') return '获取已取消';
    return '正在获取字幕';
  };

  return (
    <div className="shelf" data-compact={!railExpanded} data-rail-mode={railMode}>
      <aside
        className="rail"
        aria-label="学习导航"
        onMouseEnter={handleRailMouseEnter}
        onMouseLeave={handleRailMouseLeave}
        onFocus={handleRailFocus}
        onBlur={handleRailBlur}
      >
        <button
          className="rail-toggle"
          aria-label={railPinned ? '取消固定（移出自动收回）' : '固定展开侧边栏'}
          aria-expanded={railExpanded}
          aria-pressed={railPinned}
          data-tip={railExpanded ? undefined : '移入抽出 · 点击固定'}
          onClick={() => {
            clearRailTimer();
            const nextPinned = !railPinned;
            preferences.setItem('studio_rail_pinned', nextPinned ? '1' : '0');
            setRailPinned(nextPinned);
            if (!nextPinned) setRailPeeking(false);
          }}
        >
          <PanelLeft />
          <span>{railPinned ? '已固定书架' : '固定展开'}</span>
        </button>
        <button
          aria-current={activeTab === 'discover' ? 'page' : undefined}
          aria-label="精选发现"
          data-tip={railExpanded ? undefined : '精选发现'}
          onClick={() => {
            switchHomeTab('discover');
            window.scrollTo({ top: 0 });
          }}
        >
          <Compass />
          <span>精选发现</span>
        </button>
        <button
          aria-current={activeTab === 'shelf' ? 'page' : undefined}
          aria-label="我的书架"
          data-tip={railExpanded ? undefined : '我的书架'}
          onClick={() => {
            switchHomeTab('shelf');
            window.scrollTo({ top: 0 });
          }}
        >
          <Library />
          <span>我的书架</span>
        </button>
        <button
          data-tour="corpus-entry"
          aria-label="个人语料库与复习"
          data-tip={railExpanded ? undefined : '个人语料库与复习'}
          onClick={() => {
            if (!railPinned) setRailPeeking(false);
            onOpenCorpus();
          }}
        >
          <BookMarked />
          <span>个人语料库</span>
        </button>
        <button
          aria-label="添加课程"
          data-tip={railExpanded ? undefined : '添加课程'}
          onClick={() => {
            if (!railPinned) setRailPeeking(false);
            switchHomeTab('shelf');
            window.setTimeout(() => inputRef.current?.focus(), 40);
          }}
        >
          <Plus />
          <span>添加课程</span>
        </button>
        {railExpanded && <RailLiteraryCompanion />}
      </aside>

      <header>
        <div className="shelf-inner topbar">
          <Brand />
          <StudioTabs
            as="nav"
            className="switcher"
            label="学习语言"
            index={SWITCHER_LANGS.findIndex((l) => l.code === activeLanguage)}
          >
            {SWITCHER_LANGS.map(({ code, native }) => (
              <button
                key={code}
                aria-pressed={code === activeLanguage}
                onClick={() => {
                  onSelectLanguage(code);
                  setSearch('');
                  setDiscoverQuery('');
                }}
              >
                {native}
              </button>
            ))}
          </StudioTabs>
          <div className="actions">
            {onUpdateStatusChange && (
              <UpdateHeaderPill
                status={updateStatus}
                onStatusChange={onUpdateStatusChange}
                onRevealBanner={onRevealUpdateBanner}
              />
            )}
            <button
              type="button"
              className="date-pill"
              aria-label={`今日日期 ${todayYmd}，查看学习足迹与观看记录`}
              data-tip="查看学习日历、观看历史与错题记录"
              onClick={() => onOpenCorpus('history')}
            >
              <CalendarDays size={15} />
              <time dateTime={todayYmd}>{todayYmd}</time>
            </button>
            <button data-tour="corpus-entry" className="mobile-action" aria-label="个人语料库与复习" data-tip="个人语料库与复习" onClick={() => onOpenCorpus('items')}>
              <BookMarked size={17} />
              <span>个人语料库</span>
            </button>
            <div
              className="relative"
              onBlur={(e) => {
                if (!e.currentTarget.contains(e.relatedTarget)) setMenu(false);
              }}
            >
              <button aria-label="数据管理" data-tip="数据管理" aria-expanded={menu} onClick={() => setMenu(!menu)}>
                <Ellipsis size={18} />
              </button>
              {menu && (
                <div className="backup-menu">
                  <button
                    onClick={() => {
                      setMenu(false);
                      handleExport().catch(message);
                    }}
                  >
                    <Download size={15} />
                    导出学习备份
                  </button>
                  <button
                    onClick={() => {
                      setMenu(false);
                      restoreInputRef.current?.click();
                    }}
                  >
                    <Upload size={15} />
                    恢复学习备份
                  </button>
                  {onStartTour && (
                    <button
                      onClick={() => {
                        setMenu(false);
                        onStartTour();
                      }}
                    >
                      <Compass size={15} />
                      重新查看新手引导
                    </button>
                  )}
                </div>
              )}
            </div>
            <FilmProjectorButton />
            <ThemeToggleButton
              dark={dark}
              onToggle={onToggleDark}
              ariaLabel="切换深浅色主题"
              size={18}
              className="theme-switch"
            />
            <button data-tour="settings-entry" className="settings-action" aria-label="设置" data-tip="设置" onClick={() => onOpenSettings('account')}>
              <Settings size={17} />
              <span>设置</span>
            </button>
            <input ref={restoreInputRef} type="file" accept=".json" hidden onChange={handleRestoreFile} />
          </div>
        </div>
      </header>

      {edition === 'print' && <PosterRotation letters={<PaperLetters />} />}
      <main className="shelf-inner">
        <nav className="home-tabs" aria-label="首页视图切换">
          <button
            type="button"
            aria-pressed={activeTab === 'discover'}
            onClick={() => switchHomeTab('discover')}
          >
            <Compass size={16} />
            精选发现
            {catalogLessons.filter((l) => l.language_code === activeLanguage).length > 0 && (
              <span className="tab-count">
                {catalogLessons.filter((l) => l.language_code === activeLanguage).length}
              </span>
            )}
          </button>
          <button
            type="button"
            aria-pressed={activeTab === 'shelf'}
            onClick={() => switchHomeTab('shelf')}
          >
            <Library size={16} />
            我的书架
            {items.length > 0 && <span className="tab-count">{items.length}</span>}
          </button>
          {edition === 'classic' ? <HorizonPixelFrieze /> : edition === 'film' && <EditionBand />}
        </nav>

        {error && (
          <p role="alert" className="mt-3" style={{ color: 'var(--danger)' }}>
            {error}
          </p>
        )}
        {notice && <Toast message={notice} />}
        {alternateDbs.length > 0 && (
          <div
            role="status"
            className="mt-3 p-3 rounded-lg border flex items-center justify-between gap-3 flex-wrap text-sm"
            style={{
              backgroundColor: 'var(--bg-panel)',
              borderColor: 'var(--accent)',
            }}
          >
            <div className="min-w-0 flex-1">
              <div className="font-medium">
                检测到另一处本地数据含 {alternateDbs[0].missing_video_count} 个未导入课程
              </div>
              <div className="text-xs truncate" style={{ color: 'var(--text-muted)' }} title={alternateDbs[0].path}>
                来源：{alternateDbs[0].path}
              </div>
            </div>
            <button
              type="button"
              disabled={mergingDbPath !== null}
              onClick={() => void handleMergeAlternateDb(alternateDbs[0])}
              className="px-3 py-1.5 rounded text-xs font-medium cursor-pointer disabled:opacity-50"
              style={{ backgroundColor: 'var(--accent)', color: '#fff' }}
            >
              {mergingDbPath ? '正在合并…' : '一键安全合并'}
            </button>
          </div>
        )}
        {readiness && onReadinessChange && (
          <ReadinessBanner
            readiness={readiness}
            activeLanguage={activeLanguage}
            onReadinessChange={onReadinessChange}
            onOpenSettings={(tab) => onOpenSettings(tab)}
          />
        )}

        {activeTab === 'discover' ? (
          <section className="discover-section" aria-label="精选发现">
            <div className="topic-strip" role="tablist" aria-label="精选主题分类">
              <button
                type="button"
                role="tab"
                aria-selected={selectedTopic === 'all'}
                className="topic-pill"
                onClick={() => setSelectedTopic('all')}
              >
                全部主题
              </button>
              {langTopics.map((topic) => (
                <button
                  key={topic.slug}
                  type="button"
                  role="tab"
                  aria-selected={selectedTopic === topic.slug}
                  className="topic-pill"
                  onClick={() => setSelectedTopic(topic.slug)}
                >
                  <span>{topic.name}</span>
                  {topic.lesson_count > 0 && <span className="pill-count">{topic.lesson_count}</span>}
                </button>
              ))}
            </div>

            <div className="discover-toolbar">
              <div className="level-strip" role="group" aria-label="CEFR 难度筛选">
                {CEFR_FILTERS.map((lv) => (
                  <button
                    key={lv.code}
                    type="button"
                    aria-pressed={selectedLevel === lv.code}
                    onClick={() => setSelectedLevel(lv.code)}
                  >
                    {lv.label}
                  </button>
                ))}
              </div>
              <label className="finder">
                <Search size={16} />
                <input
                  type="search"
                  aria-label="搜索精选课"
                  placeholder="搜索精选课"
                  ref={searchInput}
                  value={discoverQuery}
                  onChange={(e) => setDiscoverQuery(e.target.value)}
                />
              </label>
            </div>

            {filteredCatalog.length > 0 ? (
              <div className="catalog-grid">
                {filteredCatalog.map((lesson) => {
                  const coverUrl = lesson.cover_url || lesson.thumbnail_url;
                  const coverSrc = coverUrl ? resolveApiUrl(coverUrl) : '';
                  const topicName = langTopics.find((t) => t.slug === lesson.topic_slug)?.name || lesson.topic_slug;
                  return (
                    <article key={lesson.id} className="catalog-card" aria-label={lesson.title}>
                      <button
                        type="button"
                        className="catalog-card-main"
                        aria-label={`开始精听 ${lesson.title}`}
                        onClick={() => onOpenVideo(lesson.id)}
                      >
                        <span className="catalog-cover">
                          <AudioLines size={28} />
                          {coverSrc && (
                            <img
                              loading="lazy"
                              src={coverSrc}
                              alt=""
                              onError={(e) => {
                                e.currentTarget.hidden = true;
                              }}
                            />
                          )}
                          {lesson.cefr_level && <span className="cefr-tag">{lesson.cefr_level}</span>}
                          {lesson.duration_ms > 0 && <span className="dur-tag">{formatMs(lesson.duration_ms)}</span>}
                        </span>
                        <span className="catalog-meta">
                          <strong title={lesson.title}>{lesson.title}</strong>
                          <span className="catalog-sub">
                            {topicName && <span>{topicName}</span>}
                            {lesson.sentence_count > 0 && <span>{lesson.sentence_count} 句</span>}
                            {lesson.media_video_available && (
                              <span title="支持视频与音频切换">
                                <Video size={13} /> 视频
                              </span>
                            )}
                            {!lesson.media_video_available && lesson.media_audio_available && (
                              <span title="省流音频">
                                <Headphones size={13} /> 音频
                              </span>
                            )}
                          </span>
                          {lesson.duration_ms > 0 && lesson.last_position_ms > 0 && (
                            <progress aria-label="播放进度" value={lesson.last_position_ms} max={lesson.duration_ms} />
                          )}
                        </span>
                      </button>
                      <button
                        type="button"
                        className="shelf-pin"
                        aria-pressed={lesson.in_shelf}
                        aria-label={lesson.in_shelf ? `从书架移出 ${lesson.title}` : `加入书架 ${lesson.title}`}
                        disabled={shelfBusyId === lesson.id}
                        onClick={(e) => void handleToggleShelf(e, lesson.id, !lesson.in_shelf)}
                      >
                        {lesson.in_shelf ? <BookmarkCheck size={16} /> : <Bookmark size={16} />}
                        <span>{lesson.in_shelf ? '已在书架' : '加入书架'}</span>
                      </button>
                    </article>
                  );
                })}
              </div>
            ) : (
              <div className="catalog-empty" role="status">
                <p>当前语言与筛选条件下暂无精选课程</p>
                <button type="button" className="catalog-empty-btn" onClick={() => switchHomeTab('shelf')}>
                  {isAdmin ? '前往我的书架发布精选课' : '前往我的书架导入课程'}
                </button>
              </div>
            )}
          </section>
        ) : (
          <>
            <form className="import-bar" data-tour="import-bar" aria-label="添加课程" onSubmit={handleCreate}>
              <label>
                {parsedInput?.ok ? <Check aria-label={parsedInput.label} /> : <Link2 />}
                <input
                  ref={inputRef}
                  aria-label="课程链接"
                  aria-invalid={Boolean(youtubeError)}
                  aria-describedby={youtubeError ? 'youtube-link-error' : undefined}
                  value={url}
                  onChange={(e) => {
                    setUrl(e.target.value);
                    setError('');
                  }}
                  disabled={busy}
                  autoComplete="off"
                  placeholder="粘贴 YouTube、B站（BV / b23.tv）、播客或音视频直链"
                />
                {parsedInput?.ok && parsedInput.label && (
                  <span className="platform-chip">{parsedInput.label}</span>
                )}
              </label>
              <button
                type="button"
                aria-label="标题与语言"
                data-tip="标题与语言"
                aria-controls="import-options"
                aria-expanded={importOptions}
                onClick={() => setImportOptions(!importOptions)}
              >
                <SlidersHorizontal size={17} />
                {newVideoLang !== 'auto' && newVideoLang.toUpperCase()}
              </button>
              <button className="primary" aria-busy={busy} disabled={busy || !url.trim() || !!youtubeError}>
                <Plus size={17} />
                {busy ? '连接中…' : '开始精听'}
              </button>
              <div id="import-options" hidden={!importOptions}>
                <label>
                  标题
                  <input
                    placeholder={resolvedMeta?.title || '使用原视频标题'}
                    aria-label="自定义标题"
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                  />
                </label>
                <label>
                  语言
                  <select
                    aria-label="视频学习语言"
                    value={newVideoLang}
                    onChange={(e) => setNewVideoLang(e.target.value as LearningLanguage | 'auto')}
                  >
                    <option value="auto">自动识别</option>
                    {LIBRARY_FILTERS.slice(1).map(({ code, label }) => (
                      <option key={code} value={code}>
                        {label}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
            </form>
            {youtubeError && <p id="youtube-link-error" role="alert" style={{ color: 'var(--danger)' }}>{youtubeError}</p>}
            {/^av\d{9}$/i.test(url.trim()) && (
              <button type="button" className="underline" disabled={busy} onClick={() => {
                setError('');
                setUrl('https://youtu.be/' + url.trim());
              }}>改用 YouTube 打开此编号</button>
            )}
            {parsedInput?.ok && (parsedInput.platform === 'youtube' || parsedInput.platform === 'bilibili') && (resolvingMeta || resolvedMeta?.title) && (
              <div className="meta-preview" aria-live="polite">
                {resolvedMeta?.thumbnail_url && <img referrerPolicy="no-referrer" src={resolvedMeta.thumbnail_url} alt="" />}
                <div className="meta-preview-info">
                  <strong>
                    {resolvedMeta?.title || (parsedInput.platform === 'bilibili' ? '正在获取 B 站视频信息…' : '正在获取 YouTube 视频信息…')}
                  </strong>
                  {resolvedMeta?.title && (
                    <span>
                      {[resolvedMeta.channel || (parsedInput.platform === 'bilibili' ? 'B 站' : 'YouTube'), resolvedMeta.duration_ms > 0 ? formatMs(resolvedMeta.duration_ms) : '']
                        .filter(Boolean)
                        .join(' · ')}
                    </span>
                  )}
                </div>
              </div>
            )}

            <div className="library-tools">
              <h2>
                {sampleLang === 'ru' && <Moscow />}
                我的书架
              </h2>
              <label className="finder">
                <Search size={16} />
                <input
                  type="search"
                  aria-label="搜索视频"
                  placeholder="搜索课程"
                  ref={searchInput}
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              </label>
            </div>

            {lowPrecisionVideos.length > 0 && (
              <details className="timing-queue">
                <summary>估算词轴 · {lowPrecisionVideos.length} 门</summary>
                <div className="flex gap-2">
                  <button disabled={batchAligning} onClick={() => void handleBatchAlignAll()}>
                    {batchAligning ? '正在排队…' : '批量升级逐词'}
                  </button>
                  {onOpenProxy && <button onClick={onOpenProxy}>设置字幕代理</button>}
                </div>
              </details>
            )}

            <div className="lesson-shelf">
            {lessons.map((v, idx) => {
              const isOwned = ownedIds.has(v.id);
              const isPublished = v.visibility === 'catalog';
              const platformBadge = v.source_platform && v.source_platform !== 'youtube'
                ? PLATFORM_LABELS[v.source_platform] || v.source_platform
                : '';
              const thumbSrc = v.cover_url ? resolveApiUrl(v.cover_url) : v.thumbnail_url ? resolveApiUrl(v.thumbnail_url) : '';

              return (
                <article key={v.id} data-tour={idx === 0 ? 'workbench-preview' : undefined} data-current={recent === v} aria-label={displayTitle(v)}>
                  <button
                    className="unit"
                    aria-label={`${v === recent ? '继续学习' : '打开'} ${displayTitle(v)}`}
                    onClick={() => onOpenVideo(v.id)}
                  >
                    <span className="cover">
                      {fixture(v) && v.language_code === 'ru' ? <Matryoshka /> : <AudioLines size={28} />}
                      {thumbSrc && !fixture(v) && (
                        <img
                          loading="lazy"
                          referrerPolicy="no-referrer"
                          src={thumbSrc}
                          alt=""
                          onError={(e) => {
                            e.currentTarget.hidden = true;
                          }}
                        />
                      )}
                    </span>
                    <span className="min-w-0 flex-1">
                      <strong className="truncate block" title={displayTitle(v)}>
                        {displayTitle(v)}
                      </strong>
                      <span className="subline">
                        {isPublished && <span className="badge-catalog">精选</span>}
                        {platformBadge && <span>{platformBadge}</span>}
                        <span className={v.caption_state === 'failed' && !v.sentence_count ? 'needs-retry' : ''}>
                          {captionLabel(v)}
                        </span>
                        {(v.last_position_ms > 0 || v.duration_ms > 0) && (
                          <span>
                            {v.last_position_ms > 0 ? formatMs(v.last_position_ms) + ' / ' : ''}
                            {v.duration_ms > 0 ? formatMs(v.duration_ms) : '–'}
                          </span>
                        )}
                        {(() => {
                          const watchedDay = formatIsoToYmd(v.updated_at || v.created_at);
                          return watchedDay ? (
                            <span className="shelf-date-tag" title={v.last_position_ms > 0 ? `最近观看 ${watchedDay}` : `添加于 ${watchedDay}`}>
                              {v.last_position_ms > 0 ? `观看 ${watchedDay}` : watchedDay}
                            </span>
                          ) : null;
                        })()}
                      </span>
                      {v.duration_ms > 0 && <progress aria-label="播放进度" value={v.last_position_ms} max={v.duration_ms} />}
                    </span>
                    <span className="play-unit">
                      <Play size={17} />
                      {v === recent && <span className="max-sm:sr-only">继续学习</span>}
                    </span>
                  </button>

                  {isAdmin && isOwned && !fixture(v) && (
                    <button
                      type="button"
                      className="publish-btn"
                      aria-label={isPublished ? `管理精选设置 ${displayTitle(v)}` : `发布到精选库 ${displayTitle(v)}`}
                      data-tip={isPublished ? '管理精选设置' : '发布到精选库'}
                      onClick={(e) => {
                        e.stopPropagation();
                        setPublishTarget(v);
                      }}
                    >
                      <CloudUpload size={16} />
                    </button>
                  )}

                  {isOwned ? (
                    confirmDeleteId === v.id ? (
                      <div className="remove-actions" role="group" aria-label={`确认删除 ${displayTitle(v)}`}>
                        <button
                          type="button"
                          className="remove-confirm"
                          aria-busy={deletingId === v.id}
                          disabled={deletingId !== null}
                          onClick={(e) => void handleConfirmDelete(e, v.id)}
                        >
                          {deletingId === v.id ? '删除中…' : '确认删除'}
                        </button>
                        <button
                          type="button"
                          className="remove-cancel"
                          disabled={deletingId !== null}
                          onClick={(e) => {
                            e.stopPropagation();
                            setConfirmDeleteId(null);
                          }}
                        >
                          取消
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        className="remove"
                        aria-label={`删除学习单元 ${displayTitle(v)}`}
                        data-tip="删除学习单元"
                        disabled={deletingId !== null}
                        onClick={(e) => handleRequestDelete(e, v.id)}
                      >
                        <Trash2 size={16} />
                      </button>
                    )
                  ) : (
                    <button
                      type="button"
                      className="remove"
                      aria-label={`移出书架 ${displayTitle(v)}`}
                      data-tip="移出书架"
                      disabled={shelfBusyId === v.id}
                      onClick={(e) => void handleToggleShelf(e, v.id, false)}
                    >
                      <BookmarkCheck size={16} />
                    </button>
                  )}
                </article>
              );
            })}

            </div>

            {!filtered.length && search && (
              <p className="blank" role="status">
                没有匹配的课程
              </p>
            )}
            {!sampleInList && !search && (
              <button
                className="sample"
                data-tour={lessons.length === 0 ? 'workbench-preview' : undefined}
                disabled={busy}
                onClick={handleSeedSample}
              >
                {sampleLang === 'ru' ? <Matryoshka /> : <BookOpen size={18} />}
                <span>打开字幕示例</span>
                <span>{SAMPLES[sampleLang]}</span>
              </button>
            )}
          </>
        )}
      </main>

      {publishTarget && (
        <CatalogPublishModal
          video={publishTarget}
          topics={catalogTopics}
          onClose={() => setPublishTarget(null)}
          onUpdated={onRefresh}
        />
      )}
    </div>
  );
};

function fixture(v: VideoItem) {
  return v.channel === 'Слушай Built-in Fixture';
}
function displayTitle(v: VideoItem) {
  return fixture(v) ? v.title.split('（')[0] : v.title;
}
