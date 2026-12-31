import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  computeProjectionBounds,
  createFilmHoverController,
  FILM_HOVER_LEAVE_MS,
  FILM_HOVER_OPEN_MS,
} from '../Appearance';

describe('35mm film strip hover-to-play controller', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('activates playback after hover delay and stops immediately on band leave', () => {
    const onActivate = vi.fn();
    const onStop = vi.fn();
    const ctrl = createFilmHoverController({ onActivate, onStop });

    ctrl.onFramePointerEnter(2, 'mouse', 420, 60);
    expect(onActivate).not.toHaveBeenCalled();

    vi.advanceTimersByTime(FILM_HOVER_OPEN_MS - 10);
    expect(onActivate).not.toHaveBeenCalled();

    vi.advanceTimersByTime(10);
    expect(onActivate).toHaveBeenCalledTimes(1);
    expect(onActivate).toHaveBeenCalledWith(2, 'mouse', 420, 60);
    expect(ctrl.getState().activeId).toBe(2);

    // Leaving the entire film band stops playback immediately without waiting for leave grace.
    ctrl.onBandPointerLeave('mouse');
    expect(onStop).toHaveBeenCalledTimes(1);
    expect(ctrl.getState().activeId).toBeNull();
  });

  it('debounces rapid sweeps across frames without triggering playback', () => {
    const onActivate = vi.fn();
    const onStop = vi.fn();
    const ctrl = createFilmHoverController({ onActivate, onStop });

    ctrl.onFramePointerEnter(0, 'mouse', 120, 50);
    vi.advanceTimersByTime(40);
    ctrl.onFramePointerLeave(0, 'mouse');
    ctrl.onFramePointerEnter(1, 'mouse', 260, 50);
    vi.advanceTimersByTime(40);
    ctrl.onFramePointerLeave(1, 'mouse');
    ctrl.onFramePointerEnter(2, 'mouse', 410, 50);
    vi.advanceTimersByTime(40);
    ctrl.onBandPointerLeave('mouse');

    vi.advanceTimersByTime(500);
    expect(onActivate).not.toHaveBeenCalled();
    expect(ctrl.getState().activeId).toBeNull();
  });

  it('transitions smoothly between adjacent frames without collapsing in between', () => {
    let clock = 1000;
    const onActivate = vi.fn();
    const onStop = vi.fn();
    const ctrl = createFilmHoverController({ now: () => clock, onActivate, onStop });

    ctrl.onFramePointerEnter(0, 'mouse', 120, 60);
    vi.advanceTimersByTime(FILM_HOVER_OPEN_MS);
    expect(onActivate).toHaveBeenLastCalledWith(0, 'mouse', 120, 60);

    // Move mouse to neighbor frame 1 across the 3px seam.
    clock += 100;
    ctrl.onFramePointerLeave(0, 'mouse');
    vi.advanceTimersByTime(16);
    ctrl.onFramePointerEnter(1, 'mouse', 360, 60);

    // Must not collapse frame 0 before frame 1 activates.
    vi.advanceTimersByTime(FILM_HOVER_LEAVE_MS);
    expect(onStop).not.toHaveBeenCalled();
    expect(ctrl.getState().activeId).toBe(0);

    vi.advanceTimersByTime(FILM_HOVER_OPEN_MS);
    expect(onStop).not.toHaveBeenCalled();
    expect(onActivate).toHaveBeenCalledTimes(2);
    expect(onActivate).toHaveBeenLastCalledWith(1, 'mouse', 360, 60);
    expect(ctrl.getState().activeId).toBe(1);
  });

  it('ignores synthetic pointerenter caused by shifting neighbors under a stationary cursor', () => {
    let clock = 2000;
    const onActivate = vi.fn();
    const onStop = vi.fn();
    const ctrl = createFilmHoverController({ now: () => clock, onActivate, onStop });

    ctrl.onFramePointerEnter(4, 'mouse', 500, 60);
    vi.advanceTimersByTime(FILM_HOVER_OPEN_MS);
    expect(onActivate).toHaveBeenCalledTimes(1);

    // Neighbor shifts under the exact same cursor point within shiftGuardMs -> must be ignored.
    clock += 80;
    ctrl.onFramePointerEnter(5, 'mouse', 501, 60);
    vi.advanceTimersByTime(FILM_HOVER_OPEN_MS + 50);
    expect(onActivate).toHaveBeenCalledTimes(1);
    expect(ctrl.getState().activeId).toBe(4);
  });

  it('retains click-to-toggle for touch and keyboard while mouse stays hover-driven', () => {
    const onActivate = vi.fn();
    const onStop = vi.fn();
    const ctrl = createFilmHoverController({ onActivate, onStop });

    // Touch tap toggles on and off, ignoring pointerenter.
    ctrl.onFramePointerEnter(3, 'touch', 300, 60);
    vi.advanceTimersByTime(FILM_HOVER_OPEN_MS + 50);
    expect(onActivate).not.toHaveBeenCalled();

    ctrl.onPointerDown('touch', 300, 60);
    ctrl.onFrameClick(3, 1, 300, 60);
    expect(onActivate).toHaveBeenCalledWith(3, 'tap', 300, 60);
    ctrl.onFrameClick(3, 1, 300, 60);
    expect(onStop).toHaveBeenCalledTimes(1);

    // Keyboard Enter (detail === 0) toggles on and Escape stops.
    ctrl.onFrameClick(6, 0, 0, 0);
    expect(onActivate).toHaveBeenCalledWith(6, 'keyboard', 0, 0);
    ctrl.onEscape();
    expect(onStop).toHaveBeenCalledTimes(2);
  });

  it('clamps left/right edge frames inside the band and keeps the hovered cursor inside', () => {
    // Leftmost clipped edge frame
    const leftEdge = computeProjectionBounds({
      x: -40,
      offsetWidth: 160,
      offsetHeight: 110,
      bandWidth: 1400,
      viewportHeight: 900,
      pointerX: 30,
      bandLeft: 0,
    });
    expect(leftEdge.targetLeft).toBeGreaterThanOrEqual(0);
    expect(leftEdge.targetLeft + leftEdge.width).toBeLessThanOrEqual(1400);
    expect(-40 - leftEdge.shift).toBeCloseTo(leftEdge.targetLeft, 6);

    // Rightmost edge frame
    const rightEdge = computeProjectionBounds({
      x: 1300,
      offsetWidth: 160,
      offsetHeight: 110,
      bandWidth: 1400,
      viewportHeight: 900,
      pointerX: 1360,
      bandLeft: 0,
    });
    expect(rightEdge.targetLeft).toBeGreaterThanOrEqual(0);
    expect(rightEdge.targetLeft + rightEdge.width).toBeLessThanOrEqual(1400);
    expect(rightEdge.targetLeft).toBeLessThanOrEqual(1360);
    expect(rightEdge.targetLeft + rightEdge.width).toBeGreaterThanOrEqual(1360);

    // Shifted neighbor near left edge: expanded frame must keep generous cursor margin (>= 48px)
    const shiftedNeighbor = computeProjectionBounds({
      x: 150,
      offsetWidth: 150,
      offsetHeight: 103,
      bandWidth: 1400,
      viewportHeight: 900,
      pointerX: 520,
      bandLeft: 0,
    });
    expect(shiftedNeighbor.targetLeft).toBeLessThanOrEqual(520 - 48);
    expect(shiftedNeighbor.targetLeft + shiftedNeighbor.width).toBeGreaterThanOrEqual(520 + 48);
    expect(shiftedNeighbor.targetLeft + shiftedNeighbor.width).toBeLessThanOrEqual(1400);
  });

  it('prevents ping-pong re-entry after collapse while allowing intentional pointer movement to switch', () => {
    let clock = 5000;
    const onActivate = vi.fn();
    const onStop = vi.fn();
    const ctrl = createFilmHoverController({ now: () => clock, onActivate, onStop });

    ctrl.onFramePointerEnter(0, 'mouse', 300, 140);
    vi.advanceTimersByTime(FILM_HOVER_OPEN_MS);
    expect(ctrl.getState().activeId).toBe(0);

    // Leave active frame and let leave grace collapse it while pointer stays at (634, 140).
    ctrl.onBandPointerMove('mouse', 634, 140);
    ctrl.onFramePointerLeave(0, 'mouse');
    clock += FILM_HOVER_LEAVE_MS;
    vi.advanceTimersByTime(FILM_HOVER_LEAVE_MS);
    expect(onStop).toHaveBeenCalledTimes(1);
    expect(ctrl.getState().activeId).toBeNull();

    // Collapsing frames slide underneath the stationary cursor at (634, 140) -> must be ignored!
    clock += 60;
    ctrl.onFramePointerEnter(2, 'mouse', 634, 140);
    ctrl.onFramePointerEnter(3, 'mouse', 635, 140);
    vi.advanceTimersByTime(FILM_HOVER_OPEN_MS + 50);
    expect(onActivate).toHaveBeenCalledTimes(1);
    expect(ctrl.getState().activeId).toBeNull();

    // Intentional cursor movement (>= 8px) inside frame 3 arms and opens smoothly.
    clock += 40;
    ctrl.onFramePointerMove(3, 'mouse', 660, 140);
    vi.advanceTimersByTime(FILM_HOVER_OPEN_MS);
    expect(onActivate).toHaveBeenCalledTimes(2);
    expect(ctrl.getState().activeId).toBe(3);
  });

  it('preserves widescreen and Academy aspect ratios cleanly on skinny workbench strips', () => {
    const yiyiBounds = computeProjectionBounds({
      x: 360,
      offsetWidth: 130,
      offsetHeight: 33,
      bandWidth: 1440,
      viewportHeight: 900,
      pointerX: 410,
      bandLeft: 0,
      aspectRatio: 520 / 280,
      maxHeight: 220,
    });
    const yiyiInnerW = yiyiBounds.width - 6 * yiyiBounds.scale;
    expect(yiyiInnerW / yiyiBounds.height).toBeCloseTo(520 / 280, 2);
    expect(yiyiBounds.height).toBeLessThanOrEqual(220.01);

    const sovietBounds = computeProjectionBounds({
      x: 360,
      offsetWidth: 130,
      offsetHeight: 33,
      bandWidth: 1440,
      viewportHeight: 900,
      pointerX: 410,
      bandLeft: 0,
      aspectRatio: 4 / 3,
      maxHeight: 220,
    });
    const sovietInnerW = sovietBounds.width - 6 * sovietBounds.scale;
    expect(sovietInnerW / sovietBounds.height).toBeCloseTo(4 / 3, 2);
    expect(sovietBounds.height).toBeLessThanOrEqual(220.01);
  });
});
