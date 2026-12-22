import type React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

function createMockStorage(): Storage {
  const store = new Map<string, string>();
  return {
    get length() {
      return store.size;
    },
    clear() {
      store.clear();
    },
    getItem(key: string) {
      return store.has(key) ? store.get(key)! : null;
    },
    key(index: number) {
      return Array.from(store.keys())[index] ?? null;
    },
    removeItem(key: string) {
      store.delete(key);
    },
    setItem(key: string, value: string) {
      store.set(key, String(value));
    },
  };
}

function createMockRoot() {
  const classes = new Set<string>(['dark']);
  const dataset: Record<string, string> = { theme: 'dark' };
  const style: Record<string, string> = { colorScheme: 'dark' };
  const animate = vi.fn();
  return {
    classes,
    dataset,
    style,
    animate,
    classList: {
      toggle(token: string, force?: boolean) {
        const next = force ?? !classes.has(token);
        if (next) classes.add(token);
        else classes.delete(token);
        return next;
      },
      contains(token: string) {
        return classes.has(token);
      },
    },
  };
}

function createFakeButton(rect = { left: 1180, top: 14, width: 36, height: 36 }) {
  return {
    getBoundingClientRect: () => ({
      ...rect,
      right: rect.left + rect.width,
      bottom: rect.top + rect.height,
      x: rect.left,
      y: rect.top,
      toJSON: () => ({}),
    }),
  } as unknown as HTMLButtonElement;
}

