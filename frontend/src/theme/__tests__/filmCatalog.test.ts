import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  buildTrackShots,
  DEFAULT_FILM_REEL_IDS,
  FILM_CATALOG,
  loadSavedFilmReel,
  replaceReelSlot,
  sanitizeReelIds,
  saveFilmReel,
} from '../filmCatalog';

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

describe('filmCatalog personalized 35mm single-slot reel', () => {
  beforeEach(() => {
    vi.stubGlobal('localStorage', createMemoryStorage());
  });

  it('includes the world art-cinema clips alongside the 12 classic clips', () => {
    const ids = FILM_CATALOG.map((c) => c.id);
    expect(ids).toContain('breathless');
    expect(ids).toContain('yiyi');
    expect(ids).toContain('yiyi_mcdonalds');
    expect(ids).toContain('yiyi_funeral');
    expect(ids).toContain('eighthalf');
    expect(ids).toContain('burning_dance');
    expect(ids).toContain('burning_snow');
    expect(ids).toContain('burning_tears');
    expect(ids).toContain('brutalist_sparks');
    expect(ids).toContain('brutalist_liberty');
    expect(ids).toContain('brutalist_architecture');
    expect(ids).toContain('paris_booth');
    expect(ids).toContain('paris_super8');
    expect(ids).toContain('paris_stairs');
    expect(ids).toContain('ran_meadow');
    expect(ids).toContain('ran_castle');
    expect(ids).toContain('ran_cavalry');
    expect(FILM_CATALOG).toHaveLength(29);
  });

  it('replaces a single slot or two slots without modifying any other slot', () => {
    const afterOne = replaceReelSlot(DEFAULT_FILM_REEL_IDS, 0, 'breathless');
    expect(afterOne[0]).toBe('breathless');
    expect(afterOne.slice(1)).toEqual(DEFAULT_FILM_REEL_IDS.slice(1));

    const afterTwo = replaceReelSlot(afterOne, 1, 'yiyi');
    expect(afterTwo[0]).toBe('breathless');
    expect(afterTwo[1]).toBe('yiyi');
    expect(afterTwo.slice(2)).toEqual(DEFAULT_FILM_REEL_IDS.slice(2));
  });

  it('allows the same clip in multiple distinct slots while stripping unknown IDs', () => {
    expect(sanitizeReelIds([])).toEqual([...DEFAULT_FILM_REEL_IDS]);
    expect(sanitizeReelIds(['breathless', 'unknown_clip', 'breathless', 'yiyi'])).toEqual([
      'breathless',
      'breathless',
      'yiyi',
    ]);
  });

  it('persists single-slot replacements and builds full marquee tracks', () => {
    const custom = replaceReelSlot(
      replaceReelSlot(DEFAULT_FILM_REEL_IDS, 0, 'breathless'),
      1,
      'yiyi',
    );
    saveFilmReel(custom);
    expect(loadSavedFilmReel()).toEqual(custom);

    const shots = buildTrackShots(['breathless', 'yiyi'], 12);
    expect(shots).toHaveLength(12);
    expect(shots[0].id).toBe('breathless');
    expect(shots[1].id).toBe('yiyi');
  });
});
