import {StudioTabs} from './Studio';
import React, { useEffect, useState } from 'react';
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
  const [loading, setLoading] = useState(false);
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

  const loadExpressions = async () => {
    setLoading(true);
    try {
      const res = await api.extractExpressions(videoId);
      if (!Array.isArray(res?.expressions)) throw new Error('表达列表未完整返回，请重新提取。');
      setExpressions(res.expressions);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (tab === 'difficulty') loadDifficulty();
    if (tab === 'expressions') loadExpressions();
  }, [tab, videoId]);

  const handleMarkKnown = async (lemmaId: number, glossZh: string, glossEn: string) => {
    await api.updateLemmaStatus(lemmaId, 'Known', glossZh, glossEn);
    await loadDifficulty();
    await onDataUpdated();
  };

  const handleSaveExpression = async (item: ColloquialExpressionItem) => {
    const key = `${item.sentence_id}-${item.expression}`;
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
      note: `${item.category} · ${item.note}`,
    });
    setSavedKeys((prev) => new Set(prev).add(key));
  };

  return (
    <dialog ref={node=>{if(node && !node.open) node.showModal()}} onCancel={onClose} onClick={e=>{if(e.target===e.currentTarget) onClose()}} aria-modal="true" aria-label="深度分析" className="fixed inset-0 z-50 bg-black/45 flex items-center justify-center p-4">
      <div
        className="w-full max-w-3xl max-h-[85vh] flex flex-col rounded-lg border shadow-lg overflow-hidden"
        style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
      >
        <div className="px-5 py-3.5 border-b flex items-center justify-between" style={{ borderColor: 'var(--border-subtle)' }}>
          <h3 className="font-medium text-base flex items-center gap-2">
            <Sparkles size={16} style={{ color: 'var(--accent)' }} />
            视频分析与字幕维护
          </h3>
          <button aria-label="关闭" onClick={onClose} className="p-1 cursor-pointer" style={{ color: 'var(--text-muted)' }}>
            <X size={18} />
          </button>
        </div>

        <StudioTabs label="分析栏目" index={['difficulty', 'expressions', 'maintenance'].indexOf(tab)}>

          {[
            ['difficulty', '视频难度分析', BarChart3],
            ['expressions', '口语与地道表达', MessageSquareQuote],
            ['maintenance', languageCode === 'ru' ? '智能断句与重音刷新' : '智能断句与字幕维护', Scissors],
          ].map(([k, label, Icon]) => {
            const IconComp = Icon as React.ComponentType<{ size?: number }>;
            return (
              <button
                key={String(k)}
                aria-pressed={tab === k} onClick={() => setTab(k as typeof tab)}
                className="cursor-pointer flex items-center gap-1.5"

              >
                <IconComp size={14} />
                {String(label)}
              </button>
            );
          })}
        </StudioTabs>

        <div className="p-5 overflow-y-auto flex-1 space-y-4 text-sm">
          {tab === 'difficulty' && (
            loading || !difficulty ? (
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>正在分析视频语速、句长与生词分布...</p>
            ) : (
              <>
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                  {[
                    ['预估难度等级', difficulty.estimated_level || '—'],
                    ['语速估算 (WPM)', `${difficulty.speech_rate_wpm ?? '—'} 词/分`],
                    ['平均句长', `${difficulty.avg_words_per_sentence ?? '—'} 词/句`],
                    ['总词次 / 不重复词元', `${difficulty.total_tokens ?? '—'} / ${difficulty.unique_lemmas ?? '—'}`],
                    ['词汇丰富度 (TTR)', Number.isFinite(difficulty.lexical_diversity) ? `${(difficulty.lexical_diversity * 100).toFixed(1)}%` : '—'],
                    ['新词占比 (New)', Number.isFinite(difficulty.new_ratio) ? `${(difficulty.new_ratio * 100).toFixed(1)}%` : '—'],
                  ].map(([k, v]) => (
                    <div
                      key={String(k)}
                      className="p-3 rounded border"
                      style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-page)' }}
                    >
                      <div className="text-xs" style={{ color: 'var(--text-muted)' }}>{k}</div>
                      <div className="font-semibold mt-1 text-base">{v}</div>
                    </div>
                  ))}
                </div>

                <div>
                  <div className="text-xs font-medium mb-2" style={{ color: 'var(--text-secondary)' }}>
                    高频未掌握词元 Top {difficulty.top_unknown_lemmas.length}
                  </div>
                  {difficulty.top_unknown_lemmas.length === 0 ? (
                    <p className="text-xs" style={{ color: 'var(--text-muted)' }}>当前视频所有词元均已学习或掌握。</p>
                  ) : (
                    <div className="divide-y rounded border" style={{ borderColor: 'var(--border-subtle)' }}>
                      {difficulty.top_unknown_lemmas.map((u) => (
                        <div key={u.lemma_id} className="px-3 py-2 flex items-center justify-between gap-2 text-xs">
                          <div className="min-w-0">
                            <span className="ru-text font-semibold text-sm" lang={languageCode}>{u.lemma}</span>
                            <span className="ml-2" style={{ color: 'var(--text-muted)' }}>
                              {u.pos} · 出现 {u.count} 次
                            </span>
                            {u.gloss_zh && (
                              <span className="ml-2" style={{ color: 'var(--text-secondary)' }}>
                                {u.gloss_zh}
                              </span>
                            )}
                          </div>
                          <button
                            onClick={() => handleMarkKnown(u.lemma_id, u.gloss_zh, u.gloss_en)}
                            className="px-2 py-1 rounded border cursor-pointer shrink-0 hover:opacity-85"
                            style={{ borderColor: 'var(--border-subtle)', color: 'var(--accent)' }}
                          >
                            标为已掌握
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </>
            )
          )}

          {tab === 'expressions' && (
            loading ? (
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>正在提取母语者口语与固定搭配...</p>
            ) : expressions.length === 0 ? (
              <p className="text-xs py-6 text-center" style={{ color: 'var(--text-muted)' }}>
                当前字幕中未匹配到常见口语填充词或固定搭配。
              </p>
            ) : (
              <div className="space-y-2.5">
                {expressions.map((item) => {
                  const key = `${item.sentence_id}-${item.expression}`;
                  const isSaved = savedKeys.has(key);
                  return (
                    <div
                      key={key}
                      className="p-3.5 rounded border space-y-1.5"
                      style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-page)' }}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="ru-text font-semibold text-base" lang={languageCode}>{item.expression}</span>
                          <span
                            className="text-[11px] px-1.5 py-0.5 rounded"
                            style={{ backgroundColor: 'var(--accent-soft)', color: 'var(--accent)' }}
                          >
                            {item.category}
                          </span>
                          <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                            {item.register}
                          </span>
                        </div>
                        <div className="flex items-center gap-1.5 shrink-0">
                          <button
                            onClick={() => {
                              onJumpToMs(item.start_ms);
                              onClose();
                            }}
                            className="px-2 py-1 rounded border text-xs flex items-center gap-1 cursor-pointer"
                            style={{ borderColor: 'var(--border-subtle)' }}
                          >
                            <Play size={11} />
                            {formatMs(item.start_ms)}
                          </button>
                          <button
                            onClick={() => handleSaveExpression(item)}
                            disabled={isSaved}
                            className="px-2 py-1 rounded border text-xs flex items-center gap-1 cursor-pointer disabled:opacity-60"
                            style={{ borderColor: 'var(--accent)', color: 'var(--accent)' }}
                          >
                            <BookmarkPlus size={12} />
                            {isSaved ? '已收藏' : '收藏'}
                          </button>
                        </div>
                      </div>
                      <div className="text-sm">
                        {item.meaning_zh}{' '}
                        {item.meaning_en && (!isEnglish || item.meaning_en.trim().toLowerCase() !== item.expression.trim().toLowerCase()) && (
                          <span className="text-xs opacity-75">· {item.meaning_en}</span>
                        )}
                      </div>
                      <div className="text-xs" style={{ color: 'var(--text-muted)' }}>{item.note}</div>
                      <div className="text-xs ru-text pl-2 border-l-2" lang={languageCode} style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-secondary)' }}>
                        {item.sentence_text}
                      </div>
                    </div>
                  );
                })}
              </div>
            )
          )}

          {tab === 'maintenance' && (
            <div className="space-y-3">
              <div className="p-3.5 rounded border flex items-center justify-between gap-4" style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-page)' }}>
                <div>
                  <div className="font-medium">刷新词形与标注</div>
                  <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
                    基于当前语言适配器重新计算所有句子的词形还原与标注信息，不修改原始文本。
                  </div>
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

              <div className="p-3.5 rounded border flex items-center justify-between gap-4" style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-page)' }}>
                <div>
                  <div className="font-medium">智能断句与碎句合并（保留 RawCue 映射）</div>
                  <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
                    {isEnglish
                      ? '按句末标点与停顿阈值合并零碎短行，同时保留 raw_cue_ids 映射并自动重对齐中文辅助字幕。'
                      : '按句末标点与停顿阈值合并零碎短行，同时保留 raw_cue_ids 映射并自动重对齐中文/英文辅助字幕。'}
                  </div>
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

              <div className="p-3.5 rounded border flex items-center justify-between gap-4" style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-page)' }}>
                <div>
                  <div className="font-medium">从 RawCue 一键恢复原始切分</div>
                  <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
                    放弃自定义合并或编辑，严格按照最初导入的原始字幕条目重建学习句子。
                  </div>
                </div>
                <button
                  onClick={async () => {
                    const res = await api.restoreRawCues(videoId);
                    await onDataUpdated();
                    setActionMsg(`已从 RawCue 恢复 ${res.restored_sentences} 条原始字幕句子。`);
                  }}
                  className="px-3 py-1.5 rounded border text-xs cursor-pointer shrink-0"
                  style={{ borderColor: 'var(--border-subtle)' }}
                >
                  恢复原始字幕
                </button>
              </div>

              {actionMsg && (
                <div className="text-xs px-3 py-2 rounded" style={{ backgroundColor: 'var(--accent-soft)', color: 'var(--accent)' }}>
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
