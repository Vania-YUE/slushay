import { afterEach, describe, expect, it, vi } from 'vitest';
import { mapYouTubeError } from '../playerAdapter';
import { StreamMediaAdapter } from '../streamMediaAdapter';

class FakeEventTarget {
  private listeners = new Map<string, Set<(e?: unknown) => void>>();
  addEventListener(type: string, fn: (e?: unknown) => void, opts?: { once?: boolean }) {
    const wrapped = opts?.once
      ? (e?: unknown) => {
          this.removeEventListener(type, wrapped);
          fn(e);
        }
      : fn;
    let set = this.listeners.get(type);
    if (!set) {
      set = new Set();
      this.listeners.set(type, set);
    }
    set.add(wrapped);
  }
  removeEventListener(type: string, fn: (e?: unknown) => void) {
    this.listeners.get(type)?.delete(fn);
  }
  dispatch(type: string) {
    for (const fn of [...(this.listeners.get(type) || [])]) fn({});
  }
}

class FakeElement extends FakeEventTarget {
  tagName: string;
  className = '';
  dataset: Record<string, string> = {};
  style = { cssText: '', display: '' };
  hidden = false;
  controls = false;
  playsInline = false;
  preload = '';
  crossOrigin = '';
  textContent = '';
  src = '';
  readyState = 1;
  duration = 120;
  currentTime = 0;
  playbackRate = 1;
  volume = 1;
  muted = false;
  paused = true;
  ended = false;
  children: FakeElement[] = [];

  constructor(tag: string) {
    super();
    this.tagName = tag;
  }
  setAttribute() {}
  removeAttribute(name: string) {
    if (name === 'src') this.src = '';
  }
  append(...els: FakeElement[]) {
    this.children.push(...els);
  }
  appendChild(el: FakeElement) {
    this.children.push(el);
    return el;
  }
  replaceChildren(...els: FakeElement[]) {
    this.children = [...els];
  }
  remove() {}
  load() {
    queueMicrotask(() => this.dispatch('loadedmetadata'));
  }
  play() {
    this.paused = false;
    this.dispatch('playing');
    return Promise.resolve();
  }
  pause() {
    this.paused = true;
    this.dispatch('pause');
  }
}

