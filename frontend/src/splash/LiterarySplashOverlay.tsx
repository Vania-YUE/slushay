import React, { useCallback, useEffect, useRef, useState } from 'react';
import { SIGNATURE_VIEWBOX } from '../components/Brand';
import './literarySplash.css';
import type { LiteraryTheme } from './literaryThemes';
import { playPenTick, playSignatureCompleteChord, stopSplashAudio } from './pixelAudio';
import { PixelSceneCanvas } from './PixelSceneCanvas';
import {
  PIXEL_SIG_PAD_BOTTOM,
  PIXEL_SIG_PAD_LEFT,
  PIXEL_SIG_PAD_RIGHT,
  PIXEL_SIG_PAD_TOP,
  PixelSignatureCanvas,
} from './PixelSignatureCanvas';

// Unhurried, atmospheric timing; user can close at any millisecond via click or Esc.
export const SPLASH_WRITE_MS = 2800; // Matches original 1:1 natural Cyrillic dip-pen speed
export const SPLASH_PAUSE_MS = 1500; // Calm reading beat for the literary quote & Russian cursive
export const SPLASH_DOCK_MS = 1050;  // Silky curved FLIP flight back to top-left logo
export const SPLASH_TOTAL_MS = SPLASH_WRITE_MS + SPLASH_PAUSE_MS + SPLASH_DOCK_MS; // 5350ms

type SplashPhase = 'writing' | 'paused' | 'docking';

interface LockedBox {
  left: number;
  top: number;
  width: number;
  height: number;
}

export interface LiterarySplashOverlayProps {
  theme: LiteraryTheme;
  soundEnabled: boolean;
  dark: boolean;
  onRevealTargetBrand: (withSettlePulse?: boolean) => void;
  onFinish: () => void;
}

function measureTargetBrandRect(): DOMRect {
  if (typeof document !== 'undefined') {
    const anchor = document.querySelector<HTMLElement>('[data-slushay-brand-anchor="workbench"]');
    const svg = anchor?.querySelector<SVGSVGElement>('svg.signature');
    const target = svg ?? anchor;
    if (target) {
      const rect = target.getBoundingClientRect();
      if (rect.width > 12 && rect.height > 8) {
        // Expand target rect by the exact SVG viewBox padding so the padded pixel canvas
        // lands 1:1 over the unclipped <svg class="signature"> glyph and baseline.
        const unitX = rect.width / SIGNATURE_VIEWBOX.width;
        const unitY = rect.height / SIGNATURE_VIEWBOX.height;
        return new DOMRect(
          rect.left - PIXEL_SIG_PAD_LEFT * unitX,
          rect.top - PIXEL_SIG_PAD_TOP * unitY,
          rect.width + (PIXEL_SIG_PAD_LEFT + PIXEL_SIG_PAD_RIGHT) * unitX,
          rect.height + (PIXEL_SIG_PAD_TOP + PIXEL_SIG_PAD_BOTTOM) * unitY,
        );
      }
    }
  }
  // Safe fallback matching Workbench top-left compact Brand geometry
  return new DOMRect(18, 6, 86, 36);
}

