import { afterEach, describe, expect, it, vi } from 'vitest';
import { YouTubeAdapter } from '../playerAdapter';

describe('YouTubeAdapter real-time volume settle guard', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('prevents stale YouTube iframe volume/mute cache from snapping back during the settle window, then syncs external changes', async () => {
    let nowMs = 1000;
    vi.spyOn(performance, 'now').mockImplementation(() => nowMs);

    // Mock stale YouTube iframe player that lags behind postMessage setVolume/mute calls
    let remoteVolume = 80;
    let remoteMuted = false;
    const setVolumeSpy = vi.fn();
    const muteSpy = vi.fn();
    const unMuteSpy = vi.fn();

    class FakeYTPlayer {
      constructor(_el: unknown, opts: { events?: { onReady?: () => void } }) {
        queueMicrotask(() => opts.events?.onReady?.());
      }
      loadVideoById = vi.fn();
      cueVideoById = vi.fn();
      playVideo = vi.fn();
      pauseVideo = vi.fn();
      seekTo = vi.fn();
      getCurrentTime = () => 0;
      getDuration = () => 120;
      getPlaybackRate = () => 1;
      getAvailablePlaybackRates = () => [0.5, 1, 1.5];
      setPlaybackRate = vi.fn();
      getVolume = () => remoteVolume;
      setVolume = setVolumeSpy;
      mute = muteSpy;
      unMute = unMuteSpy;
      isMuted = () => remoteMuted;
      destroy = vi.fn();
    }

    vi.stubGlobal('window', {
      YT: {
        Player: FakeYTPlayer,
        PlayerState: { UNSTARTED: -1, ENDED: 0, PLAYING: 1, PAUSED: 2, BUFFERING: 3, CUED: 5 },
      },
      location: { origin: 'http://127.0.0.1:8765' },
      setTimeout: globalThis.setTimeout,
      clearTimeout: globalThis.clearTimeout,
    });
    vi.stubGlobal('document', {
      createElement: () => ({ style: {} }),
    });

    const container = {
      innerHTML: '',
      appendChild: vi.fn(),
      querySelector: () => null,
    } as unknown as HTMLElement;

    const adapter = new YouTubeAdapter(container);
    await adapter.load('dQw4w9WgXcQ', 0);

    // User drags volume down to 35% while YouTube iframe still caches 80%
    adapter.setVolume(35);
    expect(setVolumeSpy).toHaveBeenLastCalledWith(35);
    expect(adapter.getVolume()).toBe(35);
    expect(adapter.isMuted()).toBe(false);

    // 16ms later (next rAF frame), YouTube iframe still reports stale 80% — must NOT snap back
    nowMs += 16;
    expect(adapter.getVolume()).toBe(35);

    // User drags to 0% -> immediately muted locally and sends mute()
    nowMs += 50;
    adapter.setVolume(0);
    expect(muteSpy).toHaveBeenCalled();
    expect(adapter.getVolume()).toBe(0);
    expect(adapter.isMuted()).toBe(true);

    // User drags back up to 60% -> calls unMute() + setVolume(60)
    nowMs += 50;
    adapter.setVolume(60);
    expect(unMuteSpy).toHaveBeenCalled();
    expect(setVolumeSpy).toHaveBeenLastCalledWith(60);
    expect(adapter.getVolume()).toBe(60);
    expect(adapter.isMuted()).toBe(false);

    // After settle window (>650ms), external changes inside YouTube iframe ARE reflected
    nowMs += 700;
    remoteVolume = 25;
    remoteMuted = true;
    expect(adapter.getVolume()).toBe(25);
    expect(adapter.isMuted()).toBe(true);

    adapter.destroy();
  });
});
