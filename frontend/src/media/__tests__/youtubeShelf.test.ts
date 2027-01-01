import { afterEach, expect, it, vi } from 'vitest';
import { YouTubeAdapter, YouTubeShelf } from '../playerAdapter';

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it('pauses and reuses a working iframe only for the same lesson, and expires it', async () => {
  vi.useFakeTimers();
  const frame = { setAttribute: vi.fn() };
  const element = () => ({
    appendChild: vi.fn(), moveBefore: vi.fn(), remove: vi.fn(), style: {},
    querySelector: () => frame,
  });
  const mount = element();
  const pause = vi.fn(), destroy = vi.fn(), cue = vi.fn(), seek = vi.fn();
  let state!: (e: { data: number }) => void;
  class Player {
    constructor(_: unknown, opts: { events: { onReady(): void; onStateChange: typeof state } }) {
      state = opts.events.onStateChange;
      Promise.resolve().then(opts.events.onReady);
    }
    pauseVideo = pause;
    destroy = destroy;
    cueVideoById = cue;
    seekTo = seek;
    getCurrentTime = () => 23;
    getPlaybackRate = () => 1;
  }
  vi.stubGlobal('window', { YT: { Player, PlayerState: { PLAYING: 1, PAUSED: 2 } },
    location: { origin: 'http://localhost' }, setTimeout, clearTimeout });
  vi.stubGlobal('document', { body: element(), createElement: element });
  const adapter = new YouTubeAdapter(mount as unknown as HTMLElement);
  await adapter.load('abcdefghijk');
  const shelf = new YouTubeShelf();
  expect(shelf.store('a', adapter)).toBe(false);
  state({ data: 1 });
  expect(shelf.store('a', adapter)).toBe(true);
  expect(pause).toHaveBeenCalled();
  state({ data: 2 });
  const target = element();
  const restored = shelf.take('a', target as unknown as HTMLElement);
  expect(restored).toBe(adapter);
  expect(target.moveBefore).toHaveBeenCalledWith(frame, null);
  restored!.resumePaused(23000);
  expect(seek).toHaveBeenCalledWith(23, true);
  expect(cue).not.toHaveBeenCalled();
  vi.advanceTimersByTime(120000);
  expect(destroy).not.toHaveBeenCalled();
  expect(shelf.store('a', adapter)).toBe(true);
  vi.advanceTimersByTime(120000);
  expect(destroy).toHaveBeenCalledOnce();
  expect(shelf.take('a', target as unknown as HTMLElement)).toBeUndefined();
});

it('destroys the parked player when opening another lesson', () => {
  vi.stubGlobal('window', { setTimeout, clearTimeout });
  vi.stubGlobal('document', { body: { appendChild: vi.fn() }, createElement: () => ({ remove: vi.fn() }) });
  const shelf = new YouTubeShelf();
  const adapter = { moveFrame: vi.fn(() => true), destroy: vi.fn() };
  shelf.store('previous', adapter as unknown as YouTubeAdapter);
  expect(shelf.take('next', {} as HTMLElement)).toBeUndefined();
  expect(adapter.destroy).toHaveBeenCalledOnce();
});
