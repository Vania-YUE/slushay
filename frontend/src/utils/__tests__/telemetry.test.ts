import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../../api/client';
import {
  flushWordClicks,
  getPendingWordClicks,
  isTelemetryEnabledCache,
  setTelemetryEnabledCache,
  trackUsageEvent,
  trackWordClick,
} from '../telemetry';

describe('frontend telemetry utility', () => {
  const spy = vi.spyOn(api, 'recordTelemetryEvent');

  beforeEach(() => {
    vi.useFakeTimers();
    spy.mockReset();
    spy.mockResolvedValue({ recorded: true });
    setTelemetryEnabledCache(false);
  });

  afterEach(() => {
    setTelemetryEnabledCache(false);
    vi.useRealTimers();
  });

  it('sends zero requests and buffers nothing when disabled by default', () => {
    expect(isTelemetryEnabledCache()).toBe(false);
    for (let i = 0; i < 15; i += 1) trackWordClick();
    trackUsageEvent('blind_mode_toggle');
    vi.advanceTimersByTime(30000);
    expect(getPendingWordClicks()).toBe(0);
    expect(spy).not.toHaveBeenCalled();
  });

  it('batches word clicks every 10 clicks or after 15s idle and clears on disable', () => {
    setTelemetryEnabledCache(true);
    for (let i = 0; i < 9; i += 1) trackWordClick();
    expect(getPendingWordClicks()).toBe(9);
    expect(spy).not.toHaveBeenCalled();

    // 10th click flushes immediately as one batched delta=10 call
    trackWordClick();
    expect(getPendingWordClicks()).toBe(0);
    expect(spy).toHaveBeenCalledTimes(1);
    expect(spy).toHaveBeenLastCalledWith({ event: 'word_click', delta: 10, theme: 'classic' });

    // Smaller count flushes after 15s timer
    trackWordClick();
    trackWordClick();
    vi.advanceTimersByTime(15000);
    expect(spy).toHaveBeenCalledTimes(2);
    expect(spy).toHaveBeenLastCalledWith({ event: 'word_click', delta: 2, theme: 'classic' });

    // Disabling immediately drops pending clicks without sending
    trackWordClick();
    trackWordClick();
    setTelemetryEnabledCache(false);
    expect(getPendingWordClicks()).toBe(0);
    flushWordClicks();
    vi.advanceTimersByTime(30000);
    expect(spy).toHaveBeenCalledTimes(2);
  });
});
