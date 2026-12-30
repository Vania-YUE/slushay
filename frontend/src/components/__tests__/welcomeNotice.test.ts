import { beforeEach, describe, expect, it } from 'vitest';
import {
  dismissWelcomeNoticePermanently,
  isWelcomeNoticeDismissed,
  shouldAutoShowWelcomeNotice,
  WELCOME_NOTICE_DISMISSED_KEY,
  WELCOME_NOTICE_ITEMS,
} from '../WelcomeNoticeModal';

const store = new Map<string, string>();
Object.defineProperty(globalThis, 'localStorage', {
  configurable: true,
  value: {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => { store.set(k, String(v)); },
    removeItem: (k: string) => { store.delete(k); },
    clear: () => { store.clear(); },
  },
});

describe('WelcomeNoticeModal helpers', () => {
  beforeEach(() => {
    store.clear();
  });

  it('shows on home page for brand-new users and hides during boot or direct study route', () => {
    expect(isWelcomeNoticeDismissed()).toBe(false);
    expect(
      shouldAutoShowWelcomeNotice({
        booting: false,
        activeVideoId: null,
        dismissedForever: false,
        dismissedSession: false,
      }),
    ).toBe(true);
    expect(
      shouldAutoShowWelcomeNotice({
        booting: true,
        activeVideoId: null,
        dismissedForever: false,
        dismissedSession: false,
      }),
    ).toBe(false);
    expect(
      shouldAutoShowWelcomeNotice({
        booting: false,
        activeVideoId: 12,
        dismissedForever: false,
        dismissedSession: false,
      }),
    ).toBe(false);
  });

  it('persists permanent dismissal for 不再提示 while session close does not touch storage', () => {
    expect(
      shouldAutoShowWelcomeNotice({
        booting: false,
        activeVideoId: null,
        dismissedForever: false,
        dismissedSession: true,
      }),
    ).toBe(false);
    expect(store.get(WELCOME_NOTICE_DISMISSED_KEY)).toBeUndefined();

    dismissWelcomeNoticePermanently();
    expect(store.get(WELCOME_NOTICE_DISMISSED_KEY)).toBe('1');
    expect(isWelcomeNoticeDismissed()).toBe(true);
    expect(
      shouldAutoShowWelcomeNotice({
        booting: false,
        activeVideoId: null,
        dismissedForever: isWelcomeNoticeDismissed(),
        dismissedSession: false,
      }),
    ).toBe(false);
  });

  it('keeps four concise user-facing guidance points', () => {
    expect(WELCOME_NOTICE_ITEMS.length).toBe(4);
    for (const item of WELCOME_NOTICE_ITEMS) {
      expect(item.label.length).toBeGreaterThan(0);
      expect(item.text.length).toBeGreaterThan(10);
    }
  });
});
