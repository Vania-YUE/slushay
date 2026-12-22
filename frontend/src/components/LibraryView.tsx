import { preferences } from '../api/session';
import './library.css';
import { Brand, Matryoshka, Moscow } from './Brand';
import { StudioTabs, Toast } from './Studio';
import { ThemeToggleButton } from './ThemeToggleButton';
import React, { useEffect, useRef, useState } from 'react';
import {
  Library, PanelLeft, BookMarked,
  Download,
  Play,
  Plus,
  Settings,
  AudioLines, Link2, Ellipsis, Search, BookOpen, SlidersHorizontal, Check,
  Trash2,
  Upload,
} from 'lucide-react';
import { api } from '../api/client';
import type { LanguageConfig, LearningLanguage, VideoItem } from '../types';
import { formatMs } from '../utils/time';
import { parseYouTubeUrl } from '../utils/youtubeUrl';

interface LibraryViewProps {
  onOpenProxy?: () => void;
  videos: VideoItem[];
  activeLanguage: LearningLanguage;
  libraryFilter: LearningLanguage | 'all';
  languages: LanguageConfig[];
  dark: boolean;
  onSelectLanguage: (lang: LearningLanguage) => void;
  onChangeLibraryFilter: (filter: LearningLanguage | 'all') => void;
  onToggleDark: (e: React.MouseEvent<HTMLButtonElement>) => void;
  onOpenVideo: (videoId: number) => void;
  onRefresh: () => Promise<void>;
  onOpenSettings: () => void;
  onOpenCorpus: () => void;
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

const SAMPLES = {
  ru: '莫斯科街头采访',
  en: '伦敦播客访谈',
  es: '马德里日常对话',
};

export const LibraryView: React.FC<LibraryViewProps> = ({
  onOpenProxy,
  videos,
  activeLanguage,
  libraryFilter,
  dark,
  onSelectLanguage,
  onChangeLibraryFilter,
  onToggleDark,
  onOpenVideo,
  onRefresh,
  onOpenSettings,
  onOpenCorpus,
}) => {
  const [url, setUrl] = useState('');
  const [title, setTitle] = useState('');
  const [newVideoLang, setNewVideoLang] = useState<LearningLanguage | 'auto'>('auto');
  const [busy, setBusy] = useState(false);
  const [batchAligning, setBatchAligning] = useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const restoreInputRef = useRef<HTMLInputElement>(null);

  const lowPrecisionVideos = videos.filter(
    (v) =>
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

  const sampleLang: LearningLanguage = libraryFilter !== 'all' ? libraryFilter : activeLanguage;

  const [importOptions, setImportOptions] = useState(false);
  const parsedInput = url.trim() ? parseYouTubeUrl(url) : null;

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy || !url.trim()) return;
    const normalized = parseYouTubeUrl(url);
    if (!normalized.ok) {
      setError(normalized.reason);
      return;
    }
    setBusy(true);
    setError('');
    try {
      const created = await api.createVideo({
        url: normalized.canonicalUrl,
        title: title.trim(),
        language_code: newVideoLang,
      });
      setUrl('');
      setTitle('');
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
  const [menu, setMenu] = useState(false);
  const searchInput = useRef<HTMLInputElement>(null);
  const items = videos.filter(v => libraryFilter === 'all' || v.language_code === libraryFilter);
  const filtered = items.filter(v => [v.title,v.channel,v.youtube_id].join(' ').toLowerCase().includes(search.trim().toLowerCase()));
  const recent = items.find(v => v.last_position_ms > 0 && v.sentence_count);
  const sampleInList = items.some(v => fixture(v) && v.language_code === sampleLang);
  const lessons = recent && !search.trim() ? [recent, ...filtered.filter(v => v !== recent)] : filtered;
  const inputRef = useRef<HTMLInputElement>(null);
  const message = (reason:unknown) => setError(reason instanceof Error ? reason.message : '请求失败，请检查本地服务');
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if(e.key === 'Escape') {
        setMenu(false);
        setConfirmDeleteId(null);
      }
      if((e.ctrlKey || e.metaKey) && e.key.toLowerCase()==='k' && !document.querySelector('[aria-modal="true"]')) {
        e.preventDefault();
        searchInput.current?.focus();
      }
    }
    window.addEventListener('keydown',key);
    return ()=>window.removeEventListener('keydown',key);
  }, []);
  useEffect(()=>{
    if (!notice) return;
    const timer = setTimeout(()=>setNotice(''),2600);
    return ()=>clearTimeout(timer);
  },[notice]);
  const [compact, setCompact] = useState(()=>preferences.getItem('studio_compact')==='1');
  const captionLabel = (v: VideoItem) => {
    if (v.sentence_count) {
      const readyTag =
        v.translated_count === v.sentence_count
          ? v.language_code === 'en'
            ? ' · 中英双语就绪'
            : ' · 三语就绪'
          : '';
      return `${v.sentence_count} 句${readyTag}`;
    }
    if (v.caption_state === 'failed') return '字幕未就绪 · 可重试';
    if (v.caption_state === 'cancelled') return '获取已取消';
    return '正在获取字幕';
  };
  return <div className="shelf" data-compact={compact}>
    <aside className="rail" aria-label="学习导航">
      <button className="rail-toggle" aria-label={compact?'展开导航':'收起导航'} aria-expanded={!compact}
        onClick={()=>{preferences.setItem('studio_compact',compact?'0':'1');setCompact(!compact)}}>
        <PanelLeft/>
      </button>
      <button aria-current="page" aria-label="视频资料库" data-tip="视频资料库" onClick={()=>window.scrollTo({top:0})}><Library/><span>视频资料库</span></button>
      <button aria-label="个人语料库与复习" data-tip="个人语料库与复习" onClick={onOpenCorpus}><BookMarked/><span>个人语料库</span></button>
      <button aria-label="添加视频" data-tip="添加视频" onClick={()=>inputRef.current?.focus()}><Plus/><span>添加视频</span></button>
      <button aria-label="设置" data-tip="设置" onClick={onOpenSettings}><Settings/><span>设置</span></button>
    </aside>
    <header><div className="shelf-inner topbar">
      <Brand/>
      <StudioTabs as="nav" className="switcher" label="学习语言"
        index={SWITCHER_LANGS.findIndex(l => l.code === activeLanguage)}>
        {SWITCHER_LANGS.map(({ code, native }) => (
          <button
            key={code}
            aria-pressed={code === activeLanguage}
            onClick={() => {
              onSelectLanguage(code);
              setSearch('');
            }}
          >
            {native}
          </button>
        ))}
      </StudioTabs>
      <div className="actions">
        <button className="mobile-action" aria-label="个人语料库与复习" data-tip="个人语料库与复习" onClick={onOpenCorpus}><BookMarked size={17}/><span>个人语料库</span></button>
        <ThemeToggleButton
          dark={dark}
          onToggle={onToggleDark}
          ariaLabel="切换深浅色主题"
          size={18}
          className="theme-switch"
        />
        <button className="mobile-action" aria-label="设置" data-tip="设置" onClick={onOpenSettings}><Settings size={18}/></button>
        <div className="relative" onBlur={e=>{if(!e.currentTarget.contains(e.relatedTarget))setMenu(false)}}>
          <button aria-label="数据管理" data-tip="数据管理" aria-expanded={menu} onClick={()=>setMenu(!menu)}><Ellipsis size={18}/></button>
          {menu&&<div className="backup-menu">
            <button onClick={()=>{setMenu(false); handleExport().catch(message)}}><Download size={15}/>导出学习备份</button>
            <button onClick={()=>{setMenu(false);restoreInputRef.current?.click()}}><Upload size={15}/>恢复学习备份</button>
          </div>}
        </div>
        <input ref={restoreInputRef} type="file" accept=".json" hidden onChange={handleRestoreFile}/>
      </div>
    </div></header>
    <main className="shelf-inner">
      <form className="import-bar" aria-label="添加视频" onSubmit={handleCreate}>
        <label>
          {parsedInput?.ok ? <Check aria-label={`视频 ID ${parsedInput.videoId}`}/> : <Link2/>}
          <input ref={inputRef} aria-label="YouTube 链接" value={url}
            onChange={e=>{setUrl(e.target.value);setError('')}} disabled={busy}
            autoComplete="off" placeholder="YouTube 链接或视频 ID"/>
        </label>
        <button type="button" aria-label="标题与语言" data-tip="标题与语言" aria-controls="import-options"
          aria-expanded={importOptions} onClick={()=>setImportOptions(!importOptions)}>
          <SlidersHorizontal size={17}/>
          {newVideoLang !== 'auto' && newVideoLang.toUpperCase()}
        </button>
        <button className="primary" aria-busy={busy} disabled={busy||!url.trim()}><Plus size={17}/>{busy?'连接中…':'开始精听'}</button>
        <div id="import-options" hidden={!importOptions}>
          <label>标题<input placeholder="使用视频标题" aria-label="自定义标题" value={title} onChange={e=>setTitle(e.target.value)}/></label>
          <label>语言<select aria-label="视频学习语言" value={newVideoLang} onChange={e=>setNewVideoLang(e.target.value as LearningLanguage | 'auto')}>
            <option value="auto">自动识别</option>
            {LIBRARY_FILTERS.slice(1).map(({code,label})=><option key={code} value={code}>{label}</option>)}
          </select></label>
        </div>
      </form>
      {error && <p role="alert" className="mt-3" style={{color:'var(--danger)'}}>{error}</p>}
      {notice && <Toast message={notice}/>}
      <div className="library-tools">
        <h2>{sampleLang === 'ru' && <Moscow/>}视频资料库</h2>
        <select aria-label="资料库语种筛选" value={libraryFilter}
          onChange={e=>onChangeLibraryFilter(e.target.value as LearningLanguage | 'all')}>
          {LIBRARY_FILTERS.map(({code,label})=><option key={code} value={code}>{code==='all'?'全部语言':label}</option>)}
        </select>
        <label className="finder"><Search size={16}/><input type="search" aria-label="搜索视频" placeholder="搜索视频" ref={searchInput} value={search} onChange={e=>setSearch(e.target.value)}/></label>
      </div>
      {lowPrecisionVideos.length > 0 && (
        <details className="timing-queue">
          <summary>估算词轴 · {lowPrecisionVideos.length} 门</summary>
          <div className="flex gap-2">
            <button disabled={batchAligning} onClick={()=>void handleBatchAlignAll()}>
              {batchAligning?'正在排队…':'批量升级逐词'}
            </button>
            {onOpenProxy && <button onClick={onOpenProxy}>设置字幕代理</button>}
          </div>
        </details>
      )}
      {lessons.map(v=><article key={v.id} data-current={recent===v} aria-label={displayTitle(v)}>
        <button className="unit" aria-label={`${v===recent ? '继续学习' : '打开'} ${displayTitle(v)}`} onClick={()=>onOpenVideo(v.id)}>
          <span className="cover">
            {fixture(v) && v.language_code === 'ru' ? <Matryoshka/> : <AudioLines size={28}/>}
            {v.thumbnail_url && !fixture(v) &&
              <img loading="lazy" src={v.thumbnail_url} alt="" onError={e=>e.currentTarget.hidden=true}/>}
          </span>
          <span className="min-w-0 flex-1">
            <strong className="truncate block" title={displayTitle(v)}>{displayTitle(v)}</strong>
            <span className="subline">
              {libraryFilter==='all' && <span>{v.language_code.toUpperCase()}</span>}
              <span className={v.caption_state === 'failed' && !v.sentence_count ? 'needs-retry' : ''}>{captionLabel(v)}</span>
              {(v.last_position_ms>0||v.duration_ms>0) && <span>{v.last_position_ms>0?formatMs(v.last_position_ms)+' / ':''}{v.duration_ms>0?formatMs(v.duration_ms):'–'}</span>}
            </span>
            {v.duration_ms>0&&<progress aria-label="播放进度" value={v.last_position_ms} max={v.duration_ms}/>}
          </span>
          <span className="play-unit"><Play size={17}/>{v===recent && <span className="max-sm:sr-only">继续学习</span>}</span>
        </button>
        {confirmDeleteId === v.id ? (
          <div className="remove-actions" role="group" aria-label={`确认删除 ${displayTitle(v)}`}>
            <button
              type="button"
              className="remove-confirm"
              aria-busy={deletingId === v.id}
              disabled={deletingId !== null}
              onClick={e => void handleConfirmDelete(e, v.id)}
            >
              {deletingId === v.id ? '删除中…' : '确认删除'}
            </button>
            <button
              type="button"
              className="remove-cancel"
              disabled={deletingId !== null}
              onClick={e => {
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
            onClick={e => handleRequestDelete(e, v.id)}
          >
            <Trash2 size={16}/>
          </button>
        )}
      </article>)}
      {!filtered.length && search && <p className="blank" role="status">没有匹配的视频</p>}
      {!sampleInList && !search && <button className="sample" disabled={busy} onClick={handleSeedSample}>
        {sampleLang === 'ru' ? <Matryoshka/> : <BookOpen size={18}/>}
        <span>打开字幕示例</span><span>{SAMPLES[sampleLang]}</span>
      </button>}
    </main>
  </div>;
};

function fixture(v: VideoItem) { return v.channel === 'Слушай Built-in Fixture'; }
function displayTitle(v:VideoItem) { return fixture(v)?v.title.split('（')[0]:v.title; }
