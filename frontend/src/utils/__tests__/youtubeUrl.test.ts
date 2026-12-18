import { describe, expect, it } from 'vitest';
import { parseYouTubeUrl } from '../youtubeUrl';

describe('parseYouTubeUrl', () => {
  const validCases: Array<[string, string]> = [
    ['https://www.youtube.com/watch?v=vif8NQcjVf0', 'vif8NQcjVf0'],
    ['https://www.youtube.com/watch?app=desktop&list=PL123&v=I67ilKxL_Ro&t=45s&si=abc', 'I67ilKxL_Ro'],
    ['https://youtu.be/I67ilKxL_Ro?si=share99&t=120&list=PLxyz', 'I67ilKxL_Ro'],
    ['youtu.be/W-3ZOqm-Ozk?t=10', 'W-3ZOqm-Ozk'],
    ['https://m.youtube.com/watch?v=W-3ZOqm-Ozk&feature=share', 'W-3ZOqm-Ozk'],
    ['https://music.youtube.com/watch?v=W-3ZOqm-Ozk&si=abc', 'W-3ZOqm-Ozk'],
    ['https://www.youtube.com/shorts/W-3ZOqm-Ozk?feature=share', 'W-3ZOqm-Ozk'],
    ['https://www.youtube.com/live/W-3ZOqm-Ozk?si=abc', 'W-3ZOqm-Ozk'],
    ['https://www.youtube-nocookie.com/embed/W-3ZOqm-Ozk?start=5', 'W-3ZOqm-Ozk'],
    ['W-3ZOqm-Ozk', 'W-3ZOqm-Ozk'],
    ['分享一期播客 https://youtu.be/I67ilKxL_Ro?si=test&t=45。', 'I67ilKxL_Ro'],
  ];

  it.each(validCases)('normalizes %s -> %s', (input, expectedId) => {
    const res = parseYouTubeUrl(input);
    expect(res.ok).toBe(true);
    if (res.ok) {
      expect(res.videoId).toBe(expectedId);
      expect(res.canonicalUrl).toBe(`https://www.youtube.com/watch?v=${expectedId}`);
    }
  });

  it('rejects unrelated domains and playlist-only URLs', () => {
    expect(parseYouTubeUrl('').ok).toBe(false);
    expect(parseYouTubeUrl('https://example.com/watch?v=vif8NQcjVf0').ok).toBe(false);
    expect(parseYouTubeUrl('https://www.youtube.com/playlist?list=PL12345').ok).toBe(false);
    expect(parseYouTubeUrl('https://youtu.be/short').ok).toBe(false);
  });
});
