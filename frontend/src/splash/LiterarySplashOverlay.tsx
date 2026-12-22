import React, { useCallback, useEffect, useRef, useState } from 'react';
import './literarySplash.css';
import type { LiteraryTheme } from './literaryThemes';
import { playPenTick, playSignatureCompleteChord, stopSplashAudio } from './pixelAudio';
import { PixelSceneCanvas } from './PixelSceneCanvas';
import { SIGNATURE_VIEWBOX } from '../components/Brand';
import {
  PIXEL_SIG_PAD_BOTTOM,
  PIXEL_SIG_PAD_LEFT,
  PIXEL_SIG_PAD_RIGHT,
  PIXEL_SIG_PAD_TOP,
  PixelSignatureCanvas,
} from './PixelSignatureCanvas';

export const SPLASH_WRITE_MS = 1480;
export const SPLASH_PAUSE_MS = 250;
export const SPLASH_DOCK_MS = 640;
export const SPLASH_TOTAL_MS = SPLASH_WRITE_MS + SPLASH_PAUSE_MS + SPLASH_DOCK_MS; // 2370ms (within 2.2s–2.6s)

type SplashPhase = 'writing' | 'paused' | 'docking';

interface DockTransform {
  left: number;
  top: number;
  width: number;
  height: number;
  dx: number;
  dy: number;
  sx: number;
  sy: number;
  active: boolean;
}

export interface LiterarySplashOverlayProps {
  theme: LiteraryTheme;
  soundEnabled: boolean;
  dark: boolean;
  onRevealTargetBrand: () => void;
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
  return new DOMRect(20, 12, 82, 30);
}

export const LiterarySplashOverlay: React.FC<LiterarySplashOverlayProps> = ({
  theme,
  soundEnabled,
  dark,
  onRevealTargetBrand,
  onFinish,
}) => {
  const [phase, setPhase] = useState<SplashPhase>('writing');
  const [dock, setDock] = useState<DockTransform | null>(null);
  const sigBoxRef = useRef<HTMLDivElement>(null);
  const finishedRef = useRef(false);
  const timersRef = useRef<number[]>([]);

  const clearTimers = useCallback(() => {
    for (const id of timersRef.current) {
      window.clearTimeout(id);
    }
    timersRef.current = [];
  }, []);

  const finishNow = useCallback(() => {
    if (finishedRef.current) return;
    finishedRef.current = true;
    clearTimers();
    stopSplashAudio();
    onRevealTargetBrand();
    onFinish();
  }, [clearTimers, onFinish, onRevealTargetBrand]);

  const handleSkip = useCallback(() => {
    finishNow();
  }, [finishNow]);

  // Esc key immediately skips the splash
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

  // Hard safety net so the splash can never stall even if RAF is throttled in a background tab
  useEffect(() => {
    const safetyId = window.setTimeout(() => {
      finishNow();
    }, SPLASH_TOTAL_MS + 900);
    return () => {
      window.clearTimeout(safetyId);
      clearTimers();
      stopSplashAudio();
    };
  }, [clearTimers, finishNow]);

  const startDocking = useCallback(() => {
    if (finishedRef.current) return;
    const sigEl = sigBoxRef.current;
    const fromRect = sigEl?.getBoundingClientRect();
    const toRect = measureTargetBrandRect();

    setPhase('docking');

    if (fromRect && fromRect.width > 10 && fromRect.height > 10) {
      const dx = toRect.left - fromRect.left;
      const dy = toRect.top - fromRect.top;
      const sx = toRect.width / fromRect.width;
      const sy = toRect.height / fromRect.height;

      // Step 1: Lock at exact current viewport coordinates with zero visual jump
      setDock({
        left: fromRect.left,
        top: fromRect.top,
        width: fromRect.width,
        height: fromRect.height,
        dx,
        dy,
        sx,
        sy,
        active: false,
      });

      // Step 2: Trigger GPU-composited FLIP glide on next paint frame
      requestAnimationFrame(() => {
        requestAnimationFrame(() => {
          if (finishedRef.current) return;
          setDock((prev) => (prev ? { ...prev, active: true } : prev));
        });
      });
    }

    // Reveal the real top-left Brand slightly before FLIP finishes for a zero-flash crossfade handoff
    const revealTimer = window.setTimeout(() => {
      if (!finishedRef.current) {
        onRevealTargetBrand();
      }
    }, Math.max(0, SPLASH_DOCK_MS - 150));

    const doneTimer = window.setTimeout(() => {
      finishNow();
    }, SPLASH_DOCK_MS + 30);

    timersRef.current.push(revealTimer, doneTimer);
  }, [finishNow, onRevealTargetBrand]);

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

  const dockStyle: React.CSSProperties | undefined = dock
    ? {
        position: 'fixed',
        left: `${dock.left}px`,
        top: `${dock.top}px`,
        width: `${dock.width}px`,
        height: `${dock.height}px`,
        margin: 0,
        transformOrigin: 'top left',
        transform: dock.active
          ? `translate3d(${dock.dx}px, ${dock.dy}px, 0) scale(${dock.sx}, ${dock.sy})`
          : 'translate3d(0, 0, 0) scale(1, 1)',
      }
    : undefined;

  return (
    <div
      className="literary-splash"
      data-phase={phase}
      data-theme={theme.id}
      data-dark-target={dark ? 'true' : 'false'}
      role="presentation"
      aria-label={`正在进入课程，${theme.authorZh}像素开屏，点击或按 Esc 跳过`}
      onClick={handleSkip}
    >
      <div className="literary-splash-backdrop" aria-hidden="true" />

      <div className="literary-splash-stage">
        <div
          ref={sigBoxRef}
          className="literary-splash-signature-wrap"
          data-docking={dock?.active ? 'active' : dock ? 'locked' : 'center'}
          style={dockStyle}
        >
          <PixelSignatureCanvas
            durationMs={SPLASH_WRITE_MS}
            inkColor="#12463a"
            nibColor="#0c8a69"
            onPenTick={handlePenTick}
            onComplete={handleSignatureComplete}
            className="literary-splash-signature-canvas"
          />
        </div>

        <div className="literary-splash-characters">
          <PixelSceneCanvas theme={theme} className="literary-splash-scene-canvas" />
          <div className="literary-splash-caption">
            <span className="literary-splash-author">{theme.authorZh}</span>
            <span className="literary-splash-sep" aria-hidden="true">·</span>
            <span className="literary-splash-cast">{theme.castZh}</span>
          </div>
        </div>
      </div>

      <button
        type="button"
        className="literary-splash-skip"
        onClick={(e) => {
          e.stopPropagation();
          handleSkip();
        }}
      >
        跳过 · Esc
      </button>
    </div>
  );
};
