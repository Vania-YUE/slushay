import type React from 'react';
import { flushSync } from 'react-dom';
import { preferences } from '../api/session';

export type Theme = 'light' | 'dark';

const STORAGE_KEY = 'slushay_dark';
const THEME_COLOR_DARK = '#111616';
const THEME_COLOR_LIGHT = '#f6f7f4';
const REVEAL_DURATION_MS = 480;
const REVEAL_EASING = 'cubic-bezier(.4, 0, .2, 1)';

type ViewTransitionLike = {
  ready: Promise<void>;
  finished: Promise<void>;
  skipTransition?: () => void;
};

type DocumentWithViewTransition = Document & {
  startViewTransition?: (updateCallback: () => void | Promise<void>) => ViewTransitionLike;
};

let running: ViewTransitionLike | null = null;

export function readInitialDark(): boolean {
  try {
    const saved = preferences.getItem(STORAGE_KEY);
    if (saved === '0') return false;
    if (saved === '1') return true;
  } catch {
    // Fall back to pre-painted root class when storage is unavailable
  }
  if (typeof document !== 'undefined') {
    const root = document.documentElement;
    if (root.dataset.theme === 'light') return false;
    if (root.dataset.theme === 'dark') return true;
    return root.classList.contains('dark');
  }
  return true;
}

export function applyTheme(dark: boolean, persist = true): void {
  const root = document.documentElement;
  const theme: Theme = dark ? 'dark' : 'light';
  root.classList.toggle('dark', dark);
  root.dataset.theme = theme;
  root.style.colorScheme = theme;

  const meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]');
  if (meta) {
    meta.content = dark ? THEME_COLOR_DARK : THEME_COLOR_LIGHT;
  }

  if (persist) {
    try {
      preferences.setItem(STORAGE_KEY, dark ? '1' : '0');
    } catch {
      // Ignore storage quota or private mode errors
    }
  }
}

export function computeRevealOriginAndRadius(
  button: HTMLElement,
  event: Pick<React.MouseEvent<HTMLElement>, 'detail' | 'clientX' | 'clientY'>,
  viewportWidth: number = window.innerWidth,
  viewportHeight: number = window.innerHeight,
): { x: number; y: number; endRadius: number } {
  const rect = button.getBoundingClientRect();
  // Keyboard activation (Enter/Space) yields detail === 0 and clientX/Y === 0; anchor at button center.
  const useCenter = event.detail === 0 || (event.clientX === 0 && event.clientY === 0);
  const x = useCenter ? rect.left + rect.width / 2 : event.clientX;
  const y = useCenter ? rect.top + rect.height / 2 : event.clientY;
  const endRadius = Math.hypot(
    Math.max(x, viewportWidth - x),
    Math.max(y, viewportHeight - y),
  );
  return { x, y, endRadius };
}

export function toggleThemeWithReveal(
  e: React.MouseEvent<HTMLButtonElement>,
  nextDark: boolean,
  onChange?: (dark: boolean) => void,
): void {
  const root = document.documentElement;
  const { x, y, endRadius } = computeRevealOriginAndRadius(e.currentTarget, e);

  const reduce =
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const doc = document as DocumentWithViewTransition;

  if (typeof doc.startViewTransition !== 'function' || reduce) {
    applyTheme(nextDark);
    onChange?.(nextDark);
    return;
  }

  try {
    running?.skipTransition?.();
  } catch {
    // Ignore if previous transition already settled
  }

  const toDark = nextDark;
  root.dataset.themeTransition = toDark ? 'to-dark' : 'to-light';

  const vt = doc.startViewTransition(() => {
    applyTheme(nextDark);
    if (onChange) {
      flushSync(() => onChange(nextDark));
    }
  });
  running = vt;

  vt.ready
    .then(() => {
      if (typeof root.animate !== 'function') return;
      const clip = [
        `circle(0px at ${x}px ${y}px)`,
        `circle(${endRadius}px at ${x}px ${y}px)`,
      ];
      root.animate(
        { clipPath: toDark ? clip : [...clip].reverse() },
        {
          duration: REVEAL_DURATION_MS,
          easing: REVEAL_EASING,
          // Light -> Dark: new (dark) layer expands from button; Dark -> Light: old (dark) layer shrinks into button
          pseudoElement: toDark ? '::view-transition-new(root)' : '::view-transition-old(root)',
        },
      );
    })
    .catch(() => {
      // Transition was skipped or aborted; theme state is already updated
    });

  vt.finished
    .catch(() => {
      // Ignore AbortError from rapid clicks skipping an in-flight transition
    })
    .finally(() => {
      if (running === vt) {
        delete root.dataset.themeTransition;
        running = null;
      }
    });
}

export function _resetThemeTransitionForTest(): void {
  running = null;
  if (typeof document !== 'undefined') {
    delete document.documentElement.dataset.themeTransition;
  }
}
