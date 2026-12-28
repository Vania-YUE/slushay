import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { ArrowRight, CheckCircle2, ExternalLink, Loader2, RefreshCw, X } from 'lucide-react';
import { api } from '../api/client';
import { resolveApiUrl } from '../api/session';
import type { AppUpdateStatus } from '../types';
import './update-banner.css';

interface UpdateBannerProps {
  status: AppUpdateStatus | null;
  dismissed?: boolean;
  onStatusChange: (next: AppUpdateStatus) => void;
  onDismissSession: () => void;
}

export interface UpdateHeaderPillProps {
  status: AppUpdateStatus | null;
  onStatusChange: (next: AppUpdateStatus) => void;
  onRevealBanner?: () => void;
  compact?: boolean;
}

const ACTIVE_STATES = new Set(['downloading', 'verifying', 'installing', 'restarting']);

function extractReleaseHighlight(notes: string): string {
  if (!notes) return '';
  const lines = notes
    .split(/\r?\n/)
    .map((line) => line.replace(/^[\s#>*\-•]+/, '').trim())
    .filter((line) => line.length >= 4 && !/^sha256/i.test(line) && !/^https?:\/\//i.test(line));
  return lines[0] || '';
}

export function isUpdateVisible(status: AppUpdateStatus | null): boolean {
  if (!status) return false;
  const isActive = ACTIVE_STATES.has(status.state);
  return (status.update_available && !status.ignored) || isActive || status.state === 'done';
}

export const UpdateBanner: React.FC<UpdateBannerProps> = ({
  status,
  dismissed = false,
  onStatusChange,
  onDismissSession,
}) => {
  const [busy, setBusy] = useState(false);
  const [reloading, setReloading] = useState(false);
  const [localError, setLocalError] = useState('');
  const barRef = useRef<HTMLElement | null>(null);

  const isActive = Boolean(status && ACTIVE_STATES.has(status.state));
  const isRestarting = status?.state === 'restarting';
  const targetVersion = status?.target_version || status?.latest_version || '';
  const shouldShow = Boolean(
    status &&
      (((status.update_available && !status.ignored) && !dismissed) ||
        isActive ||
        status.state === 'done' ||
        reloading),
  );

  // Poll backend progress while downloading / verifying / installing (stays active even if banner was dismissed)
  useEffect(() => {
    if (!status || !ACTIVE_STATES.has(status.state) || status.state === 'restarting') return;
    const timer = window.setInterval(() => {
      api
        .getAppUpdate(false)
        .then((next) => {
          if (status.target_version && next.current_version === status.target_version &&
              status.current_version !== next.current_version) {
            window.location.reload();
            return;
          }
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
    if (!isRestarting) return;
    let cancelled = false;
    const startedAt = Date.now();
    const timer = window.setInterval(async () => {
      if (cancelled) return;
      if (Date.now() - startedAt > 300000) {
        window.clearInterval(timer);
        setLocalError('暂未确认新版启动，请从桌面打开 Слушай 并检查版本。');
        return;
      }
      try {
        const res = await fetch(resolveApiUrl('/api/health'), { cache: 'no-store' });
        if (!res.ok || cancelled) return;
        const data = (await res.json()) as { status?: string; version?: string };
        const upgraded = Boolean(targetVersion && data.version === targetVersion);
        if (!cancelled && data.status === 'ok' && upgraded) {
          setReloading(true);
          window.clearInterval(timer);
          window.setTimeout(() => window.location.reload(), 600);
        }
      } catch {
        // Expected while the installer replaces the backend.
      }
    }, 1200);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [isRestarting, targetVersion]);

  // Keep --update-topbar-h synced so fixed sidebar rail and 100dvh workbench never overlap or clip
  useLayoutEffect(() => {
    const root = document.documentElement;
    if (!shouldShow || !barRef.current) {
      root.style.removeProperty('--update-topbar-h');
      return;
    }
    const el = barRef.current;
    const syncHeight = () => {
      const h = Math.ceil(el.getBoundingClientRect().height);
      if (h > 0) root.style.setProperty('--update-topbar-h', `${h}px`);
    };
    syncHeight();
    if (typeof ResizeObserver !== 'undefined') {
      const ro = new ResizeObserver(syncHeight);
      ro.observe(el);
      return () => {
        ro.disconnect();
        root.style.removeProperty('--update-topbar-h');
      };
    }
    return () => {
      root.style.removeProperty('--update-topbar-h');
    };
  }, [shouldShow]);

  if (!status || !shouldShow) return null;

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
  const highlight = extractReleaseHighlight(status.release_notes);

  return (
    <aside
      ref={barRef}
      className="update-topbar"
      role="region"
      aria-label="应用更新通知栏"
      data-state={status.state}
    >
      <div className="update-topbar-inner">
        <div className="update-topbar-lead">
          {status.state === 'done' || reloading ? (
            <span className="update-topbar-done-icon" aria-hidden="true">
              <CheckCircle2 size={15} />
            </span>
          ) : (
            <span className="update-topbar-dot" aria-hidden="true" />
          )}

          <span className="update-topbar-badge">
            {reloading || status.state === 'done'
              ? `v${targetVersion}`
              : `新版本 v${status.latest_version}`}
          </span>

          <span className="update-topbar-text">
            {reloading
              ? `已升级至 v${targetVersion}，正在自动刷新页面…`
              : status.state === 'done'
                ? status.message || `新版本 v${targetVersion} 已准备就绪，重启页面即可生效`
                : isActive
                  ? status.message || '正在下载并准备安装更新…'
                  : highlight
                    ? `当前 v${status.current_version} · ${highlight}`
                    : `发现新版本 v${status.latest_version}（当前 v${status.current_version}），建议立即更新`}
          </span>
        </div>

        {(isActive || reloading) && (
          <div className="update-topbar-progress" aria-live="polite">
            <div className="update-topbar-track">
              <div
                className="update-topbar-fill"
                style={{ width: `${reloading ? 100 : Math.max(6, status.progress)}%` }}
              />
            </div>
            <span className="update-topbar-pct">{reloading ? '100%' : `${status.progress}%`}</span>
          </div>
        )}

        {errMsg && (
          <span className="update-topbar-error" role="alert">
            {errMsg}
          </span>
        )}

        <div className="update-topbar-actions">
          {!isActive && !reloading && (
            <>
              {status.state === 'done' ? (
                <button
                  type="button"
                  className="update-blue-pill"
                  onClick={() => window.location.reload()}
                >
                  <RefreshCw size={13} />
                  <span>重启以更新</span>
                  <ArrowRight size={14} aria-hidden="true" />
                </button>
              ) : status.can_auto_update ? (
                <button
                  type="button"
                  className="update-blue-pill"
                  disabled={busy}
                  onClick={() => void handleApply()}
                >
                  {busy ? (
                    <Loader2 size={13} className="update-spin" />
                  ) : null}
                  <span>{errMsg ? '重试更新' : '立即更新'}</span>
                  <ArrowRight size={14} aria-hidden="true" />
                </button>
              ) : (
                <a
                  href={status.release_url}
                  target="_blank"
                  rel="noreferrer"
                  className="update-blue-pill"
                >
                  <span>下载更新</span>
                  <ArrowRight size={14} aria-hidden="true" />
                </a>
              )}

              {status.release_url && status.can_auto_update && status.state !== 'done' && (
                <a
                  href={status.release_url}
                  target="_blank"
                  rel="noreferrer"
                  className="update-topbar-link"
                >
                  <span>详情</span>
                  <ExternalLink size={11} />
                </a>
              )}

              {status.state !== 'done' && (
                <button
                  type="button"
                  className="update-topbar-ghost"
                  disabled={busy}
                  onClick={() => void handleIgnore()}
                >
                  忽略
                </button>
              )}

              <button
                type="button"
                className="update-topbar-close"
                aria-label="收起顶部更新通知栏"
                title="收起通知栏（顶栏更新按钮仍保留）"
                onClick={onDismissSession}
              >
                <X size={15} />
              </button>
            </>
          )}
        </div>
      </div>
    </aside>
  );
};

export const UpdateHeaderPill: React.FC<UpdateHeaderPillProps> = ({
  status,
  onStatusChange,
  onRevealBanner,
  compact = false,
}) => {
  const [busy, setBusy] = useState(false);

  if (!isUpdateVisible(status) || !status) return null;

  const isActive = ACTIVE_STATES.has(status.state);
  const targetVersion = status.target_version || status.latest_version || '';

  const handleClick = async () => {
    onRevealBanner?.();
    if (status.state === 'done') {
      window.location.reload();
      return;
    }
    if (isActive || busy) return;
    if (!status.can_auto_update) return;
    setBusy(true);
    try {
      const next = await api.applyAppUpdate();
      onStatusChange(next);
    } catch {
      // Error surfaces in top notification bar once revealed
    } finally {
      setBusy(false);
    }
  };

  if (!isActive && status.state !== 'done' && !status.can_auto_update && status.release_url) {
    return (
      <a
        href={status.release_url}
        target="_blank"
        rel="noreferrer"
        className={`update-header-pill${compact ? ' is-compact' : ''}`}
        aria-label={`更新到新版本 v${status.latest_version}`}
        data-tip={`发现新版本 v${status.latest_version}（当前 v${status.current_version}），点击前往下载`}
      >
        <span className="update-header-dot" aria-hidden="true" />
        <span>{`更新 v${status.latest_version}`}</span>
        <ArrowRight size={13} aria-hidden="true" />
      </a>
    );
  }

  let label = `更新 v${status.latest_version}`;
  if (status.state === 'done') {
    label = '重启以更新';
  } else if (status.state === 'restarting') {
    label = '正在重启…';
  } else if (isActive) {
    label = `更新中 ${status.progress}%`;
  } else if (busy) {
    label = '启动更新…';
  } else if (!compact && status.can_auto_update) {
    label = `更新至 v${status.latest_version}`;
  }

  const isDone = status.state === 'done';
  const pillClass = [
    'update-header-pill',
    compact ? 'is-compact' : '',
    isActive || busy ? 'is-active' : '',
    isDone ? 'is-done' : '',
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <button
      type="button"
      className={pillClass}
      disabled={busy}
      aria-label={
        isDone
          ? `重启以更新至 v${targetVersion}`
          : `一键更新至 v${status.latest_version}`
      }
      data-tip={
        isDone
          ? `新版本 v${targetVersion} 已就绪，点击立即刷新重启`
          : `发现新版本 v${status.latest_version}（当前 v${status.current_version}），点击立即更新`
      }
      onClick={() => void handleClick()}
    >
      {isActive && (
        <span
          className="update-header-pill-fill"
          style={{ width: `${Math.min(100, Math.max(4, status.progress))}%` }}
          aria-hidden="true"
        />
      )}
      {isActive || busy ? (
        <Loader2 size={13} className="update-spin" aria-hidden="true" />
      ) : isDone ? (
        <RefreshCw size={12} aria-hidden="true" />
      ) : (
        <span className="update-header-dot" aria-hidden="true" />
      )}
      <span>{label}</span>
      {!isActive && !busy && !isDone && <ArrowRight size={13} aria-hidden="true" />}
    </button>
  );
};
