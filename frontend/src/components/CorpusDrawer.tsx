import React, { useEffect, useRef, useState } from 'react';
import { BookOpen, Check, PencilLine, Play, Search, Trash2, X } from 'lucide-react';
import { api } from '../api/client';
import type { CorpusItem, LearningLanguage, MasteryStatus, VocabStats } from '../types';
import { formatMs } from '../utils/time';
import './corpus.css';

interface CorpusDrawerProps {
  activeLanguage: LearningLanguage;
  currentVideoId?: number;
  onChangeLanguage: (lang: LearningLanguage) => void;
  onJumpToVideoSentence: (videoId: number, startMs: number) => void;
  onClose: () => void;
}

const statuses = {New:'未学习', Learning:'学习中', Reviewing:'复习中', Known:'已掌握', Ignored:'已忽略'};
const kinds = {word:'单词', phrase:'短语', expression:'表达', sentence:'句子', note:'笔记'};
const tabs = {items:'收藏', review:'复习', notes:'句子笔记', search:'查例句', stats:'统计'};
type Tab = keyof typeof tabs;
type CorpusLangFilter = LearningLanguage | 'all';

const CORPUS_LANGS: Array<{ code: CorpusLangFilter; label: string }> = [
  { code: 'all', label: '全部' },
  { code: 'en', label: '英语' },
  { code: 'ru', label: '俄语' },
  { code: 'es', label: '西语' },
];

const LANG_NAME_MAP: Record<LearningLanguage, string> = {
  ru: '俄语',
  en: '英语',
  es: '西班牙语',
};

export const CorpusDrawer: React.FC<CorpusDrawerProps> = (props) => {
  const {activeLanguage, onClose, currentVideoId} = props;
  const dialog = useRef<HTMLDialogElement>(null);
  const [lang, setLang] = useState<CorpusLangFilter>(activeLanguage);
  const [tab, setTab] = useState<Tab>('items');
  const [dirty, setDirty] = useState(false);
  const canLeave = () => {
    if (dirty && !window.confirm('放弃尚未保存的修改？')) return false;
    setDirty(false);
    return true;
  };
  useEffect(() => {
    const node = dialog.current!;
    node.showModal();
    return () => node.close();
  }, []);
  return (
    <dialog ref={dialog} aria-label="个人语料库" className="corpus"
      onCancel={e => {e.preventDefault(); if(canLeave()) onClose();}}
      onClick={e => {if(e.target === dialog.current && canLeave()) onClose();}}
      onKeyDown={e=>e.stopPropagation()}>
      <div className="corpus-panel">
        <header>
          <h2><BookOpen size={19}/> 个人语料库</h2>
          <div className="language" role="group" aria-label="语料库语种筛选">
            {CORPUS_LANGS.map(({ code, label }) => (
              <button
                key={code}
                aria-pressed={lang === code}
                onClick={() => {
                  if (code === lang || !canLeave()) return;
                  setLang(code);
                  if (code !== 'all' && !currentVideoId) props.onChangeLanguage(code);
                }}
              >
                {label}
              </button>
            ))}
          </div>
          <button aria-label="关闭语料库" onClick={()=>canLeave() && onClose()}><X size={18}/></button>
        </header>
        <nav aria-label="语料库栏目" style={{'--selected':Object.keys(tabs).indexOf(tab),'--count':Object.keys(tabs).length} as React.CSSProperties}>
          {Object.entries(tabs).map(([key,label])=>
            <button key={key} aria-pressed={tab===key}
              onClick={()=>{if(key!==tab && canLeave())setTab(key as Tab);}}>{label}</button>)}
        </nav>
        <Panel key={lang+tab} {...props} tab={tab} lang={lang} setDirty={setDirty} canLeave={canLeave}/>
      </div>
    </dialog>
  );
};

