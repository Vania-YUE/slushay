import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  maxClockExtrapolationMs,
  PlaybackClockAnchor,
  YouTubeAdapter,
} from '../playerAdapter';
import {
  computeWordSeekMs,
  findActiveTokenIndex,
  SubtitleSyncEngine,
  type SyncCue,
} from '../subtitleSyncEngine';

const FIXTURE_CUES: SyncCue[] = [
  { id: 1, start_ms: 1000, end_ms: 4500 },
  { id: 2, start_ms: 4800, end_ms: 8200 },
  // Overlapping cue: starts at 8000 while cue 2 ends at 8200
  { id: 3, start_ms: 8000, end_ms: 12000 },
  // Gap between 12000 and 14500
  { id: 4, start_ms: 14500, end_ms: 18000 },
];

describe('PoC 2: SubtitleSyncEngine', () => {
  it('uses half-open interval start <= time < end and handles gaps & overlaps', () => {
    const engine = new SubtitleSyncEngine();
    engine.setCues(FIXTURE_CUES);

    expect(engine.findActiveCueIndex(999)).toBe(-1);
    expect(engine.findActiveCueIndex(1000)).toBe(0);
    expect(engine.findActiveCueIndex(4499)).toBe(0);
    expect(engine.findActiveCueIndex(4500)).toBe(-1); // half-open boundary

    // Overlap at 8100 prefers later-started cue 3 (index 2)
    expect(engine.findActiveCueIndex(8100)).toBe(2);

    // Gap at 13000 returns -1
    expect(engine.findActiveCueIndex(13000)).toBe(-1);
    expect(engine.findActiveCueIndex(14500)).toBe(3);
  });

  it('applies global subtitle offset accurately', () => {
    const engine = new SubtitleSyncEngine();
    engine.setCues(FIXTURE_CUES);
    engine.updateConfig({ subtitleOffsetMs: 500 });

    expect(engine.findActiveCueIndex(1499)).toBe(-1);
    expect(engine.findActiveCueIndex(1500)).toBe(0);
  });

  it('loops single sentence without infinite seek thrashing (cooldown guard)', () => {
    const engine = new SubtitleSyncEngine();
    engine.setCues(FIXTURE_CUES);
    engine.lockCue(1);
    engine.updateConfig({ singleLoop: true, leadMs: 100, lagMs: 0 });

    // Reach end of cue 1 at wall=1000ms -> seeks back to 1000 - 100 = 900ms
    const act1 = engine.tick(4480, true, 1000);
    expect(act1.command).toBe('seek');
    expect(act1.seekToMs).toBe(900);

    // Immediate next tick 50ms later while player hasn't settled -> MUST NOT seek again
    const act2 = engine.tick(4490, true, 1050);
    expect(act2.command).toBe('none');

    // After cooldown expires (300ms later), next loop boundary works again
    const act3 = engine.tick(4480, true, 1300);
    expect(act3.command).toBe('seek');
  });

  it('auto-pauses at sentence end and never auto-resumes user pause', () => {
    const engine = new SubtitleSyncEngine();
    engine.setCues(FIXTURE_CUES);
    engine.updateConfig({ autoPause: true });

    const act = engine.tick(4470, true, 1000);
    expect(act.command).toBe('pause');
    expect(act.pauseReason).toBe('auto_sentence');
    expect(engine.getPauseReason()).toBe('auto_sentence');

    // If user manually paused, lookup close must NOT auto-resume
    engine.markPaused('user');
    expect(engine.canAutoResumeFrom('lookup')).toBe(false);

    // If paused by lookup, closing lookup MAY auto-resume
    engine.markPaused('lookup');
    expect(engine.canAutoResumeFrom('lookup')).toBe(true);
  });
});

