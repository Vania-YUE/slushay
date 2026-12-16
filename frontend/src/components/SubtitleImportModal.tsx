import React, { useState } from 'react';
import { Upload, X } from 'lucide-react';
import { api } from '../api/client';
import type { LearningLanguage } from '../types';

interface SubtitleImportModalProps {
  videoId: number;
  hasContent: boolean;
  languageCode: LearningLanguage;
  onClose: () => void;
  onImported: () => Promise<void>;
}

export const SubtitleImportModal: React.FC<SubtitleImportModalProps> = ({
  videoId, hasContent,
  languageCode,
  onClose,
  onImported,
}) => {
  const [trackLang, setTrackLang] = useState<LearningLanguage | 'zh' | 'en'>(languageCode);
  const [format, setFormat] = useState<'auto' | 'srt' | 'vtt' | 'timestamped' | 'plain'>('auto');
  const [content, setContent] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const handleFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    setContent(text);
    const lower = file.name.toLowerCase();
    if (lower.endsWith('.vtt')) setFormat('vtt');
    else if (lower.endsWith('.srt')) setFormat('srt');
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!content.trim()) {
      setError('请先选择字幕文件或粘贴字幕文本');
      return;
    }
    if (trackLang === languageCode && hasContent &&
        !confirm('重新导入原文会替换当前字幕与手动修改。建议先在资料库导出备份。继续？')) return;
    setBusy(true);
    setError('');
    try {
      await api.importCaptions(videoId, {
        content,
        format,
        track_lang: trackLang,
        replace_existing: trackLang === languageCode,
      });
      await onImported();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : '导入失败，请检查字幕格式');
    } finally {
      setBusy(false);
    }
  };

  return (
    <dialog ref={node=>{if(node && !node.open) node.showModal()}} onCancel={onClose} aria-modal="true" aria-label="导入字幕" className="fixed inset-0 z-50 bg-black/45 flex items-center justify-center p-4">
      <div
        className="w-full max-w-2xl rounded-lg border shadow-lg max-h-[90dvh] overflow-y-auto"
        style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
      >
        <div className="px-5 py-3.5 border-b flex items-center justify-between" style={{ borderColor: 'var(--border-subtle)' }}>
          <h3 className="font-medium text-base">导入字幕 / 文本（SRT · VTT · 时间戳文本）</h3>
          <button aria-label="关闭" onClick={onClose} className="p-1 cursor-pointer" style={{ color: 'var(--text-muted)' }}>
            <X size={18} />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-5 space-y-4">
          <div className="flex flex-wrap gap-4 items-center text-sm">
            <label className="flex items-center gap-2">
              <span style={{ color: 'var(--text-secondary)' }}>目标轨道:</span>
              <select
                value={trackLang}
                onChange={(e) => setTrackLang(e.target.value as LearningLanguage | 'zh' | 'en')}
                className="px-2.5 py-1 rounded border"
                style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
              >
                <option value={languageCode}>
                  {languageCode === 'es' ? '西班牙语主字幕 (ES · 生成句子与词形索引)' : '俄语主字幕 (RU · 生成句子与词形索引)'}
                </option>
                <option value="zh">中文辅助字幕 (ZH · 按时间区间对齐)</option>
                <option value="en">英文辅助字幕 (EN · 按时间区间对齐)</option>
              </select>
            </label>

            <label className="flex items-center gap-2">
              <span style={{ color: 'var(--text-secondary)' }}>格式:</span>
              <select
                value={format}
                onChange={(e) => setFormat(e.target.value as typeof format)}
                className="px-2.5 py-1 rounded border"
                style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
              >
                <option value="auto">自动识别</option>
                <option value="srt">SRT</option>
                <option value="vtt">WebVTT</option>
                <option value="timestamped">带时间戳文本 [00:12] ...</option>
                <option value="plain">纯文本（按行切分）</option>
              </select>
            </label>

            <label
              className="px-3 py-1.5 rounded border text-xs flex items-center gap-1.5 cursor-pointer hover:opacity-85"
              style={{ borderColor: 'var(--accent)', color: 'var(--accent)' }}
            >
              <Upload size={13} />
              选择本地文件
              <input type="file" accept=".srt,.vtt,.txt" className="hidden" onChange={handleFile} />
            </label>
          </div>

          <textarea
            value={content}
            onChange={(e) => setContent(e.target.value)}
            rows={11}
            placeholder={`粘贴 SRT / VTT 字幕内容，或带时间戳文本：\n1\n00:00:01,000 --> 00:00:04,500\nЯ познакомился с интересным человеком.`}
            className="w-full p-3 rounded border text-sm font-mono outline-none resize-y"
            style={{
              backgroundColor: 'var(--bg-page)',
              borderColor: 'var(--border-subtle)',
              color: 'var(--text-primary)',
            }}
          />

          <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
            注：原始字幕将独立保留在 RawCue 中；导入中文/英文轨道时会按毫秒时间区间重叠度自动对齐，不假设各语种行数相同。
          </p>

          {error && <p className="text-xs text-red-600 dark:text-red-400">{error}</p>}

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="px-3.5 py-1.5 rounded border text-sm cursor-pointer"
              style={{ borderColor: 'var(--border-subtle)' }}
            >
              取消
            </button>
            <button
              type="submit"
              disabled={busy}
              className="px-4 py-1.5 rounded text-sm text-white cursor-pointer disabled:opacity-50"
              style={{ backgroundColor: 'var(--accent)' }}
            >
              {busy ? '解析导入中...' : '确认导入'}
            </button>
          </div>
        </form>
      </div>
    </dialog>
  );
};
