import type { PauseReason } from '../types';

export interface SyncCue {
  follow_end_ms?: number;
  id: number;
  start_ms: number;
  end_ms: number;
}

export interface SyncConfig {
  subtitleOffsetMs: number;
  leadMs: number;
  lagMs: number;
  loopTailMs?: number;
  singleLoop: boolean;
  autoPause: boolean;
  repeatTarget: number; // 0 = infinite when singleLoop is on, >=1 = exact repeats
  repeatGapMs: number;
  abStartMs: number | null;
  abEndMs: number | null;
}

export interface SyncTickAction {
  activeIndex: number;
  activeCueId: number | null;
  command: 'none' | 'seek' | 'pause';
  seekToMs?: number;
  pauseReason?: PauseReason;
  delayResumeMs?: number;
}

/**
 * SubtitleSyncEngine — pure millisecond-based timeline engine.
 * - Uses actual player clock (timeMs) as sole source of truth.
 * - Half-open interval: adjustedStart <= timeMs < adjustedEnd.
 * - Binary search with overlap handling & gap handling.
 * - Generation counter & seek cooldown prevent infinite loop thrashing.
 * - Pause reason state machine never auto-resumes a user-initiated pause.
 */
export class SubtitleSyncEngine {
  private cues: SyncCue[] = [];
  private config: SyncConfig = {
    subtitleOffsetMs: 0,
    leadMs: 0,
    lagMs: 0,
    loopTailMs: 0,
    singleLoop: false,
    autoPause: false,
    repeatTarget: 0,
    repeatGapMs: 0,
    abStartMs: null,
    abEndMs: null,
  };

  private generation = 0;
  private pauseReason: PauseReason = 'none';
  private byId = new Map<number, SyncCue>();
  private latestEnds: number[] = [];
  private target: SyncCue | null = null;
  private completedRepeats = 0;
  private lastBoundaryHandledCueId: number | null = null;
  private lastSeekWallMs = -Infinity;

  setCues(cues: SyncCue[]): void {
    this.cues = [...cues].sort((a, b) => a.start_ms - b.start_ms || a.end_ms - b.end_ms);
    this.byId = new Map(this.cues.map(cue => [cue.id, cue]));
    let maxEnd = -Infinity;
    this.latestEnds = this.cues.map(cue => (maxEnd = Math.max(maxEnd, cue.follow_end_ms ?? cue.end_ms)));
    this.onUserSeek();
  }

  updateConfig(partial: Partial<SyncConfig>): void {
    const prev = this.config;
    this.config = { ...prev, ...partial };
    if (prev.abStartMs !== this.config.abStartMs || prev.abEndMs !== this.config.abEndMs ||
        (prev.singleLoop && !this.config.singleLoop)) {
      // Invalidate any pending gap timer when leaving a loop.
      this.onUserSeek();
    } else if (prev.singleLoop !== this.config.singleLoop || prev.repeatTarget !== this.config.repeatTarget) {
      this.completedRepeats = 0;
      this.lastBoundaryHandledCueId = null;
    }
  }

  getConfig(): SyncConfig {
    return { ...this.config };
  }

  getGeneration(): number {
    return this.generation;
  }

  getPauseReason(): PauseReason {
    return this.pauseReason;
  }

  markPaused(reason: PauseReason): void {
    this.pauseReason = reason;
  }

  markPlaying(): void {
    this.pauseReason = 'none';
  }

  /**
   * Whether closing lookup popover / finishing loop gap is allowed to resume playback.
   * Crucially: NEVER returns true if the user manually paused!
   */
  canAutoResumeFrom(expectedReason: PauseReason): boolean {
    return this.pauseReason === expectedReason;
  }

  lockCue(cueId: number | null): void {
    this.target = cueId === null ? null : this.byId.get(cueId) ?? null;
    this.completedRepeats = 0;
    this.lastBoundaryHandledCueId = null;
  }

  onUserSeek(): void {
    this.generation += 1;
    this.lockCue(null);
    this.lastSeekWallMs = -Infinity;
  }

  getCueWindow(cue: SyncCue): { startMs: number; endMs: number } {
    const offset = this.config.subtitleOffsetMs;
    const startMs = Math.max(0, cue.start_ms + offset - this.config.leadMs);
    const endMs = Math.max(startMs + 100, cue.end_ms + offset + this.config.lagMs);
    return { startMs, endMs };
  }