describe('Playback boundaries', () => {
  const createEngine = () => {
    const engine = new SubtitleSyncEngine();
    engine.setCues(FIXTURE_CUES);
    return engine;
  };

  it('finds a long underlying subtitle after a short overlap and respects offset', () => {
    const e = createEngine();
    e.setCues([{id: 1, start_ms: 0, end_ms: 80000}, {id: 2, start_ms: 1000, end_ms: 3000}]);
    e.updateConfig({ subtitleOffsetMs: -200 });
    expect(e.findActiveCueIndex(60000)).toBe(0);
    expect(e.findActiveCueIndex(79800)).toBe(-1);
  });

  it('auto-pauses even if a polling interval crosses into a gap or the next cue', () => {
    const e = createEngine();
    e.updateConfig({autoPause: true});
    expect(e.tick(4410, true).command).toBe('none');
    expect(e.tick(4510, true).command).toBe('pause');
    e.markPlaying();
    expect(e.tick(4520, true).command).toBe('none');
    e.tick(8100, true);
    expect(e.tick(12020, true).command).toBe('pause');
  });

  it('releases a finite loop after exactly two plays and follows the next sentence', () => {
    const e = createEngine();
    e.updateConfig({singleLoop: true, repeatTarget: 2});
    e.lockCue(1);
    expect(e.tick(4505, true, 0).seekToMs).toBe(1000);
    expect(e.tick(4510, true, 50).command).toBe('none');
    e.tick(1000, true, 150);
    expect(e.tick(4470, true, 3600).command).toBe('none');
    expect(e.tick(4490, true, 3620).command).toBe('none');
    expect(e.tick(5000, true, 4130).command).toBe('none');
    expect(e.tick(8200, true, 7330).seekToMs).toBe(4800);
  });

  it('does not repeat the completed sentence after resuming an automatic pause', () => {
    const e = createEngine();
    e.updateConfig({singleLoop: true, repeatTarget: 1, autoPause: true});
    e.lockCue(1);
    expect(e.tick(4480, true).command).toBe('pause');
    e.markPlaying();
    expect(e.tick(4490, true).command).toBe('none');
    expect(e.tick(4500, true).command).toBe('none');
    expect(e.tick(4990, true).command).toBe('none');
    expect(e.tick(8190, true).command).toBe('pause');
  });

  it('keeps an A–B loop intact with sentence controls enabled', () => {
    const e = createEngine();
    e.updateConfig({singleLoop: true, autoPause: true, abStartMs: 1700, abEndMs: 8600});
    e.lockCue(1);
    expect(e.tick(4480, true).command).toBe('none');
    expect(e.tick(8580, true).seekToMs).toBe(1700);
  });

  it('invalidates pending repeat timers on loop cancellation and unlocks on seek', () => {
    const e = createEngine();
    e.updateConfig({singleLoop: true, repeatGapMs: 500});
    e.lockCue(1);
    const gap = e.tick(4480, true);
    expect(gap).toMatchObject({command: 'pause', pauseReason: 'loop_gap', delayResumeMs: 500});
    const gen = e.getGeneration();
    e.updateConfig({singleLoop: false});
    expect(e.getGeneration()).not.toBe(gen);
    e.updateConfig({singleLoop: true, repeatGapMs: 0});
    e.lockCue(1);
    e.onUserSeek();
    expect(e.tick(8300, true).command).toBe('none');
    expect(e.tick(12040, true).seekToMs).toBe(8000);
  });

  it('applies lag beyond a sentence end without missing a gap', () => {
    const e = createEngine();
    e.updateConfig({autoPause: true, lagMs: 200});
    e.tick(4400, true);
    expect(e.tick(4500, true).command).toBe('none');
    expect(e.tick(4700, true).command).toBe('pause');
  });
});

it('adopts a distant position after seeking with native player controls', () => {
  const e = new SubtitleSyncEngine();
  e.setCues(FIXTURE_CUES);
  e.updateConfig({singleLoop: true});
  e.tick(1100, true);
  expect(e.tick(14900, true).command).toBe('none');
  expect(e.tick(18010, true).seekToMs).toBe(14500);
  expect(e.tick(2300, true, Date.now()+900).command).toBe('none');
  expect(e.tick(4550, true, Date.now()+3200).seekToMs).toBe(1000);
});

