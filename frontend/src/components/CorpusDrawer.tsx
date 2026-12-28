import React, { useEffect, useRef, useState } from 'react';
import { BookOpen, CalendarDays, Check, Flame, PencilLine, Play, Search, Trash2, Video, X } from 'lucide-react';
import { api } from '../api/client';
import type { CorpusItem, LearningLanguage, MasteryStatus, StudyActivityResponse, VocabStats } from '../types';
import { formatIsoToYmd } from '../utils/date';
import { formatMs } from '../utils/time';
import { StudioTabs } from './Studio';
import './corpus.css';

export type CorpusTab = keyof typeof tabs;

interface CorpusDrawerProps {
  initialTab?: CorpusTab;
  activeLanguage: LearningLanguage;
  currentVideoId?: number;
  onChangeLanguage: (lang: LearningLanguage) => void;
  onJumpToVideoSentence: (videoId: number, startMs: number) => void;
  onClose: () => void;
}

const statuses = {New:'未学习', Learning:'学习中', Reviewing:'复习中', Known:'已掌握', Ignored:'已忽略'};
const kinds = {word:'单词', phrase:'短语', expression:'表达', sentence:'句子', note:'笔记'};
const tabs = {items:'收藏', review:'复习', history:'学习足迹', notes:'句子笔记', search:'查例句', stats:'统计'};
type Tab = CorpusTab;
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
  const {activeLanguage, onClose, currentVideoId, initialTab = 'items'} = props;
  const dialog = useRef<HTMLDialogElement>(null);
  const [lang, setLang] = useState<CorpusLangFilter>(activeLanguage);
  const [tab, setTab] = useState<Tab>(initialTab);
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
          <select aria-label="语料库语种筛选" value={lang} onChange={e=>{
            const code = e.target.value as CorpusLangFilter;
            if (code === lang || !canLeave()) return;
            setLang(code);
            if (code !== 'all' && !currentVideoId) props.onChangeLanguage(code);
          }}>
            {CORPUS_LANGS.map(({code,label})=><option key={code} value={code}>{code==='all'?'全部语言':label}</option>)}
          </select>
          <button aria-label="关闭语料库" onClick={()=>canLeave() && onClose()}><X size={18}/></button>
        </header>
        <StudioTabs label="语料库栏目" index={Object.keys(tabs).indexOf(tab)}>
          {Object.entries(tabs).map(([key,label])=>
            <button key={key} aria-pressed={tab===key}
              onClick={()=>{if(key!==tab && canLeave())setTab(key as Tab);}}>{label}</button>)}
        </StudioTabs>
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
  const [activity,setActivity] = useState<StudyActivityResponse|null>(null);
  const [selectedDate,setSelectedDate] = useState<string>('');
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
      }else if(tab==='history'){
        const data = await api.getStudyActivity({days: 84, language_code: lang, date: selectedDate || undefined});
        if(active){
          setActivity(data);
          if(!selectedDate) setSelectedDate(data.selected_date);
        }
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
  },[tab,lang,scopedVideo,kind,filter,revision,selectedDate]);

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
        {!items.length && !error && <p className="empty">{kind||filter?'没有匹配的收藏':'暂无收藏'}</p>}
        {items.map(it=>{
          const itemLang: LearningLanguage = it.language_code || (lang === 'all' ? activeLanguage : lang);
          const showMeaningEn =
            it.meaning_en &&
            (itemLang !== 'en' || it.meaning_en.trim().toLowerCase() !== it.text_ru.trim().toLowerCase());
          return <article key={it.id}>
          <div className="line">
            {lang === 'all' && <span className="corpus-lang-badge" data-lang={itemLang}>{itemLang.toUpperCase()}</span>}
            <small>{kinds[it.item_type]}</small>
            {it.created_at && <small>{formatIsoToYmd(it.created_at)}</small>}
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
          {it.meaning_zh && <p lang="zh-CN">{it.meaning_zh}</p>}
          {showMeaningEn && <p lang="en">{it.meaning_en}</p>}
          {it.sentence_text && it.sentence_text!==it.text_ru && <p lang={itemLang}>{it.sentence_text}</p>}
          {replay(it.video_id,it.timestamp_ms,it.video_title)}
          {editor(it.id,it.note,it)}
        </article>;})}
        {items.length>=300 && <small>显示最近 300 项，请搜索更早的收藏。</small>}
      </>}
      {tab==='notes' && <>
        {!notes.length && !error && <p className="empty">暂无句子笔记</p>}
        {notes.map(n=>{
          const noteLang: LearningLanguage = n.language_code || (lang === 'all' ? activeLanguage : lang);
          return <article key={n.id}>
          {lang === 'all' && n.language_code && <div className="line"><span className="corpus-lang-badge" data-lang={noteLang}>{noteLang.toUpperCase()}</span></div>}
          <h3 lang={noteLang}>{n.text_ru}</h3>
          {replay(n.video_id,n.start_ms,n.video_title)}
          {editor(n.id,n.note)}
        </article>;})}
      </>}
      {tab==='review' && !error && (card? (() => {
        const cardLang = card.language_code;
        if (!Object.hasOwn(LANG_NAME_MAP, cardLang)) {
          return <p role="alert">无法确定这条收藏的语言，未提交评分。</p>;
        }
        const showCardEn =
          card.meaning_en &&
          (cardLang !== 'en' || card.meaning_en.trim().toLowerCase() !== card.text_ru.trim().toLowerCase());
        return <article key={card.id} className="review">
          <div className="line">
            {lang === 'all' && <span className="corpus-lang-badge" data-lang={cardLang}>{cardLang.toUpperCase()}</span>}
            <small aria-live="polite">本轮复习　{index+1} / {items.length}</small>
          </div>
          <progress aria-label="复习进度" max={items.length} value={index+1}/>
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
          return <article key={`${mLang}:${m.sentence_id}:${m.matched_form}`}>
          <div className="line">
            {lang === 'all' && <span className="corpus-lang-badge" data-lang={mLang}>{mLang.toUpperCase()}</span>}
            <small>{m.matched_form} · {m.matched_lemma}</small>
          </div>
          <h3 lang={mLang}>{m.text_ru}</h3>
          <p>{m.text_zh}</p>
          {replay(m.video_id,m.start_ms,m.video_title)}
        </article>;})}
      </>}
      {tab==='history' && activity && (() => {
        const activeDate = activity.selected_date || activity.today;
        const levelFor = (n: number) => (n <= 0 ? 0 : n === 1 ? 1 : n <= 3 ? 2 : n <= 6 ? 3 : 4);
        const actionLabels: Record<'mistake' | 'review' | 'saved', string> = {
          mistake: '错题再练',
          review: '复习巩固',
          saved: '新收藏',
        };
        return <div className="activity-view">
          <div className="activity-summary" aria-label="学习足迹总览">
            <div>
              <span>今日日期</span>
              <strong><CalendarDays size={15}/> {activity.today}</strong>
            </div>
            <div>
              <span>连续学习</span>
              <strong><Flame size={15}/> {activity.streak_days} 天</strong>
            </div>
            <div>
              <span>近 12 周活跃</span>
              <strong>{activity.total_active_days} 天</strong>
            </div>
          </div>

          <div className="activity-heatmap-card">
            <div className="activity-section-head">
              <strong>学习日历（点击日期查看当天记录）</strong>
              {activeDate !== activity.today && (
                <button type="button" className="activity-today-btn" onClick={() => setSelectedDate(activity.today)}>
                  回到今天
                </button>
              )}
            </div>
            <div className="activity-heatmap-grid" role="grid" aria-label="近 12 周学习热力图">
              {activity.days.map((d) => (
                <button
                  key={d.date}
                  type="button"
                  role="gridcell"
                  className="activity-cell"
                  data-level={levelFor(d.total_actions)}
                  data-selected={d.date === activeDate ? 'true' : 'false'}
                  data-today={d.date === activity.today ? 'true' : 'false'}
                  aria-label={`${d.date}：看过 ${d.videos_count} 个视频，收藏 ${d.corpus_count} 条，复习 ${d.reviews_count} 次`}
                  title={`${d.date} · 视频 ${d.videos_count} · 收藏 ${d.corpus_count} · 复习 ${d.reviews_count}${d.mistakes_count ? `（错题 ${d.mistakes_count}）` : ''}`}
                  onClick={() => setSelectedDate(d.date)}
                />
              ))}
            </div>
            <div className="activity-legend" aria-hidden="true">
              <span>少</span>
              {[0, 1, 2, 3, 4].map((lv) => <i key={lv} className="activity-cell-sample" data-level={lv} />)}
              <span>多</span>
            </div>
          </div>

          <div className="activity-day-panel">
            <div className="activity-section-head">
              <strong>{activeDate} 学习记录</strong>
              <small>
                视频 {activity.selected_videos.length} · 错题/收藏 {activity.selected_corpus.length}
              </small>
            </div>

            {activity.selected_videos.length === 0 && activity.selected_corpus.length === 0 ? (
              <p className="activity-empty">这一天还没有观看或错题复习记录。</p>
            ) : (
              <>
                {activity.selected_videos.length > 0 && (
                  <div className="activity-list">
                    <small className="activity-subhead">看过的视频</small>
                    {activity.selected_videos.map((v) => (
                      <button
                        key={`${v.study_date}-${v.video_id}`}
                        type="button"
                        className="activity-video-row"
                        onClick={() => {
                          if (canLeave()) {
                            onJumpToVideoSentence(v.video_id, v.last_position_ms);
                            onClose();
                          }
                        }}
                      >
                        <Video size={15} />
                        <span className="activity-video-main">
                          <strong>{v.title}</strong>
                          <small>
                            {v.language_code.toUpperCase()}
                            {v.source_platform && v.source_platform !== 'youtube' ? ` · ${v.source_platform === 'bilibili' ? 'B站' : v.source_platform}` : ''}
                            {v.last_position_ms > 0 ? ` · 看到 ${formatMs(v.last_position_ms)}` : ''}
                            {v.duration_ms > 0 ? ` / ${formatMs(v.duration_ms)}` : ''}
                          </small>
                        </span>
                        <Play size={14} />
                      </button>
                    ))}
                  </div>
                )}

                {activity.selected_corpus.length > 0 && (
                  <div className="activity-list">
                    <small className="activity-subhead">当日错题本与收藏</small>
                    {activity.selected_corpus.map((c) => (
                      <div key={`${c.study_date}-${c.id}-${c.action}`} className="activity-corpus-row">
                        <div className="activity-corpus-head">
                          <span className="activity-action-pill" data-action={c.action}>
                            {actionLabels[c.action]}
                          </span>
                          <strong lang={c.language_code}>{c.text_ru}</strong>
                          {c.meaning_zh && <span className="activity-corpus-zh">{c.meaning_zh}</span>}
                        </div>
                        {c.video_id && replay(c.video_id, c.timestamp_ms, c.video_title || `课程 #${c.video_id}`)}
                      </div>
                    ))}
                  </div>
                )}
              </>
            )}
          </div>

          {activity.recent_videos.length > 0 && (
            <div className="activity-day-panel">
              <div className="activity-section-head">
                <strong>近期观看时间线</strong>
                <small>点击直接续播</small>
              </div>
              <div className="activity-list">
                {activity.recent_videos.map((v) => (
                  <button
                    key={`recent-${v.study_date}-${v.video_id}`}
                    type="button"
                    className="activity-video-row"
                    onClick={() => {
                      if (canLeave()) {
                        onJumpToVideoSentence(v.video_id, v.last_position_ms);
                        onClose();
                      }
                    }}
                  >
                    <time className="activity-date-chip" dateTime={v.study_date}>{v.study_date}</time>
                    <span className="activity-video-main">
                      <strong>{v.title}</strong>
                      <small>
                        {v.language_code.toUpperCase()}
                        {v.last_position_ms > 0 ? ` · ${formatMs(v.last_position_ms)}` : ''}
                        {v.duration_ms > 0 ? ` / ${formatMs(v.duration_ms)}` : ''}
                      </small>
                    </span>
                    <Play size={14} />
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>;
      })()}
      {tab==='stats' && stats && <>
        <p>{scopedVideo ? '当前视频' : lang === 'all' ? '全部语言视频' : `${LANG_NAME_MAP[lang]}全部视频`}</p>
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
