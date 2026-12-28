import React, { useCallback, useEffect, useLayoutEffect, useState } from 'react';
import { ArrowLeft, ArrowRight, Check, Sparkles, X } from 'lucide-react';
import './onboarding-tour.css';

export const ONBOARDING_TOUR_KEY = 'slushay_onboarding_tour_v1';

export function hasCompletedOnboardingTour(): boolean {
  try {
    const val = localStorage.getItem(ONBOARDING_TOUR_KEY);
    return val === 'done' || val === 'skipped';
  } catch {
    return false;
  }
}

export function markOnboardingTour(status: 'done' | 'skipped'): void {
  try {
    localStorage.setItem(ONBOARDING_TOUR_KEY, status);
  } catch {
    // ignore storage errors
  }
}

interface TourStep {
  id: string;
  selectors: string[];
  tag: string;
  title: string;
  body: string;
  requireShelf?: boolean;
}

const TOUR_STEPS: TourStep[] = [
  {
    id: 'import',
    selectors: ['[data-tour="import-bar"]'],
    tag: '第一步 · 导入课程',
    title: '粘贴链接，即刻创建精听课',
    body: '支持 YouTube、B 站（BV / b23.tv）、播客或音视频直链，粘贴后自动补全标题与封面；初次体验也可以直接点击下方「打开字幕示例」马上试听。',
    requireShelf: true,
  },
  {
    id: 'readiness',
    selectors: ['[data-tour="readiness-banner"]'],
    tag: '第二步 · 冷启动就绪',
    title: '一键补齐词典与翻译引擎',
    body: '首次使用可在此检查并一键构建俄语重音词典、下载大BKRS / OpenRussian 等离线词库；未配置付费 API Key 时默认启用免费翻译兜底，免配置也能看懂中文。',
  },
  {
    id: 'workbench',
    selectors: ['[data-tour="reader-toolbar"]', '[data-tour="workbench-preview"]'],
    tag: '第三步 · 精听工作台',
    title: '逐词卡拉 OK 高亮与盲听训练',
    body: '进入任意课程即可体验逐词同步高亮，支持一键切换「盲听」隐藏字幕、单句循环、单词精听条、0.5x–2x 变速以及 ±0.2s 字幕偏移校准。',
  },
  {
    id: 'corpus',
    selectors: ['[data-tour="corpus-entry"]'],
    tag: '第四步 · 查词与语料库',
    title: '点词秒查 · 间隔复习巩固',
    body: '学习时点击任意词即可听原声、查看词典核实重音、六格变格与中文释义；一键收藏进「个人语料库」，按间隔复习卡片随时回顾生词与笔记。',
  },
  {
    id: 'settings',
    selectors: ['[data-tour="settings-entry"]'],
    tag: '第五步 · 进阶配置',
    title: '字幕代理、B 站凭据与自定义模型',
    body: '遇到 YouTube 反爬限流或 B 站 CC 字幕需登录时，可在「设置 → 字幕」配置代理与 B 站 SESSDATA；也可在「AI 翻译」接入 DeepSeek、Gemini 或 DeepL。',
  },
];

interface TargetRect {
  top: number;
  left: number;
  width: number;
  height: number;
}

interface OnboardingTourProps {
  open: boolean;
  onEnsureShelf?: () => void;
  onFinish: (status: 'done' | 'skipped') => void;
}

function findVisibleTarget(selectors: string[]): HTMLElement | null {
  for (const sel of selectors) {
    const nodes = document.querySelectorAll<HTMLElement>(sel);
    for (const el of nodes) {
      const rect = el.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) {
        return el;
      }
    }
  }
  return null;
}

