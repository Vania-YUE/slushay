import React, { useEffect, useRef, useState } from 'react';
import {
  BookMarked,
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

interface LibraryViewProps {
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

export const LibraryView: React.FC<LibraryViewProps> = ({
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
  const [newVideoLang, setNewVideoLang] = useState<LearningLanguage>(activeLanguage);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const restoreInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    setNewVideoLang(activeLanguage);
  }, [activeLanguage]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!url.trim()) return;
    setBusy(true);
    setError('');
    try {
      const created = await api.createVideo({
        url: url.trim(),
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
      const sample = await api.seedSampleVideo(activeLanguage);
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
  const lang = activeLanguage === 'es' ? '西班牙语' : '俄语';
  const items = videos.filter(v => libraryFilter === 'all' || v.language_code === libraryFilter);
  const filtered = items.filter(v => [v.title,v.channel,v.youtube_id].join(' ').toLowerCase().includes(search.trim().toLowerCase()));
  const recent = items.find(v => v.last_position_ms > 0);
  const feature = recent || items[0];
  const es = (feature?.language_code || activeLanguage) === 'es';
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
  return <div className="shelf">
    <header><div className="shelf-inner topbar">
      <h1><AudioLines size={25} strokeWidth={2.4}/>Слушай</h1>
      <nav aria-label="学习语言" className="switcher" data-es={activeLanguage==='es'}>
        {(['ru','es'] as const).map(l=><button key={l} aria-pressed={l===activeLanguage} onClick={()=>{onSelectLanguage(l);setSearch('')}}>{l==='ru'?'Русский':'Español'}</button>)}
      </nav>
      <div className="actions">
        <button title="个人语料库与复习" onClick={onOpenCorpus}><BookMarked size={17}/><span>个人语料库</span></button>
        <button title="切换深浅色主题" onClick={onToggleDark}>{dark?<Sun size={18}/>:<Moon size={18}/>}</button>
        <button title="设置" onClick={onOpenSettings}><Settings size={18}/></button>
        <div className="relative" onBlur={e=>{if(!e.currentTarget.contains(e.relatedTarget))setMenu(false)}}>
          <button title="数据管理" aria-expanded={menu} onClick={()=>setMenu(!menu)}><Ellipsis size={18}/></button>
          {menu&&<div className="backup-menu">
            <button onClick={()=>{setMenu(false); handleExport().catch(message)}}><Download size={15}/>导出学习备份</button>
            <button onClick={()=>{setMenu(false);restoreInputRef.current?.click()}}><Upload size={15}/>恢复学习备份</button>
          </div>}
        </div>
        <input ref={restoreInputRef} type="file" accept=".json" hidden onChange={handleRestoreFile}/>
      </div>
    </div></header>
    <main className="shelf-inner">
      <section className="record" key={feature?.id || activeLanguage}>
        <Soundscape/>
        <div className="record-body">
          <small><span className="dot"/>{recent?'继续精听':feature?'最近添加':'字幕体验'}<b>/</b>{es?'ESPAÑOL':'РУССКИЙ'}</small>
          <h2>{feature ? displayTitle(feature) : es?'Madrid':'Москва'}{!feature&&<i>.</i>}</h2>
          <p>{feature ? [feature.sentence_count?feature.sentence_count+' 句字幕':'待导入字幕',recent?'上次听到 '+formatMs(recent.last_position_ms):'尚未开始'].join('　·　') : es?'马德里日常对话　 /　 西中英对照':'莫斯科街头采访　 /　 俄中英对照'}</p>
          <button className="primary" disabled={busy} onClick={feature?()=>onOpenVideo(feature.id):handleSeedSample}><Play size={15} fill="currentColor"/>{recent?'继续学习':feature?'进入精听':'打开字幕示例'}</button>
        </div>
      </section>
      <form className="import-bar" onSubmit={handleCreate}>
        <label><Link2 size={19}/><input aria-label="YouTube 链接" value={url} onChange={e=>setUrl(e.target.value)} placeholder="粘贴 YouTube 链接或视频 ID"/></label>
        <input aria-label="自定义标题" placeholder="自定义标题（可选）" value={title} onChange={e=>setTitle(e.target.value)}/>
        <select aria-label="视频学习语言" value={newVideoLang} onChange={e=>setNewVideoLang(e.target.value as LearningLanguage)}><option value="ru">俄语</option><option value="es">西班牙语</option></select>
        <button className="primary" disabled={busy||!url.trim()}><Plus size={17}/>{busy?'处理中…':'添加视频'}</button>
      </form>
      {(error||notice)&&<p role="status" className="mt-3" style={{color:error?'var(--danger)':'var(--accent)'}}>{error||notice}</p>}
      <div className="library-tools">
        <h2>视频资料库 <small>{items.length}</small></h2>
        <select aria-label="资料库筛选" value={libraryFilter} onChange={e=>onChangeLibraryFilter(e.target.value as LearningLanguage|'all')}>
          <option value={activeLanguage}>{lang}</option><option value="all">全部语言</option>
        </select>
        <label className="finder"><Search size={16}/><input type="search" aria-label="搜索视频" placeholder="搜索视频" ref={searchInput} value={search} onChange={e=>setSearch(e.target.value)}/></label>
      </div>
      {filtered.map(v=><article key={v.id}>
        <button className="unit" onClick={()=>onOpenVideo(v.id)}>
          <span className="cover"><AudioLines size={28}/>{v.thumbnail_url && !fixture(v)&&<img loading="lazy" src={v.thumbnail_url} alt="" onError={e=>e.currentTarget.hidden=true}/>}</span>
          <span className="min-w-0 flex-1">
            <strong className="truncate block">{displayTitle(v)}</strong>
            <span className="subline">{v.language_code.toUpperCase()}　·　{v.sentence_count||0} 句{v.sentence_count && v.translated_count === v.sentence_count ? ' · 三语就绪' : v.caption_state === 'fetching' || v.caption_state === 'checking' ? ` · 处理中${v.pipeline_progress ? ` ${v.pipeline_progress}%` : ''}` : ''}　·　{formatMs(v.last_position_ms)}{v.duration_ms>0?' / '+formatMs(v.duration_ms):''}{fixture(v)?<span className="hidden sm:inline">　字幕示例</span>:null}</span>
            {v.duration_ms>0&&<progress value={v.last_position_ms} max={v.duration_ms}/>}
          </span>
          <Play size={17}/>
        </button>
        <button className="remove" title="删除学习单元" onClick={e=>handleDelete(e,v.id).catch(message)}><Trash2 size={16}/></button>
      </article>)}
      {!filtered.length&&<div className="blank">{search?'没有匹配的视频':'添加 YouTube 视频后自动获取原语言字幕，人工字幕优先。'}</div>}
      {feature&&<button className="sample" disabled={busy} onClick={handleSeedSample}><BookOpen size={15}/>打开{lang}字幕示例</button>}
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