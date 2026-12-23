import { describe, expect, it } from 'vitest';
import { parseMediaInput } from '../mediaUrl';

describe('parseMediaInput', () => {
  it('parses YouTube URLs and bare video IDs', () => {
    const res = parseMediaInput('https://youtu.be/dQw4w9WgXcQ?t=30');
    expect(res.ok).toBe(true);
    expect(res.platform).toBe('youtube');
    expect(res.canonicalInput).toBe('https://www.youtube.com/watch?v=dQw4w9WgXcQ');
  });

  it('parses Bilibili BV links with page parameter and share text', () => {
    const share = '【俄语精听】 https://www.bilibili.com/video/BV1xx411c7mD?p=2&vd_source=abc';
    const res = parseMediaInput(share);
    expect(res.ok).toBe(true);
    expect(res.platform).toBe('bilibili');
    expect(res.label).toContain('BV1xx411c7mD');
    expect(res.label).toContain('P2');
  });

  it('parses Bilibili b23.tv short links from mobile share text', () => {
    const res = parseMediaInput('快来看看这个西语采访 https://b23.tv/abc1234。');
    expect(res.ok).toBe(true);
    expect(res.platform).toBe('bilibili');
    expect(res.canonicalInput).toBe('https://b23.tv/abc1234');
  });

  it('parses direct audio/video URLs and generic podcast pages', () => {
    const direct = parseMediaInput('https://cdn.example.com/episode-01.mp3?token=1');
    expect(direct.ok).toBe(true);
    expect(direct.platform).toBe('direct');

    const podcast = parseMediaInput('https://podcast.example.org/episodes/42');
    expect(podcast.ok).toBe(true);
    expect(podcast.platform).toBe('generic');
  });

  it('rejects empty or invalid non-URL text', () => {
    expect(parseMediaInput('').ok).toBe(false);
    expect(parseMediaInput('hello world').ok).toBe(false);
  });
});
