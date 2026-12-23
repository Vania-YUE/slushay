import React, { useEffect, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { preferences } from '../../api/session';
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
  type HorizonSceneId,
  type HorizonSpriteMatrix,
} from './horizonScenes';
import './horizonFrieze.css';

export const HORIZON_W = 280;
export const HORIZON_H = 40;
const BASELINE_Y = 38;
export const HORIZON_SCENE_STORAGE_KEY = 'slushay_horizon_scene';

interface SnowSeed {
  x: number;
  y: number;
  speed: number;
  drift: number;
  phase: number;
  size: number;
}

const SNOW_SEEDS: readonly SnowSeed[] = Array.from({ length: 24 }, (_, i) => ({
  x: (i * 17 + 9) % HORIZON_W,
  y: (i * 11 + 3) % (BASELINE_Y - 2),
  speed: 6 + (i % 5) * 1.8,
  drift: 1.5 + (i % 3) * 0.9,
  phase: i * 0.73,
  size: i % 5 === 0 ? 2 : 1,
}));

function drawSprite(
  ctx: CanvasRenderingContext2D,
  matrix: HorizonSpriteMatrix,
  frameIdx: number,
  x: number,
  baselineY: number,
  yOffset = 0,
): void {
  const frame = matrix.frames[frameIdx] ?? matrix.frames[0];
  const topY = Math.round(baselineY - frame.length + yOffset);
  const drawX = Math.round(x);
  for (let r = 0; r < frame.length; r += 1) {
    const row = frame[r];
    for (let c = 0; c < row.length; c += 1) {
      const ch = row[c];
      if (ch === '.') continue;
      const color = matrix.palette[ch];
      if (!color) continue;
      ctx.fillStyle = color;
      ctx.fillRect(drawX + c, topY + r, 1, 1);
    }
  }
}

function drawGroundShadow(
  ctx: CanvasRenderingContext2D,
  x: number,
  width: number,
  dark: boolean,
): void {
  ctx.fillStyle = dark ? 'rgba(0, 0, 0, 0.42)' : 'rgba(20, 32, 28, 0.14)';
  ctx.fillRect(Math.round(x), BASELINE_Y, Math.round(width), 2);
}

function drawSnowLayer(
  ctx: CanvasRenderingContext2D,
  tSec: number,
  dark: boolean,
  slanted: boolean,
  density = 18,
): void {
  const count = Math.min(density, SNOW_SEEDS.length);
  for (let i = 0; i < count; i += 1) {
    const s = SNOW_SEEDS[i];
    const py = Math.floor((s.y + tSec * s.speed) % (BASELINE_Y - 1));
    const px = slanted
      ? Math.floor(((s.x - tSec * s.speed * 0.65) % HORIZON_W + HORIZON_W) % HORIZON_W)
      : Math.floor((s.x + Math.sin(tSec * 1.4 + s.phase) * s.drift + HORIZON_W) % HORIZON_W);
    ctx.fillStyle = dark ? 'rgba(225, 238, 250, 0.72)' : 'rgba(95, 118, 140, 0.46)';
    ctx.fillRect(px, py, s.size, 1);
  }
}

function easeOutCubic(t: number): number {
  const clamped = Math.max(0, Math.min(1, t));
  return 1 - (1 - clamped) ** 3;
}

// ---------------------------------------------------------------------------
// Scene Renderers
// ---------------------------------------------------------------------------

