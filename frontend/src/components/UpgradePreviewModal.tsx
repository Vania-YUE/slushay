import React, { useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, Sparkles, X } from 'lucide-react';
import type { LearningLanguage, SemanticResegmentResponse, UpgradePreviewResponse } from '../types';
import { formatMsPrecise } from '../utils/time';

interface UpgradePreviewModalProps {
  languageCode: LearningLanguage;
  preview: UpgradePreviewResponse | null;
  loading: boolean;
  applying: boolean;
  error: string;
  applyResult: SemanticResegmentResponse | null;
  onApply: (opts: { retranslate: boolean }) => void;
  onClose: () => void;
}

export const UpgradePreviewModal: React.FC<UpgradePreviewModalProps> = ({
  languageCode,
  preview,
  loading,
  applying,
  error,
  applyResult,
  onApply,
  onClose,
}) => {
  const [retranslate, setRetranslate] = useState(false);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !applying) onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [applying, onClose]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 p-4"
      role="dialog"
      aria-modal="true"
      aria-label="智能语义断句与重音升级预览"
      onClick={() => { if (!applying) onClose(); }}
    >
      <div
        className="w-full max-w-2xl max-h-[86dvh] flex flex-col rounded-xl border shadow-2xl overflow-hidden"
        style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
        onClick={(e) => e.stopPropagation()}
      >
        <div
          className="px-4 py-3 border-b flex items-center justify-between gap-2 shrink-0"
          style={{ borderColor: 'var(--border-subtle)' }}
        >
          <div className="flex items-center gap-2 font-medium text-sm">
            <Sparkles size={15} style={{ color: 'var(--accent)' }} />
            <span>老课程语义断句{languageCode === 'ru' ? '与重音' : ''}升级预览（非破坏性）</span>
          </div>
          <button
            type="button"
            disabled={applying}
            onClick={onClose}
            className="p-1 rounded hover:bg-[var(--bg-subtle)] cursor-pointer disabled:opacity-50"
            aria-label="关闭预览弹窗"
          >
            <X size={16} />
          </button>
        </div>

        <div className="p-4 overflow-y-auto space-y-4 text-xs">
          {loading ? (
            <div className="py-10 text-center" style={{ color: 'var(--text-muted)' }}>
              正在基于原始字幕与词级时间轴计算语义断句预览…
            </div>
          ) : error ? (
            <div className="p-3 rounded-lg border border-red-500/40 bg-red-500/10 text-red-400">
              {error}
            </div>
          ) : preview ? (
            <>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                <div className="p-2.5 rounded-lg" style={{ backgroundColor: 'var(--bg-subtle)' }}>
                  <div style={{ color: 'var(--text-muted)' }}>原始字幕片段</div>
                  <div className="text-base font-semibold mt-0.5">{preview.raw_cues}</div>
                </div>
                <div className="p-2.5 rounded-lg" style={{ backgroundColor: 'var(--bg-subtle)' }}>
                  <div style={{ color: 'var(--text-muted)' }}>当前学习句数</div>
                  <div className="text-base font-semibold mt-0.5">{preview.current_sentences}</div>
                </div>
                <div className="p-2.5 rounded-lg" style={{ backgroundColor: 'var(--bg-subtle)' }}>
                  <div style={{ color: 'var(--text-muted)' }}>升级后语义句数</div>
                  <div className="text-base font-semibold mt-0.5" style={{ color: 'var(--accent)' }}>
                    {preview.new_sentences}
                  </div>
                </div>
                <div className="p-2.5 rounded-lg" style={{ backgroundColor: 'var(--bg-subtle)' }}>
                  <div style={{ color: 'var(--text-muted)' }}>合并 / 拆分</div>
                  <div className="text-base font-semibold mt-0.5">
                    {preview.merged_count} / {preview.split_count}
                  </div>
                </div>
              </div>

              {languageCode === 'ru' && (
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                  <div className="p-2.5 rounded-lg" style={{ backgroundColor: 'var(--bg-subtle)' }}>
                    <div style={{ color: 'var(--text-muted)' }}>已词典核实重音</div>
                    <div className="text-sm font-semibold mt-0.5" style={{ color: 'var(--accent)' }}>
                      {preview.verified_stress_count}
                    </div>
                  </div>
                  <div className="p-2.5 rounded-lg" style={{ backgroundColor: 'var(--bg-subtle)' }}>
                    <div style={{ color: 'var(--text-muted)' }}>多规范变体</div>
                    <div className="text-sm font-semibold mt-0.5">{preview.multiple_accepted_count}</div>
                  </div>
                  <div className="p-2.5 rounded-lg" style={{ backgroundColor: 'var(--bg-subtle)' }}>
                    <div style={{ color: 'var(--text-muted)' }}>语境歧义（不强标）</div>
                    <div className="text-sm font-semibold mt-0.5">{preview.ambiguous_stress_count}</div>
                  </div>
                  <div className="p-2.5 rounded-lg" style={{ backgroundColor: 'var(--bg-subtle)' }}>
                    <div style={{ color: 'var(--text-muted)' }}>词典未收录</div>
                    <div className="text-sm font-semibold mt-0.5">{preview.unknown_stress_count}</div>
                  </div>
                </div>
              )}

              <div
                className="p-2.5 rounded-lg border flex items-start gap-2"
                style={{
                  borderColor: preview.integrity_ok ? 'color-mix(in srgb, var(--accent) 40%, transparent)' : 'rgba(239,68,68,.45)',
                  backgroundColor: preview.integrity_ok ? 'var(--accent-soft)' : 'rgba(239,68,68,.08)',
                }}
              >
                {preview.integrity_ok ? (
                  <CheckCircle2 size={15} style={{ color: 'var(--accent)', flexShrink: 0, marginTop: 1 }} />
                ) : (
                  <AlertTriangle size={15} className="text-red-400 shrink-0 mt-0.5" />
                )}
                <div className="space-y-1">
                  <div className="font-medium">
                    {preview.integrity_ok
                      ? '完整性预检通过：原词序列 100% 保留，已有词级时间戳完整继承，手动编辑与笔记受保护。'
                      : '完整性预检未通过，已禁止覆盖原课程：'}
                  </div>
                  {preview.integrity_issues?.length > 0 && (
                    <ul className="list-disc pl-4 space-y-0.5" style={{ color: 'var(--text-secondary)' }}>
                      {preview.integrity_issues.map((issue, i) => (
                        <li key={i}>{issue}</li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>

              {preview.sample_diffs.length > 0 ? (
                <div className="space-y-2">
                  <div className="font-medium" style={{ color: 'var(--text-secondary)' }}>
                    合并 / 拆分前后对比示例（展示前 {preview.sample_diffs.length} 处变化）
                  </div>
                  <div className="space-y-2 max-h-60 overflow-y-auto pr-1">
                    {preview.sample_diffs.map((d, idx) => (
                      <div
                        key={idx}
                        className="p-2.5 rounded-lg border space-y-1.5"
                        style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                      >
                        <div className="font-mono text-[11px]" style={{ color: 'var(--text-muted)' }}>
                          {formatMsPrecise(d.start_ms)} → {formatMsPrecise(d.end_ms)}
                        </div>
                        <div className="space-y-0.5" style={{ color: 'var(--text-muted)' }}>
                          {d.before.map((b, bi) => (
                            <div key={bi} className="ru-text text-xs line-through opacity-75">
                              {b}
                            </div>
                          ))}
                        </div>
                        <div className="ru-text text-sm font-medium" style={{ color: 'var(--text-primary)' }}>
                          → {d.after}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              ) : (
                <div className="p-3 rounded-lg" style={{ backgroundColor: 'var(--bg-subtle)', color: 'var(--text-secondary)' }}>
                  当前课程分段已接近自然语义句，无需大幅合并或拆分。
                </div>
              )}

              <label className="flex items-center gap-2 cursor-pointer select-none" style={{ color: 'var(--text-secondary)' }}>
                <input
                  type="checkbox"
                  checked={retranslate}
                  onChange={(e) => setRetranslate(e.target.checked)}
                />
                <span>对合并后变化的新句子重新对齐/生成中英文翻译（默认仅复用已有翻译与手动编辑，不主动发起付费批量翻译）</span>
              </label>

              {applyResult && (
                <div
                  className="p-2.5 rounded-lg border text-xs"
                  style={{ borderColor: 'var(--accent)', backgroundColor: 'var(--accent-soft)' }}
                >
                  升级完成：{applyResult.before_sentences} 句 → {applyResult.after_sentences} 句 · 原词保留率{' '}
                  {Math.round(applyResult.token_preservation_rate * 100)}% · 词轴保留率{' '}
                  {Math.round(applyResult.word_timing_preservation_rate * 100)}%
                </div>
              )}
            </>
          ) : null}
        </div>

        <div
          className="px-4 py-3 border-t flex items-center justify-end gap-2 shrink-0 text-xs"
          style={{ borderColor: 'var(--border-subtle)' }}
        >
          <button
            type="button"
            disabled={applying}
            onClick={onClose}
            className="px-3 py-1.5 rounded border cursor-pointer disabled:opacity-50"
            style={{ borderColor: 'var(--border-subtle)' }}
          >
            {applyResult ? '完成并关闭' : '取消'}
          </button>
          {!applyResult && (
            <button
              type="button"
              aria-busy={applying} disabled={loading || applying || !preview || !preview.integrity_ok}
              onClick={() => onApply({ retranslate })}
              className="px-3.5 py-1.5 rounded text-white cursor-pointer disabled:opacity-50"
              style={{ backgroundColor: 'var(--accent)' }}
            >
              {applying ? '正在事务应用…' : '确认事务应用升级'}
            </button>
          )}
        </div>
      </div>
    </div>
  );
};
