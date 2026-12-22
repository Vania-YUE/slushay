import { preferences } from '../api/session';
import './library.css';
import { Toast } from './Studio';
import React, { useEffect, useRef, useState } from 'react';
import {
  Library, PanelLeft, BookMarked,
  Download,
  Moon,
  Play,
  Plus,
  Settings,
  AudioLines, Link2, Ellipsis, Search, BookOpen,
  Sun,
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
  onToggleDark: () => void;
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

const LANG_META: Record<
  LearningLanguage,
  { name: string; upper: string; sampleTitle: string; sampleDesc: string }
> = {
  ru: {
    name: '俄语',
    upper: 'РУССКИЙ',
    sampleTitle: 'Москва',
    sampleDesc: '莫斯科街头采访　 /　 俄中英对照',
  },
  en: {
    name: '英语',
    upper: 'ENGLISH',
    sampleTitle: 'London Podcast',
    sampleDesc: '伦敦播客访谈　 /　 英中双语精听',
  },
  es: {
    name: '西班牙语',
    upper: 'ESPAÑOL',
    sampleTitle: 'Madrid',
    sampleDesc: '马德里日常对话　 /　 西中英对照',
  },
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
          ? `已启动后台逐词升级（${res.queued} 门课程，保留译文与笔记）；若当前代理 429 可在「设置 → 字幕代理与逐词」配独立端口`
          : '全部课程均已达到高精度逐词同步',
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : '启动批量升级失败');
    } finally {
      setBatchAligning(false);
    }
  };

  const sampleLang: LearningLanguage = libraryFilter !== 'all' ? libraryFilter : activeLanguage;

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

  const handleDelete = async (e: React.MouseEvent, id: number) => {
    e.stopPropagation();
    if (!window.confirm('确定删除该视频学习单元及其字幕吗？')) return;
    await api.deleteVideo(id);
    await onRefresh();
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
  const feature = recent || items.find(v => v.sentence_count) || items[0];
  const featureLang: LearningLanguage = feature?.language_code || sampleLang;
  const featureMeta = LANG_META[featureLang] || LANG_META.ru;
  const sampleMeta = LANG_META[sampleLang] || LANG_META.ru;
  const switcherIdx = Math.max(0, SWITCHER_LANGS.findIndex((item) => item.code === activeLanguage));
  const addLangHint =
    newVideoLang === 'auto'
      ? '自动识别原语言 · 自动获取字幕'
      : `${(LANG_META[newVideoLang] || LANG_META.ru).name}原文 · 自动获取字幕`;
  const message = (reason:unknown) => setError(reason instanceof Error ? reason.message : '请求失败，请检查本地服务');
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if(e.key === 'Escape') setMenu(false);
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
  const percent=feature?.duration_ms ? Math.min(100,Math.max(0,Math.floor(feature.last_position_ms*100/feature.duration_ms))) : 0;
  return <div className="shelf" data-compact={compact}>
    <aside className="rail" aria-label="学习导航">
      <button className="rail-toggle" title={compact?'展开导航':'收起导航'} aria-expanded={!compact}
        onClick={()=>{preferences.setItem('studio_compact',compact?'0':'1');setCompact(!compact)}}>
        <PanelLeft/><span>导航</span>
      </button>
      <button aria-current="page" aria-label="视频资料库" data-tip="视频资料库" onClick={()=>window.scrollTo({top:0})}><Library/><span>视频资料库</span></button>
      <button aria-label="个人语料库与复习" data-tip="个人语料库与复习" onClick={onOpenCorpus}><BookMarked/><span>个人语料库</span></button>
      <button aria-label="添加视频" data-tip="添加视频" onClick={()=>document.querySelector<HTMLInputElement>('.import-bar input')?.focus()}><Plus/><span>添加视频</span></button>
      <button aria-label="设置" data-tip="设置" onClick={onOpenSettings}><Settings/><span>设置</span></button>
    </aside>
    <header><div className="shelf-inner topbar">
      <h1><AudioLines size={25} strokeWidth={2.4}/>Слушай</h1>
      <nav
        aria-label="学习语言"
        className="switcher switcher-multi"
        style={{ '--lang-index': switcherIdx, '--lang-count': SWITCHER_LANGS.length } as React.CSSProperties}
      >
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
      </nav>
      <div className="actions">
        <button className="mobile-action" aria-label="个人语料库与复习" data-tip="个人语料库与复习" onClick={onOpenCorpus}><BookMarked size={17}/><span>个人语料库</span></button>
        <button aria-label="切换深浅色主题" data-tip="切换深浅色主题" onClick={onToggleDark}>{dark?<Sun size={18}/>:<Moon size={18}/>}</button>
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
      <section className="new-lesson" aria-labelledby="new-title">
        <h2 id="new-title">添加视频 <small>{addLangHint}</small></h2>
      <form className="import-bar" onSubmit={handleCreate}>
        <label><Link2 size={19}/><input aria-label="YouTube 链接" value={url} onChange={e=>{setUrl(e.target.value);setError('')}} disabled={busy} autoComplete="off" placeholder="粘贴 YouTube 链接或视频 ID"/></label>
        <input aria-label="自定义标题" placeholder="自定义标题（可选）" value={title} onChange={e=>setTitle(e.target.value)}/>
        <select aria-label="视频学习语言" value={newVideoLang} onChange={e=>setNewVideoLang(e.target.value as LearningLanguage | 'auto')}>
          <option value="auto">自动识别</option>
          <option value="en">英语 (EN)</option>
          <option value="ru">俄语 (RU)</option>
          <option value="es">西语 (ES)</option>
        </select>
        <button className="primary" aria-busy={busy} disabled={busy||!url.trim()}><Plus size={17}/>{busy?'连接中…':'开始精听'}</button>
      </form>
      {error ? <p role="alert" className="mt-3" style={{color:'var(--danger)'}}>{error}</p> :
        parsedInput && parsedInput.ok ? (
          <p className="mt-2 text-xs" style={{color:'var(--text-muted)'}}>
            已识别视频 ID：<code style={{color:'var(--accent)'}}>{parsedInput.videoId}</code>
            {parsedInput.hadExtraParams ? ' · 将自动清洗短链与附加参数' : ''}
          </p>
        ) :
        notice && <Toast message={notice}/>}
      </section>
      <section className="record" key={feature?.id || featureLang}>
        <Soundscape/>
        {feature && feature.duration_ms>0 && <div className="record-progress">
          <span>播放进度</span><b>{percent}%</b>
          <progress value={percent} max={100} aria-label="当前课程播放进度"/>
        </div>}
        <div className="record-body">
          <small><span className="dot"/>{recent?'继续精听':feature?'最近添加':'字幕体验'}<b>/</b>{featureMeta.upper}</small>
          <h2>{feature ? displayTitle(feature) : featureMeta.sampleTitle}{!feature&&<i>.</i>}</h2>
          <p>{feature ? [captionLabel(feature),recent?'上次听到 '+formatMs(recent.last_position_ms):'尚未开始'].join('　·　') : featureMeta.sampleDesc}</p>
          <button className="primary" disabled={busy} onClick={feature?()=>onOpenVideo(feature.id):handleSeedSample}><Play size={15} fill="currentColor"/>{recent?'继续学习':feature?'进入精听':'打开字幕示例'}</button>
        </div>
      </section>
      <div className="library-tools">
        <h2>视频资料库 <small>{items.length}</small></h2>
        <div className="lang-filter-pills" role="group" aria-label="资料库语种筛选">
          {LIBRARY_FILTERS.map(({ code, label }) => (
            <button
              key={code}
              type="button"
              aria-pressed={libraryFilter === code}
              onClick={() => onChangeLibraryFilter(code)}
            >
              {label}
            </button>
          ))}
        </div>
        <label className="finder"><Search size={16}/><input type="search" aria-label="搜索视频" placeholder="搜索视频" ref={searchInput} value={search} onChange={e=>setSearch(e.target.value)}/></label>
      </div>
      {lowPrecisionVideos.length > 0 && (
        <div
          className="mb-3 px-3.5 py-2 rounded-lg border flex items-center justify-between gap-3 flex-wrap text-xs"
          style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-panel)', color: 'var(--text-secondary)' }}
        >
          <span>
            当前有 <strong style={{ color: 'var(--text-primary)' }}>{lowPrecisionVideos.length}</strong> 门课程使用估算词轴
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={batchAligning}
              onClick={() => void handleBatchAlignAll()}
              className="px-2.5 py-1 rounded border cursor-pointer disabled:opacity-50"
              style={{ borderColor: 'var(--accent)', color: 'var(--accent)' }}
            >
              {batchAligning ? '正在排队…' : '一键批量升级逐词'}
            </button>
            {onOpenProxy && <button
              type="button"
              onClick={onOpenProxy}
              className="px-2.5 py-1 rounded border cursor-pointer"
              style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-secondary)' }}
            >
              配置独立代理
            </button>}
          </div>
        </div>
      )}
      {filtered.map(v=><article key={v.id}>
        <button className="unit" onClick={()=>onOpenVideo(v.id)}>
          <span className="cover"><AudioLines size={28}/>{v.thumbnail_url && !fixture(v)&&<img loading="lazy" src={v.thumbnail_url} alt="" onError={e=>e.currentTarget.hidden=true}/>}</span>
          <span className="min-w-0 flex-1">
            <strong className="truncate block">{displayTitle(v)}</strong>
            <span className="subline"><span className="lang-badge" data-lang={v.language_code}>{v.language_code.toUpperCase()}</span>　·　<span className={v.caption_state === "failed" && !v.sentence_count ? "needs-retry" : ""}>{captionLabel(v)}</span>　·　{formatMs(v.last_position_ms)}{v.duration_ms>0?' / '+formatMs(v.duration_ms):''}{fixture(v)?<span className="hidden sm:inline">　字幕示例</span>:null}</span>
            {v.duration_ms>0&&<progress aria-label="播放进度" value={v.last_position_ms} max={v.duration_ms}/>}
          </span>
          <Play size={17}/>
        </button>
        <button className="remove" aria-label="删除学习单元" data-tip="删除学习单元" onClick={e=>handleDelete(e,v.id).catch(message)}><Trash2 size={16}/></button>
      </article>)}
      {!filtered.length&&<div className="blank">{search?'没有匹配的视频':'还没有课程。粘贴链接，或先试听上面的示例。'}</div>}
      {feature&&<button className="sample" disabled={busy} onClick={handleSeedSample}><BookOpen size={15}/>打开{sampleMeta.name}字幕示例</button>}
    </main>
  </div>;
};

function fixture(v: VideoItem) { return v.channel === 'Слушай Built-in Fixture'; }
function displayTitle(v:VideoItem) { return fixture(v)?v.title.split('（')[0]:v.title; }

const Soundscape = React.memo(function Soundscape() {
  return <svg viewBox="0 0 680 300" preserveAspectRatio="none" aria-hidden="true">
    {Array.from({length:42},(_,i)=>{
      const a=i/42;
      const points=Array.from({length:171},(_,k)=>{
        const x=k*4, u=x/680;
        const envelope=Math.sin(Math.PI*u*.94)**1.6;
        const y=154+(a-.5)*80+envelope*(70*Math.sin(11*u+2.7*a)+38*Math.cos(18*u-3.1*a)+18*Math.sin(28*u+a));
        return x+','+y.toFixed(1);
      });
      return <polyline key={i} points={points.join(' ')} fill="none" stroke="currentColor" strokeWidth="1.05" opacity={.24+.55*a}/>;
    })}
  </svg>;
});