function renderCatherineScene(
  ctx: CanvasRenderingContext2D,
  elapsedMs: number,
  stage: number,
  stageElapsedMs: number,
  dark: boolean,
): void {
  const tSec = elapsedMs / 1000;
  const saluting = stage > 0 && stageElapsedMs < 2700;
  const stepRatio = saluting ? easeOutCubic(stageElapsedMs / 320) : 0;

  // Crimson imperial carpet leading from throne to guard formation
  ctx.fillStyle = dark ? 'rgba(140, 34, 42, 0.52)' : 'rgba(154, 42, 50, 0.34)';
  ctx.fillRect(14, BASELINE_Y, 246, 2);
  ctx.fillStyle = dark ? 'rgba(216, 166, 66, 0.45)' : 'rgba(190, 140, 42, 0.45)';
  ctx.fillRect(14, BASELINE_Y - 1, 246, 1);

  // Subtle Winter Palace golden chandelier dust motes
  for (let i = 0; i < 10; i += 1) {
    const s = SNOW_SEEDS[i];
    const mx = Math.floor((s.x + Math.sin(tSec * 0.7 + s.phase) * 3 + HORIZON_W) % HORIZON_W);
    const my = Math.floor((s.y + tSec * 1.5) % (BASELINE_Y - 6)) + 2;
    const alpha = saluting ? 0.55 : 0.22 + 0.14 * Math.sin(tSec * 2 + s.phase);
    ctx.fillStyle = `rgba(244, 208, 112, ${alpha})`;
    ctx.fillRect(mx, my, 1, 1);
  }

  // Left: Catherine II on sculpted Baroque crimson-velvet & gold throne (36x28)
  drawGroundShadow(ctx, 8, 28, dark);
  drawSprite(ctx, CATHERINE_THRONE, saluting ? 1 : 0, 8, BASELINE_Y, 0);

  // Center-right: Imperial 18th-century regimental flag-bearer
  const flagX = 132 - Math.round(stepRatio * 4);
  const wave = Math.floor(elapsedMs / 180) % 2;
  // Flagpole
  ctx.fillStyle = '#a87d36';
  ctx.fillRect(flagX + 2, 4, 1, BASELINE_Y - 4);
  ctx.fillStyle = '#f4d374';
  ctx.fillRect(flagX + 1, 2, 3, 2);
  // Waving imperial black-gold-white banner
  const flagDrop = saluting ? 2 : 0;
  ctx.fillStyle = '#202226';
  ctx.fillRect(flagX + 3, 5 + flagDrop, 11, 2);
  ctx.fillRect(flagX + 14, 5 + flagDrop + wave, 5, 2);
  ctx.fillStyle = '#e5b54b';
  ctx.fillRect(flagX + 3, 7 + flagDrop, 11, 2);
  ctx.fillRect(flagX + 14, 7 + flagDrop + wave, 5, 2);
  ctx.fillStyle = '#ebe7dc';
  ctx.fillRect(flagX + 3, 9 + flagDrop, 11, 2);
  ctx.fillRect(flagX + 14, 9 + flagDrop + wave, 5, 2);
  // Flag-bearer soldier silhouette
  drawGroundShadow(ctx, flagX - 2, 10, dark);
  drawSprite(ctx, GUARD_SOLDIER, 0, flagX - 5, BASELINE_Y, 0);

  // Right: 3 Imperial Guard soldiers (Preobrazhensky regiment)
  const soldierXs = [172, 204, 236];
  for (let i = 0; i < soldierXs.length; i += 1) {
    const sx = soldierXs[i] - Math.round(stepRatio * 6);
    const bob = !saluting && (elapsedMs + i * 240) % 1200 > 600 ? -1 : 0;
    drawGroundShadow(ctx, sx + 2, 10, dark);
    drawSprite(ctx, GUARD_SOLDIER, saluting ? 1 : 0, sx, BASELINE_Y, bob);
  }

  // Celebratory golden salute sparks above soldiers during «Ура!»
  if (saluting && stageElapsedMs < 1300) {
    const p = stageElapsedMs / 1300;
    for (let i = 0; i < 12; i += 1) {
      const sx = Math.floor(156 + i * 9 + Math.sin(p * 6 + i) * 3);
      const sy = Math.floor(20 - p * 16 + (i % 3) * 3);
      if (sy >= 1 && sy < BASELINE_Y - 2) {
        ctx.fillStyle = `rgba(248, 214, 116, ${Math.max(0, 1 - p)})`;
        ctx.fillRect(sx, sy, i % 3 === 0 ? 2 : 1, 1);
      }
    }
  }
}

