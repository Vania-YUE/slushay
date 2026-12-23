import { Capacitor } from '@capacitor/core';
import { App as CapApp } from '@capacitor/app';
import { Preferences } from '@capacitor/preferences';

declare global {
  interface Window {
    __SLUSHAY_PENDING_SHARE__?: string;
    SlushayAndroid?: {
      consumePendingShare?: () => string;
    };
  }
}

export function isNativeApp(): boolean {
  try {
    return Capacitor.isNativePlatform();
  } catch {
    return false;
  }
}

export function isNativeAndroid(): boolean {
  try {
    return Capacitor.isNativePlatform() && Capacitor.getPlatform() === 'android';
  } catch {
    return false;
  }
}

export async function nativePrefGet(key: string): Promise<string | null> {
  if (!isNativeApp()) return null;
  try {
    const res = await Preferences.get({ key });
    return res.value ?? null;
  } catch {
    return null;
  }
}

export function nativePrefSet(key: string, value: string): void {
  if (!isNativeApp()) return;
  void Preferences.set({ key, value }).catch(() => {});
}

export function nativePrefRemove(key: string): void {
  if (!isNativeApp()) return;
  void Preferences.remove({ key }).catch(() => {});
}

export async function hydrateKeysFromNativePrefs(keys: string[]): Promise<boolean> {
  if (!isNativeApp() || typeof localStorage === 'undefined') return false;
  let hydrated = false;
  for (const key of keys) {
    try {
      const existing = localStorage.getItem(key);
      if (existing !== null) continue;
      const val = await nativePrefGet(key);
      if (val !== null) {
        localStorage.setItem(key, val);
        hydrated = true;
      }
    } catch {
      // ignore individual key errors
    }
  }
  return hydrated;
}

export function extractShareTextFromDeepLink(url: string): string {
  try {
    const parsed = new URL(url);
    const q = parsed.searchParams.get('url') || parsed.searchParams.get('text') || '';
    return q.trim();
  } catch {
    return '';
  }
}

export function subscribeIncomingShares(onShareText: (text: string) => void): () => void {
  const deliver = (raw: string | undefined | null) => {
    const text = (raw || '').trim();
    if (text) onShareText(text);
  };

  // 1. Drain any cold-start share injected by Android MainActivity.java before React mounted
  if (typeof window !== 'undefined') {
    const fromBridge = window.SlushayAndroid?.consumePendingShare?.() || '';
    const fromGlobal = window.__SLUSHAY_PENDING_SHARE__ || '';
    if (window.__SLUSHAY_PENDING_SHARE__) delete window.__SLUSHAY_PENDING_SHARE__;
    const initial = (fromBridge || fromGlobal).trim();
    if (initial) {
      queueMicrotask(() => deliver(initial));
    }
  }

  // 2. Listen for warm ACTION_SEND share events dispatched by MainActivity.java
  const onDomShare = (event: Event) => {
    const detail = (event as CustomEvent<{ text?: string }>).detail;
    deliver(detail?.text);
  };
  if (typeof window !== 'undefined') {
    window.addEventListener('slushay:share', onDomShare);
  }

  // 3. Listen for Capacitor deep links (slushay://import?url=...) and Android hardware back button
  let appUrlHandle: { remove: () => Promise<void> } | null = null;
  let backHandle: { remove: () => Promise<void> } | null = null;

  if (isNativeApp()) {
    void CapApp.addListener('appUrlOpen', (data) => {
      const shared = extractShareTextFromDeepLink(data.url || '');
      deliver(shared || data.url);
    }).then((h) => {
      appUrlHandle = h;
    }).catch(() => {});

    void CapApp.addListener('backButton', ({ canGoBack }) => {
      if (typeof window !== 'undefined' && (location.hash.startsWith('#study/') || canGoBack)) {
        window.history.back();
      } else {
        void CapApp.minimizeApp().catch(() => {});
      }
    }).then((h) => {
      backHandle = h;
    }).catch(() => {});
  }

  return () => {
    if (typeof window !== 'undefined') {
      window.removeEventListener('slushay:share', onDomShare);
    }
    void appUrlHandle?.remove();
    void backHandle?.remove();
  };
}