describe('Word-level intensive listening sync', () => {
  it('computes non-negative pre-roll word seek targets with subtitle offset', () => {
    expect(computeWordSeekMs(12960, 0, 140)).toBe(12820);
    expect(computeWordSeekMs(80, 0, 140)).toBe(0);
    expect(computeWordSeekMs(12960, 200, 150)).toBe(13010);
  });

  it('clamps sentence-initial words to minStartMs without backing into the previous sentence', () => {
    // Word at sentence start (5000ms) with 140ms lead -> clamped to sentence start 5000ms
    expect(computeWordSeekMs(5000, 0, 140, 5000)).toBe(5000);
    // Word 60ms after sentence start with 140ms lead -> clamped to 5000ms
    expect(computeWordSeekMs(5060, 0, 140, 5000)).toBe(5000);
    // Word well inside sentence (5300ms) -> retains full 140ms pre-roll
    expect(computeWordSeekMs(5300, 0, 140, 5000)).toBe(5160);
    // Works with positive and negative subtitle offsets
    expect(computeWordSeekMs(5000, 200, 140, 5200)).toBe(5200);
    expect(computeWordSeekMs(5000, -300, 140, 4700)).toBe(4700);
    // If word precedes minStartMs (wordStartMs + offset < minStartMs), does not push forward
    expect(computeWordSeekMs(4800, 0, 140, 5000)).toBe(4660);
    // Negative minStartMs clamps at 0; non-finite minStartMs is ignored
    expect(computeWordSeekMs(30, 0, 140, -50)).toBe(0);
    expect(computeWordSeekMs(5000, 0, 140, Number.NaN)).toBe(4860);
  });

  it('tracks active token across speech, punctuation skips, and micro-gaps', () => {
    const tokens = [
      { is_punctuation: 0, start_ms: 12100, end_ms: 12350 },
      { is_punctuation: 0, start_ms: 12380, end_ms: 12900 },
      { is_punctuation: 0, start_ms: 12960, end_ms: 13480 },
      { is_punctuation: 1, start_ms: null, end_ms: null },
    ];
    expect(findActiveTokenIndex(tokens, 12000)).toBe(-1);
    expect(findActiveTokenIndex(tokens, 12100)).toBe(0);
    expect(findActiveTokenIndex(tokens, 12365)).toBe(0); // 15ms micro-gap stays steady
    expect(findActiveTokenIndex(tokens, 12960)).toBe(2);
    expect(findActiveTokenIndex(tokens, 13479)).toBe(2);
    expect(findActiveTokenIndex(tokens, 13900)).toBe(-1);
  });
});

it('follows the main Russian row through the translation but repeats only the source', () => {
  const engine = new SubtitleSyncEngine();
  engine.setCues([
    { id: 1, start_ms: 0, end_ms: 1272, follow_end_ms: 2545 },
    { id: 3, start_ms: 2545, end_ms: 5090, follow_end_ms: 7000 },
  ]);
  expect(engine.tick(1800, false).activeCueId).toBe(1);
  expect(engine.tick(2545, false).activeCueId).toBe(3);
  engine.updateConfig({ singleLoop: true });
  engine.tick(100, true, 1000);
  expect(engine.tick(1272, true, 2172)).toMatchObject({ command: 'seek', seekToMs: 0 });
});

describe('findActiveTokenIndex anti-rush and sentenceBounds', () => {
  const tokens = [
    { is_punctuation: 0, start_ms: 1000, end_ms: 1300 },
    { is_punctuation: 0, start_ms: 1400, end_ms: 1700 },
    { is_punctuation: 0, start_ms: 2100, end_ms: 2450 },
    { is_punctuation: 1, start_ms: null, end_ms: null },
  ];
  const bounds = { startMs: 950, endMs: 2500 };

  it('never highlights a word before its start_ms', () => {
    expect(findActiveTokenIndex(tokens, 950, bounds)).toBe(-1);
    expect(findActiveTokenIndex(tokens, 999, bounds)).toBe(-1);
    expect(findActiveTokenIndex(tokens, 1000, bounds)).toBe(0);
    // In long pause between token 1 (end 1700) and token 2 (start 2100):
    // after 220ms hold expires (1920ms), stays -1 and never rushes token 2 early
    expect(findActiveTokenIndex(tokens, 1919, bounds)).toBe(1);
    expect(findActiveTokenIndex(tokens, 1920, bounds)).toBe(-1);
    expect(findActiveTokenIndex(tokens, 2099, bounds)).toBe(-1);
    expect(findActiveTokenIndex(tokens, 2100, bounds)).toBe(2);
  });

  it('holds previous token across short micro-gaps (< 220ms) without rushing next token', () => {
    // 100ms micro-gap between token 0 (end 1300) and token 1 (start 1400)
    expect(findActiveTokenIndex(tokens, 1300, bounds)).toBe(0);
    expect(findActiveTokenIndex(tokens, 1399, bounds)).toBe(0);
    expect(findActiveTokenIndex(tokens, 1400, bounds)).toBe(1);
  });

  it('returns -1 outside sentenceBounds, clearing highlight during follow_end_ms window', () => {
    expect(findActiveTokenIndex(tokens, 949, bounds)).toBe(-1);
    // Still inside sentenceBounds right after last word (2450..2499) -> holds last word (< 220ms)
    expect(findActiveTokenIndex(tokens, 2480, bounds)).toBe(2);
    // Entering follow_end_ms translation interval at sentenceBounds.endMs (2500) -> immediately clears to -1
    expect(findActiveTokenIndex(tokens, 2500, bounds)).toBe(-1);
    expect(findActiveTokenIndex(tokens, 2550, bounds)).toBe(-1);
  });
});

