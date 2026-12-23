import { describe, expect, it } from 'vitest';
import { RAIL_COMPANIONS, getRailCompanion } from '../railCompanions';

describe('railCompanions 16-bit sprites and verified quotes', () => {
  it('registers 5 distinct Russian literary sidebar companions', () => {
    expect(RAIL_COMPANIONS).toHaveLength(5);
    const ids = new Set(RAIL_COMPANIONS.map((c) => c.id));
    expect(ids).toEqual(new Set(['behemoth', 'oblomov', 'akaky', 'tatiana', 'chekhov']));
  });

  it('enforces uniform row lengths and complete palette coverage across all 4 frames', () => {
    for (const c of RAIL_COMPANIONS) {
      const frames = [c.frameIdle, c.frameAlt, c.frameHover, c.frameReact];
      const expectedRows = c.frameIdle.length;
      const expectedCols = c.frameIdle[0].length;
      expect(expectedRows).toBeGreaterThanOrEqual(20);
      expect(expectedCols).toBeGreaterThanOrEqual(20);

      for (const frame of frames) {
        expect(frame).toHaveLength(expectedRows);
        for (const row of frame) {
          expect(row).toHaveLength(expectedCols);
          for (const ch of row) {
            if (ch === '.') continue;
            expect(c.palette[ch], `${c.id} missing palette key '${ch}'`).toBeTruthy();
          }
        }
      }
    }
  });

  it('provides at least 3 verbatim Russian quotes with Chinese translations per companion', () => {
    for (const c of RAIL_COMPANIONS) {
      expect(c.workZh.startsWith('《') && c.workZh.endsWith('》')).toBe(true);
      expect(c.quotes.length).toBeGreaterThanOrEqual(3);
      const uniqueRu = new Set(c.quotes.map((q) => q.ru));
      expect(uniqueRu.size).toBe(c.quotes.length);

      for (const q of c.quotes) {
        expect(q.ru.startsWith('«') && q.ru.endsWith('»')).toBe(true);
        expect(/[А-Яа-яЁё]/.test(q.ru)).toBe(true);
        expect(q.zh.trim().length).toBeGreaterThan(3);
      }
    }
  });

  it('falls back cleanly to Behemoth when storage id is missing or unknown', () => {
    expect(getRailCompanion(null).id).toBe('behemoth');
    expect(getRailCompanion('unknown-author').id).toBe('behemoth');
    expect(getRailCompanion('tatiana').nameZh).toBe('塔季扬娜');
  });
});
