import { StudioTabs } from './Studio';
import React, { useEffect, useMemo, useState } from 'react';
import {
  BarChart3,
  BookmarkPlus,
  MessageSquareQuote,
  Play,
  RefreshCw,
  Scissors,
  Sparkles,
  X,
} from 'lucide-react';
import { api } from '../api/client';
import type {
  ColloquialExpressionItem,
  LearningLanguage,
  VideoDifficultyResponse,
  VideoKeyChunk,
} from '../types';
import { formatMs } from '../utils/time';

interface VideoInsightsModalProps {
  videoId: number;
  videoTitle: string;
  languageCode: LearningLanguage;
  onJumpToMs: (ms: number) => void;
  onDataUpdated: () => Promise<void>;
  onClose: () => void;
}

function renderHighlightedSentence(sentence: string, matched: string): React.ReactNode {
  const needle = (matched || '').trim();
  if (!needle) return sentence;
  const idx = sentence.toLowerCase().indexOf(needle.toLowerCase());
  if (idx < 0) return sentence;
  const before = sentence.slice(0, idx);
  const hit = sentence.slice(idx, idx + needle.length);
  const after = sentence.slice(idx + needle.length);
  return (
    <>
      {before}
      <mark
        className="px-0.5 rounded-sm font-medium"
        style={{ backgroundColor: 'var(--accent-soft)', color: 'var(--accent)' }}
      >
        {hit}
      </mark>
      {after}
    </>
  );
}

