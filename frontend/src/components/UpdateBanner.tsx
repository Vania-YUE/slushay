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
const UPDATE_SYNC_CHANNEL = 'slushay-app-update';

export interface RestartingFeedback {
  progress: number;
  message: string;
}

export function formatUpdateSize(bytes?: number | null): string {
  if (!bytes || !Number.isFinite(bytes) || bytes <= 0) return '';
  if (bytes < 1024 * 1024) {
    return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  }
  const mb = bytes / (1024 * 1024);
  return mb >= 100 ? `${Math.round(mb)} MB` : `${mb.toFixed(1)} MB`;
}

export function computeRestartingFeedback(
  elapsedMs: number,
  serverOffline: boolean,
  baseProgress: number,
  targetVersion: string,
  updateKind?: 'patch' | 'full' | '',
): RestartingFeedback {
  const version = targetVersion ? `v${targetVersion}` : '新版本';
  const stage = serverOffline
    ? (updateKind === 'patch' ? '正在重启' : '正在安装并重启')
    : '正在准备安装';
  return {
    progress: baseProgress,
    message: `${stage} ${version} · 已等待 ${Math.floor(Math.max(0, elapsedMs) / 1000)} 秒`,
  };
}

function normalizeVer(raw?: string | null): string {
  return (raw || '').trim().replace(/^v/i, '');
}

