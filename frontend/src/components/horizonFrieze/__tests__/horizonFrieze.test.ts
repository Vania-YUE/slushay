import { describe, expect, it } from 'vitest';
import { TROIKA_CYCLE_SPAN, getLightStagePalette, stepTroikaMotion } from '../HorizonPixelFrieze';
import {
  ARKADINA_SPRITE,
  CATHERINE_THRONE,
  DOSTOEVSKY_GIANT,
  DOSTOEVSKY_NORMAL,
  DOSTOEVSKY_WARDROBE,
  GUARD_SOLDIER,
  HORIZON_SCENES,
  IGLA_STRANGER,
  LENSKY_DUELIST,
  NINA_SPRITE,
  ONEGIN_DUELIST,
  PAWNBROKER_SPRITE,
  RASKOLNIKOV_SPRITE,
  TREPLEV_SPRITE,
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
  RASKOLNIKOV_SPRITE,
  PAWNBROKER_SPRITE,
  DOSTOEVSKY_NORMAL,
  DOSTOEVSKY_GIANT,
  DOSTOEVSKY_WARDROBE,
  TREPLEV_SPRITE,
  NINA_SPRITE,
  ARKADINA_SPRITE,
};

describe('horizonScenes panoramic Russian cultural sprites & dialogues', () => {
  it('registers all 7 panoramic scenes including Crime & Punishment, Dostoevsky 1881 study, and Chekhov Seagull', () => {
    expect(HORIZON_SCENES).toHaveLength(7);
    expect(HORIZON_SCENES.map((s) => s.id)).toEqual([
      'catherine_salute',
      'onegin_duel',
      'tsoi_igla',
      'gogol_troika',
      'crime_punishment',
      'dostoevsky_study',
      'chekhov_seagull',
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
    expect(getHorizonScene('crime_punishment').dialogues[2]?.ru).toContain('Тварь дрожащая');
    expect(getHorizonScene('crime_punishment').dialogues[3]?.ru).toContain('Я себя убил');
    expect(getHorizonScene('dostoevsky_study').dialogues[1]?.ru).toContain('вставочка');
    expect(getHorizonScene('dostoevsky_study').dialogues[4]?.ru).toContain('Дневник');
    expect(getHorizonScene('chekhov_seagull').dialogues[1]?.ru).toContain('новые формы');
    expect(getHorizonScene('chekhov_seagull').dialogues[3]?.ru).toContain('повязку');
    expect(getHorizonScene('chekhov_seagull').dialogues[5]?.ru).toContain('застрелился');
  });

  it('falls back cleanly when stored scene id is unknown', () => {
    expect(getHorizonScene(null).id).toBe('catherine_salute');
    expect(getHorizonScene('missing').id).toBe('catherine_salute');
    expect(getHorizonScene('tsoi_igla').maxStage).toBe(4);
    expect(getHorizonScene('crime_punishment').maxStage).toBe(3);
    expect(getHorizonScene('dostoevsky_study').maxStage).toBe(4);
    expect(getHorizonScene('chekhov_seagull').maxStage).toBe(5);
  });

  it('provides tailored Light Mode atmospheric palettes for all 7 scenes including dramatic stage shifts', () => {
    for (const scene of HORIZON_SCENES) {
      for (let st = 0; st <= scene.maxStage; st += 1) {
        const pal = getLightStagePalette(scene.id, st);
        expect(pal.topRgba).toMatch(/^rgba\(/);
        expect(pal.bottomRgba).toMatch(/^rgba\(/);
        expect(pal.horizonRgba).toMatch(/^rgba\(/);
      }
    }
    // Crime & Punishment shifts from feverish yellow to cold twilight slate in Stage 3
    expect(getLightStagePalette('crime_punishment', 2).topRgba).not.toBe(
      getLightStagePalette('crime_punishment', 3).topRgba,
    );
    // Chekhov Seagull shifts palette across Acts I -> III -> IV
    expect(getLightStagePalette('chekhov_seagull', 1).topRgba).not.toBe(
      getLightStagePalette('chekhov_seagull', 3).topRgba,
    );
    expect(getLightStagePalette('chekhov_seagull', 3).topRgba).not.toBe(
      getLightStagePalette('chekhov_seagull', 4).topRgba,
    );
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
