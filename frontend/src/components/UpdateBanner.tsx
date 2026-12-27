import React, { useEffect, useRef, useState } from 'react';
import { ArrowUpCircle, CheckCircle2, ExternalLink, RefreshCw, X } from 'lucide-react';
import { api } from '../api/client';
import { resolveApiUrl } from '../api/session';
import type { AppUpdateStatus } from '../types';
import './update-banner.css';

interface UpdateBannerProps {
  status: AppUpdateStatus | null;
  onStatusChange: (next: AppUpdateStatus) => void;
  onDismissSession: () => void;
}

const ACTIVE_STATES = new Set(['downloading', 'verifying', 'installing', 'restarting']);

export const UpdateBanner: React.FC<UpdateBannerProps> = ({
  status,
  onStatusChange,
  onDismissSession,
}) => {
  const [busy, setBusy] = useState(false);
  const [reloading, setReloading] = useState(false);
  const [localError, setLocalError] = useState('');
  const sawDisconnectRef = useRef(false);

  const isActive = Boolean(status && ACTIVE_STATES.has(status.state));
  const isRestarting = status?.state === 'restarting';
  const targetVersion = status?.target_version || status?.latest_version || '';

  // Poll backend progress while downloading / verifying / installing
  useEffect(() => {
    if (!status || !ACTIVE_STATES.has(status.state) || status.state === 'restarting') return;
    const timer = window.setInterval(() => {
      api
        .getAppUpdate(false)
        .then((next) => {
          onStatusChange(next);
        })
        .catch(() => {
          // Installer may already be stopping the old backend; let restart watcher handle it
        });
    }, 900);
    return () => window.clearInterval(timer);
  }, [status?.state, onStatusChange]);

  // Wait for silent upgrade to stop old server & bring up the new version, then reload cleanly
  useEffect(() => {
    if (!isRestarting) {
      sawDisconnectRef.current = false;
      return;
    }
    let cancelled = false;
    const startedAt = Date.now();
    const timer = window.setInterval(async () => {
      if (cancelled) return;
      try {
        const res = await fetch(resolveApiUrl('/api/health'), { cache: 'no-store' });
        if (!res.ok) {
          sawDisconnectRef.current = true;
          return;
        }
        const data = (await res.json()) as { status?: string; version?: string };
        const upgraded = Boolean(targetVersion && data.version === targetVersion);
        const reconnected = sawDisconnectRef.current && Date.now() - startedAt > 3000;
        if (data.status === 'ok' && (upgraded || reconnected)) {
          setReloading(true);
          window.clearInterval(timer);
          window.setTimeout(() => window.location.reload(), 600);
        }
      } catch {
        sawDisconnectRef.current = true;
      }
    }, 1200);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [isRestarting, targetVersion]);

  if (!status) return null;
  const shouldShow = (status.update_available && !status.ignored) || isActive || status.state === 'done';
  if (!shouldShow) return null;

  const handleApply = async () => {
    setLocalError('');
    setBusy(true);
    try {
      const next = await api.applyAppUpdate();
      onStatusChange(next);
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : '启动更新失败，请稍后重试');
    } finally {
      setBusy(false);
    }
  };

  const handleIgnore = async () => {
    setLocalError('');
    setBusy(true);
    try {
      const next = await api.ignoreAppUpdate(status.latest_version);
      onStatusChange(next);
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : '保存忽略状态失败');
    } finally {
      setBusy(false);
    }
  };

  const errMsg = localError || status.error;

  return (
    <aside className="update-toast" role="region" aria-label="应用更新通知">
      <div className="update-toast-head">
        <div className="update-toast-title-wrap">
          <span className="update-toast-icon" aria-hidden="true">
            {status.state === 'done' || reloading ? <CheckCircle2 size={15} /> : <ArrowUpCircle size={15} />}
          </span>
          <span className="update-toast-title">
            {reloading
              ? `已升级至 v${targetVersion}`
              : status.state === 'done'
                ? `更新已就绪 v${targetVersion}`
                : `发现新版本 v${status.latest_version}`}
          </span>
          <span className="update-toast-current">当前 v{status.current_version}</span>
        </div>
        {!isActive && (
          <button
            type="button"
            className="update-toast-close"
            aria-label="暂时关闭更新提示"
            onClick={onDismissSession}
          >
            <X size={15} />
          </button>
        )}
      </div>

      {!isActive && status.state !== 'done' && status.release_notes && (
        <p className="update-toast-notes">{status.release_notes}</p>
      )}

      {(isActive || reloading) && (
        <div className="update-toast-progress" aria-live="polite">
          <div className="update-toast-bar-track">
            <div
              className="update-toast-bar-fill"
              style={{ width: `${reloading ? 100 : Math.max(4, status.progress)}%` }}
            />
          </div>
          <div className="update-toast-status">
            <span>{reloading ? '新版本已启动，正在自动刷新页面…' : status.message || '正在准备更新…'}</span>
            <span>{reloading ? '100%' : `${status.progress}%`}</span>
          </div>
        </div>
      )}

      {status.state === 'done' && status.message && (
        <div className="update-toast-status" aria-live="polite">
          <span>{status.message}</span>
        </div>
      )}

      {errMsg && (
        <p className="update-toast-error" role="alert">
          {errMsg}
        </p>
      )}

      {!isActive && !reloading && (
        <div className="update-toast-actions">
          {status.state === 'done' ? (
            <button
              type="button"
              className="update-toast-primary"
              onClick={() => window.location.reload()}
            >
              <RefreshCw size={13} />
              刷新页面
            </button>
          ) : status.can_auto_update ? (
            <button
              type="button"
              className="update-toast-primary"
              disabled={busy}
              onClick={() => void handleApply()}
            >
              {errMsg ? '重试更新' : '现在更新'}
            </button>
          ) : (
            <a
              href={status.release_url}
              target="_blank"
              rel="noreferrer"
              className="update-toast-primary"
            >
              查看新版本
              <ExternalLink size={12} />
            </a>
          )}

          {status.state !== 'done' && (
            <button
              type="button"
              className="update-toast-secondary"
              disabled={busy}
              onClick={() => void handleIgnore()}
            >
              忽略此版本
            </button>
          )}

          {status.release_url && status.can_auto_update && (
            <a
              href={status.release_url}
              target="_blank"
              rel="noreferrer"
              className="update-toast-link"
            >
              更新详情
              <ExternalLink size={11} />
            </a>
          )}
        </div>
      )}
    </aside>
  );
};
