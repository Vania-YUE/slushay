import React, { useEffect, useId, useRef, useState } from 'react';
import { X } from 'lucide-react';
import { preferences } from '../api/session';
import type { TelemetryStatus } from '../types';
import './welcome-notice.css';

export const WELCOME_NOTICE_DISMISSED_KEY = 'slushay_welcome_notice_dismissed_v1';

export interface NoticeItem {
  id: string;
  label: string;
  text: string;
}

export const WELCOME_NOTICE_ITEMS: NoticeItem[] = [
  {
    id: 'network',
    label: '视频源与网络',
    text: '目前最适配、最推荐的还是 YouTube（共享节点容易触发平台限流，建议使用稳定的独立节点，也可手动导入字幕）；学习 B 站与本地音视频无需代理。',
  },
  {
    id: 'languages',
    label: '语种与平台状态',
    text: '俄语离线词典与重音最完整，西班牙语与英语仍在持续打磨；macOS 一键安装当前为测试版。',
  },
  {
    id: 'updates',
    label: '增量更新与问题反馈',
    text: '桌面安装版后续小版本支持约 5–6 MB 增量热更新，无需每次重下完整包；如遇到任何报错或使用问题，可加 QQ 1736660235 反馈（附「查看诊断」截图定位更快）。',
  },
];

export function isWelcomeNoticeDismissed(): boolean {
  try {
    return preferences.getItem(WELCOME_NOTICE_DISMISSED_KEY) === '1';
  } catch {
    return false;
  }
}

export function dismissWelcomeNoticePermanently(): void {
  try {
    preferences.setItem(WELCOME_NOTICE_DISMISSED_KEY, '1');
  } catch {
    // ignore storage errors
  }
}

export function shouldAutoShowWelcomeNotice(input: {
  booting: boolean;
  activeVideoId: number | null;
  dismissedForever: boolean;
  dismissedSession: boolean;
}): boolean {
  if (input.booting) return false;
  if (input.activeVideoId !== null) return false;
  if (input.dismissedForever || input.dismissedSession) return false;
  return true;
}

export function shouldAutoShowTelemetryPrompt(input: {
  booting: boolean;
  activeVideoId: number | null;
  welcomeNoticeOpen: boolean;
  isAdmin: boolean;
  consent: string | undefined;
  dismissedSession: boolean;
}): boolean {
  if (input.booting || input.activeVideoId !== null) return false;
  if (input.welcomeNoticeOpen || input.dismissedSession) return false;
  if (!input.isAdmin) return false;
  return input.consent === 'undecided';
}

interface WelcomeNoticeModalProps {
  open: boolean;
  telemetryOnly?: boolean;
  telemetryStatus?: TelemetryStatus | null;
  telemetryBusy?: boolean;
  onDecideTelemetry?: (consent: 'accepted' | 'declined') => void;
  onAcknowledge: () => void;
  onDismissForever: () => void;
  onClose: () => void;
}