  /**
   * Binary search for active cue at timeMs under start <= timeMs < end.
   * For overlapping cues, prefers the latest-started cue that still contains timeMs.
   */
  findActiveCueIndex(timeMs: number): number {
    if (this.cues.length === 0) return -1;
    const offset = this.config.subtitleOffsetMs;

    let lo = 0;
    let hi = this.cues.length - 1;
    let candidate = -1;

    while (lo <= hi) {
      const mid = (lo + hi) >>> 1;
      const start = this.cues[mid].start_ms + offset;
      if (start <= timeMs) {
        candidate = mid;
        lo = mid + 1;
      } else {
        hi = mid - 1;
      }
    }

    if (candidate === -1) return -1;

    // Walk backward across potential overlaps to find the most recently started matching cue
    for (let i = candidate; i >= 0; i--) {
      const start = this.cues[i].start_ms + offset;
      const end = (this.cues[i].follow_end_ms ?? this.cues[i].end_ms) + offset;
      if (start <= timeMs && timeMs < end) {
        return i;
      }
      // Only stop if no earlier cue can still be active, even in long overlaps.
      if (this.latestEnds[i] + offset <= timeMs) break;
    }

    return -1;
  }

  tick(timeMs: number, isPlaying: boolean, nowWallMs = Date.now()): SyncTickAction {
    const activeIndex = this.findActiveCueIndex(timeMs);
    const activeCue = activeIndex >= 0 ? this.cues[activeIndex] : null;

    const current = { activeIndex, activeCueId: activeCue?.id ?? null };
    const idle: SyncTickAction = { ...current, command: 'none' };
    if (!isPlaying) return idle;

    const { abStartMs, abEndMs, autoPause, singleLoop, repeatTarget } = this.config;
    const coolingDown = nowWallMs - this.lastSeekWallMs < 180;

    // A-B owns the entire interval, including all sentence boundaries within it.
    if (abStartMs !== null && abEndMs !== null && abEndMs > abStartMs + 100) {
      if (coolingDown || timeMs < abEndMs - 30) return idle;
      return this.repeat(idle, abStartMs, nowWallMs);
    }

    if (!singleLoop && !autoPause) {
      this.target = null;
      return idle;
    }

    // Seeking via the native iframe bypasses onUserSeek. A player position far
    // outside the locked window should adopt the new sentence, not snap back.
    // Allow early keyframe landing and a delayed poll near the old end.
    if (this.target && !coolingDown) {
      const { startMs, endMs } = this.getCueWindow(this.target);
      if (timeMs > endMs + 1000 || timeMs < startMs - 2000) this.onUserSeek();
    }

    // Hold the cue until its buffered end. A player tick can jump past the
    // final 40ms of a sentence into a gap or the beginning of another sentence.
    if (!this.target && activeCue && activeCue.id !== this.lastBoundaryHandledCueId) {
      this.target = activeCue;
      this.lastBoundaryHandledCueId = null;
    }
    if (!this.target) return idle;
    const { startMs, endMs } = this.getCueWindow(this.target);
    const loopTail = singleLoop && this.config.lagMs === 0 ? Math.max(0, this.config.loopTailMs ?? 0) : 0;
    let triggerMs = endMs - 40;
    if (loopTail > 0) {
      const targetIdx = this.cues.findIndex((c) => c.id === this.target!.id);
      const nextCue = targetIdx >= 0 && targetIdx + 1 < this.cues.length ? this.cues[targetIdx + 1] : null;
      const offset = this.config.subtitleOffsetMs;
      if (nextCue) {
        // Hard never-bleed guard: stay strictly before nextCue.start_ms (leaving ~100ms for async player seek)
        // while using available inter-sentence silence up to loopTail so the final syllable still finishes cleanly.
        const safeCeiling = nextCue.start_ms + offset - 100;
        const desiredEnd = endMs + loopTail;
        const minEnd = Math.max(startMs + 100, endMs - 60);
        triggerMs = Math.max(minEnd, Math.min(desiredEnd, safeCeiling));
      } else {
        triggerMs = endMs + loopTail;
      }
    }
    if (timeMs < triggerMs || coolingDown) return idle;

    if (singleLoop && (repeatTarget === 0 || this.completedRepeats + 1 < repeatTarget)) {
      this.completedRepeats++;
      return this.repeat(idle, startMs, nowWallMs);
    }

    // Release once only. Neither the trailing frames nor resuming an automatic
    // pause should restart a completed finite loop on the old sentence.
    this.lastBoundaryHandledCueId = this.target.id;
    this.target = null;
    this.completedRepeats = 0;
    if (!autoPause) return idle;
    this.pauseReason = 'auto_sentence';
    return { ...current, command: 'pause', pauseReason: 'auto_sentence' };
  }

