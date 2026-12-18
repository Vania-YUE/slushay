import {StudioTabs} from './Studio';
import React, { useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, ClipboardPaste, ExternalLink, FileAudio, Upload, X } from 'lucide-react';
import { api } from '../api/client';
import type { AsrCapabilitiesResponse, CaptionPreviewResponse, LearningLanguage } from '../types';
import { formatMs } from '../utils/time';

export type ImportModalTab = 'youtube_transcript' | 'file' | 'local_asr';

interface SubtitleImportModalProps {
  videoId: number;
  hasContent: boolean;
  languageCode: LearningLanguage;
  initialTab?: ImportModalTab;
  onClose: () => void;
  onImported: () => Promise<void>;
}

const FORMAT_LABELS: Record<string, string> = {
  youtube_transcript: 'YouTube 文字记录',
  srt: 'SRT 字幕',
  vtt: 'WebVTT 字幕',
  timestamped: '带时间戳文本',
  plain: '无时间戳纯文本',
};

export const SubtitleImportModal: React.FC<SubtitleImportModalProps> = ({
  videoId,
  hasContent,
  languageCode,
  initialTab = 'file',
  onClose,
  onImported,
}) => {
  const [activeTab, setActiveTab] = useState<ImportModalTab>(initialTab);
  const [trackLang, setTrackLang] = useState<LearningLanguage | 'zh' | 'en'>(languageCode);
  const [format, setFormat] = useState<'auto' | 'srt' | 'vtt' | 'youtube_transcript' | 'timestamped' | 'plain'>(
    initialTab === 'youtube_transcript' ? 'youtube_transcript' : 'auto',
  );
  const [semanticSegment, setSemanticSegment] = useState(true);
  const [content, setContent] = useState('');
  const [preview, setPreview] = useState<CaptionPreviewResponse | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [showHelpers, setShowHelpers] = useState(false);

  // Local ASR upload state
  const [asrCaps, setAsrCaps] = useState<AsrCapabilitiesResponse | null>(null);
  const [asrFile, setAsrFile] = useState<File | null>(null);
  const [asrBusy, setAsrBusy] = useState(false);

  useEffect(() => {
    if (activeTab === 'youtube_transcript') {
      setTrackLang(languageCode);
      setFormat('auto');
    }
    if (activeTab === 'local_asr' && !asrCaps) {
      api.getAsrStatus().then(setAsrCaps).catch(() => {});
    }
  }, [activeTab, languageCode, asrCaps]);

  const handleFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    setContent(text);
    setPreview(null);
    const lower = file.name.toLowerCase();
    if (lower.endsWith('.vtt')) setFormat('vtt');
    else if (lower.endsWith('.srt')) setFormat('srt');
    else setFormat('auto');
  };

  const handlePreview = async () => {
    if (!content.trim()) {
      setError('请先粘贴内容后再预览');
      return;
    }
    setPreviewBusy(true);
    setError('');
    try {
      const res = await api.previewCaptions(videoId, {
        content,
        format: activeTab === 'youtube_transcript' ? 'auto' : format,
        language_code: languageCode,
      });
      setPreview(res);
    } catch (err) {
      setPreview(null);
      setError(err instanceof Error ? err.message : '预览解析失败');
    } finally {
      setPreviewBusy(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!content.trim()) {
      setError(
        activeTab === 'youtube_transcript'
          ? '请先从 YouTube「显示文字记录」复制并粘贴内容'
          : '请先选择字幕文件或粘贴字幕文本',
      );
      return;
    }
    if (
      trackLang === languageCode &&
      hasContent &&
      !confirm('重新导入原文会替换当前字幕（保留笔记与收藏并保留原始备份）。继续？')
    ) {
      return;
    }
    setBusy(true);
    setError('');
    try {
      let chosenFmt = activeTab === 'youtube_transcript' ? 'auto' : format;
      if (activeTab === 'youtube_transcript' && preview?.detected_format === 'plain') {
        chosenFmt = 'plain';
      }
      await api.importCaptions(videoId, {
        content,
        format: chosenFmt,
        track_lang: activeTab === 'youtube_transcript' ? languageCode : trackLang,
        replace_existing: (activeTab === 'youtube_transcript' ? languageCode : trackLang) === languageCode,
        semantic_segment: semanticSegment,
      });
      await onImported();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : '导入失败，请检查字幕格式');
    } finally {
      setBusy(false);
    }
  };

  const handleLocalAsrSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!asrFile) {
      setError('请先选择本地音频或视频文件');
      return;
    }
    if (hasContent && !confirm('本地语音转写完成后将替换当前原文字幕（笔记和收藏会保留）。继续？')) {
      return;
    }
    setAsrBusy(true);
    setError('');
    try {
      await api.transcribeLocalAudio(videoId, asrFile);
      await onImported();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : '启动本地语音转写失败');
    } finally {
      setAsrBusy(false);
    }
  };

  const langName = languageCode === 'es' ? '西班牙语' : languageCode === 'en' ? '英语' : '俄语';
  const isEnglish = languageCode === 'en';

  return (
    <dialog
      ref={(node) => {
        if (node && !node.open) node.showModal();
      }}
      onCancel={onClose}
      aria-modal="true"
      aria-label="导入字幕与文字记录"
      className="fixed inset-0 z-50 bg-black/45 flex items-center justify-center p-4"
    >
      <div
        className="w-full max-w-2xl rounded-lg border shadow-lg max-h-[90dvh] overflow-y-auto"
        style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
      >
        <div
          className="px-5 py-3.5 border-b flex items-center justify-between"
          style={{ borderColor: 'var(--border-subtle)' }}
        >
          <h3 className="font-medium text-base">导入{langName}字幕</h3>
          <button
            type="button"
            aria-label="关闭"
            onClick={onClose}
            className="p-1 cursor-pointer"
            style={{ color: 'var(--text-muted)' }}
          >
            <X size={18} />
          </button>
        </div>

        {/* Mode Tabs */}
        <StudioTabs label="字幕来源" index={['youtube_transcript', 'file', 'local_asr'].indexOf(activeTab)}>

          <button
            type="button"
            aria-pressed={activeTab === 'youtube_transcript'}
            onClick={() => {
              setActiveTab('youtube_transcript');
              setError('');
              setPreview(null);
            }}
            className="flex items-center gap-1.5 cursor-pointer font-medium"

          >
            <ClipboardPaste size={13} />
            粘贴文字记录
          </button>
          <button
            type="button"
            aria-pressed={activeTab === 'file'}
            onClick={() => {
              setActiveTab('file');
              setError('');
              setPreview(null);
            }}
            className="flex items-center gap-1.5 cursor-pointer font-medium"

          >
            <Upload size={13} />
            字幕文件
          </button>
          <button
            type="button"
            aria-pressed={activeTab === 'local_asr'}
            onClick={() => {
              setActiveTab('local_asr');
              setError('');
            }}
            className="flex items-center gap-1.5 cursor-pointer font-medium"

          >
            <FileAudio size={13} />
            本地转写
          </button>
        </StudioTabs>

        {activeTab === 'local_asr' ? (
          <form onSubmit={handleLocalAsrSubmit} className="p-5 space-y-4">
            <div
              className="p-3 rounded border text-xs space-y-1.5"
              style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)', color: 'var(--text-secondary)' }}
            >
              <div className="font-medium" style={{ color: 'var(--text-primary)' }}>
                本地离线语音转写状态（faster-whisper）
              </div>
              {asrCaps ? (
                <div className="flex flex-wrap gap-3">
                  <span>模块: {asrCaps.installed ? '已安装' : '未安装'}</span>
                  <span>设备: {asrCaps.device.toUpperCase()} ({asrCaps.compute_type})</span>
                  <span>模型: {asrCaps.model_size} ({asrCaps.model_cached ? '已缓存' : '首次使用时按需下载'})</span>
                  <span>CPU 核心: {asrCaps.cpu_count}</span>
                </div>
              ) : (
                <div>正在检测本地转写模块状态…</div>
              )}
              <p style={{ color: 'var(--text-muted)' }}>
                当在线视频无法自动拉取字幕时，可上传您拥有合法使用权的本地音频或视频文件（支持 MP3/M4A/WAV/MP4/WEBM/MKV），系统将在后台非阻塞转写为{langName}句子与词级时间戳，并支持随时取消。
              </p>
            </div>

            <div className="flex items-center gap-3">
              <label
                className="px-3.5 py-2 rounded border text-xs flex items-center gap-1.5 cursor-pointer hover:opacity-85"
                style={{ borderColor: 'var(--accent)', color: 'var(--accent)' }}
              >
                <FileAudio size={14} />
                选择本地音频 / 视频文件
                <input
                  type="file"
                  accept=".mp3,.m4a,.wav,.ogg,.flac,.aac,.opus,.mp4,.webm,.mkv,.mov"
                  className="hidden"
                  onChange={(e) => setAsrFile(e.target.files?.[0] || null)}
                />
              </label>
              <span className="text-xs truncate" style={{ color: 'var(--text-muted)' }}>
                {asrFile ? `${asrFile.name} (${(asrFile.size / (1024 * 1024)).toFixed(1)} MB)` : '尚未选择文件'}
              </span>
            </div>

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
                disabled={asrBusy || !asrFile || (asrCaps !== null && !asrCaps.installed)}
                className="px-4 py-1.5 rounded text-sm text-white cursor-pointer disabled:opacity-50"
                style={{ backgroundColor: 'var(--accent)' }}
              >
                {asrBusy ? '上传并启动转写中…' : '开始本地转写'}
              </button>
            </div>
          </form>
        ) : (
          <form onSubmit={handleSubmit} className="p-5 space-y-4">
            {activeTab === 'youtube_transcript' ? (
              <div
                className="p-3 rounded border text-xs space-y-1.5"
                style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)', color: 'var(--text-secondary)' }}
              >
                <div className="font-medium" style={{ color: 'var(--text-primary)' }}>
                  从 YouTube 直接复制粘贴文字记录（推荐离线兜底方案）
                </div>
                <ol className="list-decimal list-inside space-y-0.5">
                  <li>在 YouTube 视频简介区点击「显示文字记录」（Show transcript），确认已开启时间戳。</li>
                  <li>全选并复制文字记录内容（支持 <code>0:00</code>、<code>01:25</code>、<code>1:02:35</code> 分行或同行格式）。</li>
                  <li>粘贴到下方文本框，可先点击「解析预览」核对断句与时间顺序，再保存导入{languageCode === 'ru' ? '并自动接续翻译与重音' : '并自动接续翻译'}。</li>
                </ol>
                <div className="pt-1 flex items-center justify-between flex-wrap gap-2">
                  <label className="flex items-center gap-1.5 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={semanticSegment}
                      onChange={(e) => {
                        setSemanticSegment(e.target.checked);
                        setPreview(null);
                      }}
                    />
                    <span>导入时自动执行语义断句（保留原始 RawCue 可随时恢复）</span>
                  </label>
                  <button
                    type="button"
                    className="underline cursor-pointer"
                    style={{ color: 'var(--text-muted)' }}
                    onClick={() => setShowHelpers((v) => !v)}
                  >
                    {showHelpers ? '收起外部手动工具说明' : '外部手动下载辅助（可选）'}
                  </button>
                </div>
                {showHelpers && (
                  <div className="pt-1.5 border-t flex flex-wrap items-center gap-3" style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}>
                    <span>仅作手动参考，本平台不会自动将视频链接发送给第三方服务：</span>
                    <a href="https://downsub.com/" target="_blank" rel="noreferrer" className="underline inline-flex items-center gap-1">
                      DownSub <ExternalLink size={11} />
                    </a>
                    <a href="https://savesubs.com/" target="_blank" rel="noreferrer" className="underline inline-flex items-center gap-1">
                      SaveSubs <ExternalLink size={11} />
                    </a>
                  </div>
                )}
              </div>
            ) : (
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
                      {languageCode === 'es'
                        ? '西班牙语原文字幕 (ES · 生成句子与词形索引)'
                        : languageCode === 'en'
                          ? '英语原文字幕 (EN · 生成句子与词形索引)'
                          : '俄语原文字幕 (RU · 生成句子与词形索引)'}
                    </option>
                    <option value="zh">中文辅助字幕 (ZH · 按时间区间对齐)</option>
                    {!isEnglish && <option value="en">英文辅助字幕 (EN · 按时间区间对齐)</option>}
                  </select>
                </label>

                <label className="flex items-center gap-2">
                  <span style={{ color: 'var(--text-secondary)' }}>格式:</span>
                  <select
                    value={format}
                    onChange={(e) => {
                      setFormat(e.target.value as typeof format);
                      setPreview(null);
                    }}
                    className="px-2.5 py-1 rounded border"
                    style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
                  >
                    <option value="auto">自动识别</option>
                    <option value="srt">SRT</option>
                    <option value="vtt">WebVTT</option>
                    <option value="youtube_transcript">YouTube 文字记录</option>
                    <option value="timestamped">带时间戳文本 [00:12] ...</option>
                    <option value="plain">纯文本（无时间戳）</option>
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
            )}

            <textarea
              value={content}
              onChange={(e) => {
                setContent(e.target.value);
                setPreview(null);
              }}
              rows={9}
              placeholder={
                activeTab === 'youtube_transcript'
                  ? languageCode === 'es'
                    ? `0:00\n¡Hola a todos!\n\n0:03\nHoy vamos a hablar sobre la tecnología moderna.`
                    : languageCode === 'en'
                      ? `0:00\nHey everyone, welcome back to the podcast!\n\n0:04\nToday we're talking about music and storytelling.`
                      : `0:00\nВсем привет!\n\n0:03\nСегодня мы поговорим о том,\n\n0:06\nчто происходит в современном мире.`
                  : languageCode === 'en'
                    ? `粘贴 SRT / VTT 字幕内容，或带时间戳文本：\n1\n00:00:01,000 --> 00:00:04,500\nWelcome back to the podcast.`
                    : languageCode === 'es'
                      ? `粘贴 SRT / VTT 字幕内容，或带时间戳文本：\n1\n00:00:01,000 --> 00:00:04,500\nHola a todos, bienvenidos al episodio de hoy.`
                      : `粘贴 SRT / VTT 字幕内容，或带时间戳文本：\n1\n00:00:01,000 --> 00:00:04,500\nЯ познакомился с интересным человеком.`
              }
              className="w-full p-3 rounded border text-sm font-mono outline-none resize-y"
              style={{
                backgroundColor: 'var(--bg-page)',
                borderColor: 'var(--border-subtle)',
                color: 'var(--text-primary)',
              }}
            />

            {/* Parsed Preview Panel */}
            {preview && (
              <div
                className="p-3 rounded border text-xs space-y-2"
                style={{ backgroundColor: 'var(--bg-page)', borderColor: 'var(--border-subtle)' }}
              >
                <div className="flex flex-wrap items-center gap-2 font-medium">
                  <CheckCircle2 size={14} style={{ color: 'var(--accent)' }} />
                  <span>识别格式：{FORMAT_LABELS[preview.detected_format] || preview.detected_format}</span>
                  <span>· 原始条目 {preview.cue_count} 条</span>
                  <span>· 断句后 {preview.sentence_count} 句</span>
                  {preview.inferred_end_times && preview.has_timestamps && (
                    <span className="px-1.5 py-0.5 rounded" style={{ backgroundColor: 'var(--accent-soft)', color: 'var(--accent)' }}>
                      结束时间已推算标注
                    </span>
                  )}
                </div>

                {preview.warnings.length > 0 && (
                  <div className="space-y-1 text-amber-500">
                    {preview.warnings.map((w, i) => (
                      <div key={i} className="flex items-start gap-1.5">
                        <AlertTriangle size={13} className="shrink-0 mt-0.5" />
                        <span>{w}</span>
                      </div>
                    ))}
                  </div>
                )}

                <div className="max-h-36 overflow-y-auto space-y-1 pt-1 border-t" style={{ borderColor: 'var(--border-subtle)' }}>
                  {(semanticSegment && preview.has_timestamps ? preview.sample_sentences : preview.sample_cues).map((item, idx) => (
                    <div key={idx} className="flex gap-2">
                      <span className="font-mono shrink-0" style={{ color: 'var(--text-muted)' }}>
                        {preview.has_timestamps ? `${formatMs(item.start_ms)}–${formatMs(item.end_ms)}` : '无时间轴'}
                      </span>
                      <span className="truncate">{item.text}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
              {isEnglish
                ? '注：原始字幕将独立保留在 RawCue 中；导入中文辅助轨道时会按毫秒时间区间重叠度自动对齐，不假设行数相同。'
                : '注：原始字幕将独立保留在 RawCue 中；导入中文/英文轨道时会按毫秒时间区间重叠度自动对齐，不假设各语种行数相同。'}
            </p>

            {error && <p className="text-xs text-red-600 dark:text-red-400">{error}</p>}

            <div className="flex justify-between items-center gap-2 pt-2">
              <button
                type="button"
                disabled={previewBusy || !content.trim()}
                onClick={() => void handlePreview()}
                className="px-3.5 py-1.5 rounded border text-sm cursor-pointer disabled:opacity-50"
                style={{ borderColor: 'var(--accent)', color: 'var(--accent)' }}
              >
                {previewBusy ? '解析中…' : '解析预览'}
              </button>

              <div className="flex items-center gap-2">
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
                  {busy ? '解析导入中...' : activeTab === 'youtube_transcript' ? '确认导入文字记录' : '确认导入'}
                </button>
              </div>
            </div>
          </form>
        )}
      </div>
    </dialog>
  );
};