describe('toggleThemeWithReveal', () => {
  let root: ReturnType<typeof createMockRoot>;
  let metaThemeColor: { content: string };
  let reducedMotion = false;
  let storage: Storage;

  beforeEach(() => {
    vi.resetModules();
    root = createMockRoot();
    metaThemeColor = { content: '#111616' };
    reducedMotion = false;
    storage = createMockStorage();

    vi.stubGlobal('localStorage', storage);
    vi.stubGlobal('sessionStorage', createMockStorage());
    vi.stubGlobal('window', {
      innerWidth: 1280,
      innerHeight: 800,
      matchMedia: vi.fn(() => ({ matches: reducedMotion })),
    });
    vi.stubGlobal('document', {
      documentElement: root,
      querySelector: vi.fn((sel: string) => (sel === 'meta[name="theme-color"]' ? metaThemeColor : null)),
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('computes click origin for mouse events and button center for keyboard activation', async () => {
    const { computeRevealOriginAndRadius } = await import('../toggleTheme');
    const button = createFakeButton({ left: 1200, top: 20, width: 36, height: 36 });

    const mouse = computeRevealOriginAndRadius(button, { detail: 1, clientX: 1210, clientY: 32 }, 1280, 800);
    expect(mouse.x).toBe(1210);
    expect(mouse.y).toBe(32);
    expect(mouse.endRadius).toBeCloseTo(Math.hypot(1210, 800 - 32), 6);

    const keyboard = computeRevealOriginAndRadius(button, { detail: 0, clientX: 0, clientY: 0 }, 1280, 800);
    expect(keyboard.x).toBe(1218);
    expect(keyboard.y).toBe(38);
    expect(keyboard.endRadius).toBeCloseTo(Math.hypot(1218, 800 - 38), 6);
  });

  it('falls back immediately without View Transitions API or when reduced motion is enabled', async () => {
    const { toggleThemeWithReveal } = await import('../toggleTheme');
    const button = createFakeButton();
    const onChange = vi.fn();
    const ev = { currentTarget: button, detail: 1, clientX: 1200, clientY: 30 } as React.MouseEvent<HTMLButtonElement>;

    // Unsupported browser (no startViewTransition)
    toggleThemeWithReveal(ev, false, onChange);
    expect(root.classList.contains('dark')).toBe(false);
    expect(root.dataset.theme).toBe('light');
    expect(root.style.colorScheme).toBe('light');
    expect(metaThemeColor.content).toBe('#f6f7f4');
    expect(storage.getItem('slushay_dark')).toBe('0');
    expect(onChange).toHaveBeenCalledWith(false);
    expect(root.animate).not.toHaveBeenCalled();

    // Reduced motion enabled even when startViewTransition exists
    reducedMotion = true;
    const startVT = vi.fn();
    (document as unknown as Record<string, unknown>).startViewTransition = startVT;
    toggleThemeWithReveal(ev, true, onChange);
    expect(startVT).not.toHaveBeenCalled();
    expect(root.classList.contains('dark')).toBe(true);
    expect(root.dataset.theme).toBe('dark');
    expect(metaThemeColor.content).toBe('#111616');
    expect(storage.getItem('slushay_dark')).toBe('1');
  });

  it('animates circular reveal with proper pseudo-element direction and cleans up transition state', async () => {
    const { toggleThemeWithReveal } = await import('../toggleTheme');
    const button = createFakeButton({ left: 1200, top: 20, width: 36, height: 36 });
    const ev = { currentTarget: button, detail: 1, clientX: 1218, clientY: 38 } as React.MouseEvent<HTMLButtonElement>;

    let resolveReady!: () => void;
    let resolveFinished!: () => void;
    const startVT = vi.fn((cb: () => void) => {
      cb();
      return {
        ready: new Promise<void>((r) => { resolveReady = r; }),
        finished: new Promise<void>((r) => { resolveFinished = r; }),
        skipTransition: vi.fn(),
      };
    });
    (document as unknown as Record<string, unknown>).startViewTransition = startVT;

    // Dark -> Light: old(root) shrinks from endRadius -> 0px
    toggleThemeWithReveal(ev, false);
    expect(root.dataset.themeTransition).toBe('to-light');
    expect(root.classList.contains('dark')).toBe(false);
    resolveReady();
    await Promise.resolve();
    await Promise.resolve();
    expect(root.animate).toHaveBeenCalledTimes(1);
    const [keyframes1, opts1] = root.animate.mock.calls[0];
    expect(opts1.pseudoElement).toBe('::view-transition-old(root)');
    expect(keyframes1.clipPath[1]).toBe('circle(0px at 1218px 38px)');
    resolveFinished();
    await Promise.resolve();
    await Promise.resolve();
    expect(root.dataset.themeTransition).toBeUndefined();

    // Light -> Dark: new(root) expands from 0px -> endRadius
    toggleThemeWithReveal(ev, true);
    expect(root.dataset.themeTransition).toBe('to-dark');
    expect(root.classList.contains('dark')).toBe(true);
    resolveReady();
    await Promise.resolve();
    await Promise.resolve();
    expect(root.animate).toHaveBeenCalledTimes(2);
    const [keyframes2, opts2] = root.animate.mock.calls[1];
    expect(opts2.pseudoElement).toBe('::view-transition-new(root)');
    expect(keyframes2.clipPath[0]).toBe('circle(0px at 1218px 38px)');
    resolveFinished();
    await Promise.resolve();
    await Promise.resolve();
    expect(root.dataset.themeTransition).toBeUndefined();
  });

  it('skips in-flight transition on rapid clicks without clearing the newer transition state', async () => {
    const { toggleThemeWithReveal } = await import('../toggleTheme');
    const button = createFakeButton();
    const ev = { currentTarget: button, detail: 1, clientX: 1200, clientY: 30 } as React.MouseEvent<HTMLButtonElement>;

    const transitions: Array<{
      skipTransition: ReturnType<typeof vi.fn>;
      resolveFinished: () => void;
    }> = [];

    (document as unknown as Record<string, unknown>).startViewTransition = vi.fn((cb: () => void) => {
      cb();
      let resolveFinished!: () => void;
      const skipTransition = vi.fn();
      transitions.push({ skipTransition, resolveFinished });
      return {
        ready: Promise.resolve(),
        finished: new Promise<void>((r) => {
          transitions[transitions.length - 1].resolveFinished = r;
        }),
        skipTransition,
      };
    });

    toggleThemeWithReveal(ev, false);
    expect(root.dataset.themeTransition).toBe('to-light');

    // Second click before first finishes
    toggleThemeWithReveal(ev, true);
    expect(transitions[0].skipTransition).toHaveBeenCalledTimes(1);
    expect(root.dataset.themeTransition).toBe('to-dark');

    // First transition settling late must NOT clear the active second transition's attribute
    transitions[0].resolveFinished();
    await Promise.resolve();
    await Promise.resolve();
    expect(root.dataset.themeTransition).toBe('to-dark');

    // Second transition finishing cleans up properly
    transitions[1].resolveFinished();
    await Promise.resolve();
    await Promise.resolve();
    expect(root.dataset.themeTransition).toBeUndefined();
  });
});