describe('PlaybackClockAnchor high-precision interpolation', () => {
  it('smoothly extrapolates at 0.75x / 1.0x / 1.25x / 1.5x and strictly clamps against silent stall', () => {
    const cases = [
      { rate: 0.75, elapsedMs: 100, expectedDelta: 75, maxClamp: 210 },
      { rate: 1.0, elapsedMs: 100, expectedDelta: 100, maxClamp: 280 },
      { rate: 1.25, elapsedMs: 100, expectedDelta: 125, maxClamp: 350 },
      { rate: 1.5, elapsedMs: 100, expectedDelta: 150, maxClamp: 360 },
    ];

    for (const c of cases) {
      expect(maxClockExtrapolationMs(c.rate)).toBe(c.maxClamp);
      const clock = new PlaybackClockAnchor();
      clock.reset(10000, c.rate, true, 1000);

      // Smooth extrapolation while iframe rawMs is unchanged
      expect(clock.sample(10000, c.rate, 1000 + c.elapsedMs)).toBe(10000 + c.expectedDelta);

      // Silent buffering stall for 3000ms must clamp strictly to maxClamp
      expect(clock.sample(10000, c.rate, 4000)).toBe(10000 + c.maxClamp);
    }
  });

  it('resets anchor immediately on 1ms raw tick change, seek, buffering/pause, and rate change with zero drift', () => {
    const clock = new PlaybackClockAnchor();
    clock.reset(5000, 1.0, true, 100);

    // Extrapolate 120ms while rawMs is flat
    expect(clock.sample(5000, 1.0, 220)).toBe(5120);

    // Even a 1ms rawMs change resets anchor immediately (zero cumulative drift)
    expect(clock.sample(5001, 1.0, 236)).toBe(5001);
    expect(clock.sample(5001, 1.0, 286)).toBe(5051);

    // Rate switch to 1.5x resets anchor immediately to real rawMs
    expect(clock.sample(5001, 1.5, 300)).toBe(5001);
    expect(clock.sample(5001, 1.5, 340)).toBe(5061);

    // Seek jump resets anchor immediately
    clock.reset(18000, 1.5, true, 400);
    expect(clock.sample(18000, 1.5, 420)).toBe(18030);

    // Buffering / paused stops extrapolation immediately
    clock.reset(18030, 1.5, false, 500);
    expect(clock.sample(18030, 1.5, 1500)).toBe(18030);

    // Resume playing starts fresh from anchor with zero drift
    clock.reset(18030, 1.25, true, 1600);
    expect(clock.sample(18030, 1.25, 1680)).toBe(18130);
  });

  it('applies bounded loopTailMs cushion without ever bleeding into the next sentence', () => {
    const engine = new SubtitleSyncEngine();
    engine.setCues([
      { id: 1, start_ms: 399, end_ms: 2760 },
      { id: 2, start_ms: 2760, end_ms: 5625 },
      { id: 3, start_ms: 6040, end_ms: 10125 },
    ]);
    engine.updateConfig({ singleLoop: true, lagMs: 0, loopTailMs: 150 });
    engine.lockCue(1);

    // Flush cues (gap = 0): NEVER triggers after nextCue.start_ms (2760); fires 60ms early (2700) so async seek never bleeds into "В этом"
    expect(engine.tick(2690, true, 1000).command).toBe('none');
    expect(engine.tick(2700, true, 1010)).toMatchObject({ command: 'seek', seekToMs: 399 });

    // Cue followed by 415ms silence gap (5625..6040): uses full 150ms loopTailMs (5775) while staying 265ms before next sentence
    engine.lockCue(2);
    expect(engine.tick(5765, true, 2000).command).toBe('none');
    expect(engine.tick(5775, true, 2010)).toMatchObject({ command: 'seek', seekToMs: 2760 });

    // Last sentence (no nextCue): uses full 150ms loopTailMs (10275)
    engine.lockCue(3);
    expect(engine.tick(10270, true, 3000).command).toBe('none');
    expect(engine.tick(10275, true, 3010)).toMatchObject({ command: 'seek', seekToMs: 6040 });
  });
});

