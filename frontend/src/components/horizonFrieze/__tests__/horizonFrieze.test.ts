import { describe, expect, it } from 'vitest';
import { TROIKA_CYCLE_SPAN, stepTroikaMotion } from '../HorizonPixelFrieze';
import {
  CATHERINE_THRONE,
  GUARD_SOLDIER,
  HORIZON_SCENES,
  IGLA_STRANGER,
  LENSKY_DUELIST,
  ONEGIN_DUELIST,
  TROIKA_HORSE_CHESTNUT,
  TROIKA_HORSE_DARKBAY,
  TROIKA_HORSE_WHITE,
  TROIKA_SLEIGH,
  VIKTOR_TSOI,
  getHorizonScene,
  type HorizonSpriteMatrix,
} from '../horizonScenes';

const ALL_MATRICES: Record<string, HorizonSpriteMatrix> = {
  CATHERINE_THRONE,
  GUARD_SOLDIER,
  ONEGIN_DUELIST,
  LENSKY_DUELIST,
  VIKTOR_TSOI,
  IGLA_STRANGER,
  TROIKA_SLEIGH,
  TROIKA_HORSE_WHITE,
  TROIKA_HORSE_CHESTNUT,
  TROIKA_HORSE_DARKBAY,
};

describe('horizonScenes panoramic Russian cultural sprites & dialogues', () => {
  it('registers all 4 panoramic scenes including Catherine II, Onegin duel, Viktor Tsoi, and Troika', () => {
    expect(HORIZON_SCENES).toHaveLength(4);
    expect(HORIZON_SCENES.map((s) => s.id)).toEqual([
      'catherine_salute',
      'onegin_duel',
      'tsoi_igla',
      'gogol_troika',
    ]);
  });

  it('enforces uniform frame dimensions and complete palette coverage for every sprite', () => {
    for (const [name, matrix] of Object.entries(ALL_MATRICES)) {
      expect(matrix.frames.length, `${name} should have at least 2 frames`).toBeGreaterThanOrEqual(2);
      const rows = matrix.frames[0].length;
      const cols = matrix.frames[0][0].length;
      for (let fi = 0; fi < matrix.frames.length; fi += 1) {
        const frame = matrix.frames[fi];
        expect(frame, `${name}[${fi}] row count`).toHaveLength(rows);
        for (let ri = 0; ri < frame.length; ri += 1) {
          const row = frame[ri];
          expect(row, `${name}[${fi}] row ${ri} width`).toHaveLength(cols);
          for (const ch of row) {
            if (ch === '.') continue;
            expect(matrix.palette[ch], `${name}[${fi}] missing palette key '${ch}'`).toBeTruthy();
          }
        }
      }
    }
  });

  it('provides verified Russian Cyrillic dialogues with Chinese translations for every active stage', () => {
    for (const scene of HORIZON_SCENES) {
      expect(scene.dialogues).toHaveLength(scene.maxStage + 1);
      expect(scene.dialogues[0]).toBeNull();
      for (let st = 1; st <= scene.maxStage; st += 1) {
        const d = scene.dialogues[st];
        expect(d, `${scene.id} stage ${st} dialogue`).not.toBeNull();
        expect(/[А-Яа-яЁё]/.test(d!.ru), `${scene.id} stage ${st} Cyrillic text`).toBe(true);
        expect(d!.zh.trim().length).toBeGreaterThan(1);
        expect(d!.anchorPct).toBeGreaterThanOrEqual(10);
        expect(d!.anchorPct).toBeLessThanOrEqual(90);
      }
    }
    // Verify key iconic Russian phrases
    expect(getHorizonScene('catherine_salute').dialogues[1]?.ru).toContain('Ура!');
    expect(getHorizonScene('onegin_duel').dialogues[1]?.ru).toContain('Теперь сходитесь');
    expect(getHorizonScene('tsoi_igla').dialogues[2]?.ru).toContain('прикурить');
    expect(getHorizonScene('tsoi_igla').dialogues[4]?.ru).toContain('удачи в бою');
  });

  it('falls back cleanly when stored scene id is unknown', () => {
    expect(getHorizonScene(null).id).toBe('catherine_salute');
    expect(getHorizonScene('missing').id).toBe('catherine_salute');
    expect(getHorizonScene('tsoi_igla').maxStage).toBe(4);
  });

  it('integrates troika motion continuously across click-boost transitions without teleportation', () => {
    let state = { dist: 140, postDist: 20, midDist: 10, farDist: 5, gaitPhase: 3 };
    const dt = 1 / 60;

    // Cruise for 30 frames, then click boost, then cruise out of boost
    for (let i = 0; i < 180; i += 1) {
      const prev = state;
      const boosting = i >= 30;
      const boostElapsedMs = boosting ? (i - 30) * (1000 / 60) : 0;
      const next = stepTroikaMotion(prev, dt, boosting, boostElapsedMs);
      const delta = (next.state.dist - prev.dist + TROIKA_CYCLE_SPAN) % TROIKA_CYCLE_SPAN;
      expect(delta).toBeGreaterThan(0);
      expect(delta).toBeLessThan(2.0);
      expect(next.state.gaitPhase).toBeGreaterThan(prev.gaitPhase);
      expect(next.state.midDist).not.toBe(prev.midDist);
      expect(next.state.farDist).not.toBe(prev.farDist);
      state = next.state;
    }
  });
});