export const VideoInsightsModal: React.FC<VideoInsightsModalProps> = ({
  videoId,
  videoTitle,
  languageCode,
  onJumpToMs,
  onDataUpdated,
  onClose,
}) => {
  const langName = languageCode === 'es' ? '西班牙语' : languageCode === 'en' ? '英语' : '俄语';
  const isEnglish = languageCode === 'en';
  const [tab, setTab] = useState<'difficulty' | 'expressions' | 'maintenance'>('difficulty');
  const [difficulty, setDifficulty] = useState<VideoDifficultyResponse | null>(null);
  const [expressions, setExpressions] = useState<ColloquialExpressionItem[]>([]);
  const [exprCategories, setExprCategories] = useState<Array<{ name: string; count: number }>>([]);
  const [activeCategory, setActiveCategory] = useState<string>('全部');
  const [exprMode, setExprMode] = useState<'local' | 'ai'>('local');
  const [aiAvailable, setAiAvailable] = useState(false);
  const [exprSummary, setExprSummary] = useState('');
  const [exprError, setExprError] = useState('');
  const [loading, setLoading] = useState(false);
  const [aiLoading, setAiLoading] = useState(false);
  const [savedKeys, setSavedKeys] = useState<Set<string>>(new Set());
  const [actionMsg, setActionMsg] = useState('');

  const loadDifficulty = async () => {
    setLoading(true);
    try {
      const res = await api.getVideoDifficulty(videoId);
      if (!Array.isArray(res?.top_unknown_lemmas)) throw new Error('分析结果未完整返回，请重新分析。');
      setDifficulty(res);
    } finally {
      setLoading(false);
    }
  };

  const loadExpressions = async (opts?: { mode?: 'auto' | 'local' | 'ai'; force_refresh?: boolean }) => {
    const isAiCall = opts?.mode === 'ai';
    if (isAiCall) setAiLoading(true);
    else setLoading(true);
    setExprError('');
    try {
      const res = await api.extractExpressions(videoId, opts);
      if (!Array.isArray(res?.expressions)) throw new Error('表达列表未完整返回，请重新提取。');
      setExpressions(res.expressions);
      const cats = Array.isArray(res.categories)
        ? res.categories
        : Array.from(
            res.expressions.reduce((map, it) => {
              map.set(it.category, (map.get(it.category) || 0) + 1);
              return map;
            }, new Map<string, number>()),
          ).map(([name, count]) => ({ name, count }));
      setExprCategories(cats);
      setActiveCategory('全部');
      setExprMode(res.mode === 'ai' ? 'ai' : 'local');
      setAiAvailable(Boolean(res.ai_available));
      setExprSummary(res.summary || '');
    } catch (err) {
      setExprError(err instanceof Error ? err.message : '提取失败，请稍后重试。');
    } finally {
      if (isAiCall) setAiLoading(false);
      else setLoading(false);
    }
  };

  useEffect(() => {
    if (tab === 'difficulty') loadDifficulty();
    if (tab === 'expressions') loadExpressions({ mode: 'auto' });
  }, [tab, videoId]);

  const filteredExpressions = useMemo(() => {
    if (activeCategory === '全部') return expressions;
    return expressions.filter((it) => it.category === activeCategory);
  }, [expressions, activeCategory]);

  const handleMarkKnown = async (lemmaId: number, glossZh: string, glossEn: string) => {
    await api.updateLemmaStatus(lemmaId, 'Known', glossZh, glossEn);
    await loadDifficulty();
    await onDataUpdated();
  };

  const handleSaveChunk = async (chunk: VideoKeyChunk) => {
    const key = `chunk-${chunk.chunk}`;
    await api.createCorpusItem({
      language_code: languageCode,
      item_type: 'phrase',
      text_ru: chunk.chunk,
      meaning_zh: chunk.meaning_zh,
      meaning_en: chunk.meaning_en,
      sentence_id: chunk.sentence_id,
      sentence_text: chunk.sentence_text,
      video_id: videoId,
      video_title: videoTitle,
      timestamp_ms: chunk.start_ms,
      mastery_status: 'Learning',
      note: `${chunk.chunk_type} · 出现 ${chunk.count} 次`,
    });
    setSavedKeys((prev) => new Set(prev).add(key));
  };

  const handleSaveExpression = async (item: ColloquialExpressionItem) => {
    const key = `expr-${item.expression}`;
    const noteParts = [item.category, item.pattern ? `句架：${item.pattern}` : '', item.note].filter(Boolean);
    await api.createCorpusItem({
      language_code: languageCode,
      item_type: 'expression',
      text_ru: item.expression,
      meaning_zh: item.meaning_zh,
      meaning_en: item.meaning_en,
      sentence_id: item.sentence_id,
      sentence_text: item.sentence_text,
      video_id: videoId,
      video_title: videoTitle,
      timestamp_ms: item.start_ms,
      mastery_status: 'Learning',
      note: noteParts.join(' · '),
    });
    setSavedKeys((prev) => new Set(prev).add(key));
  };

  const jumpAndClose = (ms: number) => {
    onJumpToMs(ms);
    onClose();
  };

  return (
    <dialog
      ref={(node) => {
        if (node && !node.open) node.showModal();
      }}
      onCancel={onClose}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      aria-modal="true"
      aria-label="课程分析"
      className="fixed inset-0 z-50 bg-black/45 flex items-center justify-center p-4"
    >
      <div
        className="w-full max-w-3xl max-h-[85vh] flex flex-col rounded-lg border shadow-lg overflow-hidden"
        style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
      >
        <div
          className="px-5 py-3.5 border-b flex items-center justify-between"
          style={{ borderColor: 'var(--border-subtle)' }}
        >
          <h3 className="font-medium text-base flex items-center gap-2">
            <Sparkles size={16} style={{ color: 'var(--accent)' }} />
            课程分析
          </h3>
          <button
            aria-label="关闭"
            onClick={onClose}
            className="p-1 cursor-pointer"
            style={{ color: 'var(--text-muted)' }}
          >
            <X size={18} />
          </button>
        </div>

        <StudioTabs label="分析栏目" index={['difficulty', 'expressions', 'maintenance'].indexOf(tab)}>
          {[
            ['difficulty', '难度', BarChart3],
            ['expressions', '口语表达', MessageSquareQuote],
            ['maintenance', '字幕维护', Scissors],
          ].map(([k, label, Icon]) => {
            const IconComp = Icon as React.ComponentType<{ size?: number }>;
            return (
              <button
                key={String(k)}
                aria-pressed={tab === k}
                onClick={() => setTab(k as typeof tab)}
                className="cursor-pointer flex items-center gap-1.5"
              >
                <IconComp size={14} />
                {String(label)}
              </button>
            );
          })}
        </StudioTabs>

        <div className="p-5 overflow-y-auto flex-1 space-y-5 text-sm">
          {tab === 'difficulty' &&
            (loading || !difficulty ? (
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                正在分析视频语速、高频词块与核心生词...
              </p>
            ) : (
              <>
                <dl className="metrics">
                  {[
                    ['预估难度', difficulty.estimated_level || '—'],
                    ['语速估算', `${difficulty.speech_rate_wpm ?? '—'} 词/分`],
                    ['平均句长', `${difficulty.avg_words_per_sentence ?? '—'} 词/句`],
                    ['总词次 / 不重复词元', `${difficulty.total_tokens ?? '—'} / ${difficulty.unique_lemmas ?? '—'}`],
                    [
                      '词汇丰富度 (TTR)',
                      Number.isFinite(difficulty.lexical_diversity)
                        ? `${(difficulty.lexical_diversity * 100).toFixed(1)}%`
                        : '—',
                    ],
                    [
                      '实词生词率',
                      Number.isFinite(difficulty.new_ratio)
                        ? `${(difficulty.new_ratio * 100).toFixed(1)}%`
                        : '—',
                    ],
                  ].map(([k, v]) => (
                    <div key={String(k)}>
                      <dt>{k}</dt>
                      <dd>{v}</dd>
                    </div>
                  ))}
                </dl>

                {Array.isArray(difficulty.key_chunks) && difficulty.key_chunks.length > 0 && (
                  <section aria-label="本片高频词块">
                    <div className="text-xs font-medium mb-2" style={{ color: 'var(--text-secondary)' }}>
                      本片高频词块
                    </div>
                    <div className="divide-y" style={{ borderColor: 'var(--border-subtle)' }}>
                      {difficulty.key_chunks.map((c) => {
                        const key = `chunk-${c.chunk}`;
                        const isSaved = savedKeys.has(key);
                        const gloss = c.meaning_zh || (!isEnglish ? c.meaning_en : '');
                        return (
                          <div
                            key={key}
                            className="py-2 flex items-center justify-between gap-3 text-xs"
                            style={{ borderColor: 'var(--border-subtle)' }}
                          >
                            <div className="min-w-0 flex items-baseline gap-2 flex-wrap">
                              <span className="ru-text font-semibold text-sm" lang={languageCode}>
                                {c.chunk}
                              </span>
                              <span
                                className="text-[11px] px-1.5 py-0.5 rounded"
                                style={{ backgroundColor: 'var(--accent-soft)', color: 'var(--accent)' }}
                              >
                                {c.chunk_type}
                              </span>
                              <span style={{ color: 'var(--text-muted)' }}>×{c.count}</span>
                              {gloss && (
                                <span style={{ color: 'var(--text-secondary)' }} className="truncate">
                                  {gloss}
                                </span>
                              )}
                            </div>
                            <div className="flex items-center gap-1.5 shrink-0">
                              <button
                                onClick={() => jumpAndClose(c.start_ms)}
                                aria-label={`跳转到词块 ${c.chunk}`}
                                className="px-2 py-1 rounded border flex items-center gap-1 cursor-pointer hover:opacity-85"
                                style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-secondary)' }}
                              >
                                <Play size={10} />
                                {formatMs(c.start_ms)}
                              </button>
                              <button
                                onClick={() => handleSaveChunk(c)}
                                disabled={isSaved}
                                className="px-2 py-1 rounded border flex items-center gap-1 cursor-pointer disabled:opacity-60 hover:opacity-85"
                                style={{ borderColor: 'var(--accent)', color: 'var(--accent)' }}
                              >
                                <BookmarkPlus size={11} />
                                {isSaved ? '已收藏' : '收藏'}
                              </button>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </section>
                )}

                <section aria-label="核心高频生词">
                  <div className="text-xs font-medium mb-2" style={{ color: 'var(--text-secondary)' }}>
                    核心高频生词
                  </div>
                  {difficulty.top_unknown_lemmas.length === 0 ? (
                    <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                      当前视频的核心实词均已学习或掌握。
                    </p>
                  ) : (
                    <div className="divide-y" style={{ borderColor: 'var(--border-subtle)' }}>
                      {difficulty.top_unknown_lemmas.map((u) => {
                        const gloss = u.gloss_zh || (!isEnglish ? u.gloss_en : '');
                        return (
                          <div
                            key={u.lemma_id}
                            className="py-2.5 flex items-start justify-between gap-3 text-xs"
                            style={{ borderColor: 'var(--border-subtle)' }}
                          >
                            <div className="min-w-0 space-y-1">
                              <div className="flex items-baseline gap-2 flex-wrap">
                                <span className="ru-text font-semibold text-sm" lang={languageCode}>
                                  {u.lemma}
                                </span>
                                <span style={{ color: 'var(--text-muted)' }}>
                                  {u.pos_zh || u.pos} · {u.count} 次
                                </span>
                                {gloss && <span style={{ color: 'var(--text-secondary)' }}>{gloss}</span>}
                              </div>
                              {Array.isArray(u.sample_chunks) && u.sample_chunks.length > 0 && (
                                <div className="flex items-center gap-1.5 flex-wrap">
                                  <span style={{ color: 'var(--text-muted)' }}>搭配</span>
                                  {u.sample_chunks.map((ch) => (
                                    <span
                                      key={ch}
                                      lang={languageCode}
                                      className="ru-text px-1.5 py-0.5 rounded text-[11px]"
                                      style={{
                                        backgroundColor: 'var(--bg-page)',
                                        color: 'var(--text-secondary)',
                                      }}
                                    >
                                      {ch}
                                    </span>
                                  ))}
                                </div>
                              )}
                            </div>
                            <div className="flex items-center gap-1.5 shrink-0">
                              {u.sample_sentence && typeof u.first_start_ms === 'number' && (
                                <button
                                  onClick={() => jumpAndClose(u.first_start_ms!)}
                                  aria-label={`定位生词 ${u.lemma}`}
                                  className="px-2 py-1 rounded border flex items-center gap-1 cursor-pointer hover:opacity-85"
                                  style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-secondary)' }}
                                >
                                  <Play size={10} />
                                  {formatMs(u.first_start_ms)}
                                </button>
                              )}
                              <button
                                onClick={() => handleMarkKnown(u.lemma_id, u.gloss_zh, u.gloss_en)}
                                className="px-2 py-1 rounded border cursor-pointer hover:opacity-85"
                                style={{ borderColor: 'var(--border-subtle)', color: 'var(--accent)' }}
                              >
                                标为已掌握
                              </button>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </section>
              </>
            ))}

          {tab === 'expressions' && (
            <div className="space-y-3.5">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <div
                  role="group"
                  aria-label="表达分类筛选"
                  className="flex items-center gap-1.5 flex-wrap"
                >
                  {expressions.length > 0 && (
                    <button
                      aria-pressed={activeCategory === '全部'}
                      onClick={() => setActiveCategory('全部')}
                      className="px-2.5 py-1 rounded text-xs cursor-pointer transition-opacity"
                      style={
                        activeCategory === '全部'
                          ? { backgroundColor: 'var(--accent)', color: 'var(--on-accent)', fontWeight: 500 }
                          : { backgroundColor: 'var(--bg-page)', color: 'var(--text-secondary)' }
                      }
                    >
                      全部 ({expressions.length})
                    </button>
                  )}
                  {exprCategories.map((cat) => (
                    <button
                      key={cat.name}
                      aria-pressed={activeCategory === cat.name}
                      onClick={() => setActiveCategory(cat.name)}
                      className="px-2.5 py-1 rounded text-xs cursor-pointer transition-opacity"
                      style={
                        activeCategory === cat.name
                          ? { backgroundColor: 'var(--accent)', color: 'var(--on-accent)', fontWeight: 500 }
                          : { backgroundColor: 'var(--bg-page)', color: 'var(--text-secondary)' }
                      }
                    >
                      {cat.name} ({cat.count})
                    </button>
                  ))}
                </div>

                {aiAvailable && (
                  <div className="flex items-center gap-1.5 shrink-0">
                    {exprMode === 'ai' ? (
                      <>
                        <button
                          onClick={() => loadExpressions({ mode: 'ai', force_refresh: true })}
                          disabled={aiLoading}
                          className="px-2.5 py-1 rounded border text-xs flex items-center gap-1 cursor-pointer disabled:opacity-60"
                          style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-secondary)' }}
                        >
                          <RefreshCw size={11} className={aiLoading ? 'animate-spin' : ''} />
                          重新拆解
                        </button>
                        <button
                          onClick={() => loadExpressions({ mode: 'local' })}
                          disabled={aiLoading}
                          className="px-2.5 py-1 rounded border text-xs cursor-pointer disabled:opacity-60"
                          style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}
                        >
                          本地词块
                        </button>
                      </>
                    ) : (
                      <button
                        onClick={() => loadExpressions({ mode: 'ai' })}
                        disabled={aiLoading}
                        className="px-2.5 py-1 rounded text-xs text-white flex items-center gap-1 cursor-pointer disabled:opacity-60"
                        style={{ backgroundColor: 'var(--accent)' }}
                      >
                        <Sparkles size={12} />
                        {aiLoading ? '正在拆解本片表达...' : 'AI 语境拆解'}
                      </button>
                    )}
                  </div>
                )}
              </div>

              {exprSummary && (
                <p className="text-xs leading-relaxed" style={{ color: 'var(--text-secondary)' }}>
                  {exprSummary}
                </p>
              )}

              {exprError && (
                <div
                  role="alert"
                  className="text-xs px-3 py-2 rounded border"
                  style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-secondary)' }}
                >
                  {exprError}
                </div>
              )}

              {loading || aiLoading ? (
                <p className="text-xs py-4" style={{ color: 'var(--text-muted)' }}>
                  {aiLoading ? '正在结合本片语境提炼地道口语词块与句架...' : '正在提取本片地道表达与词块...'}
                </p>
              ) : filteredExpressions.length === 0 ? (
                <p className="text-xs py-6 text-center" style={{ color: 'var(--text-muted)' }}>
                  当前字幕中未匹配到常见口语词块或固定搭配。
                </p>
              ) : (
                <div className="space-y-2.5">
                  {filteredExpressions.map((item) => {
                    const key = `expr-${item.expression}`;
                    const isSaved = savedKeys.has(key);
                    const occCount = item.occurrence_count || item.occurrences?.length || 1;
                    const occList =
                      item.occurrences && item.occurrences.length > 0
                        ? item.occurrences
                        : [{ sentence_id: item.sentence_id, start_ms: item.start_ms, matched_text: item.matched_text }];
                    return (
                      <article
                        key={`${item.expression}-${item.category}`}
                        className="p-3.5 rounded border space-y-2"
                        style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-page)' }}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="flex items-center gap-2 flex-wrap">
                            <span className="ru-text font-semibold text-base" lang={languageCode}>
                              {item.expression}
                            </span>
                            <span
                              className="text-[11px] px-1.5 py-0.5 rounded"
                              style={{ backgroundColor: 'var(--accent-soft)', color: 'var(--accent)' }}
                            >
                              {item.category}
                            </span>
                            {occCount > 1 && (
                              <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                                出现 {occCount} 次
                              </span>
                            )}
                          </div>
                          <button
                            onClick={() => handleSaveExpression(item)}
                            disabled={isSaved}
                            className="px-2 py-1 rounded border text-xs flex items-center gap-1 cursor-pointer shrink-0 disabled:opacity-60"
                            style={{ borderColor: 'var(--accent)', color: 'var(--accent)' }}
                          >
                            <BookmarkPlus size={12} />
                            {isSaved ? '已收藏' : '收藏'}
                          </button>
                        </div>

                        <div className="text-sm">
                          {item.meaning_zh}{' '}
                          {item.meaning_en &&
                            (!isEnglish || item.meaning_en.trim().toLowerCase() !== item.expression.trim().toLowerCase()) && (
                              <span className="text-xs opacity-75">· {item.meaning_en}</span>
                            )}
                        </div>

                        {item.pattern && (
                          <div className="text-xs flex items-baseline gap-1.5 flex-wrap">
                            <span style={{ color: 'var(--text-muted)' }}>句架</span>
                            <span
                              lang={languageCode}
                              className="ru-text px-1.5 py-0.5 rounded font-medium"
                              style={{ backgroundColor: 'var(--bg-panel)', color: 'var(--text-primary)' }}
                            >
                              {item.pattern}
                            </span>
                          </div>
                        )}

                        {item.note && (
                          <div className="text-xs" style={{ color: 'var(--text-muted)' }}>
                            {item.note}
                          </div>
                        )}

                        <div
                          className="text-xs ru-text pl-2.5 border-l-2 leading-relaxed"
                          lang={languageCode}
                          style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-secondary)' }}
                        >
                          {renderHighlightedSentence(item.sentence_text, item.matched_text)}
                        </div>

                        <div className="flex items-center gap-1.5 flex-wrap pt-0.5">
                          {occList.slice(0, 4).map((occ, idx) => (
                            <button
                              key={`${occ.sentence_id}-${idx}`}
                              onClick={() => jumpAndClose(occ.start_ms)}
                              aria-label={`跳转到 ${item.expression} ${formatMs(occ.start_ms)}`}
                              className="px-2 py-0.5 rounded border text-[11px] flex items-center gap-1 cursor-pointer hover:opacity-85"
                              style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-secondary)' }}
                            >
                              <Play size={10} />
                              {formatMs(occ.start_ms)}
                            </button>
                          ))}
                          {occCount > 4 && (
                            <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                              +{occCount - 4} 处
                            </span>
                          )}
                        </div>
                      </article>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {tab === 'maintenance' && (
            <div className="space-y-3">
              <div className="py-2 flex items-center justify-between gap-4">
                <div>
                  <div className="font-medium">词形与标注</div>
                </div>
                <button
                  onClick={async () => {
                    const res = await api.reanalyzeVideo(videoId);
                    await onDataUpdated();
                    setActionMsg(
                      languageCode === 'ru'
                        ? `已重新分析 ${res.reanalyzed_sentences} 句俄语词形与重音。`
                        : `已重新分析 ${res.reanalyzed_sentences} 句${langName}词形与索引。`,
                    );
                  }}
                  className="px-3 py-1.5 rounded text-xs text-white flex items-center gap-1.5 cursor-pointer shrink-0"
                  style={{ backgroundColor: 'var(--accent)' }}
                >
                  <RefreshCw size={13} />
                  立即刷新
                </button>
              </div>

              <div className="py-2 flex items-center justify-between gap-4">
                <div>
                  <div className="font-medium">合并碎句并对齐译文</div>
                </div>
                <button
                  onClick={async () => {
                    const res = await api.resegmentVideo(videoId);
                    await onDataUpdated();
                    setActionMsg(`智能断句完成：${res.raw_cues} 条原始字幕合并为 ${res.sentences} 个学习句子。`);
                  }}
                  className="px-3 py-1.5 rounded border text-xs flex items-center gap-1.5 cursor-pointer shrink-0"
                  style={{ borderColor: 'var(--accent)', color: 'var(--accent)' }}
                >
                  <Scissors size={13} />
                  执行断句
                </button>
              </div>

              <div className="py-2 flex items-center justify-between gap-4">
                <div>
                  <div className="font-medium">原始分段</div>
                  <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
                    将放弃自定义合并和编辑。
                  </div>
                </div>
                <button
                  onClick={async () => {
                    const res = await api.restoreRawCues(videoId);
                    await onDataUpdated();
                    setActionMsg(`已恢复 ${res.restored_sentences} 条原始字幕句子。`);
                  }}
                  className="px-3 py-1.5 rounded border text-xs cursor-pointer shrink-0"
                  style={{ borderColor: 'var(--border-subtle)' }}
                >
                  恢复原始字幕
                </button>
              </div>

              {actionMsg && (
                <div
                  className="text-xs px-3 py-2 rounded"
                  style={{ backgroundColor: 'var(--accent-soft)', color: 'var(--accent)' }}
                >
                  {actionMsg}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </dialog>
  );
};
