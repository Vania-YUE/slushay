import React, { useEffect, useId, useRef } from 'react';
import { X } from 'lucide-react';
import { preferences } from '../api/session';
import './welcome-notice.css';

export const WELCOME_NOTICE_DISMISSED_KEY = 'slushay_welcome_notice_dismissed_v1';

export interface NoticeItem {
  id: string;
  label: string;
  text: string;
}

export const WELCOME_NOTICE_ITEMS: NoticeItem[] = [
  {
    id: 'installer',
    label: '安装与安全提示',
    text: '个人开源安装包暂未购买商业签名，首次运行若弹出 Windows 蓝屏保护或杀毒提醒，点「更多信息 → 仍要运行」或放行即可。',
  },
  {
    id: 'network',
    label: '视频源与网络',
    text: '学习 B 站与本地音视频无需代理；导入 YouTube 视频时，共享节点容易触发平台限流，建议使用稳定的独立节点或手动导入字幕。',
  },
  {
    id: 'languages',
    label: '语种与平台状态',
    text: '俄语离线词典与重音最完整，西班牙语与英语仍在持续打磨；macOS 一键安装当前为测试版。',
  },
  {
    id: 'updates',
    label: '增量更新与反馈',
    text: '桌面安装版后续小版本支持约 5–6 MB 增量热更新，无需每次重下完整包；遇到异常可点「查看诊断」截图反馈。',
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

interface WelcomeNoticeModalProps {
  open: boolean;
  onAcknowledge: () => void;
  onDismissForever: () => void;
  onClose: () => void;
}

export const WelcomeNoticeModal: React.FC<WelcomeNoticeModalProps> = ({
  open,
  onAcknowledge,
  onDismissForever,
  onClose,
}) => {
  const titleId = useId();
  const descId = useId();
  const primaryBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const prevFocus = document.activeElement as HTMLElement | null;
    primaryBtnRef.current?.focus();
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      prevFocus?.focus?.();
    };
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="welcome-notice-layer"
      role="presentation"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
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
            <span className="welcome-notice-kicker">公告栏</span>
            <h2 id={titleId} className="welcome-notice-title">
              欢迎使用 Слушай · 使用前须知
            </h2>
          </div>
          <button
            type="button"
            className="welcome-notice-close"
            aria-label="关闭公告"
            onClick={onClose}
          >
            <X size={16} />
          </button>
        </div>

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
      </div>
    </div>
  );
};
