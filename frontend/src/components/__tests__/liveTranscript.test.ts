import { describe, expect, it } from 'vitest';
import { activePreview } from '../LiveTranscript';

describe('live transcript clock', () => {
  const cues = [
    { start_ms: 300, end_ms: 800, text: 'Hello' },
    { start_ms: 900, end_ms: 1400, text: 'World' },
  ];

  it('respects gaps, boundaries and the unfinished tail', () => {
    expect([299, 300, 799, 800, 899, 900, 1400, 1800000].map(t => activePreview(cues, t)))
      .toEqual([-1, 0, 0, -1, -1, 1, -1, -1]);
    expect(activePreview(undefined, 500)).toBe(-1);
  });

  it('follows a seek back after the stream grows', () => {
    const long = Array.from({ length: 1800 }, (_, i) => ({
      start_ms: i * 1000, end_ms: (i + 1) * 1000, text: String(i),
    }));
    expect(activePreview(long, 1799500)).toBe(1799);
    expect(activePreview(long, 100)).toBe(0);
  });
});
