import { preferences } from '../api/session';
import {
  LITERARY_THEMES,
  resolveThemeVariant,
  type LiteraryTheme,
  type LiteraryThemeId,
  type LiteraryWorkVariant,
} from './literaryThemes';

export const SPLASH_ENABLED_KEY = 'slushay_splash_enabled';
export const SPLASH_SOUND_KEY = 'slushay_splash_sound';
export const SPLASH_LAST_THEME_KEY = 'slushay_splash_last_theme';
const SPLASH_BAG_KEY = 'slushay_splash_bag';
const SPLASH_WORK_BAGS_KEY = 'slushay_splash_work_bags';
const SPLASH_LAST_WORKS_KEY = 'slushay_splash_last_works';

let memoryLastTheme: LiteraryThemeId | null = null;
let memoryBag: LiteraryThemeId[] = [];
let memoryWorkBags: Partial<Record<LiteraryThemeId, string[]>> = {};
let memoryLastWorks: Partial<Record<LiteraryThemeId, string>> = {};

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

function clampRng(rng: () => number): number {
  const raw = rng();
  return Number.isFinite(raw) ? Math.min(0.999999, Math.max(0, raw)) : 0;
}

function shuffleWithBoundaryGuard<T>(items: readonly T[], lastItem: T | null | undefined, rng: () => number): T[] {
  const bag = [...items];
  for (let i = bag.length - 1; i > 0; i -= 1) {
    const j = Math.floor(clampRng(rng) * (i + 1));
    [bag[i], bag[j]] = [bag[j], bag[i]];
  }
  if (lastItem !== null && lastItem !== undefined && bag.length > 1 && bag[0] === lastItem) {
    const swapIdx = 1 + Math.floor(clampRng(rng) * (bag.length - 1));
    [bag[0], bag[swapIdx]] = [bag[swapIdx], bag[0]];
  }
  return bag;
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
  const index = Math.floor(clampRng(rng) * pool.length);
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

function readWorkBags(): Partial<Record<LiteraryThemeId, string[]>> {
  const raw = safeGetStorage(SPLASH_WORK_BAGS_KEY);
  if (raw) {
    try {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        return parsed as Partial<Record<LiteraryThemeId, string[]>>;
      }
    } catch {
      // fall back to memory
    }
  }
  return { ...memoryWorkBags };
}

function writeWorkBags(bags: Partial<Record<LiteraryThemeId, string[]>>): void {
  memoryWorkBags = { ...bags };
  safeSetStorage(SPLASH_WORK_BAGS_KEY, JSON.stringify(bags));
}

function readLastWorks(): Partial<Record<LiteraryThemeId, string>> {
  const raw = safeGetStorage(SPLASH_LAST_WORKS_KEY);
  if (raw) {
    try {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        return parsed as Partial<Record<LiteraryThemeId, string>>;
      }
    } catch {
      // fall back to memory
    }
  }
  return { ...memoryLastWorks };
}

function writeLastWorks(lastWorks: Partial<Record<LiteraryThemeId, string>>): void {
  memoryLastWorks = { ...lastWorks };
  safeSetStorage(SPLASH_LAST_WORKS_KEY, JSON.stringify(lastWorks));
}

/**
 * Per-author shuffle-bag selector for works/quotes:
 * - Visits every work/quote of an author before repeating
 * - Never repeats the same work/quote on consecutive visits to that author
 */
export function selectNextWorkForTheme(
  theme: LiteraryTheme,
  rng: () => number = Math.random,
): LiteraryWorkVariant {
  const works = theme.works;
  if (works.length <= 1) {
    return works[0] ?? {
      id: `${theme.id}-default`,
      workTitleZh: theme.workTitleZh,
      castZh: theme.castZh,
      quoteZh: theme.quoteZh,
      quoteRu: theme.quoteRu,
      effect: theme.effect,
    };
  }

  const validIds = new Set(works.map((w) => w.id));
  const allBags = readWorkBags();
  const lastWorks = readLastWorks();
  const lastWorkId = lastWorks[theme.id] ?? null;

  let bag = (allBags[theme.id] ?? []).filter((id) => validIds.has(id));
  if (bag.length === 0) {
    bag = shuffleWithBoundaryGuard(
      works.map((w) => w.id),
      lastWorkId,
      rng,
    );
  }

  let nextWorkId = bag.shift();
  if (!nextWorkId || (lastWorkId && nextWorkId === lastWorkId && works.length > 1)) {
    const pool = works.filter((w) => w.id !== lastWorkId);
    const picked = pool[Math.floor(clampRng(rng) * pool.length)] ?? works[0];
    nextWorkId = picked.id;
    bag = bag.filter((id) => id !== nextWorkId);
  }

  allBags[theme.id] = bag;
  lastWorks[theme.id] = nextWorkId;
  writeWorkBags(allBags);
  writeLastWorks(lastWorks);

  return works.find((w) => w.id === nextWorkId) ?? works[0];
}

/**
 * Dual-layer shuffle-bag selector backed by sessionStorage + memory fallback:
 * 1. Outer bag visits all authors before repeating any author (zero consecutive author repeats).
 * 2. Inner per-author bag rotates all works/quotes of that author without repeats.
 */
export function selectNextSplashTheme(rng: () => number = Math.random): LiteraryTheme {
  const lastId = readLastThemeId();
  let bag = readBag();

  if (bag.length === 0) {
    bag = shuffleWithBoundaryGuard(
      LITERARY_THEMES.map((t) => t.id),
      lastId,
      rng,
    );
  }

  let nextId = bag.shift();
  if (!nextId || (lastId && nextId === lastId && LITERARY_THEMES.length > 1)) {
    const picked = pickNextLiteraryTheme(lastId, rng);
    nextId = picked.id;
    bag = bag.filter((id) => id !== nextId);
  }

  writeBag(bag);
  writeLastThemeId(nextId);

  const baseTheme = LITERARY_THEMES.find((t) => t.id === nextId) ?? LITERARY_THEMES[0];
  const variant = selectNextWorkForTheme(baseTheme, rng);
  return resolveThemeVariant(baseTheme, variant);
}

export function resetSplashSelectorState(): void {
  memoryLastTheme = null;
  memoryBag = [];
  memoryWorkBags = {};
  memoryLastWorks = {};
  try {
    if (typeof sessionStorage !== 'undefined') {
      sessionStorage.removeItem(SPLASH_LAST_THEME_KEY);
      sessionStorage.removeItem(SPLASH_BAG_KEY);
      sessionStorage.removeItem(SPLASH_WORK_BAGS_KEY);
      sessionStorage.removeItem(SPLASH_LAST_WORKS_KEY);
    }
  } catch {
    // ignore
  }
}