function renderOneginDuelScene(
  ctx: CanvasRenderingContext2D,
  elapsedMs: number,
  stage: number,
  stageElapsedMs: number,
  dark: boolean,
): void {
  const tSec = elapsedMs / 1000;

  // Frozen background silhouettes: snowy birch trunks + watermill wheel at far right
  const birchColor = dark ? 'rgba(182, 198, 212, 0.22)' : 'rgba(84, 102, 118, 0.22)';
  ctx.fillStyle = birchColor;
  for (const bx of [14, 108, 196]) {
    ctx.fillRect(bx, 6, 2, BASELINE_Y - 6);
    ctx.fillRect(bx - 3, 12, 3, 1);
    ctx.fillRect(bx + 2, 10, 4, 1);
    ctx.fillRect(bx - 2, 18, 2, 1);
  }
  // Wooden watermill silhouette on right bank (у мельницы)
  ctx.fillStyle = dark ? 'rgba(116, 134, 150, 0.26)' : 'rgba(72, 86, 98, 0.24)';
  ctx.fillRect(252, 14, 18, BASELINE_Y - 14);
  ctx.fillRect(250, 11, 22, 3);
  ctx.fillRect(254, 8, 14, 3);
  // Mill wheel
  ctx.fillRect(245, 21, 8, 8);
  ctx.fillStyle = dark ? '#0f1211' : '#f3efe6';
  ctx.fillRect(247, 23, 4, 4);

  // Two dropped cloaks marking the 32-pace barrier line on the snow
  ctx.fillStyle = dark ? '#2d353d' : '#65707a';
  ctx.fillRect(102, BASELINE_Y - 2, 10, 2);
  ctx.fillRect(166, BASELINE_Y - 2, 10, 2);

  // Zaretsky (the second) in center-background waving handkerchief at stage >= 1
  ctx.fillStyle = dark ? '#3c4650' : '#586470';
  ctx.fillRect(136, BASELINE_Y - 13, 5, 13);
  ctx.fillStyle = '#e8ceb8';
  ctx.fillRect(137, BASELINE_Y - 16, 3, 3);
  ctx.fillStyle = '#252a30';
  ctx.fillRect(136, BASELINE_Y - 18, 5, 2);
  if (stage === 1 && stageElapsedMs < 1400) {
    // Waving white handkerchief signaling «Теперь сходитесь!»
    const waveY = Math.floor(elapsedMs / 140) % 2;
    ctx.fillStyle = '#f5f2ea';
    ctx.fillRect(141, BASELINE_Y - 16 - waveY, 3, 2);
  }

  // Compute positions with smooth walking interpolation
  let oneginX = 36;
  let lenskyX = 228;
  let oneginFrame = 0;
  let lenskyFrame = 0;

  if (stage === 1) {
    const walkP = easeOutCubic(stageElapsedMs / 1000);
    oneginX = 36 + walkP * 48;
    lenskyX = 228 - walkP * 48;
    const stride = walkP < 0.98 && Math.floor(elapsedMs / 150) % 2 === 1 ? 1 : 0;
    oneginFrame = stride;
    lenskyFrame = stride;
  } else if (stage === 2) {
    oneginX = 84;
    lenskyX = 180;
    oneginFrame = 2; // Aiming / fired Lepage pistol
    lenskyFrame = stageElapsedMs > 260 ? 2 : 0; // Falls slowly after shot
  }

  drawGroundShadow(ctx, oneginX + 2, 11, dark);
  drawSprite(ctx, ONEGIN_DUELIST, oneginFrame, oneginX, BASELINE_Y, 0);

  drawGroundShadow(ctx, lenskyX + 3, 11, dark);
  drawSprite(ctx, LENSKY_DUELIST, lenskyFrame, lenskyX, BASELINE_Y, 0);

  // Muzzle flash & drifting pixel gunpowder smoke on Stage 2
  if (stage === 2) {
    if (stageElapsedMs < 180) {
      ctx.fillStyle = '#fff5b8';
      ctx.fillRect(oneginX + 15, BASELINE_Y - 13, 5, 3);
      ctx.fillStyle = '#ff9a3c';
      ctx.fillRect(oneginX + 16, BASELINE_Y - 14, 3, 5);
    }
    if (stageElapsedMs < 2400) {
      const sp = stageElapsedMs / 2400;
      for (let i = 0; i < 8; i += 1) {
        const sx = Math.floor(oneginX + 16 + sp * (24 + i * 7));
        const sy = Math.floor(BASELINE_Y - 13 - sp * (6 + (i % 3) * 3) + Math.sin(i * 1.4) * 2);
        const alpha = Math.max(0, (1 - sp) * 0.65);
        ctx.fillStyle = dark
          ? `rgba(225, 232, 238, ${alpha})`
          : `rgba(116, 126, 134, ${alpha})`;
        ctx.fillRect(sx, sy, 3 + (i % 2), 2);
      }
    }
  }

  drawSnowLayer(ctx, tSec, dark, false, 18);
}

