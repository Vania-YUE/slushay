import { expect, it, vi } from 'vitest';
import { mapYouTubeError, shouldRetryYouTubeTransport, youtubeWatchUrl, YouTubeShelf } from '../playerAdapter';

it('keeps explicit embed denials separate from transport failures and bot challenges', () => {
  for (const code of [101, 150, 152, 153]) {
    const err = mapYouTubeError(code);
    expect(err.message).toContain(String(code));
    expect(err.message).not.toMatch(/代理|人机验证/);
    expect(shouldRetryYouTubeTransport(code)).toBe(false);
  }
  expect(mapYouTubeError(153).message).toContain('来源信息');
  expect(mapYouTubeError(150).message).toContain('按提示登录');
  expect(shouldRetryYouTubeTransport(-3)).toBe(false);
  expect(shouldRetryYouTubeTransport(-1)).toBe(true);
  for (const reason of ['REQUEST_BLOCKED', 'RATE_LIMITED', 'LOGIN_REQUIRED', 'PRIVATE_VIDEO', 'VIDEO_UNAVAILABLE']) {
    expect(shouldRetryYouTubeTransport(-1, reason)).toBe(false);
  }
});

it.each(['REQUEST_BLOCKED', 'LOGIN_REQUIRED', 'RATE_LIMITED', 'YouTube 要求对媒体请求进行人机验证'])(
  'pauses automatic fallback across lessons after %s without affecting another session', (reason) => {
  vi.useFakeTimers();
  try {
    const shelf = new YouTubeShelf();
    shelf.noteRestriction(reason);
    shelf.clear();
    expect(shelf.canAutoFallback(-1)).toBe(false);
    expect(new YouTubeShelf().canAutoFallback(-1)).toBe(true);
    vi.advanceTimersByTime(600_000);
    expect(shelf.canAutoFallback(-1)).toBe(true);
    expect(shelf.canAutoFallback(150)).toBe(false);
  } finally {
    vi.useRealTimers();
  }
});

it('opens the original lesson at the current whole second without stale share parameters', () => {
  expect(youtubeWatchUrl('abc_123-xyz', 35999)).toBe('https://www.youtube.com/watch?v=abc_123-xyz&t=35');
  expect(youtubeWatchUrl('abc_123-xyz', 0)).toBe('https://www.youtube.com/watch?v=abc_123-xyz');
});