export const OnboardingTour: React.FC<OnboardingTourProps> = ({
  open,
  onEnsureShelf,
  onFinish,
}) => {
  const [stepIdx, setStepIdx] = useState(0);
  const [rect, setRect] = useState<TargetRect | null>(null);
  const [vw, setVw] = useState(() => (typeof window !== 'undefined' ? window.innerWidth : 1280));
  const [vh, setVh] = useState(() => (typeof window !== 'undefined' ? window.innerHeight : 800));

  useEffect(() => {
    if (open) setStepIdx(0);
  }, [open]);

  const step = TOUR_STEPS[stepIdx] || TOUR_STEPS[0];

  const measure = useCallback(() => {
    if (!open) return;
    setVw(window.innerWidth);
    setVh(window.innerHeight);
    const target = findVisibleTarget(step.selectors);
    if (!target) {
      setRect(null);
      return;
    }
    const r = target.getBoundingClientRect();
    setRect({
      top: Math.max(4, r.top - 5),
      left: Math.max(4, r.left - 5),
      width: Math.min(window.innerWidth - 8, r.width + 10),
      height: Math.min(window.innerHeight - 8, r.height + 10),
    });
  }, [open, step]);

  useEffect(() => {
    if (!open) return;
    if (step.requireShelf) {
      onEnsureShelf?.();
    }
    const timer = window.setTimeout(() => {
      const target = findVisibleTarget(step.selectors);
      if (target) {
        const r = target.getBoundingClientRect();
        if (r.top < 72 || r.bottom > window.innerHeight - 160) {
          target.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'nearest' });
        }
      }
      measure();
    }, 60);
    return () => window.clearTimeout(timer);
  }, [open, step, onEnsureShelf, measure]);

  useLayoutEffect(() => {
    if (!open) return;
    measure();
    const onResizeOrScroll = () => measure();
    window.addEventListener('resize', onResizeOrScroll, { passive: true });
    window.addEventListener('scroll', onResizeOrScroll, { passive: true, capture: true });
    return () => {
      window.removeEventListener('resize', onResizeOrScroll);
      window.removeEventListener('scroll', onResizeOrScroll, true);
    };
  }, [open, measure]);

  const closeWith = useCallback(
    (status: 'done' | 'skipped') => {
      markOnboardingTour(status);
      onFinish(status);
    },
    [onFinish],
  );

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        closeWith('skipped');
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        if (stepIdx < TOUR_STEPS.length - 1) setStepIdx((i) => i + 1);
        else closeWith('done');
      } else if (e.key === 'ArrowLeft' && stepIdx > 0) {
        e.preventDefault();
        setStepIdx((i) => i - 1);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, stepIdx, closeWith]);

  if (!open) return null;

  const isMobile = vw < 640;
  const cardWidth = Math.min(372, vw - 24);
  const estCardHeight = 205;

  let cardStyle: React.CSSProperties;
  if (isMobile || !rect) {
    cardStyle = isMobile
      ? { left: 12, right: 12, bottom: 14, width: 'auto' }
      : {
          left: Math.round((vw - cardWidth) / 2),
          top: Math.round(Math.max(48, (vh - estCardHeight) / 2)),
          width: cardWidth,
        };
  } else {
    const spaceBelow = vh - (rect.top + rect.height);
    const spaceAbove = rect.top;
    const placeBelow = spaceBelow >= estCardHeight + 18 || spaceBelow >= spaceAbove;
    const rawTop = placeBelow
      ? rect.top + rect.height + 12
      : Math.max(12, rect.top - estCardHeight - 12);
    const clampedTop = Math.max(12, Math.min(vh - estCardHeight - 12, rawTop));
    const rawLeft = rect.left + rect.width / 2 - cardWidth / 2;
    const clampedLeft = Math.max(12, Math.min(vw - cardWidth - 12, rawLeft));
    cardStyle = {
      top: Math.round(clampedTop),
      left: Math.round(clampedLeft),
      width: cardWidth,
    };
  }

  const isLast = stepIdx === TOUR_STEPS.length - 1;

  return (
    <div className="tour-layer" role="dialog" aria-modal="true" aria-label="新手功能引导">
      {!rect && <div className="tour-backdrop" onClick={() => closeWith('skipped')} />}
      {rect && (
        <div
          className="tour-spotlight"
          aria-hidden="true"
          style={{
            top: rect.top,
            left: rect.left,
            width: rect.width,
            height: rect.height,
          }}
        />
      )}

      <div className="tour-card" style={cardStyle}>
        <div className="tour-card-head">
          <span className="tour-step-tag">
            <Sparkles size={12} aria-hidden="true" />
            {step.tag}
          </span>
          <button
            type="button"
            className="tour-close-btn"
            aria-label="跳过引导"
            onClick={() => closeWith('skipped')}
          >
            <X size={15} />
          </button>
        </div>

        <h3 className="tour-title">{step.title}</h3>
        <p className="tour-body">{step.body}</p>

        <div className="tour-footer">
          <div className="tour-dots" aria-label={`第 ${stepIdx + 1} 步，共 ${TOUR_STEPS.length} 步`}>
            {TOUR_STEPS.map((s, idx) => (
              <button
                key={s.id}
                type="button"
                aria-label={`跳到第 ${idx + 1} 步：${s.title}`}
                aria-current={idx === stepIdx ? 'step' : undefined}
                className={`tour-dot${idx === stepIdx ? ' is-active' : ''}`}
                onClick={() => setStepIdx(idx)}
              />
            ))}
          </div>

          <div className="tour-actions">
            <button
              type="button"
              className="tour-btn-skip"
              onClick={() => closeWith('skipped')}
            >
              跳过
            </button>
            {stepIdx > 0 && (
              <button
                type="button"
                className="tour-btn-ghost"
                onClick={() => setStepIdx((i) => Math.max(0, i - 1))}
              >
                <ArrowLeft size={13} />
                上一步
              </button>
            )}
            <button
              type="button"
              className="tour-btn-primary"
              onClick={() => {
                if (isLast) closeWith('done');
                else setStepIdx((i) => i + 1);
              }}
            >
              {isLast ? (
                <>
                  <Check size={13} />
                  完成
                </>
              ) : (
                <>
                  下一步
                  <ArrowRight size={13} />
                </>
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
