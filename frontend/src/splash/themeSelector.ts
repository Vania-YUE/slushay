import { preferences } from '../api/session';
import { LITERARY_THEMES, type LiteraryTheme, type LiteraryThemeId } from './literaryThemes';

export const SPLASH_ENABLED_KEY = 'slushay_splash_enabled';
export const SPLASH_SOUND_KEY = 'slushay_splash_sound';
export const SPLASH_LAST_THEME_KEY = 'slushay_splash_last_theme';
const SPLASH_BAG_KEY = 'slushay_splash_bag';

let memoryLastTheme: LiteraryThemeId | null = null;
let memoryBag: LiteraryThemeId[] = [];

function safeGetStorage(key: string): string | null {
  try {
    return typeof sessionStorage !== 'undefined' ? sessionStorage.getItem(key) : null;
  } catch {
    return null;
  }
}

function safeSetStorage(key: string, value: string): void {
  try {
    if (typeof sessionStorage !== 'undefined') {
      sessionStorage.setItem(key, value);
    }
  } catch {
    // Ignore private-mode / sandboxed storage errors.
  }
}

export function isSplashEnabled(): boolean {
  try {
    return preferences.getItem(SPLASH_ENABLED_KEY) !== '0';
  } catch {
    return true;
  }
}

export function isSplashSoundEnabled(): boolean {
  try {
    return preferences.getItem(SPLASH_SOUND_KEY) !== '0';
  } catch {
    return true;
  }
}

export function prefersReducedMotion(): boolean {
  try {
    return typeof window !== 'undefined'
      && typeof window.matchMedia === 'function'
      && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  } catch {
    return false;
  }
}

export function shouldPlayVideoSplash(enabled: boolean): boolean {
  return enabled && !prefersReducedMotion();
}

/**
 * Pure non-repeating selector for tests and runtime.
 * Never returns `lastId` when there are 2+ themes.
 */
export function pickNextLiteraryTheme(
  lastId?: LiteraryThemeId | null,
  rng: () => number = Math.random,
  themes: readonly LiteraryTheme[] = LITERARY_THEMES,
): LiteraryTheme {
  if (themes.length === 0) {
    throw new Error('LITERARY_THEMES must not be empty');
  }
  const pool = themes.length > 1 && lastId
    ? themes.filter((item) => item.id !== lastId)
    : themes;
  const raw = rng();
  const clamped = Number.isFinite(raw) ? Math.min(0.999999, Math.max(0, raw)) : 0;
  const index = Math.floor(clamped * pool.length);
  return pool[index] ?? pool[0];
}

function readBag(): LiteraryThemeId[] {
  const raw = safeGetStorage(SPLASH_BAG_KEY);
  if (raw) {
    try {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) {
        const valid = new Set(LITERARY_THEMES.map((t) => t.id));
        return parsed.filter((id): id is LiteraryThemeId => typeof id === 'string' && valid.has(id as LiteraryThemeId));
      }
    } catch {
      // fall back to memory bag
    }
  }
  return [...memoryBag];
}

function writeBag(bag: LiteraryThemeId[]): void {
  memoryBag = [...bag];
  safeSetStorage(SPLASH_BAG_KEY, JSON.stringify(bag));
}

function readLastThemeId(): LiteraryThemeId | null {
  const saved = safeGetStorage(SPLASH_LAST_THEME_KEY);
  if (saved && LITERARY_THEMES.some((t) => t.id === saved)) {
    return saved as LiteraryThemeId;
  }
  return memoryLastTheme;
}

function writeLastThemeId(id: LiteraryThemeId): void {
  memoryLastTheme = id;
  safeSetStorage(SPLASH_LAST_THEME_KEY, id);
}

/**
 * Shuffle-bag selector backed by sessionStorage + memory fallback:
 * - Visits all 6 Russian literature themes before repeating any theme
 * - Guarantees the first draw of a new bag never duplicates the last draw of the previous bag
 */
export function selectNextSplashTheme(rng: () => number = Math.random): LiteraryTheme {
  const lastId = readLastThemeId();
  let bag = readBag();

  if (bag.length === 0) {
    bag = LITERARY_THEMES.map((t) => t.id);
    // Fisher-Yates shuffle
    for (let i = bag.length - 1; i > 0; i -= 1) {
      const j = Math.floor(Math.min(0.999999, Math.max(0, rng())) * (i + 1));
      [bag[i], bag[j]] = [bag[j], bag[i]];
    }
    // Guarantee bag boundary never repeats the immediately preceding theme
    if (lastId && bag.length > 1 && bag[0] === lastId) {
      const swapIdx = 1 + Math.floor(Math.min(0.999999, Math.max(0, rng())) * (bag.length - 1));
      [bag[0], bag[swapIdx]] = [bag[swapIdx], bag[0]];
    }
  }

  let nextId = bag.shift();
  if (!nextId || (lastId && nextId === lastId && LITERARY_THEMES.length > 1)) {
    const picked = pickNextLiteraryTheme(lastId, rng);
    nextId = picked.id;
    bag = bag.filter((id) => id !== nextId);
  }

  writeBag(bag);
  writeLastThemeId(nextId);
  return LITERARY_THEMES.find((t) => t.id === nextId) ?? LITERARY_THEMES[0];
}

export function resetSplashSelectorState(): void {
  memoryLastTheme = null;
  memoryBag = [];
  try {
    if (typeof sessionStorage !== 'undefined') {
      sessionStorage.removeItem(SPLASH_LAST_THEME_KEY);
      sessionStorage.removeItem(SPLASH_BAG_KEY);
    }
  } catch {
    // ignore
  }
}