export const LiterarySplashOverlay: React.FC<LiterarySplashOverlayProps> = ({
  theme,
  soundEnabled,
  dark,
  onRevealTargetBrand,
  onFinish,
}) => {
  const [phase, setPhase] = useState<SplashPhase>('writing');
  const [lockedBox, setLockedBox] = useState<LockedBox | null>(null);
  const sigBoxRef = useRef<HTMLDivElement>(null);
  const dockAnimRef = useRef<Animation | null>(null);
  const finishedRef = useRef(false);
  const timersRef = useRef<number[]>([]);
  const onRevealRef = useRef(onRevealTargetBrand);
  const onFinishRef = useRef(onFinish);
  onRevealRef.current = onRevealTargetBrand;
  onFinishRef.current = onFinish;

  const clearTimers = useCallback(() => {
    for (const id of timersRef.current) {
      window.clearTimeout(id);
    }
    timersRef.current = [];
  }, []);

  const finishNow = useCallback((withSettlePulse = false) => {
    if (finishedRef.current) return;
    finishedRef.current = true;
    clearTimers();
    try {
      dockAnimRef.current?.cancel();
    } catch {
      // ignore
    }
    dockAnimRef.current = null;
    stopSplashAudio();
    onRevealRef.current(withSettlePulse);
    onFinishRef.current();
  }, [clearTimers]);

  const handleSkip = useCallback(() => {
    finishNow(false);
  }, [finishNow]);

  // Esc key immediately closes the splash at any phase (writing, pause, or mid-flight)
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        handleSkip();
      }
    };
    window.addEventListener('keydown', onKeyDown, true);
    return () => window.removeEventListener('keydown', onKeyDown, true);
  }, [handleSkip]);

  // Safety net so the splash can never stall even if RAF is throttled in a background tab
  useEffect(() => {
    const safetyId = window.setTimeout(() => {
      finishNow(false);
    }, SPLASH_TOTAL_MS + 1400);
    return () => {
      window.clearTimeout(safetyId);
      clearTimers();
      try {
        dockAnimRef.current?.cancel();
      } catch {
        // ignore
      }
      stopSplashAudio();
    };
  }, [clearTimers, finishNow]);

  const startDocking = useCallback(() => {
    if (finishedRef.current) return;
    const sigEl = sigBoxRef.current;
    const fromRect = sigEl?.getBoundingClientRect();
    const toRect = measureTargetBrandRect();

    setPhase('docking');

    if (sigEl && fromRect && fromRect.width > 10 && fromRect.height > 10) {
      const dx = toRect.left - fromRect.left;
      const dy = toRect.top - fromRect.top;
      const sx = toRect.width / fromRect.width;
      const sy = toRect.height / fromRect.height;

      // Lock to exact viewport coordinates before launching the curved FLIP flight
      setLockedBox({
        left: fromRect.left,
        top: fromRect.top,
        width: fromRect.width,
        height: fromRect.height,
      });

      // Curved arc control point: gently lifts and arcs left-upward so the eye clearly
      // tracks Слушай gliding back to its top-left navbar home.
      const arcX = dx * 0.42;
      const arcY = Math.min(dy * 0.62, dy * 0.5 - 38);
      const midSx = 1 + (sx - 1) * 0.48;
      const midSy = 1 + (sy - 1) * 0.48;

      requestAnimationFrame(() => {
        if (finishedRef.current || !sigBoxRef.current) return;
        const el = sigBoxRef.current;

        if (typeof el.animate === 'function') {
          const lightFilterStart = 'none';
          const darkFilterMid = 'brightness(1.75) saturate(0.55)';
          const darkFilterEnd = 'brightness(2.5) saturate(0.25)';

          const anim = el.animate(
            [
              {
                transform: 'translate3d(0px, 0px, 0) scale(1, 1)',
                opacity: 1,
                filter: lightFilterStart,
                offset: 0,
              },
              {
                // Brief graceful anticipation lift before gliding
                transform: 'translate3d(0px, -10px, 0) scale(1.045, 1.045)',
                opacity: 1,
                filter: lightFilterStart,
                offset: 0.14,
              },
              {
                // Smooth curved mid-flight arc toward top-left
                transform: `translate3d(${arcX.toFixed(1)}px, ${arcY.toFixed(1)}px, 0) scale(${midSx.toFixed(4)}, ${midSy.toFixed(4)})`,
                opacity: 1,
                filter: dark ? darkFilterMid : lightFilterStart,
                offset: 0.56,
              },
              {
                // Arrive crisply at the exact target logo coordinates
                transform: `translate3d(${dx.toFixed(1)}px, ${dy.toFixed(1)}px, 0) scale(${sx.toFixed(4)}, ${sy.toFixed(4)})`,
                opacity: 1,
                filter: dark ? darkFilterEnd : lightFilterStart,
                offset: 0.86,
              },
              {
                // Seamless crossfade into the real crisp SVG Brand underneath
                transform: `translate3d(${dx.toFixed(1)}px, ${dy.toFixed(1)}px, 0) scale(${sx.toFixed(4)}, ${sy.toFixed(4)})`,
                opacity: 0,
                filter: dark ? darkFilterEnd : lightFilterStart,
                offset: 1,
              },
            ],
            {
              duration: SPLASH_DOCK_MS,
              easing: 'cubic-bezier(0.37, 0, 0.22, 1)',
              fill: 'forwards',
            },
          );
          dockAnimRef.current = anim;
        }
      });
    }

    // Reveal the real top-left Brand right as the flying pixel Слушай arrives (~82%)
    const revealTimer = window.setTimeout(() => {
      if (!finishedRef.current) {
        onRevealRef.current(true);
      }
    }, Math.round(SPLASH_DOCK_MS * 0.80));

    const doneTimer = window.setTimeout(() => {
      finishNow(true);
    }, SPLASH_DOCK_MS + 40);

    timersRef.current.push(revealTimer, doneTimer);
  }, [dark, finishNow]);

  const handleSignatureComplete = useCallback(() => {
    if (finishedRef.current) return;
    setPhase('paused');
    playSignatureCompleteChord(soundEnabled);

    const pauseTimer = window.setTimeout(() => {
      startDocking();
    }, SPLASH_PAUSE_MS);
    timersRef.current.push(pauseTimer);
  }, [soundEnabled, startDocking]);

  const handlePenTick = useCallback(
    (step: number) => {
      if (!finishedRef.current) {
        playPenTick(step, soundEnabled);
      }
    },
    [soundEnabled],
  );

  const dockStyle: React.CSSProperties | undefined = lockedBox
    ? {
        position: 'fixed',
        left: `${lockedBox.left}px`,
        top: `${lockedBox.top}px`,
        width: `${lockedBox.width}px`,
        height: `${lockedBox.height}px`,
        margin: 0,
        transformOrigin: 'top left',
      }
    : undefined;

  return (
    <div
      className="literary-splash"
      data-phase={phase}
      data-theme={theme.id}
      data-work={theme.activeWorkId ?? theme.works[0]?.id}
      data-dark-target={dark ? 'true' : 'false'}
      role="presentation"
      aria-label={`正在进入课程，${theme.authorZh}像素开屏，点击任意处或按 Esc 随时关闭`}
      onClick={handleSkip}
    >
      <div className="literary-splash-backdrop" aria-hidden="true" />

      <div className="literary-splash-stage">
        <div
          ref={sigBoxRef}
          className="literary-splash-signature-wrap"
          data-phase={phase}
          style={dockStyle}
        >
          <PixelSignatureCanvas
            durationMs={SPLASH_WRITE_MS}
            inkColor="#111113"
            nibColor="#52525b"
            onPenTick={handlePenTick}
            onComplete={handleSignatureComplete}
            className="literary-splash-signature-canvas"
          />
        </div>

        <div className="literary-splash-characters">
          <PixelSceneCanvas theme={theme} className="literary-splash-scene-canvas" />
          <div className="literary-splash-caption">
            <span className="literary-splash-author">{theme.authorZh}</span>
            <span className="literary-splash-work">{theme.workTitleZh}</span>
            <span className="literary-splash-sep" aria-hidden="true">·</span>
            <span className="literary-splash-cast">{theme.castZh}</span>
          </div>
          <blockquote className="literary-splash-quote">
            <p className="literary-splash-quote-zh">“{theme.quoteZh}”</p>
            <p className="literary-splash-quote-ru" lang="ru">«{theme.quoteRu}»</p>
          </blockquote>
        </div>
      </div>

      <button
        type="button"
        className="literary-splash-skip"
        aria-label="关闭开屏动画"
        onClick={(e) => {
          e.stopPropagation();
          handleSkip();
        }}
      >
        点击任意处或按 Esc 关闭
      </button>
    </div>
  );
};
