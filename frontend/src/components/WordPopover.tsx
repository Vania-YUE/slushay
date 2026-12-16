import './word.css';
import React, { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  BookmarkPlus, Check, Volume2, Square,
  Columns2,
  Edit3,
  ExternalLink,
  Play,
  RotateCw,
  ShieldCheck,
  Sparkles,
  X,
} from 'lucide-react';
import { api } from '../api/client';
import type {
  LearningLanguage, CompareTranslationItem,
  MasteryStatus,
  MorphAnalysisResponse,
  StressDetail,
  TranslationResponse,
} from '../types';

interface WordInspectorProps {
  language?: LearningLanguage;
  mode: 'word' | 'phrase';
  text: string;
  sentenceText: string;
  analysis: MorphAnalysisResponse | null;
  translation: TranslationResponse | null;
  deepExplain: TranslationResponse | null;
  compareItems: CompareTranslationItem[] | null;
  loading: boolean;
  deepLoading: boolean;
  compareLoading: boolean;
  onRequestDeepExplain: () => void;
  onRequestCompare: () => void;
  onReplaySentence: () => void;
  onSaveToCorpus: () => void;
  onUpdateMastery: (status: MasteryStatus) => void;
  onStressUpdated?: (detail: StressDetail) => void;
  savedNotice?: string;
  onClose?: () => void;
}

const STATUS_LABELS: Array<{ value: MasteryStatus; label: string }> = [
  { value: 'New', label: '生词' },
  { value: 'Learning', label: '学习中' },
  { value: 'Reviewing', label: '复习中' },
  { value: 'Known', label: '已掌握' },
  { value: 'Ignored', label: '忽略' },
];

