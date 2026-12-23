import React, { useEffect, useRef, useState } from 'react';
import { Check, CloudUpload, Trash2, X } from 'lucide-react';
import { api } from '../api/client';
import type { CatalogTopic, CefrLevel, VideoItem } from '../types';

interface CatalogPublishModalProps {
  video: VideoItem;
  topics: CatalogTopic[];
  onClose: () => void;
  onUpdated: () => Promise<void> | void;
}

const CEFR_LEVELS: Array<{ value: CefrLevel; label: string }> = [
  { value: '', label: '不限级别' },
  { value: 'A1', label: 'A1 入门' },
  { value: 'A2', label: 'A2 基础' },
  { value: 'B1', label: 'B1 中级' },
  { value: 'B2', label: 'B2 中高级' },
  { value: 'C1', label: 'C1 高级' },
];

export const CatalogPublishModal: React.FC<CatalogPublishModalProps> = ({
  video,
  topics,
  onClose,
  onUpdated,
}) => {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const langTopics = topics.filter((t) => t.language_code === video.language_code);
  const [topicSlug, setTopicSlug] = useState(
    video.topic_slug || langTopics[0]?.slug || 'daily',
  );
  const [cefrLevel, setCefrLevel] = useState<CefrLevel>(video.cefr_level || 'B1');
  const [catalogOrder, setCatalogOrder] = useState<number>(video.catalog_order || 0);
  const [includeVideo, setIncludeVideo] = useState<boolean>(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [statusMsg, setStatusMsg] = useState('');

  const isPublished = video.visibility === 'catalog';

  useEffect(() => {
    const node = dialogRef.current;
    if (!node) return;
    if (!node.open) node.showModal();
    return () => {
      if (node.open) node.close();
    };
  }, []);

  const handlePublish = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    setStatusMsg('');
    try {
      const res = await api.publishCatalogLesson(video.id, {
        topic_slug: topicSlug,
        cefr_level: cefrLevel,
        catalog_order: catalogOrder,
        include_video: includeVideo,
        sync: false,
      });
      setStatusMsg(
        res?.status === 'queued'
          ? '已发布到精选库，音视频转码与上传将在后台完成'
          : '已发布到精选库',
      );
      await onUpdated();
      window.setTimeout(() => onClose(), 700);
    } catch (err) {
      setError(err instanceof Error ? err.message : '发布失败，请检查配置');
    } finally {
      setBusy(false);
    }
  };

  const handleUnpublish = async (deleteMedia: boolean) => {
    if (busy) return;
    setBusy(true);
    setError('');
    setStatusMsg('');
    try {
      await api.unpublishCatalogLesson(video.id, deleteMedia);
      setStatusMsg('已从精选库下架');
      await onUpdated();
      window.setTimeout(() => onClose(), 500);
    } catch (err) {
      setError(err instanceof Error ? err.message : '下架失败');
    } finally {
      setBusy(false);
    }
  };

  return (
    <dialog
      ref={dialogRef}
      className="publish-modal"
      aria-label="发布到精选库"
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) onClose();
      }}
      onClick={(e) => {
        if (e.target === dialogRef.current && !busy) onClose();
      }}
    >
      <div className="publish-modal-panel">
        <header className="publish-modal-head">
          <h3>
            <CloudUpload size={18} />
            {isPublished ? '管理精选课' : '发布到精选库'}
          </h3>
          <button type="button" aria-label="关闭窗口" disabled={busy} onClick={onClose}>
            <X size={18} />
          </button>
        </header>

        <p className="publish-lesson-title" title={video.title}>
          {video.title}
        </p>

        <form className="publish-form" onSubmit={handlePublish}>
          <label>
            <span>主题模块</span>
            <select
              aria-label="精选主题模块"
              value={topicSlug}
              onChange={(e) => setTopicSlug(e.target.value)}
              disabled={busy}
            >
              {langTopics.length > 0 ? (
                langTopics.map((t) => (
                  <option key={t.slug} value={t.slug}>
                    {t.name}
                  </option>
                ))
              ) : (
                <option value="daily">日常对话</option>
              )}
            </select>
          </label>

          <div className="publish-row">
            <label>
              <span>CEFR 难度</span>
              <select
                aria-label="CEFR 难度"
                value={cefrLevel}
                onChange={(e) => setCefrLevel(e.target.value as CefrLevel)}
                disabled={busy}
              >
                {CEFR_LEVELS.map((lv) => (
                  <option key={lv.value || 'none'} value={lv.value}>
                    {lv.label}
                  </option>
                ))}
              </select>
            </label>

            <label>
              <span>排序权重</span>
              <input
                type="number"
                aria-label="排序权重"
                value={catalogOrder}
                onChange={(e) => setCatalogOrder(Number(e.target.value) || 0)}
                disabled={busy}
              />
            </label>
          </div>

          <label className="publish-checkbox">
            <input
              type="checkbox"
              checked={includeVideo}
              onChange={(e) => setIncludeVideo(e.target.checked)}
              disabled={busy}
            />
            <span>同时转码 720p faststart MP4 视频与省流 M4A 音频并上传对象存储</span>
          </label>

          {error && (
            <p role="alert" className="publish-error">
              {error}
            </p>
          )}
          {statusMsg && (
            <p role="status" className="publish-ok">
              <Check size={15} />
              {statusMsg}
            </p>
          )}

          <div className="publish-actions">
            {isPublished && (
              <button
                type="button"
                className="publish-danger"
                disabled={busy}
                onClick={() => void handleUnpublish(false)}
              >
                <Trash2 size={15} />
                下架精选
              </button>
            )}
            <button type="submit" className="publish-submit" disabled={busy} aria-busy={busy}>
              <CloudUpload size={15} />
              {busy ? '处理中…' : isPublished ? '更新精选设置' : '确认发布'}
            </button>
          </div>
        </form>
      </div>
    </dialog>
  );
};