export const WelcomeNoticeModal: React.FC<WelcomeNoticeModalProps> = ({
  open,
  telemetryOnly = false,
  telemetryStatus,
  telemetryBusy = false,
  onDecideTelemetry,
  onAcknowledge,
  onDismissForever,
  onClose,
}) => {
  const titleId = useId();
  const descId = useId();
  const primaryBtnRef = useRef<HTMLButtonElement | null>(null);
  const [showPayloadPreview, setShowPayloadPreview] = useState(false);

  const showTelemetryPrompt = Boolean(
    onDecideTelemetry && telemetryStatus && telemetryStatus.consent === 'undecided',
  );

  const handleClose = () => {
    if (telemetryOnly && onDecideTelemetry && !telemetryBusy) {
      onDecideTelemetry('declined');
      return;
    }
    onClose();
  };

  useEffect(() => {
    if (!open) return;
    const prevFocus = document.activeElement as HTMLElement | null;
    primaryBtnRef.current?.focus();
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        handleClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      prevFocus?.focus?.();
    };
  }, [open, onClose, telemetryOnly, onDecideTelemetry, telemetryBusy]);

  if (!open) return null;

  return (
    <div
      className="welcome-notice-layer"
      role="presentation"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) handleClose();
      }}
    >
      <div
        className="welcome-notice-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descId}
      >
        <div className="welcome-notice-head">
          <div className="welcome-notice-heading">
            <span className="welcome-notice-kicker">
              {telemetryOnly ? '隐私与反馈' : '公告栏'}
            </span>
            <h2 id={titleId} className="welcome-notice-title">
              {telemetryOnly ? '是否分享匿名使用数据？' : '欢迎使用 Слушай · 使用前须知'}
            </h2>
          </div>
          <button
            type="button"
            className="welcome-notice-close"
            aria-label={telemetryOnly ? '拒绝并关闭' : '关闭公告'}
            onClick={handleClose}
          >
            <X size={16} />
          </button>
        </div>

        {!telemetryOnly && (
          <ul id={descId} className="welcome-notice-list">
            {WELCOME_NOTICE_ITEMS.map((item, idx) => (
              <li key={item.id} className="welcome-notice-item">
                <span className="welcome-notice-index" aria-hidden="true">
                  0{idx + 1}
                </span>
                <div className="welcome-notice-copy">
                  <strong className="welcome-notice-item-label">{item.label}</strong>
                  <p className="welcome-notice-item-text">{item.text}</p>
                </div>
              </li>
            ))}
          </ul>
        )}

        {showTelemetryPrompt && telemetryStatus && onDecideTelemetry && (
          <div
            id={telemetryOnly ? descId : undefined}
            className="welcome-telemetry-box"
          >
            <div className="welcome-telemetry-head">
              <span className="welcome-telemetry-title">
                匿名使用数据分享（可选）
              </span>
              <span className="welcome-telemetry-badge">默认关闭 · 随时可改</span>
            </div>
            <p className="welcome-telemetry-desc">
              <strong>完全不涉及您的个人隐私与本地任何情况</strong>：绝不采集视频链接、标题、本地文件路径或文件名、生词笔记、字幕内容、用户名、IP 或设备 ID。仅汇总纯粹的使用数据（版本号、系统大类、语种/主题偏好、导入类型及功能/报错次数），按天匿名反馈至作者的 GitHub「用户数据反馈」目录用于改进产品。拒绝不影响任何功能。
            </p>
            <button
              type="button"
              className="welcome-telemetry-preview-toggle"
              onClick={() => setShowPayloadPreview((v) => !v)}
            >
              {showPayloadPreview ? '收起实际发送的数据样例' : '查看实际发送的数据样例（纯 JSON）'}
            </button>
            {showPayloadPreview && (
              <pre className="welcome-telemetry-pre">
                {JSON.stringify(telemetryStatus.preview_payload, null, 2)}
              </pre>
            )}
            <div className="welcome-telemetry-actions">
              <button
                ref={telemetryOnly ? primaryBtnRef : undefined}
                type="button"
                className="welcome-telemetry-btn"
                disabled={telemetryBusy}
                onClick={() => onDecideTelemetry('declined')}
              >
                拒绝（暂不分享）
              </button>
              <button
                type="button"
                className="welcome-telemetry-btn is-primary"
                disabled={telemetryBusy}
                onClick={() => onDecideTelemetry('accepted')}
              >
                {telemetryBusy ? '正在保存…' : '接受并分享'}
              </button>
            </div>
          </div>
        )}

        {!telemetryOnly && (
          <div className="welcome-notice-footer">
            <button
              type="button"
              className="welcome-notice-mute"
              onClick={onDismissForever}
            >
              不再提示
            </button>
            <button
              ref={primaryBtnRef}
              type="button"
              className="welcome-notice-ack"
              onClick={onAcknowledge}
            >
              我知道了
            </button>
          </div>
        )}
      </div>
    </div>
  );
};