function renderTsoiIglaScene(
  ctx: CanvasRenderingContext2D,
  elapsedMs: number,
  stage: number,
  stageElapsedMs: number,
  dark: boolean,
): void {
  const tSec = elapsedMs / 1000;

  // 3 Alma-Ata snowy night alley streetlamps with soft glowing light cones
  for (const lx of [26, 140, 250]) {
    ctx.fillStyle = dark ? '#343c44' : '#7b858e';
    ctx.fillRect(lx, 6, 2, BASELINE_Y - 6);
    ctx.fillRect(lx - 2, 5, 6, 2);
    ctx.fillStyle = '#fff0b8';
    ctx.fillRect(lx - 1, 7, 4, 2);
    // Soft vertical streetlamp glow
    ctx.fillStyle = dark ? 'rgba(255, 232, 168, 0.09)' : 'rgba(220, 178, 84, 0.14)';
    ctx.fillRect(lx - 7, 9, 16, BASELINE_Y - 9);
    ctx.fillStyle = dark ? 'rgba(255, 240, 188, 0.12)' : 'rgba(220, 178, 84, 0.12)';
    ctx.fillRect(lx - 4, 9, 10, 10);
  }

  // Determine Viktor Tsoi & Stranger positions + animation frames across stages 0..4
  let tsoiX = 62;
  let tsoiFrame = 0;
  let strangerX = 232;
  let strangerFrame = 0;
  let strangerAlpha = 1;

  if (stage === 1) {
    // Stranger steps closer through the snow
    const p = easeOutCubic(stageElapsedMs / 850);
    strangerX = 232 - p * 74; // -> 158
    strangerFrame = p < 0.96 && Math.floor(elapsedMs / 150) % 2 === 1 ? 1 : 0;
  } else if (stage === 2) {
    // Stranger walks right up to Tsoi asking «Разрешите прикурить?»
    const p = easeOutCubic(stageElapsedMs / 800);
    strangerX = 158 - p * 74; // -> 84
    strangerFrame = p < 0.96 ? (Math.floor(elapsedMs / 150) % 2 === 1 ? 1 : 0) : 2;
    tsoiFrame = p > 0.72 ? 1 : 0; // Tsoi offers lighter flame
  } else if (stage === 3) {
    // Sudden blade glint lunge, stranger retreats swiftly into right night shadows; Tsoi drops to one knee
    if (stageElapsedMs < 360) {
      strangerX = 84 - easeOutCubic(stageElapsedMs / 160) * 6;
      strangerFrame = 3;
      tsoiFrame = 1;
    } else {
      const retreatP = easeOutCubic((stageElapsedMs - 360) / 850);
      strangerX = 78 + retreatP * 172;
      strangerFrame = Math.floor(elapsedMs / 110) % 2 === 1 ? 1 : 0;
      strangerAlpha = Math.max(0.15, 1 - retreatP * 0.85);
      tsoiFrame = 2; // Sinks to one knee in the snow
    }
  } else if (stage === 4) {
    // Iconic ending: Tsoi lights his cigarette, rises back up unbowed, and walks into the snowy night
    strangerAlpha = 0;
    const walkAwayP = easeOutCubic(Math.max(0, stageElapsedMs - 320) / 1400);
    tsoiX = 62 + walkAwayP * 26;
    tsoiFrame = 3; // Cigarette ember glowing
  }

  // Subtle crimson snow mark on Stage 3..4 (restrained artistic nod to «Группа крови»)
  if (stage === 3 && stageElapsedMs >= 360) {
    ctx.fillStyle = 'rgba(182, 42, 46, 0.78)';
    ctx.fillRect(tsoiX + 4, BASELINE_Y, 6, 2);
  } else if (stage === 4) {
    ctx.fillStyle = 'rgba(182, 42, 46, 0.52)';
    ctx.fillRect(66, BASELINE_Y, 6, 2);
  }

  // Draw Viktor Tsoi
  const tsoiBob = stage === 0 && elapsedMs % 1100 > 550 ? -1 : 0;
  drawGroundShadow(ctx, tsoiX + 2, 10, dark);
  drawSprite(ctx, VIKTOR_TSOI, tsoiFrame, tsoiX, BASELINE_Y, tsoiBob);

  // Warm lighter glow on Stage 2
  if (stage === 2 && tsoiFrame === 1) {
    const flick = Math.floor(elapsedMs / 95) % 2;
    ctx.fillStyle = `rgba(255, 178, 72, ${flick === 0 ? 0.24 : 0.16})`;
    ctx.fillRect(tsoiX + 9, BASELINE_Y - 21, 9, 9);
  }

  // Rising cigarette smoke in the snow when Tsoi rises on Stage 4
  if (stage === 4) {
    for (let i = 0; i < 4; i += 1) {
      const cy = (tSec * 8 + i * 3.5) % 14;
      const sx = Math.floor(tsoiX + 12 + Math.sin(tSec * 2.5 + i) * 1.6);
      const sy = Math.floor(BASELINE_Y - 18 - cy);
      const alpha = Math.max(0.1, 0.65 * (1 - cy / 14));
      ctx.fillStyle = dark ? `rgba(226, 234, 240, ${alpha})` : `rgba(104, 114, 122, ${alpha})`;
      ctx.fillRect(sx, sy, 1, 2);
    }
  }

  // Draw Stranger
  if (strangerAlpha > 0.05) {
    ctx.save();
    ctx.globalAlpha = strangerAlpha;
    drawGroundShadow(ctx, strangerX + 2, 10, dark);
    drawSprite(ctx, IGLA_STRANGER, strangerFrame, strangerX, BASELINE_Y, 0);
    ctx.restore();
  }

  // Brief silver glint flash at impact moment (Stage 3, 80ms..260ms)
  if (stage === 3 && stageElapsedMs >= 80 && stageElapsedMs < 260) {
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(tsoiX + 10, BASELINE_Y - 13, 6, 1);
    ctx.fillStyle = '#b9d8f2';
    ctx.fillRect(tsoiX + 12, BASELINE_Y - 15, 2, 5);
  }

  drawSnowLayer(ctx, tSec, dark, true, 22);
}