function Panel({tab,lang,activeLanguage,currentVideoId,onJumpToVideoSentence,onClose,setDirty,canLeave}:
  CorpusDrawerProps & {tab:Tab; lang:CorpusLangFilter; setDirty:(v:boolean)=>void; canLeave:()=>boolean}) {
  const [items,setItems] = useState<CorpusItem[]>([]);
  const [notes,setNotes] = useState<Awaited<ReturnType<typeof api.sentenceNotes>>>([]);
  const [stats,setStats] = useState<VocabStats|null>(null);
  const [result,setResult] = useState<Awaited<ReturnType<typeof api.searchCorpusAcrossVideos>> | null>(null);
  const [query,setQuery] = useState('');
  const [kind,setKind] = useState('');
  const [filter,setFilter] = useState('');
  const [edit,setEdit] = useState<number|null>(null);
  const [index,setIndex] = useState(0);
  const [reveal,setReveal] = useState(false);
  const [pending,setPending] = useState(false);
  const [error,setError] = useState('');
  const [revision,reload] = useState(0);
  const [loading,setLoading] = useState(true);
  const scopedVideo = lang !== 'all' && lang === activeLanguage ? currentVideoId : undefined;
  const card = items[index];
  const notify = () => window.dispatchEvent(new Event('slushay:notes'));
  useEffect(()=>{
    let active = true;
    setError('');
    setLoading(true);
    const load = async()=>{
      if(tab==='stats'){
        const data = await api.getVocabStats(scopedVideo,lang);
        if(active) setStats(data);
      }else if(tab==='notes'){
        const data = await api.sentenceNotes(lang);
        if(active) setNotes(data);
      }else if(tab==='items'||tab==='review'){
        const data = tab==='review' ? await api.reviewQueue(lang)
          : await api.listCorpus({language_code:lang,item_type:kind,q:filter});
        if(active) {setItems(data); setIndex(0); setReveal(false);}
      }
    };
    load().catch(()=>{if(active) setError('无法读取语料库，请检查本地服务。');})
      .finally(()=>{if(active) setLoading(false);});
    return ()=>{active=false;};
  },[tab,lang,scopedVideo,kind,filter,revision]);

  async function run(fn:()=>Promise<void>){
    if(pending) return;
    setPending(true);
    setError('');
    try{await fn();}
    catch(e){setError(e instanceof Error ? e.message : '操作失败，请重试');}
    finally{setPending(false);}
  }

  function replay(id:number|null,ms:number,title:string){
    return !!id && <button className="replay" onClick={()=>{
      if(canLeave()){onJumpToVideoSentence(id,ms);onClose();}
    }}><Play size={13}/> {formatMs(ms)} <span>{title}</span></button>;
  }
  function editor(id:number,note:string,item?:CorpusItem){
    if(edit!==id) return <>
      {note && <p className="saved-note">{note}</p>}
      <button className="edit" onClick={()=>{if(canLeave())setEdit(id);}}>
        <PencilLine size={14}/> {note?'编辑笔记':'添加笔记'}</button>
    </>;
    return <form className="editor" onChange={()=>setDirty(true)} onSubmit={e=>{
      e.preventDefault();
      const form = new FormData(e.currentTarget);
      const value = String(form.get('note')||'').trim();
      run(async()=>{
        if(item){
          const enVal = item.language_code === 'en' ? item.meaning_en : String(form.get('en') || '');
          const row = await api.updateCorpusItem(id,{note:value,meaning_zh:String(form.get('zh') || ''),meaning_en:enVal});
          setItems(rows=>rows.map(r=>r.id===id?row:r));
        }else{
          await api.updateSentence(id,{note:value});
          setNotes(rows=>rows.map(r=>r.id===id?{...r,note:value}:r).filter(r=>r.note));
        }
        setEdit(null);setDirty(false);notify();
      });
    }}>
      <textarea rows={3} name="note" aria-label="学习笔记" placeholder="写下自己的理解或使用场景…" defaultValue={note} autoFocus/>
      {item && <div className="line">
        <input name="zh" aria-label="中文释义" defaultValue={item.meaning_zh} placeholder="中文释义"/>
        {item.language_code !== 'en' && (
          <input name="en" aria-label="英文释义" defaultValue={item.meaning_en} placeholder="英文释义"/>
        )}
      </div>}
      <div className="line">
        <button type="button" onClick={()=>{setEdit(null); setDirty(false);}} disabled={pending}>取消</button>
        <button className="primary" disabled={pending}><Check size={15}/>保存笔记</button>
      </div>
    </form>;
  }

  return <section aria-busy={loading||pending}>
    {error && <div role="alert">{error} {!edit && <button onClick={()=>reload(revision+1)}>重新加载</button>}</div>}
    {tab==='items' && <form className="line filters" onSubmit={e=>{
      e.preventDefault(); if(canLeave()){setEdit(null);setFilter(query.trim());}
    }}>
      <select aria-label="收藏类型" value={kind} onChange={e=>{if(canLeave()){setEdit(null);setKind(e.target.value);}}}>
        <option value="">全部类型</option>
        {Object.entries(kinds).map(([k,v])=><option value={k} key={k}>{v}</option>)}
      </select>
      <input aria-label="搜索收藏" placeholder="词形、释义或笔记" type="search" value={query}
        onChange={e=>{setQuery(e.target.value);if(!e.target.value && filter && canLeave()){setFilter('');setEdit(null);}}}/>
      <button className="primary" aria-label="筛选"><Search size={16}/></button>
    </form>}
    {loading ? <p role="status">正在读取…</p> : <>
      {tab==='items' && <>
        {!items.length && !error && <p className="empty">{kind||filter?'没有符合筛选条件的收藏。':'点击字幕中的单词、划选短语或收藏整句，即可在这里回顾。'}</p>}
        {items.map(it=>{
          const itemLang: LearningLanguage = it.language_code || (lang === 'all' ? activeLanguage : lang);
          const showMeaningEn =
            it.meaning_en &&
            (itemLang !== 'en' || it.meaning_en.trim().toLowerCase() !== it.text_ru.trim().toLowerCase());
          return <article key={it.id}>
          <div className="line">
            <span className="corpus-lang-badge" data-lang={itemLang}>{itemLang.toUpperCase()}</span>
            <small>{kinds[it.item_type]}</small>
            {it.lemma_text && it.text_ru!==it.lemma_text && <small>原形 · {it.lemma_text}</small>}
            <select className="status" aria-label="掌握程度" disabled={pending} value={it.mastery_status} onChange={e=>{
              const mastery_status=e.target.value as MasteryStatus;
              run(async()=>{
                const row=await api.updateCorpusItem(it.id,{mastery_status});
                setItems(rows=>rows.map(r=>r.id===it.id?row:r));notify();
              });
            }}>
              {Object.entries(statuses).map(([k,v])=><option value={k} key={k}>{v}</option>)}
            </select>
            <button disabled={pending} aria-label="删除收藏" onClick={()=>{
              if(!window.confirm('删除这条收藏和关联的复习记录？'))return;
              run(async()=>{
                await api.deleteCorpusItem(it.id);
                if(edit===it.id){setEdit(null);setDirty(false);}
                setItems(rows=>rows.filter(r=>r.id!==it.id));notify();
              });
            }}><Trash2 size={14}/></button>
          </div>
          <h3 lang={itemLang}>{it.text_ru}</h3>
          <p>{[it.meaning_zh, showMeaningEn ? it.meaning_en : ''].filter(Boolean).join(' · ')}</p>
          {it.sentence_text && it.sentence_text!==it.text_ru && <p lang={itemLang}>{it.sentence_text}</p>}
          {replay(it.video_id,it.timestamp_ms,it.video_title)}
          {editor(it.id,it.note,it)}
        </article>;})}
        {items.length>=300 && <small>显示最近 300 项，请搜索更早的收藏。</small>}
      </>}
      {tab==='notes' && <>
        {!notes.length && !error && <p className="empty">在字幕旁写下笔记后，可在这里查看和回放原句。</p>}
        {notes.map(n=>{
          const noteLang: LearningLanguage = n.language_code || (lang === 'all' ? activeLanguage : lang);
          return <article key={n.id}>
          {n.language_code && <div className="line"><span className="corpus-lang-badge" data-lang={noteLang}>{noteLang.toUpperCase()}</span></div>}
          <h3 lang={noteLang}>{n.text_ru}</h3>
          {replay(n.video_id,n.start_ms,n.video_title)}
          {editor(n.id,n.note)}
        </article>;})}
      </>}
      {tab==='review' && !error && (card? (() => {
        const cardLang: LearningLanguage = card.language_code || (lang === 'all' ? activeLanguage : lang);
        const showCardEn =
          card.meaning_en &&
          (cardLang !== 'en' || card.meaning_en.trim().toLowerCase() !== card.text_ru.trim().toLowerCase());
        return <article key={card.id} className="review">
          <div className="line">
            <span className="corpus-lang-badge" data-lang={cardLang}>{cardLang.toUpperCase()}</span>
            <small aria-live="polite">本轮复习　{index+1} / {items.length}</small>
          </div>
          <progress max={items.length} value={index+1}/>
          <h3 lang={cardLang}>{card.text_ru}</h3>
          <p lang={cardLang}>{card.sentence_text}</p>
          {replay(card.video_id,card.timestamp_ms,card.video_title)}
          {!reveal ? <button className="primary" onClick={()=>setReveal(true)}>查看释义</button> : <>
            <div aria-live="polite">
              <small>{card.lemma_text}</small>
              <p>{card.meaning_zh || showCardEn ? card.meaning_zh : '这条收藏还没有释义，可在收藏中补充。'}</p>
              {showCardEn && <p>{card.meaning_en}</p>}
              {card.note && <p className="saved-note">{card.note}</p>}
            </div>
            <div className="ratings">
              {['再练 · 10 分钟','模糊 · 1 天','记得 · 7 天'].map((label,i)=>
                <button key={label} disabled={pending} onClick={()=>run(async()=>{
                  await api.rateItem(card.id,cardLang,i+1); setReveal(false);setIndex(index+1);notify();
                })}>{label}</button>)}
            </div>
          </>}
        </article>;
      })() : <div className="empty">
          <h3>{index?'本轮复习完成':'暂无到期的词汇'}</h3>
          <p>{index?'已按你的选择安排下次复习。':'收藏单词和短语后即可练习。已掌握、已忽略的条目不参与复习。'}</p>
          <button onClick={()=>reload(revision+1)}>检查待复习词汇</button>
        </div>)}
      {tab==='search' && <>
        <form className="line" onSubmit={e=>{
          e.preventDefault();
          if(query.trim())run(async()=>setResult(await api.searchCorpusAcrossVideos(query.trim(),lang)));
        }}>
          <input value={query} onChange={e=>setQuery(e.target.value)} aria-label="词元检索"
            placeholder={
              lang === 'es'
                ? '例如 tener 或 tuve'
                : lang === 'en'
                  ? '例如 run 或 running'
                  : lang === 'all'
                    ? '输入词形或词元，跨视频查原声例句'
                    : '例如 человек 或 людей'
            }/>
          <button className="primary" disabled={pending}><Search size={14}/> 查例句</button>
        </form>
        {result && <p>关联词元 {result.resolved_lemmas.join(', ')} · {result.matches.length} 处原声例句</p>}
        {result?.matches.map(m=>{
          const mLang: LearningLanguage = m.language_code || (lang === 'all' ? activeLanguage : lang);
          return <article key={m.sentence_id+m.matched_form}>
          <div className="line">
            <span className="corpus-lang-badge" data-lang={mLang}>{mLang.toUpperCase()}</span>
            <small>{m.matched_form} · {m.matched_lemma}</small>
          </div>
          <h3 lang={mLang}>{m.text_ru}</h3>
          <p>{m.text_zh}</p>
          {replay(m.video_id,m.start_ms,m.video_title)}
        </article>;})}
      </>}
      {tab==='stats' && stats && <>
        <p>{scopedVideo ? '当前视频' : lang === 'all' ? '全部语言视频' : `${LANG_NAME_MAP[lang]}全部视频`} · 词汇统计</p>
        <dl>{[
          ['词元覆盖率', (stats.lemma_coverage*100).toFixed(1)+'%'],
          ['词次覆盖率', (stats.token_coverage*100).toFixed(1)+'%'],
          ['总词次',stats.total_tokens],['不重复词形',stats.unique_word_forms],['不重复词元',stats.unique_lemmas],
          ['已掌握',stats.known_lemmas],['学习中',stats.learning_lemmas],['新词元',stats.new_lemmas],
        ].map(([label,value])=><div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
      </>}
    </>}
  </section>;
}
