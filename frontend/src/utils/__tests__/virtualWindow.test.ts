import { describe, expect, it } from 'vitest';
import {
  buildRowOffsets,
  computeVirtualWindow,
  DEFAULT_ROW_HEIGHT,
  estimateScrollTopForIndex,
  findIndexAtOffset,
  OVERSCAN_ROWS,
  VIRTUALIZE_THRESHOLD,
} from '../virtualWindow';

describe('virtualWindow transcript virtualization', () => {
  it('renders all rows without virtualization for lessons at or below threshold', () => {
    const ids = Array.from({ length: VIRTUALIZE_THRESHOLD }, (_, i) => i + 1);
    const res = computeVirtualWindow({
      ids,
      heights: new Map(),
      scrollTop: 0,
      viewportHeight: 800,
    });
    expect(res.virtualized).toBe(false);
    expect(res.startIndex).toBe(0);
    expect(res.endIndex).toBe(VIRTUALIZE_THRESHOLD);
    expect(res.topPadPx).toBe(0);
    expect(res.bottomPadPx).toBe(0);
    expect(res.totalHeightPx).toBe(VIRTUALIZE_THRESHOLD * DEFAULT_ROW_HEIGHT);
  });

  it('caps mounted rows on 1000-sentence lessons and preserves total scroll height', () => {
    const count = 1000;
    const ids = Array.from({ length: count }, (_, i) => i + 100);
    const heights = new Map<number, number>([
      [100, 180],
      [101, 210],
      [450, 240],
    ]);
    const offsets = buildRowOffsets(ids, heights);
    const targetScroll = estimateScrollTopForIndex(offsets, 450, 760);

    const res = computeVirtualWindow({
      ids,
      heights,
      scrollTop: targetScroll,
      viewportHeight: 760,
    });

    expect(res.virtualized).toBe(true);
    const mountedCount = res.endIndex - res.startIndex;
    expect(mountedCount).toBeGreaterThan(10);
    expect(mountedCount).toBeLessThan(OVERSCAN_ROWS * 2 + 12);
    expect(res.startIndex).toBeLessThanOrEqual(450);
    expect(res.endIndex).toBeGreaterThan(450);

    const mountedHeight = res.offsets[res.endIndex] - res.offsets[res.startIndex];
    expect(res.topPadPx + mountedHeight + res.bottomPadPx).toBe(res.totalHeightPx);
  });

  it('binary-searches exact row indices across variable heights', () => {
    const ids = [10, 20, 30, 40];
    const heights = new Map<number, number>([
      [10, 100],
      [20, 250],
      [30, 80],
      [40, 170],
    ]);
    const offsets = buildRowOffsets(ids, heights);
    expect(offsets).toEqual([0, 100, 350, 430, 600]);
    expect(findIndexAtOffset(offsets, 0)).toBe(0);
    expect(findIndexAtOffset(offsets, 99)).toBe(0);
    expect(findIndexAtOffset(offsets, 100)).toBe(1);
    expect(findIndexAtOffset(offsets, 349)).toBe(1);
    expect(findIndexAtOffset(offsets, 350)).toBe(2);
    expect(findIndexAtOffset(offsets, 599)).toBe(3);
    expect(findIndexAtOffset(offsets, 9999)).toBe(3);
  });
});
