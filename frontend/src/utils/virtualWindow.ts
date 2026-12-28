export const VIRTUALIZE_THRESHOLD = 80;
export const DEFAULT_ROW_HEIGHT = 152;
export const OVERSCAN_ROWS = 14;

export interface VirtualWindowInput {
  ids: readonly number[];
  heights: ReadonlyMap<number, number>;
  scrollTop: number;
  viewportHeight: number;
  overscan?: number;
  threshold?: number;
  defaultHeight?: number;
}

export interface VirtualWindowResult {
  virtualized: boolean;
  startIndex: number;
  endIndex: number;
  topPadPx: number;
  bottomPadPx: number;
  totalHeightPx: number;
  offsets: number[];
}

export function buildRowOffsets(
  ids: readonly number[],
  heights: ReadonlyMap<number, number>,
  defaultHeight = DEFAULT_ROW_HEIGHT,
): number[] {
  const n = ids.length;
  const offsets = new Array<number>(n + 1);
  offsets[0] = 0;
  let acc = 0;
  for (let i = 0; i < n; i++) {
    const h = heights.get(ids[i]);
    acc += h && h > 0 ? h : defaultHeight;
    offsets[i + 1] = acc;
  }
  return offsets;
}

/** Return the first row index whose bottom offset exceeds scrollY (binary search). */
export function findIndexAtOffset(offsets: readonly number[], scrollY: number): number {
  const n = offsets.length - 1;
  if (n <= 0) return 0;
  if (scrollY <= 0) return 0;
  const total = offsets[n];
  if (scrollY >= total) return n - 1;

  let lo = 0;
  let hi = n - 1;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (offsets[mid + 1] <= scrollY) {
      lo = mid + 1;
    } else {
      hi = mid;
    }
  }
  return lo;
}

export function estimateScrollTopForIndex(
  offsets: readonly number[],
  index: number,
  viewportHeight: number,
  anchorRatio = 0.34,
): number {
  const n = offsets.length - 1;
  if (n <= 0 || index < 0) return 0;
  const clamped = Math.min(index, n - 1);
  const rowTop = offsets[clamped];
  const rowHeight = Math.max(40, offsets[clamped + 1] - rowTop);
  const vh = Math.max(200, viewportHeight || 720);
  return Math.max(0, Math.round(rowTop - Math.max(0, (vh - rowHeight) * anchorRatio)));
}

export function computeVirtualWindow(input: VirtualWindowInput): VirtualWindowResult {
  const {
    ids,
    heights,
    scrollTop,
    viewportHeight,
    overscan = OVERSCAN_ROWS,
    threshold = VIRTUALIZE_THRESHOLD,
    defaultHeight = DEFAULT_ROW_HEIGHT,
  } = input;

  const n = ids.length;
  if (n === 0) {
    return {
      virtualized: false,
      startIndex: 0,
      endIndex: 0,
      topPadPx: 0,
      bottomPadPx: 0,
      totalHeightPx: 0,
      offsets: [0],
    };
  }

  const offsets = buildRowOffsets(ids, heights, defaultHeight);
  const totalHeightPx = offsets[n];

  if (n <= threshold) {
    return {
      virtualized: false,
      startIndex: 0,
      endIndex: n,
      topPadPx: 0,
      bottomPadPx: 0,
      totalHeightPx,
      offsets,
    };
  }

  const vh = Math.max(240, viewportHeight || 720);
  const safeScrollTop = Math.max(0, Math.min(scrollTop, totalHeightPx));
  const firstVisible = findIndexAtOffset(offsets, safeScrollTop);
  const lastVisible = findIndexAtOffset(offsets, safeScrollTop + vh);

  const startIndex = Math.max(0, firstVisible - overscan);
  const endIndex = Math.min(n, lastVisible + 1 + overscan);
  const topPadPx = offsets[startIndex];
  const bottomPadPx = Math.max(0, totalHeightPx - offsets[endIndex]);

  return {
    virtualized: true,
    startIndex,
    endIndex,
    topPadPx,
    bottomPadPx,
    totalHeightPx,
    offsets,
  };
}
