import { api } from '../api/client';

let enabledCache = false;
let pendingWordClicks = 0;
let wordClickTimer: ReturnType<typeof setTimeout> | null = null;
let pagehideBound = false;

export function setTelemetryEnabledCache(enabled: boolean): void {
  enabledCache = Boolean(enabled);
  if (!enabledCache) {
    pendingWordClicks = 0;
    if (wordClickTimer !== null) {
      clearTimeout(wordClickTimer);
      wordClickTimer = null;
    }
  } else if (!pagehideBound && typeof window !== 'undefined') {
    pagehideBound = true;
    window.addEventListener('pagehide', flushWordClicks);
  }
}

export function isTelemetryEnabledCache(): boolean {
  return enabledCache;
}

export function getPendingWordClicks(): number {
  return pendingWordClicks;
}

export function getCurrentThemeId(): 'classic' | 'print' | 'film' {
  if (typeof document === 'undefined') return 'classic';
  const ed = document.documentElement.dataset.edition;
  if (ed === 'print' || ed === 'film') return ed;
  return 'classic';
}

export function flushWordClicks(): void {
  if (wordClickTimer !== null) {
    clearTimeout(wordClickTimer);
    wordClickTimer = null;
  }
  if (!enabledCache || pendingWordClicks <= 0) {
    pendingWordClicks = 0;
    return;
  }
  const delta = pendingWordClicks;
  pendingWordClicks = 0;
  void api
    .recordTelemetryEvent({
      event: 'word_click',
      delta,
      theme: getCurrentThemeId(),
    })
    .catch(() => {});
}

export function trackWordClick(): void {
  if (!enabledCache) return;
  pendingWordClicks += 1;
  if (pendingWordClicks >= 10) {
    flushWordClicks();
    return;
  }
  if (wordClickTimer === null) {
    wordClickTimer = setTimeout(flushWordClicks, 15000);
  }
}

export function trackUsageEvent(
  event?: string,
  opts?: { language?: string; theme?: string; errorCode?: string },
): void {
  if (!enabledCache) return;
  void api
    .recordTelemetryEvent({
      event,
      error_code: opts?.errorCode,
      language: opts?.language,
      theme: opts?.theme ?? getCurrentThemeId(),
    })
    .catch(() => {});
}
