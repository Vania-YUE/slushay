import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { CheckCircle2, ChevronDown, ExternalLink, QrCode, RefreshCw, Smartphone } from 'lucide-react';
import { encode } from 'uqr';
import { api } from '../api/client';
import type {
  BilibiliQrStatus,
  BilibiliSettingsResponse,
  SystemReadinessStatus,
} from '../types';
import './readiness-banner.css';

interface BilibiliLoginPanelProps {
  settings: BilibiliSettingsResponse | null;
  autoStartQr?: boolean;
  compact?: boolean;
  showClear?: boolean;
  onManageInSettings?: () => void;
  onSettingsChange?: (next: BilibiliSettingsResponse) => void;
  onReadinessChange?: (next: SystemReadinessStatus) => void;
  onConnected?: (settings: BilibiliSettingsResponse) => void;
}

export function buildQrSvgPath(data: boolean[][]): string {
  let d = '';
  for (let y = 0; y < data.length; y++) {
    const row = data[y];
    for (let x = 0; x < row.length; x++) {
      if (row[x]) {
        d += `M${x},${y}h1v1h-1z`;
      }
    }
  }
  return d;
}

export const BilibiliLoginPanel: React.FC<BilibiliLoginPanelProps> = ({
  settings,
  autoStartQr = false,
  compact = false,
  showClear = false,
  onManageInSettings,
  onSettingsChange,
  onReadinessChange,
  onConnected,
}) => {
  const [qrUrl, setQrUrl] = useState('');
  const [qrKey, setQrKey] = useState('');
  const [qrStatus, setQrStatus] = useState<BilibiliQrStatus | 'idle' | 'loading'>('idle');
  const [qrMessage, setQrMessage] = useState('');
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  const [manualInput, setManualInput] = useState('');
  const [manualSaving, setManualSaving] = useState(false);

  const activeKeyRef = useRef('');
  const mountedRef = useRef(true);
  const autoStartedRef = useRef(false);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      activeKeyRef.current = '';
    };
  }, []);

  const qrMatrix = useMemo(() => {
    if (!qrUrl) return null;
    try {
      const encoded = encode(qrUrl, { ecc: 'M', border: 2 });
      return { size: encoded.size, path: buildQrSvgPath(encoded.data) };
    } catch {
      return null;
    }
  }, [qrUrl]);

  const stopQr = useCallback(() => {
    activeKeyRef.current = '';
    setQrUrl('');
    setQrKey('');
    setQrStatus('idle');
    setQrMessage('');
  }, []);

  const startQr = useCallback(async () => {
    setError('');
    setNotice('');
    setQrStatus('loading');
    setQrMessage('正在向 B 站生成本地直连二维码…');
    try {
      const res = await api.generateBilibiliQr();
      if (!mountedRef.current) return;
      activeKeyRef.current = res.qrcode_key;
      setQrUrl(res.qrcode_url);
      setQrKey(res.qrcode_key);
      setQrStatus('waiting');
      setQrMessage('请用手机哔哩哔哩 App 扫一扫');
    } catch (err) {
      if (!mountedRef.current) return;
      activeKeyRef.current = '';
      setQrStatus('error');
      setError(err instanceof Error ? err.message : '生成 B 站登录二维码失败');
      setQrMessage('');
    }
  }, []);

  useEffect(() => {
    if (autoStartQr && !autoStartedRef.current && !settings?.configured) {
      autoStartedRef.current = true;
      void startQr();
    }
  }, [autoStartQr, settings?.configured, startQr]);

  useEffect(() => {
    if (!qrKey || (qrStatus !== 'waiting' && qrStatus !== 'scanned')) return;

    let timer: number | undefined;
    let cancelled = false;

    const pollOnce = async () => {
      if (cancelled || activeKeyRef.current !== qrKey) return;
      try {
        const res = await api.pollBilibiliQr(qrKey);
        if (cancelled || !mountedRef.current || activeKeyRef.current !== qrKey) return;

        setQrStatus(res.status);
        setQrMessage(res.message);

        if (res.status === 'confirmed') {
          activeKeyRef.current = '';
          setQrKey('');
          setQrUrl('');
          if (res.settings) {
            onSettingsChange?.(res.settings);
            setNotice(`已连接 B 站账号（${res.settings.masked}）`);
            onConnected?.(res.settings);
          } else {
            setNotice(res.message || '已连接 B 站账号');
          }
          if (res.readiness) {
            onReadinessChange?.(res.readiness);
          } else if (onReadinessChange) {
            api.getSystemReadiness().then(onReadinessChange).catch(() => {});
          }
          return;
        }

        if (res.status === 'expired' || res.status === 'error') {
          activeKeyRef.current = '';
          return;
        }

        timer = window.setTimeout(() => {
          void pollOnce();
        }, 2000);
      } catch (err) {
        if (cancelled || !mountedRef.current || activeKeyRef.current !== qrKey) return;
        activeKeyRef.current = '';
        setQrStatus('error');
        setError(err instanceof Error ? err.message : '查询扫码状态失败，请重试');
      }
    };

    timer = window.setTimeout(() => {
      void pollOnce();
    }, 1500);

    return () => {
      cancelled = true;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [qrKey, qrStatus, onConnected, onReadinessChange, onSettingsChange]);

  const handleSaveManual = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = manualInput.trim();
    if (!trimmed) return;
    setError('');
    setNotice('');
    setManualSaving(true);
    try {
      const saved = await api.updateBilibiliSettings({ sessdata: trimmed });
      setManualInput('');
      stopQr();
      onSettingsChange?.(saved);
      setNotice(saved.configured ? `已保存 B 站凭据（${saved.masked}）` : '已更新');
      onConnected?.(saved);
      if (onReadinessChange) {
        api.getSystemReadiness().then(onReadinessChange).catch(() => {});
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存 B 站 SESSDATA 失败');
    } finally {
      setManualSaving(false);
    }
  };

  const handleClear = async () => {
    setError('');
    setNotice('');
    setManualSaving(true);
    try {
      const saved = await api.updateBilibiliSettings({ sessdata: '' });
      setManualInput('');
      stopQr();
      onSettingsChange?.(saved);
      setNotice(saved.using_env_fallback ? '已清空页面设置（当前回落使用环境变量）' : '已清空 B 站登录凭据');
      if (onReadinessChange) {
        api.getSystemReadiness().then(onReadinessChange).catch(() => {});
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '清空 B 站凭据失败');
    } finally {
      setManualSaving(false);
    }
  };

  const qrActive = qrStatus === 'waiting' || qrStatus === 'scanned' || qrStatus === 'expired';

  return (
    <div className={`bili-login-panel${compact ? ' is-compact' : ''}`}>
      <div className="bili-qr-section">
        <div className="bili-qr-head">
          <div className="bili-qr-title">
            <Smartphone size={14} aria-hidden="true" />
            <strong>手机 B 站扫码一键登录</strong>
            <span className="bili-qr-badge">推荐 · 本地直连</span>
          </div>
          <div className="bili-qr-actions">
            {!qrActive && qrStatus !== 'loading' && (
              <button
                type="button"
                className="bili-btn-primary"
                onClick={() => void startQr()}
              >
                <QrCode size={13} />
                {settings?.configured ? '重新扫码登录' : '生成登录二维码'}
              </button>
            )}
            {qrActive && (
              <>
                <button
                  type="button"
                  className="bili-btn-ghost"
                  onClick={() => void startQr()}
                >
                  <RefreshCw size={12} />
                  刷新二维码
                </button>
                <button
                  type="button"
                  className="bili-btn-ghost"
                  onClick={stopQr}
                >
                  取消
                </button>
              </>
            )}
            {showClear && settings?.saved_in_db && (
              <button
                type="button"
                disabled={manualSaving}
                className="bili-btn-ghost"
                onClick={() => void handleClear()}
              >
                清空凭据
              </button>
            )}
            {onManageInSettings && (
              <button
                type="button"
                className="bili-btn-ghost"
                onClick={onManageInSettings}
              >
                在设置中管理
              </button>
            )}
          </div>
        </div>

        {(qrStatus === 'loading' || (qrActive && qrMatrix)) && (
          <div className="bili-qr-stage">
            <div className={`bili-qr-frame${qrStatus === 'expired' ? ' is-expired' : ''}`}>
              {qrStatus === 'loading' ? (
                <div className="bili-qr-placeholder" aria-busy="true">
                  生成中…
                </div>
              ) : qrMatrix ? (
                <svg
                  role="img"
                  aria-label="B 站手机扫码登录二维码"
                  viewBox={`0 0 ${qrMatrix.size} ${qrMatrix.size}`}
                  className="bili-qr-svg"
                  shapeRendering="crispEdges"
                >
                  <rect width={qrMatrix.size} height={qrMatrix.size} fill="#ffffff" />
                  <path d={qrMatrix.path} fill="#111827" />
                </svg>
              ) : null}
              {qrStatus === 'expired' && (
                <button
                  type="button"
                  className="bili-qr-expired-overlay"
                  onClick={() => void startQr()}
                >
                  <RefreshCw size={16} />
                  <span>已过期，点击刷新</span>
                </button>
              )}
            </div>
            <div className="bili-qr-status-col" aria-live="polite">
              <div className={`bili-qr-status-pill is-${qrStatus}`}>
                {qrStatus === 'loading' && '正在请求 B 站官方二维码…'}
                {qrStatus === 'waiting' && '等待手机扫码'}
                {qrStatus === 'scanned' && '已扫码，请在手机点击确认'}
                {qrStatus === 'expired' && '二维码已过期'}
              </div>
              {qrMessage && <p className="bili-qr-hint">{qrMessage}</p>}
              <p className="bili-qr-subhint">
                打开手机哔哩哔哩 App → 首页右上角「扫一扫」即可自动完成配置，凭据仅保存在本机。
              </p>
            </div>
          </div>
        )}

        {notice && (
          <div className="bili-notice-ok" role="status">
            <CheckCircle2 size={14} aria-hidden="true" />
            <span>{notice}</span>
          </div>
        )}

        {error && (
          <div className="bili-notice-err" role="alert">
            <span>{error}</span>
            {qrStatus === 'error' && (
              <button
                type="button"
                className="bili-btn-ghost"
                onClick={() => void startQr()}
              >
                重试
              </button>
            )}
          </div>
        )}
      </div>

      <details className="bili-manual-details">
        <summary className="bili-manual-summary">
          <ChevronDown size={13} className="bili-manual-chevron" aria-hidden="true" />
          <span>手动粘贴 SESSDATA（备选）</span>
        </summary>
        <div className="bili-manual-body">
          <ol className="readiness-bili-steps">
            <li>
              打开{' '}
              <a href="https://www.bilibili.com/" target="_blank" rel="noreferrer">
                bilibili.com <ExternalLink size={11} />
              </a>{' '}
              并登录你的 B 站账号。
            </li>
            <li>
              在 B 站页面按 <kbd>F12</kbd> 打开开发者工具 → 顶部选择 <strong>Application（应用）</strong>（窗口较窄找不到时，点顶部右侧的 <code>&gt;&gt;</code> 展开隐藏标签）。
            </li>
            <li>
              左侧栏<strong>双击</strong>或点左侧小三角 <code>▸</code> 展开 <strong>Cookies</strong>，再点 <code>https://www.bilibili.com</code>。
            </li>
            <li>
              在上方 <strong>Filter（筛选）</strong> 输入 <code>SESSDATA</code>，复制该行的 <strong>Value（值）</strong> 粘贴到下方保存（支持直接粘贴 <code>SESSDATA=xxx</code>）。
            </li>
          </ol>
          <form className="readiness-bili-form" onSubmit={(e) => void handleSaveManual(e)}>
            <input
              type="password"
              autoComplete="off"
              aria-label="B 站 SESSDATA"
              value={manualInput}
              onChange={(e) => setManualInput(e.target.value)}
              placeholder={
                settings?.configured
                  ? `已保存 (${settings.masked})，粘贴新值可替换`
                  : '粘贴从 B 站 Cookie 复制的 SESSDATA 值'
              }
            />
            <button
              type="submit"
              className="bili-btn-primary"
              disabled={manualSaving || !manualInput.trim()}
            >
              {manualSaving ? '保存中…' : '保存'}
            </button>
          </form>
        </div>
      </details>
    </div>
  );
};