export const WordInspector: React.FC<WordInspectorProps> = ({
  language,
  mode,
  text,
  sentenceText,
  analysis,
  translation,
  deepExplain,
  compareItems,
  loading,
  deepLoading,
  compareLoading,
  onRequestDeepExplain,
  onRequestCompare,
  onReplaySentence,
  onSaveToCorpus,
  onUpdateMastery,
  onStressUpdated,
  savedNotice,
  onClose,
}) => {
  const [showParadigm, setShowParadigm] = useState(false);
  const [overrideOpen, setOverrideOpen] = useState(false);
  const [overrideInput, setOverrideInput] = useState('');
  const [overrideNote, setOverrideNote] = useState('');
  const [stressBusy, setStressBusy] = useState(false);
  const [localStress, setLocalStress] = useState<StressDetail | null>(null);
  const [stressFeedback, setStressFeedback] = useState('');

  const primary = analysis?.primary;
  const currentStatus: MasteryStatus = analysis?.db_lemma?.mastery_status || 'New';

  const lang = language || analysis?.language_code || 'ru';
  const [error, setError] = useState('');
  const [writing, setWriting] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const speech = useRef<SpeechSynthesisUtterance | null>(null);
  const frame = useRef<HTMLElement>(null);

  useEffect(() => {
    setLocalStress(null);
    setOverrideOpen(false);
    setOverrideInput('');
    setOverrideNote('');
    setStressFeedback('');
    const pane = frame.current?.parentElement;
    if (pane && pane.scrollHeight > pane.clientHeight) pane.scrollTop = 0;
    return () => {
      if (speech.current) {
        speech.current = null;
        window.speechSynthesis.cancel();
      }
    };
  }, [text, lang, sentenceText]);

  const pronounce = () => {
    setError('');
    if (!window.speechSynthesis || !window.SpeechSynthesisUtterance) {
      setError('浏览器不支持朗读，请回放原句。');
      return;
    }
    const synth = window.speechSynthesis;
    if (speech.current) {
      speech.current = null;
      synth.cancel();
      setSpeaking(false);
      return;
    }
    const unavailable = '当前设备无法朗读，请安装对应语言的系统语音，或回放原句。';
    try {
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = lang === 'es' ? 'es-ES' : 'ru-RU';
      const voices = synth.getVoices().filter(v => v.lang.split(/[-_]/)[0].toLowerCase() === lang);
      const preferred = voices.find(v => v.localService && v.lang === utterance.lang)
        || voices.find(v => v.localService) || voices.find(v => v.lang === utterance.lang) || voices[0];
      if (preferred) utterance.voice = preferred;
      utterance.rate = 0.9;
      speech.current = utterance;
      const finished = (failed: boolean) => {
        if (speech.current !== utterance) return;
        speech.current = null;
        setSpeaking(false);
        if (failed) setError(unavailable);
      };
      utterance.onend = () => finished(false);
      utterance.onerror = () => finished(true);
      setSpeaking(true);
      synth.speak(utterance);
    } catch {
      speech.current = null;
      setSpeaking(false);
      setError(unavailable);
    }
  };

  const run = async (action: () => void, failure: string, write = false) => {
    if (write && writing) return;
    setError('');
    if (write) setWriting(true);
    try {
      await action();
    } catch {
      setError(failure);
    } finally {
      if (write) setWriting(false);
    }
  };

  const enclitics = analysis?.grammar_features?.enclitic_pronouns;
  const tags = primary ? [
    primary.pos_zh, analysis?.grammar_features?.mood || primary.aspect_zh,
    primary.case_zh, primary.gender_zh, primary.number_zh,
    primary.tense_zh, primary.person_zh,
    primary.reflexive && '反身 / 代词式',
    enclitics?.length && '附着代词 ' + enclitics.join(' + '),
  ].filter(Boolean) : [];
  const valid = translation && !translation.is_mock ? translation : null;
  const zh = valid?.zh || primary?.gloss_zh || analysis?.db_lemma?.gloss_zh;
  const en = valid?.en || primary?.gloss_en || analysis?.db_lemma?.gloss_en;
  const online = valid && valid.source !== 'offline_glossary';
  const comparisons = compareItems?.filter(item => !item.is_mock && item.source !== 'offline_glossary');
  const apiError = '翻译请求失败，请检查网络与设置中的模型配置，再重试。';
  const stressDetail = localStress || analysis?.stress_detail || null;
  const stressConf = (stressDetail?.confidence || analysis?.stress_confidence || 'UNKNOWN').toUpperCase();
  const stressBadgeLabel =
    stressConf === 'VERIFIED' || stressConf === 'HIGH'
      ? '已词典核实'
      : stressConf === 'MULTIPLE_ACCEPTED'
        ? '多规范变体'
        : stressConf === 'AMBIGUOUS'
          ? '语境歧义（未强标）'
          : stressConf === 'PREDICTED'
            ? '仅模型推测（未强标）'
            : '词典未收录';
  const displayHeadWord =
    lang === 'ru' && (stressConf === 'VERIFIED' || stressConf === 'HIGH')
      ? (stressDetail?.stressedForm || analysis?.stressed_form || text)
      : text;

  const submitStressAction = async (action: 'override' | 'reverify' | 'clear') => {
    if (stressBusy) return;
    setStressBusy(true);
    setStressFeedback('');
    setError('');
    try {
      const updated = await api.overrideStress({
        surface: analysis?.surface || text,
        lemma: primary?.lemma || stressDetail?.lemma || '',
        sentence: sentenceText,
        stressed_form: action === 'override' ? overrideInput.trim() : '',
        note: action === 'override' ? overrideNote.trim() : '',
        action,
      });
      setLocalStress(updated);
      setOverrideOpen(false);
      setStressFeedback(
        action === 'override'
          ? '已保存人工重音纠正'
          : action === 'clear'
            ? '已恢复词典默认核验'
            : '已完成单词重新核验',
      );
      onStressUpdated?.(updated);
    } catch (e) {
      setError(e instanceof Error ? e.message : '重音核验操作失败');
    } finally {
      setStressBusy(false);
    }
  };

  return (
    <section ref={frame} className="study-word" aria-label="词汇解析">
      <div className="study-word-head">
        <div className="study-word-title">
          <strong className="ru-text" lang={lang}>{displayHeadWord}</strong>
          {primary && primary.lemma !== text.toLowerCase() && (
            <span>原形 <b lang={lang}>{primary.stressed_lemma || primary.lemma}</b></span>
          )}
        </div>
        <div className="study-word-actions">
          <button type="button" onClick={pronounce} aria-pressed={speaking}
            title={speaking ? '停止朗读' : '朗读选词'} aria-label={speaking ? '停止朗读' : '朗读选词'}>
            {speaking ? <Square size={14} /> : <Volume2 size={16} />}
          </button>
          <button type="button" onClick={onReplaySentence} title="回放当前句" aria-label="回放当前句">
            <Play size={15} />
          </button>
          <button type="button" className="save-word" disabled={loading || writing || Boolean(savedNotice)}
            onClick={() => run(onSaveToCorpus, '收藏失败，请检查本地服务后重试。', true)}>
            {savedNotice ? <Check size={15} /> : <BookmarkPlus size={15} />}
            {savedNotice ? '已收藏' : '收藏'}
          </button>
          {onClose && <button type="button" onClick={onClose} aria-label="关闭词卡" title="关闭词卡"><X size={17} /></button>}
        </div>
      </div>

      <div className="study-gloss" aria-live="polite" aria-busy={loading}>
        {loading ? <span className="study-loading">正在查词…</span> : (
          <>
            {zh && <div className="study-zh">{zh}</div>}
            {en && <div lang="en">{en}</div>}
            {(zh || en) ? (
              <small>{online ? valid.source : '本地词表'}{valid?.cache_hit && ' · 缓存'}</small>
            ) : !translation && !analysis ? (
              <span role="alert">查词服务暂时不可用，请检查连接，再选一次。</span>
            ) : (
              <span>本地未收录该{mode === 'phrase' ? '短语' : '词条'}。可在设置中配置翻译服务，或通过词典查询。</span>
            )}
            {online && valid.context_note && <p>{valid.context_note}</p>}
          </>
        )}
      </div>
      {error && <p role="alert" className="study-alert">{error}</p>}
      {savedNotice && <div role="status" className="sr-only">{savedNotice}</div>}
      {tags.length > 0 && <div className="study-tags">
        {tags.map(tag => <span key={String(tag)}>{tag}</span>)}
      </div>}
      {analysis?.is_ambiguous && (
        <div className="study-alert">
          <AlertTriangle size={15} /> <span>存在多种读法或词形。{analysis.disambiguation_note}</span>
        </div>
      )}
      {!analysis?.is_ambiguous && analysis?.disambiguation_note && <p>{analysis.disambiguation_note}</p>}

      {lang === 'ru' && mode === 'word' && analysis && (
        <div className="study-stress-card" aria-label="俄语专业重音核验">
          <div className="study-stress-head">
            <span
              className={
                'study-stress-badge ' +
                (stressConf === 'VERIFIED' || stressConf === 'HIGH'
                  ? 'is-verified'
                  : stressConf === 'AMBIGUOUS' || stressConf === 'MULTIPLE_ACCEPTED'
                    ? 'is-ambiguous'
                    : '')
              }
            >
              <ShieldCheck size={12} />
              {stressBadgeLabel}
            </span>
            <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
              原形词形：{analysis.surface}
            </span>
          </div>
          <div className="study-stress-meta">
            <span>
              来源：
              {stressDetail?.source === 'manual'
                ? '人工纠正（本地覆盖）'
                : stressDetail?.source || '未匹配权威词典'}
            </span>
            {stressDetail?.sourceReference && <span>记录：{stressDetail.sourceReference}</span>}
          </div>
          {stressDetail?.conflict && (
            <div className="text-[11.5px] text-amber-400">词典冲突：{stressDetail.conflict}</div>
          )}
          {stressDetail?.alternatives && stressDetail.alternatives.length > 0 && (
            <div className="space-y-1">
              <div className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                {stressConf === 'MULTIPLE_ACCEPTED' ? '规范允许的重音变体：' : '词典候选重音（需结合语境确认）：'}
              </div>
              <div className="flex flex-wrap gap-1.5">
                {stressDetail.alternatives.slice(0, 6).map((alt, i) => (
                  <span
                    key={i}
                    className="px-2 py-0.5 rounded border text-xs ru-text"
                    style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
                  >
                    {alt.stressedForm}
                    {alt.gramTag ? ` (${alt.gramTag})` : ''}
                  </span>
                ))}
              </div>
            </div>
          )}
          <div className="study-word-actions">
            <button
              type="button"
              disabled={stressBusy}
              onClick={() => {
                setOverrideOpen((v) => !v);
                setOverrideInput(stressDetail?.stressedForm || analysis.surface);
              }}
            >
              <Edit3 size={12} /> 人工纠正
            </button>
            <button type="button" disabled={stressBusy} onClick={() => void submitStressAction('reverify')}>
              <RotateCw size={12} /> 重新核验单词
            </button>
            {(stressDetail?.source === 'manual' || stressDetail?.source?.includes('人工')) && (
              <button type="button" disabled={stressBusy} onClick={() => void submitStressAction('clear')}>
                恢复词典值
              </button>
            )}
          </div>
          {overrideOpen && (
            <form
              className="study-stress-form"
              onSubmit={(e) => {
                e.preventDefault();
                if (overrideInput.trim()) void submitStressAction('override');
              }}
            >
              <input
                aria-label="带重音词形"
                placeholder="输入带重音词形（可用 ' 或 ́，如 челове'ком）"
                value={overrideInput}
                onChange={(e) => setOverrideInput(e.target.value)}
              />
              <input
                aria-label="纠正说明"
                placeholder="备注（可选）"
                value={overrideNote}
                onChange={(e) => setOverrideNote(e.target.value)}
              />
              <button
                type="submit"
                disabled={stressBusy || !overrideInput.trim()}
                className="px-2.5 py-1 rounded text-white"
                style={{ backgroundColor: 'var(--accent)' }}
              >
                保存纠正
              </button>
            </form>
          )}
          {stressFeedback && <div className="text-[11px]" style={{ color: 'var(--accent)' }}>{stressFeedback}</div>}
          {analysis.external_stress_links && analysis.external_stress_links.length > 0 && (
            <nav className="study-word-actions" aria-label="权威重音核对词典">
              {analysis.external_stress_links.filter((d) => /^https?:\/\//i.test(d.url)).map((d) => (
                <a key={d.id} href={d.url} target="_blank" rel="noreferrer">
                  {d.name}
                  <ExternalLink size={11} />
                </a>
              ))}
            </nav>
          )}
        </div>
      )}

      {mode === 'word' && analysis?.db_lemma && (
        <div className="study-word-actions" role="group" aria-label="掌握程度">
          {STATUS_LABELS.map(st => (
            <button key={st.value} type="button" aria-pressed={currentStatus === st.value}
              disabled={writing} onClick={() => run(() => onUpdateMastery(st.value), '未能更新掌握程度，请重试。', true)}>
              {st.label}
            </button>
          ))}
        </div>
      )}

      {analysis && analysis.candidates.length > 1 && (
        <details>
          <summary>候选词形分析 · {analysis.candidates.length}</summary>
          {analysis.candidates.map((c, idx) => (
            <div className="study-row" key={idx}>
              <strong lang={lang}>{c.lemma}</strong>
              <span>{[c.pos_zh, c.case_zh, c.gender_zh, c.number_zh, c.aspect_zh, c.tense_zh, c.person_zh].filter(Boolean).join(' · ')}</span>
            </div>
          ))}
        </details>
      )}
      {analysis && analysis.paradigm.length > 0 && (
        <details onToggle={e => setShowParadigm(e.currentTarget.open)}>
          <summary>{lang === 'es' ? '变位表' : '变格 / 变位表'} · {analysis.paradigm.length}</summary>
          {showParadigm && <div className="max-h-48 overflow-y-auto">
            {analysis.paradigm.map((p, i) => <div className="study-row" key={i}>
              <strong lang={lang}>{p.form}</strong><span>{p.label}</span>
            </div>)}
          </div>}
        </details>
      )}

      <div className="study-word-actions">
        <button type="button" disabled={deepLoading || loading} onClick={() => run(onRequestDeepExplain, apiError)}>
          <Sparkles size={14} /> {deepLoading ? '解析中…' : 'AI 深度语法解析'}
        </button>
        <button type="button" disabled={compareLoading || loading} onClick={() => run(onRequestCompare, apiError)}>
          <Columns2 size={14} /> {compareLoading ? '对比中…' : '多引擎/模式对比'}
        </button>
      </div>
      {deepExplain && <div className="study-gloss" role="status">
        {deepExplain.is_mock || deepExplain.source === 'offline_glossary'
          ? '当前仅提供本地词形分析。可在设置中配置模型以启用语境解析。'
          : <>
            <small>{deepExplain.source}{deepExplain.cache_hit ? ' · 缓存' : ''}</small>
            <p>{deepExplain.context_note || deepExplain.zh}</p>
            {deepExplain.collocations?.length > 0 && <p>{deepExplain.collocations.join(' / ')}</p>}
          </>}
      </div>}
      {comparisons && !comparisons.length && <p role="status">请在设置中配置翻译模型后再进行对比。</p>}
      {comparisons?.map((cmp, idx) => (
        <div className="study-gloss" key={idx}>
          <small>{cmp.label} · {cmp.source}{cmp.cache_hit ? ' · 缓存' : ''}</small>
          <div className="study-zh">{cmp.literal_zh || cmp.zh}</div>
          {cmp.en && <div lang="en">{cmp.en}</div>}
        </div>
      ))}
      {analysis && analysis.dictionaries.length > 0 && (
        <nav className="study-word-actions" aria-label="外部词典">
          {analysis.dictionaries.filter(d => /^https?:\/\//i.test(d.url)).map(d => (
            <a key={d.id} href={d.url} target="_blank" rel="noreferrer">{d.name}<ExternalLink size={12} /></a>
          ))}
        </nav>
      )}
      {sentenceText && <blockquote className="ru-text" lang={lang}>{sentenceText}</blockquote>}
    </section>
  );
};