  private repeat(current: SyncTickAction, seekToMs: number, nowWallMs: number): SyncTickAction {
    this.lastSeekWallMs = nowWallMs;
    if (this.config.repeatGapMs > 0) {
      this.pauseReason = 'loop_gap';
      return {
        ...current, command: 'pause', seekToMs, pauseReason: 'loop_gap',
        delayResumeMs: this.config.repeatGapMs,
      };
    }
    return { ...current, command: 'seek', seekToMs };
  }
}

export interface TimedTokenLike {
  is_punctuation?: number;
  start_ms?: number | null;
  end_ms?: number | null;
}

/**
 * Compute target player seek position for a clicked word (with pre-roll lead and global subtitle offset).
 * When minStartMs is finite and the offset-adjusted word start is at or after minStartMs,
 * clamps the lower bound to Math.max(0, Math.round(minStartMs)) so sentence-initial words
 * do not back up into the tail of the previous sentence.
 */
export function computeWordSeekMs(
  wordStartMs: number,
  subtitleOffsetMs = 0,
  wordLeadMs = 140,
  minStartMs?: number,
): number {
  const adjustedWordStart = wordStartMs + subtitleOffsetMs;
  const rawTarget = Math.max(0, Math.round(adjustedWordStart - wordLeadMs));
  if (
    minStartMs !== undefined &&
    Number.isFinite(minStartMs) &&
    adjustedWordStart >= minStartMs
  ) {
    return Math.max(rawTarget, Math.max(0, Math.round(minStartMs)));
  }
  return rawTarget;
}

export interface SentenceBounds {
  startMs: number;
  endMs: number;
}

/**
 * Find the currently spoken non-punctuation token index inside an active sentence.
 * Expects timeMs already adjusted by -subtitleOffsetMs (matching raw token timestamps).
 * - Never highlights a token before its start_ms (strict anti-rush).
 * - When sentenceBounds is provided, returns -1 outside [startMs, endMs), preventing
 *   cross-sentence early highlighting and clearing highlights during follow_end_ms intervals.
 * - Across short inter-word micro-gaps (prevEnd <= rawTimeMs < nextStart), holds the previous
 *   token only while rawTimeMs - prevEnd < 220ms and strictly before nextStart.
 */
export function findActiveTokenIndex(
  tokens: TimedTokenLike[] | undefined,
  rawTimeMs: number,
  sentenceBounds?: SentenceBounds,
): number {
  if (!tokens || tokens.length === 0 || !Number.isFinite(rawTimeMs)) return -1;
  if (sentenceBounds) {
    if (rawTimeMs < sentenceBounds.startMs || rawTimeMs >= sentenceBounds.endMs) {
      return -1;
    }
  }

  let lastStartedIdx = -1;
  let lastStartedStart = -Infinity;
  let lastStartedEnd = -Infinity;
  let nextStartMs = Infinity;

  for (let i = 0; i < tokens.length; i++) {
    const t = tokens[i];
    if (t.is_punctuation || t.start_ms === null || t.start_ms === undefined) continue;
    const start = t.start_ms;
    const end = t.end_ms ?? start + 250;

    if (start <= rawTimeMs && rawTimeMs < end) {
      return i;
    }
    if (start <= rawTimeMs) {
      if (lastStartedIdx === -1 || start >= lastStartedStart) {
        lastStartedIdx = i;
        lastStartedStart = start;
        lastStartedEnd = end;
      }
    } else if (start < nextStartMs) {
      nextStartMs = start;
    }
  }

  // Micro-gap hold: strictly after prevEnd, strictly before nextStart, and within < 220ms.
  // Never highlights the upcoming token early.
  if (
    lastStartedIdx >= 0 &&
    rawTimeMs >= lastStartedEnd &&
    rawTimeMs < nextStartMs &&
    rawTimeMs - lastStartedEnd < 220
  ) {
    return lastStartedIdx;
  }
  return -1;
}