describe('StreamMediaAdapter', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('switches between audio and video while preserving position and playback rate', async () => {
    const createdVideos: FakeElement[] = [];
    vi.stubGlobal('document', {
      createElement: (tag: string) => {
        const el = new FakeElement(tag);
        if (tag === 'video') createdVideos.push(el);
        return el;
      },
    });
    vi.stubGlobal('window', {
      setTimeout: globalThis.setTimeout.bind(globalThis),
      clearTimeout: globalThis.clearTimeout.bind(globalThis),
    });

    const container = new FakeElement('div') as unknown as HTMLElement;
    const modes: string[] = [];
    const resolveMedia = vi.fn(async (mode: 'audio' | 'video') => ({
      url: `https://r2.example.com/lesson1/${mode}.${mode === 'audio' ? 'm4a' : 'mp4'}?sig=1`,
      expires_in: 7200,
      mode,
      source: 's3' as const,
    }));

    const adapter = new StreamMediaAdapter(container, {
      videoId: 1,
      title: 'Test Lesson',
      initialMode: 'video',
      resolveMedia,
      onModeChange: (m) => modes.push(m),
    });

    await adapter.load('', 15_000);
    expect(adapter.getMode()).toBe('video');
    expect(adapter.getCurrentTime()).toBe(15_000);

    adapter.setPlaybackRate(1.25);
    adapter.seek(42_500);
    await adapter.switchMode('audio');

    expect(adapter.getMode()).toBe('audio');
    expect(modes).toEqual(['audio']);
    expect(adapter.getCurrentTime()).toBe(42_500);
    expect(adapter.getPlaybackRate()).toBe(1.25);
    expect(createdVideos[0].src).toContain('/audio.m4a');

    adapter.destroy();
  });

  it('syncs audio mode when backend downgrades unavailable video stream and recognizes YouTube 153 embed block', async () => {
    expect(mapYouTubeError(101).embedBlocked).toBe(true);
    expect(mapYouTubeError(150).embedBlocked).toBe(true);
    expect(mapYouTubeError(152).embedBlocked).toBe(true);
    expect(mapYouTubeError(153).embedBlocked).toBe(true);

    vi.stubGlobal('document', {
      createElement: (tag: string) => new FakeElement(tag),
    });
    vi.stubGlobal('window', {
      setTimeout: globalThis.setTimeout.bind(globalThis),
      clearTimeout: globalThis.clearTimeout.bind(globalThis),
    });

    const container = new FakeElement('div') as unknown as HTMLElement;
    const modes: string[] = [];
    const resolveMedia = vi.fn(async () => ({
      url: '/api/videos/9/media?mode=audio&resolve=redirect',
      expires_in: 0,
      mode: 'audio' as const,
      source: 'local' as const,
    }));

    const adapter = new StreamMediaAdapter(container, {
      videoId: 9,
      title: 'Fallback Lesson',
      initialMode: 'video',
      resolveMedia,
      onModeChange: (m) => modes.push(m),
    });

    await adapter.load('', 0);
    expect(adapter.getMode()).toBe('audio');
    expect(modes).toEqual(['audio']);
    adapter.destroy();
  });

  it('surfaces backend 502 error without redundant audio retry or mode mutation', async () => {
    vi.stubGlobal('document', {
      createElement: (tag: string) => new FakeElement(tag),
    });
    vi.stubGlobal('window', {
      setTimeout: globalThis.setTimeout.bind(globalThis),
      clearTimeout: globalThis.clearTimeout.bind(globalThis),
    });

    const container = new FakeElement('div') as unknown as HTMLElement;
    const modes: string[] = [];
    const errors: string[] = [];
    const botErr = Object.assign(new Error('当前代理 IP 触发了 YouTube 人机验证'), { status: 502 });
    const resolveMedia = vi.fn(async () => {
      throw botErr;
    });

    const adapter = new StreamMediaAdapter(container, {
      videoId: 7,
      title: 'Bot Blocked Lesson',
      initialMode: 'video',
      resolveMedia,
      onModeChange: (m) => modes.push(m),
    });
    adapter.onStateChange((st, err) => {
      if (st === 'error' && err) errors.push(err.message);
    });

    await adapter.load('', 0);
    expect(resolveMedia).toHaveBeenCalledTimes(1);
    expect(adapter.getMode()).toBe('video');
    expect(modes).toEqual([]);
    expect(errors).toEqual(['当前代理 IP 触发了 YouTube 人机验证']);
    adapter.destroy();
  });

  it('catches audio fallback failure cleanly and emits backend detail', async () => {
    vi.stubGlobal('document', {
      createElement: (tag: string) => new FakeElement(tag),
    });
    vi.stubGlobal('window', {
      setTimeout: globalThis.setTimeout.bind(globalThis),
      clearTimeout: globalThis.clearTimeout.bind(globalThis),
    });

    const container = new FakeElement('div') as unknown as HTMLElement;
    const errors: string[] = [];
    const resolveMedia = vi.fn(async (mode: 'audio' | 'video') => {
      throw Object.assign(
        new Error(mode === 'video' ? '视频格式暂不可用' : '音频流同样受限'),
        { status: 404 },
      );
    });

    const adapter = new StreamMediaAdapter(container, {
      videoId: 11,
      title: 'Both Missing',
      initialMode: 'video',
      resolveMedia,
    });
    adapter.onStateChange((st, err) => {
      if (st === 'error' && err) errors.push(err.message);
    });

    await adapter.load('', 0);
    expect(resolveMedia).toHaveBeenCalledTimes(2);
    expect(errors).toEqual(['音频流同样受限']);
    adapter.destroy();
  });

  it('rolls back to audio mode when switching to video fails and fires onDowngrade on backend fallback', async () => {
    const createdVideos: FakeElement[] = [];
    vi.stubGlobal('document', {
      createElement: (tag: string) => {
        const el = new FakeElement(tag);
        if (tag === 'video') createdVideos.push(el);
        return el;
      },
    });
    vi.stubGlobal('window', {
      setTimeout: globalThis.setTimeout.bind(globalThis),
      clearTimeout: globalThis.clearTimeout.bind(globalThis),
    });

    const container = new FakeElement('div') as unknown as HTMLElement;
    const downgrades: string[] = [];
    let failVideo = false;
    const resolveMedia = vi.fn(async (mode: 'audio' | 'video') => {
      if (mode === 'video' && failVideo) {
        throw new Error('视频流加载失败');
      }
      if (mode === 'video') {
        return {
          url: '/api/videos/5/media?mode=audio&resolve=redirect',
          expires_in: 0,
          mode: 'audio' as const,
          source: 'local' as const,
          downgraded_from: 'video' as const,
          downgrade_reason: '无直链 MP4，已自动切省流音频',
        };
      }
      return {
        url: '/api/videos/5/media?mode=audio&resolve=redirect',
        expires_in: 0,
        mode: 'audio' as const,
        source: 'local' as const,
      };
    });

    const adapter = new StreamMediaAdapter(container, {
      videoId: 5,
      title: 'Bilibili Downgrade',
      initialMode: 'video',
      resolveMedia,
      onDowngrade: (reason) => downgrades.push(reason),
    });

    await adapter.load('', 0);
    expect(adapter.getMode()).toBe('audio');
    expect(downgrades).toEqual(['无直链 MP4，已自动切省流音频']);

    failVideo = true;
    await expect(adapter.switchMode('video')).rejects.toThrow('视频流加载失败');
    expect(adapter.getMode()).toBe('audio');
    expect(createdVideos[0].src).toContain('mode=audio');
    adapter.destroy();
  });
});
