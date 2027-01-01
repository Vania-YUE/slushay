import { expect, it } from 'vitest';
import { mapYouTubeError, shouldRetryYouTubeTransport, youtubeWatchUrl } from '../playerAdapter';

it('keeps explicit embed denials separate from transport failures and bot challenges', () => {
  for (const code of [101, 150, 152, 153]) {
    const err = mapYouTubeError(code);
    expect(err.message).toContain(String(code));
    expect(err.message).not.toMatch(/代理|人机验证/);
    expect(shouldRetryYouTubeTransport(code)).toBe(false);
  }
  expect(mapYouTubeError(153).message).toContain('来源信息');
  expect(mapYouTubeError(150).message).toContain('按提示登录');
  for (const code of [-1, -3]) {
    expect(shouldRetryYouTubeTransport(code)).toBe(true);
    for (const reason of ['REQUEST_BLOCKED', 'RATE_LIMITED', 'LOGIN_REQUIRED', 'PRIVATE_VIDEO', 'VIDEO_UNAVAILABLE']) {
      expect(shouldRetryYouTubeTransport(code, reason)).toBe(false);
    }
  }
});

it('opens the original lesson at the current whole second without stale share parameters', () => {
  expect(youtubeWatchUrl('abc_123-xyz', 35999)).toBe('https://www.youtube.com/watch?v=abc_123-xyz&t=35');
  expect(youtubeWatchUrl('abc_123-xyz', 0)).toBe('https://www.youtube.com/watch?v=abc_123-xyz');
});