export interface TroikaMotionState {
  dist: number;
  postDist: number;
  gaitPhase: number;
}

export const TROIKA_CYCLE_SPAN = HORIZON_W + 96;
export const TROIKA_POST_SPAN = 95;

/**
 * Pure frame-delta integrator for the 3-horse Troika.
 * Guarantees zero position/post/gait teleportation when clicking to boost or when boost eases back down.
 */
export function stepTroikaMotion(
  state: TroikaMotionState,
  dtSec: number,
  boosting: boolean,
  boostElapsedMs: number,
): { state: TroikaMotionState; speed: number; boostFactor: number } {
  const clampedDt = Math.max(0, Math.min(0.05, dtSec));
  const boostFactor =
    boosting && boostElapsedMs >= 0 && boostElapsedMs < 2200
      ? Math.sin((boostElapsedMs / 2200) * Math.PI)
      : 0;
  const speed = 34 + 48 * boostFactor;
  const cadenceMs = 185 - 70 * boostFactor;
  const nextDist = (state.dist + speed * clampedDt) % TROIKA_CYCLE_SPAN;
  const nextPostDist = (state.postDist + speed * 0.75 * clampedDt) % TROIKA_POST_SPAN;
  const nextGaitPhase = state.gaitPhase + (clampedDt * 1000) / cadenceMs;
  return {
    state: {
      dist: nextDist,
      postDist: nextPostDist,
      gaitPhase: nextGaitPhase,
    },
    speed,
    boostFactor,
  };
}

