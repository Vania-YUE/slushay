import { describe, expect, it } from 'vitest';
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
