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
import { preferences } from '../api/session';
import type {
  LearningLanguage, CompareTranslationItem,
  MasteryStatus,
  MorphAnalysisResponse,
  SettingsTab,
  StressDetail,
  SystemReadinessStatus,
  TranslationResponse,
} from '../types';
import { splitStressForScript } from '../utils/russianScript';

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
  readiness?: SystemReadinessStatus | null;
  onOpenSettings?: (tab: SettingsTab) => void;
  onEnableFreeTranslateAndRetry?: () => void;
  onRetryLookup?: () => void;
  savedNotice?: string;
  onClose?: () => void;
}

const HW_KEY = 'slushay_handwriting';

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
  readiness,
  onOpenSettings,
  onEnableFreeTranslateAndRetry,
  onRetryLookup,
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
  const [handwriting, setHandwriting] = useState<boolean>(() => {
    try {
      return preferences.getItem(HW_KEY) === '1';
    } catch {
      return false;
    }
  });

  const primary = analysis?.primary;
  const currentStatus: MasteryStatus = analysis?.db_lemma?.mastery_status || 'New';

  const lang = language || analysis?.language_code || 'ru';
  const isRu = lang === 'ru';
  const [error, setError] = useState('');

  useEffect(() => {
    try {
      preferences.setItem(HW_KEY, handwriting ? '1' : '0');
    } catch {
      // Ignore storage quota or private mode errors
    }
  }, [handwriting]);

  useEffect(() => {
    if (!isRu || !handwriting) return;
    try {
      void document.fonts?.load('32px "Slushay Script"', 'абв');
    } catch {
      // Ignore Font Loading API errors
    }
  }, [isRu, handwriting]);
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
      utterance.lang = lang === 'es' ? 'es-ES' : lang === 'en' ? 'en-US' : 'ru-RU';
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

  const isEnglish = lang === 'en';
  const enclitics = analysis?.grammar_features?.enclitic_pronouns;
  const valid = translation && !translation.is_mock ? translation : null;
  const phonetic =
    analysis?.phonetic ||
    analysis?.ipa ||
    primary?.phonetic ||
    primary?.ipa ||
    valid?.phonetic ||
    valid?.ipa ||
    '';
  const tags = primary
    ? (isEnglish
        ? [
            primary.pos_zh,
            primary.tense_zh,
            primary.number_zh,
            valid?.register && valid.register !== 'neutral' ? valid.register : '',
          ]
        : [
            primary.pos_zh,
            analysis?.grammar_features?.mood || primary.aspect_zh,
            primary.case_zh,
            primary.gender_zh,
            primary.number_zh,
            primary.tense_zh,
            primary.person_zh,
            primary.reflexive && '反身 / 代词式',
            enclitics?.length && '附着代词 ' + enclitics.join(' + '),
          ]
      ).filter(Boolean)
    : isEnglish && valid?.register && valid.register !== 'neutral'
      ? [valid.register]
      : [];
  const zh = valid?.zh || primary?.gloss_zh || analysis?.db_lemma?.gloss_zh;
  const rawEn = valid?.en || primary?.gloss_en || analysis?.db_lemma?.gloss_en;
  const en =
    rawEn && (!isEnglish || rawEn.trim().toLowerCase() !== text.trim().toLowerCase())
      ? rawEn
      : '';
  const rawSenses = (valid?.senses || []).filter((s) => s && s.meanings && s.meanings.length > 0);
  const normGloss = (s: string) => s.replace(/[\s;；,，]/g, '').toLowerCase();
  const senses =
    rawSenses.length === 1 &&
    !rawSenses[0].pos &&
    zh &&
    normGloss(rawSenses[0].meanings.join('')) === normGloss(zh)
      ? []
      : rawSenses;
  const examples = (valid?.examples || []).filter((ex) => typeof ex === 'string' && ex.trim().length > 0);
  const isLocalPack = Boolean(valid?.source?.startsWith('local_dict:'));
  const online = valid && valid.source !== 'offline_glossary' && !isLocalPack;
  const sourceLabel =
    isLocalPack
      ? `本地词典 · ${valid!.source.slice('local_dict:'.length)}`
      : valid?.source === 'builtin_web_translate'
        ? '内置双语词典'
        : online
          ? valid.source
          : '本地词表';
  const cleanContextNote =
    (online &&
      valid.context_note &&
      !valid.context_note.includes('已由免费双语翻译服务补全并本地缓存') &&
      !valid.context_note.includes('离线核心词表命中')
      ? valid.context_note
      : '') || analysis?.usage_note || '';
  const paradigmTable = analysis?.paradigm_table || [];
  const hasNounCols = paradigmTable.some((r) => Boolean(r.sg || r.pl));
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
  const isStressVerified = isRu && (stressConf === 'VERIFIED' || stressConf === 'HIGH');
  const displayHeadWord = isStressVerified
    ? (stressDetail?.stressedForm || analysis?.stressed_form || text)
    : text;
  const scriptParts = isRu
    ? splitStressForScript(displayHeadWord, stressDetail?.stressPositions, isStressVerified)
    : null;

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
        <div className="study-word-head-main">
          <div className="study-word-title">
            <strong className="ru-text" lang={lang}>{displayHeadWord}</strong>
            {phonetic && (
              <span className="text-xs font-mono" style={{ color: 'var(--text-muted)' }}>
                {phonetic}
              </span>
            )}
            {primary && primary.lemma !== text.toLowerCase() && (
              <span>原形 <b lang={lang}>{lang === 'ru' ? (primary.stressed_lemma || primary.lemma) : primary.lemma}</b></span>
            )}
          </div>
          <div className="study-word-actions">
            {isRu && (
              <button
                type="button"
                className="hw-toggle"
                aria-pressed={handwriting}
                aria-controls="word-hw"
                onClick={() => setHandwriting((v) => !v)}
              >
                手写体{handwriting && <Check size={12} aria-hidden="true" />}
              </button>
            )}
            <button type="button" onClick={pronounce} aria-pressed={speaking}
              title={speaking ? '停止朗读' : '朗读选词'} aria-label={speaking ? '停止朗读' : '朗读选词'}>
              {speaking ? <Square size={14} /> : <Volume2 size={16} />}
            </button>
            <button type="button" onClick={onReplaySentence} data-tip="回放当前句" aria-label="回放当前句">
              <Play size={15} />
            </button>
            <button type="button" className="save-word" aria-busy={loading || writing} data-saved={Boolean(savedNotice)} disabled={loading || writing || Boolean(savedNotice)}
              onClick={() => run(onSaveToCorpus, '收藏失败，请检查本地服务后重试。', true)}>
              {savedNotice ? <Check size={15} /> : <BookmarkPlus size={15} />}
              {savedNotice ? '已收藏' : '收藏'}
            </button>
            {onClose && <button type="button" onClick={onClose} aria-label="关闭词卡" data-tip="关闭词卡"><X size={17} /></button>}
          </div>
        </div>
        {isRu && scriptParts && (
          <div
            id="word-hw"
            className="word-hw"
            data-open={handwriting ? 'true' : 'false'}
            inert={!handwriting}
          >
            <div className="word-hw-inner">
              <p lang="ru" aria-hidden="true">
                {scriptParts.before}
                {scriptParts.mark && <span className="hw-stress">{scriptParts.mark}</span>}
                {scriptParts.after}
              </p>
            </div>
          </div>
        )}
      </div>

      <div className="study-gloss" aria-live="polite" aria-busy={loading}>
        {loading && !zh && !en ? <span className="study-loading">正在查词…</span> : (
          <>
            {zh && <div lang="zh-CN" className="study-zh">{zh}</div>}
            {en && <div lang="en">{en}</div>}
            {loading && <span className="study-loading">补充释义中…</span>}
            {senses.length > 0 && (
              <div className="study-senses" aria-label="多义项释义">
                {senses.slice(0, 4).map((s, idx) => (
                  <div key={idx} className="study-sense-row">
                    {s.pos && <span className="study-sense-pos">{s.pos}</span>}
                    <span>{s.meanings.slice(0, 5).join('；')}</span>
                  </div>
                ))}
              </div>
            )}
            {examples.length > 0 && (
              <div className="study-senses" aria-label="词典例句">
                {examples.slice(0, 2).map((ex, idx) => (
                  <div key={idx} className="study-sense-row">
                    <span className="study-sense-pos">例</span>
                    <span>{ex}</span>
                  </div>
                ))}
              </div>
            )}
            {cleanContextNote && <p>{cleanContextNote}</p>}
            {valid?.collocations && valid.collocations.length > 0 && (
              <div className="study-sense-row">
                <span className="study-sense-pos">搭配</span>
                <span>{valid.collocations.slice(0, 3).join(' · ')}</span>
              </div>
            )}
            {!loading && ((zh || en) ? (
              <>
                {!zh && (
                  <div className="study-missing-zh" role="status">
                    {!(translation?.offline_zh_dict_installed ?? readiness?.offline_dicts.any_zh_by_lang?.[lang] ?? true) ? (
                      <>
                        <span>
                          {translation?.fallback_status === 'free_disabled' || readiness?.translation.mode === 'disabled'
                            ? '离线词库未安装，暂无中文释义。'
                            : '离线词库未安装，在线中文兜底暂未返回结果。'}
                        </span>
                        <span className="study-missing-zh-ops">
                          {onOpenSettings && (
                            <button type="button" onClick={() => onOpenSettings('dict')}>
                              下载离线词库
                            </button>
                          )}
                          {(translation?.fallback_status === 'free_disabled' || readiness?.translation.mode === 'disabled') &&
                            onEnableFreeTranslateAndRetry && (
                              <button type="button" onClick={onEnableFreeTranslateAndRetry}>
                                启用在线兜底释义
                              </button>
                            )}
                          {translation?.fallback_status === 'web_failed' && onRetryLookup && (
                            <button type="button" onClick={onRetryLookup}>
                              重试
                            </button>
                          )}
                        </span>
                      </>
                    ) : (
                      (translation?.fallback_status === 'free_disabled' || readiness?.translation.mode === 'disabled') &&
                      onEnableFreeTranslateAndRetry && (
                        <>
                          <span>当前仅命中英文词库，可启用在线兜底补全中文释义。</span>
                          <span className="study-missing-zh-ops">
                            <button type="button" onClick={onEnableFreeTranslateAndRetry}>
                              启用在线兜底释义
                            </button>
                          </span>
                        </>
                      )
                    )}
                  </div>
                )}
                <small title={valid?.cache_hit ? '已缓存' : undefined}>{sourceLabel}</small>
              </>
            ) : !translation && !analysis ? (
              <span role="alert">查词服务暂时不可用，请检查连接，再选一次。</span>
            ) : (
              <div className="study-missing-zh" role="status">
                {!(translation?.offline_zh_dict_installed ?? readiness?.offline_dicts.any_zh_by_lang?.[lang] ?? true) ? (
                  <>
                    <span>
                      {translation?.fallback_status === 'free_disabled' || readiness?.translation.mode === 'disabled'
                        ? '离线词库未安装，且未启用在线兜底释义。'
                        : '离线词库未安装，且在线兜底暂不可用（请检查网络或配置翻译模型）。'}
                    </span>
                    <span className="study-missing-zh-ops">
                      {onOpenSettings && (
                        <button type="button" onClick={() => onOpenSettings('dict')}>
                          下载离线词库
                        </button>
                      )}
                      {(translation?.fallback_status === 'free_disabled' || readiness?.translation.mode === 'disabled') &&
                        onEnableFreeTranslateAndRetry && (
                          <button type="button" onClick={onEnableFreeTranslateAndRetry}>
                            启用在线兜底释义
                          </button>
                        )}
                      {onOpenSettings && (
                        <button type="button" onClick={() => onOpenSettings('ai')}>
                          配置翻译模型
                        </button>
                      )}
                    </span>
                  </>
                ) : (
                  <>
                    <span>
                      {translation?.fallback_status === 'free_disabled' || readiness?.translation.mode === 'disabled'
                        ? `本地未收录该${mode === 'phrase' ? '短语' : '词条'}，可启用在线兜底释义。`
                        : `本地未收录该${mode === 'phrase' ? '短语' : '词条'}，在线兜底暂不可用，请配置翻译模型，或导入中英文字幕。`}
                    </span>
                    <span className="study-missing-zh-ops">
                      {(translation?.fallback_status === 'free_disabled' || readiness?.translation.mode === 'disabled') &&
                        onEnableFreeTranslateAndRetry && (
                          <button type="button" onClick={onEnableFreeTranslateAndRetry}>
                            启用在线兜底释义
                          </button>
                        )}
                      {onOpenSettings && (
                        <button type="button" onClick={() => onOpenSettings('ai')}>
                          配置翻译模型
                        </button>
                      )}
                    </span>
                  </>
                )}
              </div>
            ))}
          </>
        )}
      </div>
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
      {error && <p role="alert" className="study-alert">{error}</p>}
      {savedNotice && <div role="status" className="sr-only">{savedNotice}</div>}
      {tags.length > 0 && <div className="study-tags">
        {tags.map(tag => <span key={String(tag)}>{tag}</span>)}
      </div>}
      {analysis?.is_ambiguous && (
        <div className="study-alert">
          <AlertTriangle size={15} /> <span>{analysis.disambiguation_note || '存在多种读法或词形。'}</span>
        </div>
      )}
      {!analysis?.is_ambiguous && analysis?.disambiguation_note && <p>{analysis.disambiguation_note}</p>}

      {paradigmTable.length > 0 && (
        <details className="study-paradigm-box" aria-label={lang === 'es' ? '常用变位' : isEnglish ? '词形变化' : '简明变格变位'}>
          <summary>{lang === 'es' ? '常用变位' : isEnglish ? '常见词形变化' : hasNounCols ? '六格变格速查' : '变位 / 词形速查'}</summary>
          {hasNounCols ? (
            <table className="study-paradigm-table">
              <thead>
                <tr>
                  <th>格</th>
                  <th>单数</th>
                  <th>复数</th>
                </tr>
              </thead>
              <tbody>
                {paradigmTable.slice(0, 8).map((row, idx) => (
                  <tr key={idx}>
                    <td>{row.label}</td>
                    <td className="ru-text" lang={lang}>{row.sg || '—'}</td>
                    <td className="ru-text" lang={lang}>{row.pl || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <div className="study-paradigm-grid">
              {paradigmTable.slice(0, 8).map((row, idx) => (
                <div key={idx} className="study-paradigm-cell">
                  <span>{row.label}</span>
                  <strong className="ru-text" lang={lang}>{row.form || row.sg || '—'}</strong>
                </div>
              ))}
            </div>
          )}
        </details>
      )}

      {lang === 'ru' && mode === 'word' && analysis && (
        <details
          className="study-stress-details"
          open={stressConf === 'AMBIGUOUS' || stressConf === 'MULTIPLE_ACCEPTED' || overrideOpen}
        >
          <summary>
            <span className="inline-flex items-center gap-1.5">
              <ShieldCheck size={12} />
              重音 · {stressBadgeLabel}
            </span>
          </summary>
        <div className="study-stress-card mt-1.5" aria-label="俄语重音核验">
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
        </details>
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
      {analysis && !paradigmTable.length && analysis.paradigm.length > 0 && (
        <details onToggle={e => setShowParadigm(e.currentTarget.open)}>
          <summary>{lang === 'es' ? '变位表' : isEnglish ? '词形变化' : '完整变格 / 变位表'} · {analysis.paradigm.length}</summary>
          {showParadigm && <div className="max-h-48 overflow-y-auto">
            {analysis.paradigm.map((p, i) => <div className="study-row" key={i}>
              <strong lang={lang}>{p.form}</strong><span>{p.label}</span>
            </div>)}
          </div>}
        </details>
      )}

      <div className="study-word-actions">
        <button type="button" disabled={deepLoading || loading} onClick={() => run(onRequestDeepExplain, apiError)}>
          <Sparkles size={14} /> {deepLoading ? '解析中…' : isEnglish ? 'AI 语境与用法解析' : 'AI 深度语法解析'}
        </button>
        <button type="button" disabled={compareLoading || loading} onClick={() => run(onRequestCompare, apiError)}>
          <Columns2 size={14} /> {compareLoading ? '对比中…' : '对比译文'}
        </button>
      </div>
      {deepExplain && <div className="study-gloss" role="status">
        {deepExplain.is_mock || deepExplain.source === 'offline_glossary'
          ? '当前仅提供本地词典分析。可在设置中配置模型以启用语境解析。'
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
          {cmp.en && (!isEnglish || cmp.en.trim().toLowerCase() !== text.trim().toLowerCase()) && <div lang="en">{cmp.en}</div>}
        </div>
      ))}
      {analysis && analysis.dictionaries.length > 0 && (
        <details open={isEnglish}>
          <summary>{isEnglish ? '英语词典' : '外部词典'} · {analysis.dictionaries.length}</summary>
          <nav className="study-word-actions mt-1.5" aria-label="外部词典">
            {analysis.dictionaries.filter(d => /^https?:\/\//i.test(d.url)).map(d => (
              <a key={d.id} href={d.url} target="_blank" rel="noreferrer">{d.name}<ExternalLink size={12} /></a>
            ))}
          </nav>
        </details>
      )}
      {sentenceText && <blockquote className="ru-text" lang={lang}>{sentenceText}</blockquote>}
    </section>
  );
};