describe('YouTubeAdapter seek anti-bounce guard', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  function setupMockYouTubeEnv(initialTimeSec = 5) {
    let remoteTimeSec = initialTimeSec;
    let onStateChangeCb: ((ev: { data: number }) => void) | undefined;
    const seekToSpy = vi.fn();
    const playVideoSpy = vi.fn();
    const cueVideoByIdSpy = vi.fn();

    class FakeYTPlayer {
      constructor(
        _el: unknown,
        opts: {
          events?: {
            onReady?: () => void;
            onStateChange?: (ev: { data: number }) => void;
          };
        },
      ) {
        onStateChangeCb = opts.events?.onStateChange;
        queueMicrotask(() => opts.events?.onReady?.());
      }
      loadVideoById = vi.fn();
      cueVideoById = cueVideoByIdSpy;
      playVideo = playVideoSpy;
      pauseVideo = vi.fn();
      seekTo = seekToSpy;
      getCurrentTime = () => remoteTimeSec;
      getDuration = () => 180;
      getPlaybackRate = () => 1;
      getAvailablePlaybackRates = () => [0.5, 0.75, 1, 1.25, 1.5];
      setPlaybackRate = vi.fn();
      getVolume = () => 100;
      setVolume = vi.fn();
      mute = vi.fn();
      unMute = vi.fn();
      isMuted = () => false;
      destroy = vi.fn();
    }

    const PlayerState = {
      UNSTARTED: -1,
      ENDED: 0,
      PLAYING: 1,
      PAUSED: 2,
      BUFFERING: 3,
      CUED: 5,
    };

    vi.stubGlobal('window', {
      YT: { Player: FakeYTPlayer, PlayerState },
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

    return {
      container,
      PlayerState,
      seekToSpy,
      playVideoSpy,
      cueVideoByIdSpy,
      setRemoteTimeSec: (sec: number) => {
        remoteTimeSec = sec;
      },
      emitYTState: (code: number) => {
        onStateChangeCb?.({ data: code });
      },
    };
  }

  it('prevents stale paused timestamp from bouncing back after seek + play, then releases once settled', async () => {
    let nowMs = 1000;
    vi.spyOn(performance, 'now').mockImplementation(() => nowMs);

    const env = setupMockYouTubeEnv(5.0);
    const adapter = new YouTubeAdapter(env.container);
    await adapter.load('video-es-1', 5000);
    env.emitYTState(env.PlayerState.PAUSED);

    // Paused at 5s; user clicks a word at 42.0s and starts playing
    adapter.seek(42000);
    adapter.play();
    expect(env.seekToSpy).toHaveBeenLastCalledWith(42, true);
    expect(env.playVideoSpy).toHaveBeenCalledTimes(1);

    // 100ms later: iframe enters BUFFERING / PLAYING but still reports stale 5.0s (> 750ms away)
    nowMs += 100;
    env.emitYTState(env.PlayerState.BUFFERING);
    expect(adapter.getCurrentTime()).toBe(42000);

    nowMs += 150;
    env.emitYTState(env.PlayerState.PLAYING);
    adapter.resetClockAnchor();
    expect(adapter.getCurrentTime()).toBe(42000);

    // Still within 650ms window at +400ms total; iframe still reports stale 5.0s -> stays at 42000ms
    nowMs += 150;
    expect(adapter.getCurrentTime()).toBe(42000);

    // At +450ms total, iframe finally catches up to 42.2s (within 750ms tolerance) -> guard clears immediately
    nowMs += 50;
    env.setRemoteTimeSec(42.2);
    expect(adapter.getCurrentTime()).toBe(42200);

    // Next frame 40ms later with unchanged raw tick -> resumes normal PlaybackClockAnchor extrapolation
    nowMs += 40;
    expect(adapter.getCurrentTime()).toBe(42240);

    adapter.destroy();
  });

  it('releases seek guard after 650ms window expires and clears state on load/destroy', async () => {
    let nowMs = 2000;
    vi.spyOn(performance, 'now').mockImplementation(() => nowMs);

    const env = setupMockYouTubeEnv(10.0);
    const adapter = new YouTubeAdapter(env.container);
    await adapter.load('video-es-2', 10000);
    env.emitYTState(env.PlayerState.PAUSED);

    adapter.seek(60000);
    nowMs += 600;
    expect(adapter.getCurrentTime()).toBe(60000);

    // Once 650ms window expires, raw player time is trusted again
    nowMs += 100;
    expect(adapter.getCurrentTime()).toBe(10000);

    // Starting a new seek and reloading clears pending seek state cleanly
    adapter.seek(90000);
    nowMs += 50;
    await adapter.load('video-es-3', 3000);
    env.setRemoteTimeSec(3.0);
    expect(adapter.getCurrentTime()).toBe(3000);

    adapter.destroy();
  });
});
