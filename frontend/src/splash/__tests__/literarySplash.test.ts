import { beforeEach, describe, expect, it } from 'vitest';
import {
  SPLASH_DOCK_MS,
  SPLASH_PAUSE_MS,
  SPLASH_TOTAL_MS,
  SPLASH_WRITE_MS,
} from '../LiterarySplashOverlay';
import { LITERARY_THEMES } from '../literaryThemes';
import {
  pickNextLiteraryTheme,
  resetSplashSelectorState,
  selectNextSplashTheme,
  shouldPlayVideoSplash,
} from '../themeSelector';

describe('16-bit Russian literary splash themes', () => {
  it('defines all 9 literary themes with valid uniform pixel sprite matrices and palettes', () => {
    expect(LITERARY_THEMES).toHaveLength(9);
    const ids = new Set(LITERARY_THEMES.map((t) => t.id));
    expect(ids).toEqual(
      new Set([
        'dostoevsky',
        'pushkin',
        'tolstoy',
        'bulgakov',
        'chekhov',
        'sholokhov',
        'tsvetaeva',
        'akhmatova',
        'mayakovsky',
      ]),
    );

    const effects = new Set(LITERARY_THEMES.map((t) => t.effect));
    expect(effects.size).toBe(9);

    for (const theme of LITERARY_THEMES) {
      expect(theme.workTitleZh).toMatch(/^《.+》/);
      expect(theme.quoteZh.length).toBeGreaterThanOrEqual(6);
      expect(theme.quoteRu).toMatch(/[А-Яа-яЁё]/);
      expect(theme.works.length, `${theme.id} must have at least 3 verified quotes`).toBeGreaterThanOrEqual(3);
      const workIds = new Set<string>();
      const quoteRuSet = new Set<string>();
      for (const work of theme.works) {
        expect(work.workTitleZh).toMatch(/^《.+》/);
        expect(work.quoteZh.length).toBeGreaterThanOrEqual(6);
        expect(work.quoteRu).toMatch(/[А-Яа-яЁё]/);
        workIds.add(work.id);
        quoteRuSet.add(work.quoteRu);
      }
      expect(workIds.size).toBe(theme.works.length);
      expect(quoteRuSet.size).toBe(theme.works.length);
      expect(theme.sprites).toHaveLength(3);
      for (const sprite of theme.sprites) {
        expect(sprite.frameA.length).toBeGreaterThanOrEqual(16);
        const expectedWidth = sprite.frameA[0].length;
        for (const row of sprite.frameA) {
          expect(row.length).toBe(expectedWidth);
          for (const ch of row) {
            if (ch !== '.') {
              expect(sprite.palette[ch], `${theme.id}/${sprite.id} missing color '${ch}'`).toBeTruthy();
            }
          }
        }
        if (sprite.frameB) {
          expect(sprite.frameB.length).toBe(sprite.frameA.length);
          for (const row of sprite.frameB) {
            expect(row.length).toBe(expectedWidth);
            for (const ch of row) {
              if (ch !== '.') {
                expect(sprite.palette[ch], `${theme.id}/${sprite.id} frameB missing color '${ch}'`).toBeTruthy();
              }
            }
          }
        }
      }
    }
  });

  it('uses an unhurried splash cadence with full writing, appreciation pause, and expressive FLIP dock', () => {
    expect(SPLASH_WRITE_MS).toBe(2800);
    expect(SPLASH_PAUSE_MS).toBeGreaterThanOrEqual(800);
    expect(SPLASH_DOCK_MS).toBeGreaterThanOrEqual(850);
    expect(SPLASH_TOTAL_MS).toBeGreaterThanOrEqual(4200);
    expect(SPLASH_WRITE_MS + SPLASH_PAUSE_MS + SPLASH_DOCK_MS).toBe(SPLASH_TOTAL_MS);
  });
});

describe('anti-repeat theme selector & playback guard', () => {
  beforeEach(() => {
    resetSplashSelectorState();
  });

  it('never repeats the immediately preceding theme in pickNextLiteraryTheme', () => {
    for (const theme of LITERARY_THEMES) {
      for (let i = 0; i < 20; i += 1) {
        const next = pickNextLiteraryTheme(theme.id, () => i / 20);
        expect(next.id).not.toBe(theme.id);
      }
    }
  });

  it('cycles all 9 themes per bag and never repeats across bag boundaries', () => {
    let seed = 1337;
    const rng = () => {
      seed = (seed * 16807) % 2147483647;
      return (seed - 1) / 2147483646;
    };

    const history: string[] = [];
    for (let i = 0; i < 36; i += 1) {
      const picked = selectNextSplashTheme(rng);
      if (history.length > 0) {
        expect(picked.id).not.toBe(history[history.length - 1]);
      }
      history.push(picked.id);
    }

    // Every 9-draw window covers all 9 Russian literary themes
    for (let start = 0; start < 36; start += 9) {
      expect(new Set(history.slice(start, start + 9)).size).toBe(9);
    }
  });

  it('gives Tsvetaeva, Akhmatova, and Mayakovsky 4 distinct works each and rotates all works without repeats', () => {
    let seed = 4242;
    const rng = () => {
      seed = (seed * 16807) % 2147483647;
      return (seed - 1) / 2147483646;
    };

    for (const poetId of ['tsvetaeva', 'akhmatova', 'mayakovsky'] as const) {
      const poet = LITERARY_THEMES.find((t) => t.id === poetId)!;
      expect(poet.works).toHaveLength(4);
      const distinctTitles = new Set(poet.works.map((w) => w.workTitleZh));
      expect(distinctTitles.size).toBe(4);
    }

    // Draw 36 times (4 full cycles of 9 authors) and verify every author rotates works without consecutive repeats
    const byAuthor = new Map<string, string[]>();
    for (let i = 0; i < 36; i += 1) {
      const picked = selectNextSplashTheme(rng);
      const list = byAuthor.get(picked.id) ?? [];
      if (list.length > 0) {
        expect(picked.activeWorkId).not.toBe(list[list.length - 1]);
      }
      list.push(picked.activeWorkId ?? '');
      byAuthor.set(picked.id, list);
    }

    for (const poetId of ['tsvetaeva', 'akhmatova', 'mayakovsky'] as const) {
      const seen = byAuthor.get(poetId) ?? [];
      expect(seen).toHaveLength(4);
      expect(new Set(seen).size).toBe(4);
    }
  });

  it('respects the splash enabled toggle', () => {
    expect(shouldPlayVideoSplash(false)).toBe(false);
    expect(shouldPlayVideoSplash(true)).toBe(true);
  });
});
