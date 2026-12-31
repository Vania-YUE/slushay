import { describe, expect, it } from 'vitest';
import { findActiveTokenIndex } from '../../media/subtitleSyncEngine';
import {
  canPersistPlaybackPosition,
  computeComfortableScrollDelta,
  computeEffectiveWordLeadMs,
  decideTranscriptRecenter,
  didEnterPlayingState,
  resolveWordSeekParams,
  type TranscriptRecenterDecisionInput,
} from '../WorkbenchView';

function makeDecisionInput(
  overrides: Partial<TranscriptRecenterDecisionInput> = {},
): TranscriptRecenterDecisionInput {
  return {
    loading: false,
    showingPreview: false,
    activeSentenceId: 42,
    autoFollow: true,
    userScrolledAway: false,
    searchText: '',
    notesOnly: false,
    noteId: null,
    editingSentenceId: null,
    playRecenterSeq: 0,
    lastHandledPlayRecenterSeq: 0,
    pendingRecenterSentenceId: null,
    hasMountedElement: true,
    ...overrides,
  };
}

describe('Workbench play recenter & word seek precision', () => {
  it('detects only non-playing -> playing state edge transitions', () => {
    expect(didEnterPlayingState('paused', 'playing')).toBe(true);
    expect(didEnterPlayingState('buffering', 'playing')).toBe(true);
    expect(didEnterPlayingState('cued', 'playing')).toBe(true);
    expect(didEnterPlayingState('unstarted', 'playing')).toBe(true);
    expect(didEnterPlayingState('ended', 'playing')).toBe(true);

    // Must never re-trigger while already playing or on pause/buffer transitions
    expect(didEnterPlayingState('playing', 'playing')).toBe(false);
    expect(didEnterPlayingState('playing', 'paused')).toBe(false);
    expect(didEnterPlayingState('paused', 'buffering')).toBe(false);
    expect(didEnterPlayingState('playing', 'ended')).toBe(false);
  });

  it('forces recenter on pause->play even when activeSentenceId is unchanged and autoFollow is off', () => {
    // User scrolled away before clicking play -> normal follow is blocked when seq hasn't incremented
    const scrolledAwayIdle = decideTranscriptRecenter(
      makeDecisionInput({ userScrolledAway: true }),
    );
    expect(scrolledAwayIdle.shouldScroll).toBe(false);

    // Play clicked: userScrolledAway cleared + playRecenterSeq incremented (same sentence id = 42)
    const afterPlayWithFollow = decideTranscriptRecenter(
      makeDecisionInput({
        userScrolledAway: false,
        playRecenterSeq: 1,
        lastHandledPlayRecenterSeq: 0,
      }),
    );
    expect(afterPlayWithFollow).toEqual({
      shouldScroll: true,
      mode: 'scroll_mounted',
      nextHandledPlayRecenterSeq: 1,
      nextPendingRecenterSentenceId: null,
    });

    // Even when autoFollow is explicitly disabled, clicking Play executes a one-time recenter
    const afterPlayWithoutFollow = decideTranscriptRecenter(
      makeDecisionInput({
        autoFollow: false,
        userScrolledAway: false,
        playRecenterSeq: 2,
        lastHandledPlayRecenterSeq: 1,
      }),
    );
    expect(afterPlayWithoutFollow).toEqual({
      shouldScroll: true,
      mode: 'scroll_mounted',
      nextHandledPlayRecenterSeq: 2,
      nextPendingRecenterSentenceId: null,
    });

    // Subsequent sentence progression respects autoFollow=false once playRecenterSeq is consumed
    const laterSentenceWithoutFollow = decideTranscriptRecenter(
      makeDecisionInput({
        activeSentenceId: 43,
        autoFollow: false,
        userScrolledAway: false,
        playRecenterSeq: 2,
        lastHandledPlayRecenterSeq: 2,
      }),
    );
    expect(laterSentenceWithoutFollow.shouldScroll).toBe(false);
  });

  it('performs two-phase virtualized recenter across offscreen windows and cancels if user scrolls away', () => {
    // Pass 1: target sentence 120 is outside virtual window (element not yet mounted), autoFollow=false
    const pass1 = decideTranscriptRecenter(
      makeDecisionInput({
        activeSentenceId: 120,
        autoFollow: false,
        playRecenterSeq: 1,
        lastHandledPlayRecenterSeq: 0,
        hasMountedElement: false,
      }),
    );
    expect(pass1).toEqual({
      shouldScroll: true,
      mode: 'jump_virtual',
      nextHandledPlayRecenterSeq: 1,
      nextPendingRecenterSentenceId: 120,
    });

    // Pass 2: virtual window re-rendered and mounted sentence 120 -> fine-tunes real DOM element
    const pass2 = decideTranscriptRecenter(
      makeDecisionInput({
        activeSentenceId: 120,
        autoFollow: false,
        playRecenterSeq: 1,
        lastHandledPlayRecenterSeq: pass1.nextHandledPlayRecenterSeq,
        pendingRecenterSentenceId: pass1.nextPendingRecenterSentenceId,
        hasMountedElement: true,
      }),
    );
    expect(pass2).toEqual({
      shouldScroll: true,
      mode: 'scroll_mounted',
      nextHandledPlayRecenterSeq: 1,
      nextPendingRecenterSentenceId: null,
    });

    // If user manually scrolls away before pass 2 mounts, pending recenter is cleared cleanly
    const aborted = decideTranscriptRecenter(
      makeDecisionInput({
        activeSentenceId: 120,
        autoFollow: true,
        userScrolledAway: true,
        playRecenterSeq: 1,
        lastHandledPlayRecenterSeq: 1,
        pendingRecenterSentenceId: 120,
        hasMountedElement: true,
      }),
    );
    expect(aborted).toEqual({
      shouldScroll: false,
      mode: 'none',
      nextHandledPlayRecenterSeq: 1,
      nextPendingRecenterSentenceId: null,
    });
  });

  it('does not force scroll during search, notes filter, note editing, sentence editing, or preview', () => {
    const blockedCases: Array<Partial<TranscriptRecenterDecisionInput>> = [
      { searchText: 'hola' },
      { notesOnly: true },
      { noteId: 42 },
      { editingSentenceId: 42 },
      { showingPreview: true },
      { activeSentenceId: null },
    ];
    for (const override of blockedCases) {
      const res = decideTranscriptRecenter(
        makeDecisionInput({
          playRecenterSeq: 3,
          lastHandledPlayRecenterSeq: 2,
          pendingRecenterSentenceId: 42,
          ...override,
        }),
      );
      expect(res.shouldScroll).toBe(false);
      expect(res.nextHandledPlayRecenterSeq).toBe(3);
      expect(res.nextPendingRecenterSentenceId).toBeNull();
    }

    // While still loading, preserve unconsumed playRecenterSeq for once data arrives
    const whileLoading = decideTranscriptRecenter(
      makeDecisionInput({
        loading: true,
        playRecenterSeq: 4,
        lastHandledPlayRecenterSeq: 3,
      }),
    );
    expect(whileLoading.shouldScroll).toBe(false);
    expect(whileLoading.nextHandledPlayRecenterSeq).toBe(3);
  });

  it('computes comfortable 34% viewport scroll delta only outside the [12%, 78%] band', () => {
    // Viewport 500px, row height 100px -> comfortable band dy >= 60 and dy + 100 <= 390
    expect(computeComfortableScrollDelta(150, 100, 500)).toBeNull();
    // Above top threshold (dy = 20 < 60): target top = (500 - 100) * 0.34 = 136 -> delta = -116
    expect(computeComfortableScrollDelta(20, 100, 500)).toBeCloseTo(-116);
    // Below bottom threshold (dy = 350, bottom = 450 > 390): delta = 350 - 136 = 214
    expect(computeComfortableScrollDelta(350, 100, 500)).toBeCloseTo(214);
  });

  it('clamps estimated word lead to 80ms, preserves real word lead, and highlights clicked word immediately', () => {
    expect(computeEffectiveWordLeadMs('estimated', 140)).toBe(80);
    expect(computeEffectiveWordLeadMs('estimated', 60)).toBe(60);
    expect(computeEffectiveWordLeadMs('caption', 140)).toBe(140);
    expect(computeEffectiveWordLeadMs('asr', 200)).toBe(200);
    expect(computeEffectiveWordLeadMs('aligned', 140)).toBe(140);

    const tokens = [
      { is_punctuation: 0, start_ms: 10000, end_ms: 10400 },
      { is_punctuation: 0, start_ms: 10420, end_ms: 10900 },
      { is_punctuation: 0, start_ms: 10950, end_ms: 11500 },
    ];
    const bounds = { startMs: 10000, endMs: 11600 };

    // Clicking first word in sentence -> clamped at sentence start (never backs into previous sentence)
    const firstWord = resolveWordSeekParams({
      rawStartMs: 10000,
      sentenceStartMs: 10000,
      subtitleOffsetMs: 0,
      wordLeadMs: 140,
      timingSource: 'caption',
    });
    expect(firstWord.startMs).toBe(10000);
    expect(firstWord.highlightAnchorMs).toBe(10000);
    expect(findActiveTokenIndex(tokens, firstWord.highlightAnchorMs, bounds)).toBe(0);

    // Clicking second word (10420ms) with 140ms lead:
    // player seeks to 10280ms (pre-roll), but highlightAnchorMs stays at 10420ms so clicked word highlights immediately
    const secondWord = resolveWordSeekParams({
      rawStartMs: 10420,
      sentenceStartMs: 10000,
      subtitleOffsetMs: 200,
      wordLeadMs: 140,
      timingSource: 'caption',
    });
    expect(secondWord.startMs).toBe(10480);
    expect(secondWord.highlightAnchorMs).toBe(10620);
    // Subtracting offset (200) -> 10420ms highlights index 1 (not previous index 0!)
    expect(findActiveTokenIndex(tokens, secondWord.highlightAnchorMs - 200, bounds)).toBe(1);
    // Verify old startMs - offset (10280ms) would indeed have highlighted previous word (index 0)
    expect(findActiveTokenIndex(tokens, secondWord.startMs - 200, bounds)).toBe(0);

    // Estimated mid-sentence word converges lead to 80ms
    const estWord = resolveWordSeekParams({
      rawStartMs: 10950,
      sentenceStartMs: 10000,
      subtitleOffsetMs: 0,
      wordLeadMs: 140,
      timingSource: 'estimated',
    });
    expect(estWord.effectiveLeadMs).toBe(80);
    expect(estWord.startMs).toBe(10870);
    expect(estWord.highlightAnchorMs).toBe(10950);
    expect(findActiveTokenIndex(tokens, estWord.highlightAnchorMs, bounds)).toBe(2);

    // P1 S01: Corrupt token earlier than sentence start (48560ms inside 54380..57400ms sentence)
    // must clamp strictly to sentence start and never back-jump into the previous sentence
    const corruptEarly = resolveWordSeekParams({
      rawStartMs: 48560,
      sentenceStartMs: 54380,
      sentenceEndMs: 57400,
      subtitleOffsetMs: 0,
      wordLeadMs: 140,
      timingSource: 'asr',
    });
    expect(corruptEarly.sentenceFloorMs).toBe(54380);
    expect(corruptEarly.startMs).toBe(54380);
    expect(corruptEarly.highlightAnchorMs).toBe(54380);

    // Corrupt token past sentence end must clamp inside sentence bounds too
    const corruptLate = resolveWordSeekParams({
      rawStartMs: 62000,
      sentenceStartMs: 54380,
      sentenceEndMs: 57400,
      subtitleOffsetMs: 0,
      wordLeadMs: 140,
      timingSource: 'asr',
    });
    expect(corruptLate.startMs).toBe(57260);
    expect(corruptLate.highlightAnchorMs).toBe(57400);
  });

  it('blocks playback progress persistence when media is unloaded or errored (P1 Y05)', () => {
    expect(
      canPersistPlaybackPosition({ playerState: 'error', hasPlayerError: true, mediaReady: false }),
    ).toBe(false);
    expect(
      canPersistPlaybackPosition({ playerState: 'unstarted', hasPlayerError: false, mediaReady: false }),
    ).toBe(false);
    expect(
      canPersistPlaybackPosition({ playerState: 'cued', hasPlayerError: false, mediaReady: false }),
    ).toBe(false);
    expect(
      canPersistPlaybackPosition({ playerState: 'playing', hasPlayerError: true, mediaReady: true }),
    ).toBe(false);

    // Ready & playable states persist normally
    expect(
      canPersistPlaybackPosition({ playerState: 'playing', hasPlayerError: false, mediaReady: true }),
    ).toBe(true);
    expect(
      canPersistPlaybackPosition({ playerState: 'paused', hasPlayerError: false, mediaReady: true }),
    ).toBe(true);
    expect(
      canPersistPlaybackPosition({ playerState: 'cued', hasPlayerError: false, mediaReady: true }),
    ).toBe(true);
    expect(
      canPersistPlaybackPosition({ playerState: 'ended', hasPlayerError: false, mediaReady: true }),
    ).toBe(true);
  });
});