export function getUpdatePillLabel(
  status: AppUpdateStatus,
  busy: boolean,
  compact: boolean,
): string {
  const isActive = ACTIVE_STATES.has(status.state);
  if (status.state === 'ready') return '更新已就绪';
  if (status.state === 'done') return '重启以更新';
  if (status.state === 'restarting') {
    return status.progress >= 100 ? '正在刷新…' : '正在重启…';
  }
  if (status.state === 'installing') return '准备安装…';
  if (status.state === 'verifying') return '校验中…';
  if (isActive) return `更新中 ${status.progress}%`;
  if (busy) return '启动更新…';
  if (!compact && status.can_auto_update) return `更新至 v${status.latest_version}`;
  return `更新 v${status.latest_version}`;
}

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
  const statusRef = useRef<AppUpdateStatus | null>(status);
  const tabIdRef = useRef<string>(`tab-${Math.random().toString(36).slice(2, 10)}`);
  statusRef.current = status;

  // Synchronize any other open Slushay tabs once an in-place upgrade completes so no stale tab lingers
  useEffect(() => {
    if (typeof BroadcastChannel === 'undefined') return;
    const ch = new BroadcastChannel(UPDATE_SYNC_CHANNEL);
    ch.onmessage = (ev: MessageEvent<{ type?: string; senderId?: string }>) => {
      if (ev.data?.type !== 'upgraded' || ev.data.senderId === tabIdRef.current) return;
      try {
        window.close();
      } catch {
        // Browsers block script-closing user-opened tabs; reload in place so no stale version stays open.
      }
      window.setTimeout(() => {
        if (!window.closed) {
          window.location.reload();
        }
      }, 120);
    };
    return () => ch.close();
  }, []);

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

  // Wait for silent (/VERYSILENT) upgrade to replace files & relaunch backend (--no-browser), then reload this tab in place
  useEffect(() => {
    if (!isRestarting) return;
    let cancelled = false;
    const startedAt = Date.now();
    let wentOffline = false;
    let checking = false;
    let lastBackendCheckAt = 0;

    const pushProgress = (nextProgress: number, nextMessage: string) => {
      const curr = statusRef.current;
      if (!curr || curr.state !== 'restarting') return;
      if (curr.progress === nextProgress && curr.message === nextMessage) return;
      onStatusChange({
        ...curr,
        progress: Math.max(curr.progress, nextProgress),
        message: nextMessage,
      });
    };

    const failWithMessage = (msg: string) => {
      const curr = statusRef.current;
      if (curr && curr.state === 'restarting') {
        onStatusChange({
          ...curr,
          state: 'error',
          progress: 0,
          message: '',
          error: msg,
        });
      } else {
        setLocalError(msg);
      }
    };

    const timer = window.setInterval(async () => {
      if (cancelled) return;
      if (checking) return;
      const now = Date.now();
      const elapsed = now - startedAt;
      if (elapsed > 300000) {
        window.clearInterval(timer);
        failWithMessage('暂未确认新版启动，请从桌面打开 Слушай 并检查版本。');
        return;
      }
      try {
        checking = true;
        const res = await fetch(resolveApiUrl('/api/health'), {
          cache: 'no-store',
          signal: AbortSignal.timeout(900),
        });
        if (!res.ok || cancelled) return;
        const data = (await res.json()) as { status?: string; version?: string };
        const upgraded = Boolean(
          targetVersion && normalizeVer(data.version) === normalizeVer(targetVersion),
        );
        if (!cancelled && data.status === 'ok' && upgraded) {
          setReloading(true);
          pushProgress(100, `已升级至 v${targetVersion}，正在原地刷新…`);
          window.clearInterval(timer);
          try {
            if (typeof BroadcastChannel !== 'undefined') {
              const ch = new BroadcastChannel(UPDATE_SYNC_CHANNEL);
              ch.postMessage({ type: 'upgraded', version: targetVersion, senderId: tabIdRef.current });
              ch.close();
            }
          } catch {
            // ignore channel errors
          }
          window.location.reload();
          return;
        }
        if (wentOffline && data.status === 'ok' && normalizeVer(data.version) === normalizeVer(statusRef.current?.current_version)) {
          const check = await api.getAppUpdate(false);
          if (cancelled) return;
          if (check.state === 'idle') {
            window.clearInterval(timer);
            failWithMessage('新版未启动，当前仍为旧版，请重试。');
            return;
          }
          wentOffline = false;
        }
        // Old server is still responding: periodically check if the installer exited early with an error
        if (elapsed >= 2500 && now - lastBackendCheckAt >= 3500) {
          lastBackendCheckAt = now;
          try {
            const backendState = await api.getAppUpdate(false);
            if (cancelled) return;
            if (backendState.state === 'error') {
              window.clearInterval(timer);
              onStatusChange(backendState);
              return;
            }
          } catch {
            // ignore transient errors while installer stops the old server
          }
        }
        // Old server still shutting down while Inno Setup or patch applier unpacks in background
        const fb = computeRestartingFeedback(
          elapsed,
          false,
          statusRef.current?.progress ?? 92,
          targetVersion,
          statusRef.current?.update_kind,
        );
        pushProgress(fb.progress, fb.message);
      } catch {
        // Expected while /VERYSILENT or patch applier replaces files and starts the new backend
        if (cancelled) return;
        wentOffline = true;
        const fb = computeRestartingFeedback(
          elapsed,
          true,
          statusRef.current?.progress ?? 96,
          targetVersion,
          statusRef.current?.update_kind,
        );
        pushProgress(fb.progress, fb.message);
      } finally {
        checking = false;
      }
    }, 300);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [isRestarting, targetVersion, onStatusChange]);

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
      const next = await api.applyAppUpdate(status.state === 'ready');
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
  const sizeLabel = formatUpdateSize(status.asset_size);
  const patchTag = status.update_kind === 'patch' && sizeLabel ? `增量更新 ${sizeLabel}` : '';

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
                : isActive || status.state === 'ready'
                  ? status.message || '正在下载并准备安装更新…'
                  : !status.can_auto_update && status.message
                    ? status.message
                    : highlight
                      ? `当前 v${status.current_version}${patchTag ? ` · ${patchTag}` : ''} · ${highlight}`
                      : patchTag
                        ? `发现新版本 v${status.latest_version}（当前 v${status.current_version} · ${patchTag}），建议立即更新`
                        : `发现新版本 v${status.latest_version}（当前 v${status.current_version}），建议立即更新`}
          </span>
        </div>

        {status.state === 'downloading' && !reloading && (
          <div className="update-topbar-progress" aria-live="polite">
            <div className="update-topbar-track">
              <div
                className="update-topbar-fill"
                style={{ width: `${status.progress}%` }}
              />
            </div>
            <span className="update-topbar-pct">{status.progress}%</span>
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
              {status.state === 'ready' ? (
                <>
                  <button type="button" className="update-blue-pill" disabled={busy} onClick={() => void handleApply()}>
                    <RefreshCw size={13} />立即重启
                  </button>
                  <button type="button" className="update-topbar-ghost" disabled={busy} onClick={onDismissSession}>
                    稍后重启
                  </button>
                </>
              ) : status.state === 'done' ? (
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
                  <span>{errMsg ? '重试更新' : status.install_mode === 'windows_installer' ? '后台下载' : '立即更新'}</span>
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

              {status.release_url && status.can_auto_update && status.state !== 'done' && status.state !== 'ready' && (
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

              {status.state !== 'done' && status.state !== 'ready' && (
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
    if (isActive || busy || status.state === 'ready') return;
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

  const label = getUpdatePillLabel(status, busy, compact);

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
        status.state === 'ready' ? '查看已就绪的更新' : isDone
          ? `重启以更新至 v${targetVersion}`
          : `一键更新至 v${status.latest_version}`
      }
      data-tip={
        status.state === 'ready' ? '查看已就绪的更新' : isDone
          ? `新版本 v${targetVersion} 已就绪，点击立即刷新重启`
          : `发现新版本 v${status.latest_version}（当前 v${status.current_version}），点击立即更新`
      }
      onClick={() => void handleClick()}
    >
      {status.state === 'downloading' && (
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
