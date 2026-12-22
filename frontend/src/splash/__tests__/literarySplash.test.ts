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
  it('defines all 6 literary themes with valid uniform pixel sprite matrices and palettes', () => {
    expect(LITERARY_THEMES).toHaveLength(6);
    const ids = new Set(LITERARY_THEMES.map((t) => t.id));
    expect(ids).toEqual(
      new Set(['dostoevsky', 'pushkin', 'tolstoy', 'bulgakov', 'chekhov', 'sholokhov']),
    );

    const effects = new Set(LITERARY_THEMES.map((t) => t.effect));
    expect(effects.size).toBe(6);

    for (const theme of LITERARY_THEMES) {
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

  it('keeps total splash timing strictly within 2.2s - 2.6s with ~0.25s pause and 0.55s-0.70s FLIP dock', () => {
    expect(SPLASH_TOTAL_MS).toBeGreaterThanOrEqual(2200);
    expect(SPLASH_TOTAL_MS).toBeLessThanOrEqual(2600);
    expect(SPLASH_PAUSE_MS).toBeGreaterThanOrEqual(220);
    expect(SPLASH_PAUSE_MS).toBeLessThanOrEqual(280);
    expect(SPLASH_DOCK_MS).toBeGreaterThanOrEqual(550);
    expect(SPLASH_DOCK_MS).toBeLessThanOrEqual(700);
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

  it('cycles all 6 themes per bag and never repeats across bag boundaries', () => {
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

    // Every 6-draw window covers all 6 Russian literary themes
    for (let start = 0; start < 36; start += 6) {
      expect(new Set(history.slice(start, start + 6)).size).toBe(6);
    }
  });

  it('respects the splash enabled toggle', () => {
    expect(shouldPlayVideoSplash(false)).toBe(false);
    expect(shouldPlayVideoSplash(true)).toBe(true);
  });
});
