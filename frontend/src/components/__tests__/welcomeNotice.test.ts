import { beforeEach, describe, expect, it } from 'vitest';
import {
  dismissWelcomeNoticePermanently,
  isWelcomeNoticeDismissed,
  shouldAutoShowTelemetryPrompt,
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

  it('explains first import, delayed subtitles and YouTube verification without promising playback', () => {
    expect(WELCOME_NOTICE_ITEMS.length).toBe(3);
    const joined = WELCOME_NOTICE_ITEMS.map((i) => `${i.label}:${i.text}`).join('\n');
    expect(joined).toContain('转写');
    expect(joined).toContain('重试 YouTube 嵌入');
    expect(joined).toContain('本地音视频');
    expect(joined).toContain('1736660235');
    for (const item of WELCOME_NOTICE_ITEMS) {
      expect(item.label.length).toBeGreaterThan(0);
      expect(item.text.length).toBeGreaterThan(10);
    }
  });

  it('prevents double-popup when welcome notice closes in the same session', () => {
    // Standalone telemetry prompt shows for existing admin users who dismissed old notice
    expect(
      shouldAutoShowTelemetryPrompt({
        booting: false,
        activeVideoId: null,
        welcomeNoticeOpen: false,
        isAdmin: true,
        consent: 'undecided',
        dismissedSession: false,
      }),
    ).toBe(true);

    // Must NOT pop up again once user dismissed the welcome notice in the same session
    expect(
      shouldAutoShowTelemetryPrompt({
        booting: false,
        activeVideoId: null,
        welcomeNoticeOpen: false,
        isAdmin: true,
        consent: 'undecided',
        dismissedSession: true,
      }),
    ).toBe(false);

    // Must NOT show when already decided or for non-admin users
    expect(
      shouldAutoShowTelemetryPrompt({
        booting: false,
        activeVideoId: null,
        welcomeNoticeOpen: false,
        isAdmin: true,
        consent: 'declined',
        dismissedSession: false,
      }),
    ).toBe(false);
    expect(
      shouldAutoShowTelemetryPrompt({
        booting: false,
        activeVideoId: null,
        welcomeNoticeOpen: false,
        isAdmin: false,
        consent: 'undecided',
        dismissedSession: false,
      }),
    ).toBe(false);
  });
});
