import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getApiBaseUrl, resolveApiUrl, setApiBaseUrl } from '../../api/session';
import { extractShareTextFromDeepLink, subscribeIncomingShares } from '../androidBridge';

function createMemoryStorage(): Storage {
  const store = new Map<string, string>();
  return {
    get length() {
      return store.size;
    },
    clear: () => store.clear(),
    getItem: (k: string) => (store.has(k) ? store.get(k)! : null),
    key: (i: number) => [...store.keys()][i] ?? null,
    removeItem: (k: string) => {
      store.delete(k);
    },
    setItem: (k: string, v: string) => {
      store.set(k, String(v));
    },
  };
}

describe('androidBridge and runtime server URL', () => {
  beforeEach(() => {
    vi.stubGlobal('localStorage', createMemoryStorage());
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('extracts shared links from slushay://import deep links', () => {
    const url = 'slushay://import?url=' + encodeURIComponent('https://b23.tv/abc1234');
    expect(extractShareTextFromDeepLink(url)).toBe('https://b23.tv/abc1234');
    expect(extractShareTextFromDeepLink('not-a-url')).toBe('');
  });

  it('drains cold-start pending share from SlushayAndroid bridge and handles warm share events', async () => {
    const listeners = new Map<string, Set<(e: Event) => void>>();
    let pending = '【俄语采访】 https://b23.tv/xyz999';
    const fakeWindow = {
      SlushayAndroid: {
        consumePendingShare: () => {
          const val = pending;
          pending = '';
          return val;
        },
      },
      addEventListener: (type: string, fn: (e: Event) => void) => {
        if (!listeners.has(type)) listeners.set(type, new Set());
        listeners.get(type)!.add(fn);
      },
      removeEventListener: (type: string, fn: (e: Event) => void) => {
        listeners.get(type)?.delete(fn);
      },
    };
    vi.stubGlobal('window', fakeWindow);

    const received: string[] = [];
    const unsub = subscribeIncomingShares((text) => received.push(text));
    await Promise.resolve();
    expect(received).toEqual(['【俄语采访】 https://b23.tv/xyz999']);

    // Warm share event
    for (const fn of listeners.get('slushay:share') || []) {
      fn({ detail: { text: 'https://youtu.be/dQw4w9WgXcQ' } } as unknown as Event);
    }
    expect(received).toEqual(['【俄语采访】 https://b23.tv/xyz999', 'https://youtu.be/dQw4w9WgXcQ']);
    unsub();
  });

  it('persists and validates custom cloud server URL override for Android APK', () => {
    expect(setApiBaseUrl('https://learn.example.top/')).toBe('https://learn.example.top');
    expect(getApiBaseUrl()).toBe('https://learn.example.top');
    expect(resolveApiUrl('/api/health')).toBe('https://learn.example.top/api/health');
    expect(() => setApiBaseUrl('ftp://bad.example.com')).toThrow();
    expect(setApiBaseUrl('')).toBe('');
  });
});