function renderTroikaScene(
  ctx: CanvasRenderingContext2D,
  elapsedMs: number,
  stage: number,
  stageElapsedMs: number,
  dark: boolean,
  motion: TroikaMotionState,
  boostFactor: number,
): void {
  const tSec = elapsedMs / 1000;
  const boosting = stage > 0 && boostFactor > 0.04;

  // Rushing Russian striped verst milestone posts (верстовой столб)
  const postOffset = Math.floor(motion.postDist);
  for (let px = HORIZON_W - postOffset; px > -12; px -= TROIKA_POST_SPAN) {
    ctx.fillStyle = dark ? 'rgba(210, 218, 224, 0.32)' : 'rgba(74, 84, 92, 0.34)';
    ctx.fillRect(px, BASELINE_Y - 11, 3, 11);
    ctx.fillStyle = dark ? '#161a19' : '#ebe6da';
    ctx.fillRect(px, BASELINE_Y - 9, 3, 2);
    ctx.fillRect(px, BASELINE_Y - 5, 3, 2);
  }

  // Galloping 3-horse Troika: sleigh (Chichikov + Selifan) + 3 distinct staggered galloping horses!
  const troikaX = motion.dist - 82;
  const f0 = Math.floor(motion.gaitPhase) % 2;
  const f1 = Math.floor(motion.gaitPhase + 0.45) % 2;
  const f2 = Math.floor(motion.gaitPhase + 0.8) % 2;

  const sleighX = Math.round(troikaX);
  const horseWhiteX = sleighX + 54;    // Far outer leading snow-white horse
  const horseChestnutX = sleighX + 41; // Center shaft-horse under golden duga & Valdai bell
  const horseBayX = sleighX + 29;      // Near foreground dark-bay horse with golden mane

  // Ground shadows under sleigh and all 3 horses
  drawGroundShadow(ctx, sleighX + 2, 24, dark);
  drawGroundShadow(ctx, horseBayX + 3, 44, dark);

  // Taut golden reins & wooden harness shafts connecting Selifan's hands to the 3 horses
  ctx.fillStyle = '#c89b44';
  ctx.fillRect(sleighX + 23, BASELINE_Y - 10, 18, 1);
  ctx.fillStyle = '#eab948';
  ctx.fillRect(sleighX + 24, BASELINE_Y - 11, 28, 1);
  ctx.fillRect(sleighX + 24, BASELINE_Y - 13, 38, 1);

  // Back-to-front depth draw order so all 3 horse silhouettes & heads read unmistakably:
  // 1) Far outer snow-white horse (leading out front, 3px higher)
  drawSprite(ctx, TROIKA_HORSE_WHITE, f2, horseWhiteX, BASELINE_Y - 3, f2 === 0 ? -1 : 0);

  // 2) Center chestnut shaft-horse + iconic arched golden duga (дуга) & Valdai bell
  drawSprite(ctx, TROIKA_HORSE_CHESTNUT, f1, horseChestnutX, BASELINE_Y - 1, f1 === 0 ? -1 : 0);
  const dugaX = horseChestnutX + 10;
  const dugaTopY = BASELINE_Y - 21;
  ctx.fillStyle = '#e5b244';
  ctx.fillRect(dugaX, dugaTopY, 5, 1);
  ctx.fillRect(dugaX - 1, dugaTopY + 1, 1, 7);
  ctx.fillRect(dugaX + 5, dugaTopY + 1, 1, 7);
  // Swinging golden Valdai bell inside the duga arch
  const bellSwing = f1 === 0 ? 0 : 1;
  ctx.fillStyle = '#ffe58c';
  ctx.fillRect(dugaX + 2 + bellSwing, dugaTopY + 2, 2, 2);

  // 3) Near foreground dark-bay horse with bright golden mane (100% unobstructed full horse!)
  drawSprite(ctx, TROIKA_HORSE_DARKBAY, f0, horseBayX, BASELINE_Y, f0 === 0 ? -1 : 0);

  // 4) Open Russian sleigh with top-hatted Chichikov & whip-cracking Coachman Selifan
  drawSprite(ctx, TROIKA_SLEIGH, boosting ? f0 : 0, sleighX, BASELINE_Y + 1, 0);

  // Flying snow spray behind sleigh runners and all 3 horses' hooves
  for (let i = 0; i < (boosting ? 13 : 8); i += 1) {
    const sprayX = Math.floor(sleighX - 2 - (i * 4 + (elapsedMs / 40) % 10));
    const sprayY = Math.floor(BASELINE_Y - 2 - (i % 4) - (boosting ? 2 : 0));
    if (sprayX >= 0 && sprayX < HORIZON_W) {
      ctx.fillStyle = dark ? 'rgba(232, 240, 248, 0.65)' : 'rgba(116, 130, 144, 0.5)';
      ctx.fillRect(sprayX, sprayY, i % 3 === 0 ? 2 : 1, 1);
    }
  }

  // Golden Valdai bell chime notes above the duga arch when boosting
  if (boosting) {
    const p = stageElapsedMs / 2200;
    for (let i = 0; i < 4; i += 1) {
      const bx = Math.floor(dugaX + 2 - i * 4);
      const by = Math.floor(dugaTopY - 2 - ((p * 18 + i * 4) % 9));
      if (bx >= 2 && bx < HORIZON_W - 2 && by >= 1) {
        ctx.fillStyle = '#f2c85b';
        ctx.fillRect(bx, by, 2, 1);
      }
    }
  }

  drawSnowLayer(ctx, tSec, dark, true, boosting ? 20 : 12);
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export const HorizonPixelFrieze: React.FC = () => {
  const [sceneId, setSceneId] = useState<HorizonSceneId>(() =>
    getHorizonScene(preferences.getItem(HORIZON_SCENE_STORAGE_KEY)).id,
  );
  const [stage, setStage] = useState(0);
  const [isDark, setIsDark] = useState(() =>
    typeof document !== 'undefined' ? document.documentElement.classList.contains('dark') : false,
  );

  const scene = getHorizonScene(sceneId);
  const activeDialogue = scene.dialogues[stage] ?? null;

  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const darkRef = useRef(isDark);
  darkRef.current = isDark;
  const stageRef = useRef(stage);
  stageRef.current = stage;
  const stageStartRef = useRef<number>(performance.now());
  const troikaMotionRef = useRef<TroikaMotionState>({ dist: 150, postDist: 0, gaitPhase: 0 });
  const renderOnceRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    if (typeof document === 'undefined' || typeof MutationObserver === 'undefined') return;
    const root = document.documentElement;
    const sync = () => setIsDark(root.classList.contains('dark'));
    sync();
    const obs = new MutationObserver(sync);
    obs.observe(root, { attributes: true, attributeFilter: ['class'] });
    return () => obs.disconnect();
  }, []);

  // Re-render a single frame on stage change when reduced-motion disables the rAF loop
  useEffect(() => {
    renderOnceRef.current?.();
  }, [stage, isDark]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const reducedMotion =
      typeof window !== 'undefined' &&
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    const startMs = performance.now();
    let prevNowMs = startMs;
    let rafId = 0;

    const drawFrame = (nowMs: number) => {
      const elapsedMs = nowMs - startMs;
      const dtSec = Math.max(0, (nowMs - prevNowMs) / 1000);
      prevNowMs = nowMs;
      const stageElapsedMs = nowMs - stageStartRef.current;
      const dark = darkRef.current;
      const curStage = stageRef.current;

      ctx.imageSmoothingEnabled = false;
      ctx.clearRect(0, 0, HORIZON_W, HORIZON_H);

      if (scene.id === 'catherine_salute') {
        renderCatherineScene(ctx, elapsedMs, curStage, stageElapsedMs, dark);
      } else if (scene.id === 'onegin_duel') {
        renderOneginDuelScene(ctx, elapsedMs, curStage, stageElapsedMs, dark);
      } else if (scene.id === 'tsoi_igla') {
        renderTsoiIglaScene(ctx, elapsedMs, curStage, stageElapsedMs, dark);
      } else {
        const stepped = stepTroikaMotion(
          troikaMotionRef.current,
          reducedMotion ? 0 : dtSec,
          curStage > 0,
          stageElapsedMs,
        );
        troikaMotionRef.current = stepped.state;
        renderTroikaScene(
          ctx,
          elapsedMs,
          curStage,
          stageElapsedMs,
          dark,
          stepped.state,
          stepped.boostFactor,
        );
      }
    };

    renderOnceRef.current = () => {
      if (reducedMotion) drawFrame(performance.now());
    };

    const tick = (nowMs: number) => {
      drawFrame(nowMs);
      if (!reducedMotion) {
        rafId = window.requestAnimationFrame(tick);
      }
    };

    tick(startMs);
    return () => {
      renderOnceRef.current = null;
      if (rafId) window.cancelAnimationFrame(rafId);
    };
  }, [scene.id]);

  const handleStageClick = () => {
    stageStartRef.current = performance.now();
    setStage((prev) => {
      if (scene.id === 'catherine_salute') {
        // Cycles cleanly through «Ура!», «На караул! Ура!», «Виват, Императрица! Ура!»
        return (prev % scene.maxStage) + 1;
      }
      if (scene.id === 'gogol_troika') {
        return 1;
      }
      return prev >= scene.maxStage ? 0 : prev + 1;
    });
  };

  const handleSwitch = (delta: number) => {
    const idx = HORIZON_SCENES.findIndex((s) => s.id === scene.id);
    const next = HORIZON_SCENES[(idx + delta + HORIZON_SCENES.length) % HORIZON_SCENES.length];
    setSceneId(next.id);
    preferences.setItem(HORIZON_SCENE_STORAGE_KEY, next.id);
    setStage(0);
    stageStartRef.current = performance.now();
  };

  return (
    <div
      className="horizon-frieze"
      style={{ '--frieze-accent': scene.accent } as React.CSSProperties}
    >
      <div className="horizon-stage-wrap">
        {activeDialogue && (
          <div
            key={`${scene.id}-${stage}`}
            className="horizon-bubble"
            style={{ left: `${activeDialogue.anchorPct}%` }}
            role="status"
            aria-live="polite"
          >
            <span className="horizon-bubble-ru" lang="ru">
              {activeDialogue.ru}
            </span>
            <span className="horizon-bubble-zh">{activeDialogue.zh}</span>
          </div>
        )}
        <button
          type="button"
          className="horizon-stage-btn"
          aria-label={`${scene.titleZh} · ${scene.hintZh}`}
          title={`${scene.titleZh} — ${scene.hintZh}`}
          onClick={handleStageClick}
        >
          <canvas
            ref={canvasRef}
            width={HORIZON_W}
            height={HORIZON_H}
            className="horizon-canvas"
            aria-hidden="true"
          />
        </button>
      </div>

      <div className="horizon-controls" aria-label="切换俄罗斯文化横幅场景">
        <button
          type="button"
          className="horizon-nav-btn"
          aria-label="上一幕俄罗斯文化场景"
          title="上一幕"
          onClick={() => handleSwitch(-1)}
        >
          <ChevronLeft />
        </button>
        <span className="horizon-label" title={`${scene.titleZh}（${scene.subtitleZh}）`}>
          {scene.titleZh.split(' · ')[0]}
        </span>
        <button
          type="button"
          className="horizon-nav-btn"
          aria-label="下一幕俄罗斯文化场景"
          title="下一幕"
          onClick={() => handleSwitch(1)}
        >
          <ChevronRight />
        </button>
      </div>
    </div>
  );
};
