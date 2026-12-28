import React, { useEffect, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { preferences } from '../../api/session';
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
  type HorizonSceneId,
  type HorizonSpriteMatrix,
} from './horizonScenes';
import './horizonFrieze.css';

export const HORIZON_W = 280;
export const HORIZON_H = 50;
const HORIZON_Y_PAD = 10;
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
  ctx.fillStyle = dark ? 'rgba(0, 0, 0, 0.42)' : 'rgba(22, 30, 38, 0.24)';
  ctx.fillRect(Math.round(x), BASELINE_Y, Math.round(width), 2);
}

export interface LightStagePalette {
  /** Upper tint of the panoramic light-mode bookplate backdrop */
  topRgba: string;
  /** Lower tint near the ground hairline */
  bottomRgba: string;
  /** Crisp 1px horizon rule along the baseline */
  horizonRgba: string;
}

/**
 * Returns a tailored atmospheric bookplate tint for Light Mode so glowing lamps,
 * moons, white seagulls, snow, steam, sparks, and silhouettes remain vivid on #fafafa.
 */
export function getLightStagePalette(sceneId: HorizonSceneId, stage: number): LightStagePalette {
  switch (sceneId) {
    case 'catherine_salute':
      return {
        topRgba: 'rgba(236, 226, 200, 0.56)',
        bottomRgba: 'rgba(224, 208, 174, 0.76)',
        horizonRgba: 'rgba(166, 128, 56, 0.34)',
      };
    case 'onegin_duel':
      return {
        topRgba: 'rgba(174, 198, 224, 0.72)',
        bottomRgba: 'rgba(234, 202, 180, 0.66)',
        horizonRgba: 'rgba(98, 122, 146, 0.32)',
      };
    case 'tsoi_igla':
      return {
        topRgba: 'rgba(148, 166, 188, 0.76)',
        bottomRgba: 'rgba(182, 196, 212, 0.70)',
        horizonRgba: 'rgba(66, 82, 98, 0.36)',
      };
    case 'gogol_troika':
      return {
        topRgba: 'rgba(176, 200, 224, 0.68)',
        bottomRgba: 'rgba(216, 228, 240, 0.58)',
        horizonRgba: 'rgba(92, 114, 136, 0.32)',
      };
    case 'crime_punishment':
      return stage >= 3
        ? {
            topRgba: 'rgba(164, 178, 198, 0.76)',
            bottomRgba: 'rgba(188, 200, 214, 0.72)',
            horizonRgba: 'rgba(74, 88, 106, 0.36)',
          }
        : {
            topRgba: 'rgba(228, 208, 158, 0.68)',
            bottomRgba: 'rgba(214, 188, 130, 0.76)',
            horizonRgba: 'rgba(136, 104, 48, 0.36)',
          };
    case 'dostoevsky_study':
      return {
        topRgba: 'rgba(206, 190, 164, 0.74)',
        bottomRgba: 'rgba(190, 170, 142, 0.78)',
        horizonRgba: 'rgba(104, 78, 52, 0.38)',
      };
    case 'chekhov_seagull':
      if (stage >= 4) {
        return {
          topRgba: 'rgba(150, 164, 182, 0.78)',
          bottomRgba: 'rgba(174, 186, 200, 0.74)',
          horizonRgba: 'rgba(68, 82, 98, 0.38)',
        };
      }
      if (stage === 3) {
        return {
          topRgba: 'rgba(186, 174, 154, 0.72)',
          bottomRgba: 'rgba(206, 194, 174, 0.68)',
          horizonRgba: 'rgba(116, 98, 72, 0.34)',
        };
      }
      if (stage === 2) {
        return {
          topRgba: 'rgba(150, 166, 184, 0.76)',
          bottomRgba: 'rgba(182, 194, 208, 0.70)',
          horizonRgba: 'rgba(76, 94, 114, 0.34)',
        };
      }
      return {
        topRgba: 'rgba(148, 178, 208, 0.76)',
        bottomRgba: 'rgba(184, 206, 226, 0.66)',
        horizonRgba: 'rgba(74, 106, 138, 0.34)',
      };
  }
}

/**
 * Draws a soft-tapered panoramic print plate in Light Mode so every scene
 * carries rich atmosphere without a hard rectangular sticker edge.
 */
function drawLightBackdropPlate(
  ctx: CanvasRenderingContext2D,
  sceneId: HorizonSceneId,
  stage: number,
  dark: boolean,
): void {
  if (dark) return;
  const pal = getLightStagePalette(sceneId, stage);
  const fullBottom = BASELINE_Y + HORIZON_Y_PAD + 1;
  const grad = ctx.createLinearGradient(0, 2, 0, fullBottom);
  grad.addColorStop(0, 'rgba(242, 236, 225, 0)');
  grad.addColorStop(0.18, pal.topRgba);
  grad.addColorStop(1, pal.bottomRgba);

  ctx.save();
  ctx.fillStyle = grad;
  // Center main plate spanning the extended vertical sky headroom down to baseline
  ctx.fillRect(14, 2, HORIZON_W - 28, fullBottom - 2);
  // Crisp pixel-stepped horizontal feathering along left & right edges
  ctx.globalAlpha = 0.72;
  ctx.fillRect(9, 3, 5, fullBottom - 3);
  ctx.fillRect(HORIZON_W - 14, 3, 5, fullBottom - 3);
  ctx.globalAlpha = 0.42;
  ctx.fillRect(5, 4, 4, fullBottom - 4);
  ctx.fillRect(HORIZON_W - 9, 4, 4, fullBottom - 4);
  ctx.globalAlpha = 0.18;
  ctx.fillRect(2, 5, 3, fullBottom - 5);
  ctx.fillRect(HORIZON_W - 5, 5, 3, fullBottom - 5);
  ctx.restore();

  // Subtle anchored horizon hairline resting on .home-tabs
  ctx.fillStyle = pal.horizonRgba;
  ctx.fillRect(8, fullBottom, HORIZON_W - 16, 1);
}

function drawSeagullGlyph(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  wingUp: boolean,
  dark: boolean,
  onDarkPane = false,
): void {
  if (!dark && !onDarkPane) {
    // Crisp 1px slate underside shadow keeps the white seagull unmistakably legible in Light Mode
    ctx.fillStyle = 'rgba(54, 72, 92, 0.65)';
    ctx.fillRect(x, y + 1, 3, 1);
    ctx.fillRect(x - 2, y + (wingUp ? 0 : 2), 2, 1);
    ctx.fillRect(x + 3, y + (wingUp ? 0 : 2), 2, 1);
  }
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(x, y, 3, 1);
  ctx.fillRect(x - 2, y + (wingUp ? -1 : 1), 2, 1);
  ctx.fillRect(x + 3, y + (wingUp ? -1 : 1), 2, 1);
}

function drawSnowLayer(
  ctx: CanvasRenderingContext2D,
  tSec: number,
  dark: boolean,
  slanted: boolean,
  density = 18,
): void {
  const count = Math.min(density, SNOW_SEEDS.length);
  const spanY = BASELINE_Y + HORIZON_Y_PAD - 1;
  for (let i = 0; i < count; i += 1) {
    const s = SNOW_SEEDS[i];
    const py = Math.floor((s.y + tSec * s.speed) % spanY) - HORIZON_Y_PAD;
    const px = slanted
      ? Math.floor(((s.x - tSec * s.speed * 0.65) % HORIZON_W + HORIZON_W) % HORIZON_W)
      : Math.floor((s.x + Math.sin(tSec * 1.4 + s.phase) * s.drift + HORIZON_W) % HORIZON_W);
    if (dark) {
      ctx.fillStyle = 'rgba(225, 238, 250, 0.72)';
    } else {
      ctx.fillStyle = i % 2 === 0 ? 'rgba(255, 255, 255, 0.92)' : 'rgba(66, 90, 114, 0.56)';
    }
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
  const saluting = stage > 0 && stageElapsedMs < 3400;

  // Winter Palace St. George Hall fluted Baroque colonnade arches in subtle background
  const archFill = dark ? 'rgba(218, 206, 178, 0.08)' : 'rgba(110, 92, 62, 0.24)';
  const capFill = dark ? 'rgba(228, 186, 92, 0.22)' : 'rgba(176, 122, 24, 0.56)';
  for (const cx of [54, 96, 152, 266]) {
    ctx.fillStyle = archFill;
    ctx.fillRect(cx, 6, 5, BASELINE_Y - 6);
    ctx.fillStyle = capFill;
    ctx.fillRect(cx - 1, 5, 7, 2);
    ctx.fillRect(cx - 1, BASELINE_Y - 2, 7, 2);
  }
  // Subtle ceiling frieze molding
  ctx.fillStyle = dark ? 'rgba(216, 176, 86, 0.12)' : 'rgba(164, 118, 32, 0.34)';
  ctx.fillRect(46, 3, 228, 1);

  // Two lively sparkling Winter Palace crystal-and-gold chandeliers hanging cleanly from the extended ceiling
  const twinkle = Math.floor(elapsedMs / 140) % 2;
  const glowPulse = 0.5 + 0.5 * Math.sin(tSec * (saluting ? 11 : 4.2));
  for (const chX of [76, 212]) {
    ctx.fillStyle = dark ? '#b98b34' : '#966918';
    ctx.fillRect(chX, -HORIZON_Y_PAD, 1, 5 + HORIZON_Y_PAD);
    ctx.fillRect(chX - 5, 5, 11, 1);
    ctx.fillRect(chX - 3, 6, 7, 1);
    // Sparkling crystal droplets & jumping candle flames
    ctx.fillStyle = dark ? 'rgba(235, 244, 255, 0.65)' : 'rgba(72, 92, 114, 0.78)';
    ctx.fillRect(chX - 4, 7, 1, 2 + (twinkle === 0 ? 1 : 0));
    ctx.fillRect(chX, 7, 1, 3 - (twinkle === 0 ? 1 : 0));
    ctx.fillRect(chX + 4, 7, 1, 2 + (twinkle === 0 ? 1 : 0));
    ctx.fillStyle = dark
      ? (twinkle === 0 ? '#fff6bd' : '#ffd166')
      : (twinkle === 0 ? '#d97706' : '#f59e0b');
    ctx.fillRect(chX - 5, 3 + twinkle, 1, 2);
    ctx.fillRect(chX, 2 + (1 - twinkle), 1, 2);
    ctx.fillRect(chX + 5, 3 + twinkle, 1, 2);
    const haloAlpha = (dark ? 0.08 : 0.16) + glowPulse * (saluting ? 0.18 : 0.1);
    ctx.fillStyle = dark ? `rgba(255, 232, 158, ${haloAlpha})` : `rgba(224, 162, 36, ${haloAlpha})`;
    ctx.fillRect(chX - 10, 2, 21, 10);
  }

  // Imperial crimson-and-gold baldachin drapery behind the throne (x=4..42)
  ctx.fillStyle = dark ? 'rgba(116, 22, 32, 0.4)' : 'rgba(148, 28, 40, 0.34)';
  ctx.fillRect(6, 2, 30, BASELINE_Y - 2);
  ctx.fillStyle = dark ? 'rgba(224, 178, 76, 0.38)' : 'rgba(178, 124, 24, 0.65)';
  ctx.fillRect(6, 2, 30, 1);
  ctx.fillRect(6, 2, 1, BASELINE_Y - 2);
  ctx.fillRect(35, 2, 1, BASELINE_Y - 2);

  // Crimson imperial carpet leading from throne to guard formation
  ctx.fillStyle = dark ? 'rgba(140, 34, 42, 0.56)' : 'rgba(150, 34, 44, 0.62)';
  ctx.fillRect(10, BASELINE_Y, 256, 2);
  ctx.fillStyle = dark ? 'rgba(222, 174, 72, 0.52)' : 'rgba(186, 130, 26, 0.74)';
  ctx.fillRect(10, BASELINE_Y - 1, 256, 1);

  // Golden velvet stanchion rope beside throne dais
  ctx.fillStyle = dark ? '#c9932e' : '#a16e18';
  ctx.fillRect(42, BASELINE_Y - 8, 1, 8);
  ctx.fillRect(50, BASELINE_Y - 8, 1, 8);
  ctx.fillStyle = '#a82a34';
  ctx.fillRect(43, BASELINE_Y - 6, 7, 1);
  ctx.fillRect(45, BASELINE_Y - 5, 3, 1);

  // Lively Winter Palace golden chandelier dust motes drifting across the hall
  for (let i = 0; i < 20; i += 1) {
    const s = SNOW_SEEDS[i];
    const mx = Math.floor((s.x + Math.sin(tSec * 1.4 + s.phase) * 6 + HORIZON_W) % HORIZON_W);
    const my = Math.floor((s.y + tSec * (saluting ? 4.2 : 2.4)) % (BASELINE_Y - 6)) + 2;
    const alpha = saluting ? (dark ? 0.72 : 0.85) : (dark ? 0.3 : 0.45) + 0.2 * Math.sin(tSec * 3.2 + s.phase);
    ctx.fillStyle = dark ? `rgba(248, 214, 118, ${alpha})` : `rgba(186, 116, 14, ${alpha})`;
    ctx.fillRect(mx, my, i % 4 === 0 ? 2 : 1, 1);
  }

  // Left: Catherine II on her Baroque throne with subtle regal nod & imperial crown diamond sparkle
  const queenFrame = saluting && Math.floor(stageElapsedMs / 320) % 2 === 0 ? 1 : 0;
  drawGroundShadow(ctx, 8, 28, dark);
  drawSprite(ctx, CATHERINE_THRONE, queenFrame, 8, BASELINE_Y, 0);
  // Crisp sparkling diamond cross on Catherine's imperial crown (rhythmic even at idle, dazzling when saluting!)
  const crownSpark = saluting ? (Math.floor(elapsedMs / 150) % 2 === 0) : ((elapsedMs % 1800) < 380);
  if (crownSpark) {
    ctx.fillStyle = dark ? '#fff8cc' : '#ffcf33';
    ctx.fillRect(21, BASELINE_Y - 26, 3, 1);
    ctx.fillRect(22, BASELINE_Y - 27, 1, 3);
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(22, BASELINE_Y - 26, 1, 1);
  }

  // 18th-century Regimental Drummer (барабанщик) actively drumming a crisp march even at idle, frantic roll on click!
  const drumX = 104;
  const drumPeriod = saluting ? 75 : 210;
  const drumPhase = Math.floor(elapsedMs / drumPeriod) % 4;
  const drumBeat = drumPhase % 2;
  const drumBounce = drumPhase === 0 ? -1 : 0;
  drawGroundShadow(ctx, drumX, 8, dark);
  // Tricorne + head + green-red coat (bobbing to march rhythm)
  ctx.fillStyle = '#1c2020';
  ctx.fillRect(drumX + 1, BASELINE_Y - 16 + drumBounce, 6, 2);
  ctx.fillStyle = '#f0d3be';
  ctx.fillRect(drumX + 2, BASELINE_Y - 14 + drumBounce, 4, 3);
  ctx.fillStyle = '#1f543b';
  ctx.fillRect(drumX + 1, BASELINE_Y - 11 + drumBounce, 6, 6);
  ctx.fillStyle = '#b53438';
  ctx.fillRect(drumX + 1, BASELINE_Y - 11 + drumBounce, 1, 4);
  ctx.fillStyle = '#e8e4d8';
  ctx.fillRect(drumX + 2, BASELINE_Y - 5, 2, 3);
  ctx.fillRect(drumX + 5, BASELINE_Y - 5 + (drumBeat === 0 ? -1 : 0), 2, 3);
  ctx.fillStyle = '#1c2020';
  ctx.fillRect(drumX + 2, BASELINE_Y - 2, 2, 2);
  ctx.fillRect(drumX + 5, BASELINE_Y - 2 + (drumBeat === 0 ? -1 : 0), 2, 2);
  // Brass regimental snare drum + exaggerated animated drumsticks
  ctx.fillStyle = '#d9a43e';
  ctx.fillRect(drumX - 3, BASELINE_Y - 9 + drumBounce, 5, 4);
  ctx.fillStyle = '#f2ead8';
  ctx.fillRect(drumX - 3, BASELINE_Y - 9 + drumBounce, 5, 1);
  ctx.fillStyle = '#8c222a';
  ctx.fillRect(drumX - 2, BASELINE_Y - 8 + drumBounce, 1, 2);
  ctx.fillRect(drumX, BASELINE_Y - 8 + drumBounce, 1, 2);
  ctx.fillStyle = '#f4e3b8';
  ctx.fillRect(drumX - 3, BASELINE_Y - 12 + drumBeat * 3, 4, 1);
  ctx.fillRect(drumX, BASELINE_Y - 10 - drumBeat * 2, 3, 1);
  // Rising rhythmic drumbeat notes/sparks above drum (clearly visible at idle, double burst when saluting!)
  const noteCount = saluting ? 4 : 2;
  for (let n = 0; n < noteCount; n += 1) {
    const np = ((tSec * (saluting ? 2.8 : 1.5)) + n * (1 / noteCount)) % 1;
    const nx = Math.round(drumX - 2 - np * 6 + Math.sin(np * 8 + n) * 2);
    const ny = Math.round(BASELINE_Y - 13 - np * 13);
    const nAlpha = Math.max(0, 1 - np);
    ctx.fillStyle = dark ? `rgba(255, 224, 128, ${nAlpha})` : `rgba(176, 108, 12, ${nAlpha})`;
    ctx.fillRect(nx, ny, 2, 2);
    ctx.fillRect(nx + 1, ny - 2, 1, 2);
  }

  // Center-right: Imperial 18th-century regimental flag-bearer with big, unmistakable billowing 3-segment wave!
  const flagX = 136;
  const waveSpeed = saluting ? 11.5 : 5.4;
  const w1 = Math.round(Math.sin(tSec * waveSpeed) * (saluting ? 2 : 1.2));
  const w2 = Math.round(Math.sin(tSec * waveSpeed - 1.3) * (saluting ? 2.4 : 1.6));
  const w3 = Math.round(Math.sin(tSec * waveSpeed - 2.5) * (saluting ? 2.6 : 1.8));
  const poleLift = saluting ? -2 : 0;
  ctx.fillStyle = '#a87d36';
  ctx.fillRect(flagX + 2, 3 + poleLift, 1, BASELINE_Y - 3 - poleLift);
  ctx.fillStyle = '#f4d374';
  ctx.fillRect(flagX + 1, 1 + poleLift, 3, 2);
  const fy = 4 + poleLift;
  // 3 billowing horizontal flag segments (black / Romanov gold / white)
  const segs: [number, number, number][] = [
    [flagX + 3, 8, w1],
    [flagX + 11, 7, w2],
    [flagX + 18, 6, w3],
  ];
  for (const [sx, sw, dy] of segs) {
    ctx.fillStyle = '#1e2024';
    ctx.fillRect(sx, fy + dy, sw, 2);
    ctx.fillStyle = '#e5b54b';
    ctx.fillRect(sx, fy + 2 + dy, sw, 2);
    ctx.fillStyle = '#f3eee2';
    ctx.fillRect(sx, fy + 4 + dy, sw, 2);
  }
  // Miniature black eagle emblem on the gold stripe
  ctx.fillStyle = '#181a1d';
  ctx.fillRect(flagX + 6, fy + 2 + w1, 3, 2);
  // Swinging golden banner tassel
  ctx.fillStyle = '#f7d979';
  ctx.fillRect(flagX + 24, fy + 4 + w3, 2, 2);

  const bearerHop = saluting ? (Math.floor(stageElapsedMs / 160) % 2 === 0 ? -2 : 0) : 0;
  drawGroundShadow(ctx, flagX - 2, 10, dark);
  drawSprite(ctx, GUARD_SOLDIER, saluting ? 1 : 0, flagX - 5, BASELINE_Y, bearerHop);

  // Right: 3 Imperial Guard soldiers — lively rhythmic parade cadence at idle, big exuberant cheer hops & bayonet salutes on click!
  const soldierXs = [174, 206, 238];
  const idleWaveTick = Math.floor(elapsedMs / 420);
  for (let i = 0; i < soldierXs.length; i += 1) {
    const sx = soldierXs[i];
    let hopY = 0;
    let frame = 0;
    if (saluting) {
      const cheerPhase = Math.floor((stageElapsedMs + i * 95) / 145) % 2;
      hopY = cheerPhase === 0 ? -3 : -1;
      frame = 1;
    } else {
      // Rhythmic parade-ground inspection drill: crisp staggered salute ripple + foot march cadence
      const cadence = (idleWaveTick + i) % 6;
      if (cadence === 0) {
        hopY = -1;
        frame = 1;
      } else if (cadence === 3) {
        hopY = -1;
        frame = 0;
      }
    }
    drawGroundShadow(ctx, sx + 2, 10, dark);
    drawSprite(ctx, GUARD_SOLDIER, frame, sx, BASELINE_Y, hopY);

    // Crisp metallic star glint along raised bayonet (periodic at idle, intense rapid sparkle during «Ура!»)
    const showGlint = saluting
      ? (Math.floor((stageElapsedMs + i * 110) / 180) % 2 === 0)
      : (frame === 1);
    if (showGlint) {
      const gx = sx + 5;
      const gy = BASELINE_Y - 21 + hopY;
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(gx - 1, gy, 3, 1);
      ctx.fillRect(gx, gy - 1, 1, 3);
    }
  }

  // Celebratory royal cannon-salute flash & grand gold/crimson confetti shower during «Ура!»
  if (saluting && stageElapsedMs < 2400) {
    const p = stageElapsedMs / 2400;
    if (stageElapsedMs < 420) {
      const flashA = Math.max(0, 1 - stageElapsedMs / 420);
      ctx.fillStyle = dark ? `rgba(255, 238, 168, ${flashA * 0.42})` : `rgba(234, 162, 24, ${flashA * 0.34})`;
      ctx.fillRect(156, 2, 114, BASELINE_Y - 4);
    }
    for (let i = 0; i < 30; i += 1) {
      const spread = (i % 10) * 11 + Math.sin(p * 8 + i * 1.3) * 5;
      const cx = Math.floor(156 + spread);
      const cy = Math.floor(20 - Math.sin(Math.min(1, p * 1.4) * Math.PI) * (18 + (i % 5) * 4) + p * p * 14);
      if (cx >= 140 && cx < HORIZON_W - 2 && cy >= -HORIZON_Y_PAD + 1 && cy < BASELINE_Y - 1) {
        const alpha = Math.max(0, 1 - p * 0.92);
        const palette = i % 3 === 0
          ? (dark ? `rgba(255, 222, 118, ${alpha})` : `rgba(202, 128, 12, ${alpha})`)
          : i % 3 === 1
            ? `rgba(196, 46, 56, ${alpha})`
            : (dark ? `rgba(255, 250, 238, ${alpha})` : `rgba(68, 56, 44, ${alpha})`);
        ctx.fillStyle = palette;
        ctx.fillRect(cx, cy, i % 2 === 0 ? 2 : 1, i % 3 === 0 ? 2 : 1);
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

  // Pale rosy-amber Russian winter dawn band across the distant horizon
  ctx.fillStyle = dark ? 'rgba(214, 152, 128, 0.07)' : 'rgba(218, 162, 126, 0.14)';
  ctx.fillRect(0, BASELINE_Y - 12, HORIZON_W, 6);
  ctx.fillStyle = dark ? 'rgba(136, 172, 206, 0.08)' : 'rgba(126, 154, 184, 0.1)';
  ctx.fillRect(0, BASELINE_Y - 6, HORIZON_W, 6);

  // Soft snowbank strip along the frozen ground & millstream ice reflection
  ctx.fillStyle = dark ? 'rgba(216, 232, 246, 0.14)' : 'rgba(148, 168, 186, 0.2)';
  ctx.fillRect(0, BASELINE_Y - 1, HORIZON_W, 2);
  ctx.fillStyle = dark ? 'rgba(142, 192, 232, 0.22)' : 'rgba(116, 154, 192, 0.24)';
  ctx.fillRect(216, BASELINE_Y, 44, 2);

  // Distant snowy spruce pines (ёлки) + detailed white birch grove with black bark dashes
  const pineColor = dark ? 'rgba(66, 94, 88, 0.34)' : 'rgba(42, 76, 68, 0.56)';
  for (const px of [26, 94, 158, 224]) {
    ctx.fillStyle = pineColor;
    ctx.fillRect(px, BASELINE_Y - 14, 2, 14);
    ctx.fillRect(px - 2, BASELINE_Y - 11, 6, 2);
    ctx.fillRect(px - 3, BASELINE_Y - 8, 8, 2);
    ctx.fillRect(px - 4, BASELINE_Y - 5, 10, 2);
    // Snow dusted on pine tips
    ctx.fillStyle = dark ? 'rgba(225, 238, 250, 0.26)' : 'rgba(255, 255, 255, 0.9)';
    ctx.fillRect(px - 1, BASELINE_Y - 12, 4, 1);
    ctx.fillRect(px - 2, BASELINE_Y - 9, 6, 1);
  }

  // White-barked Russian birches (берёзы) with horizontal black bark flecks
  for (const bx of [14, 110, 198]) {
    ctx.fillStyle = dark ? 'rgba(212, 222, 230, 0.32)' : 'rgba(244, 248, 252, 0.85)';
    ctx.fillRect(bx, 5, 3, BASELINE_Y - 5);
    ctx.fillStyle = dark ? 'rgba(24, 30, 34, 0.55)' : 'rgba(40, 48, 56, 0.72)';
    ctx.fillRect(bx, 11, 2, 1);
    ctx.fillRect(bx + 1, 17, 2, 1);
    ctx.fillRect(bx, 24, 2, 1);
    ctx.fillStyle = dark ? 'rgba(200, 214, 226, 0.24)' : 'rgba(72, 92, 110, 0.45)';
    ctx.fillRect(bx - 3, 10, 3, 1);
    ctx.fillRect(bx + 3, 9, 4, 1);
    ctx.fillRect(bx - 2, 16, 2, 1);
  }

  // Onegin's valet Guillot (Гильо) peeking anxiously behind the left tree stump!
  ctx.fillStyle = dark ? '#3e464e' : '#65707a';
  ctx.fillRect(4, BASELINE_Y - 8, 6, 8);
  ctx.fillStyle = '#e7ccb6';
  ctx.fillRect(7, BASELINE_Y - 11, 3, 3);
  ctx.fillStyle = '#252930';
  ctx.fillRect(6, BASELINE_Y - 13, 5, 2);

  // Detailed snow-capped wooden watermill (у мельницы) at far right with icicles & spoked wheel
  ctx.fillStyle = dark ? 'rgba(104, 118, 132, 0.36)' : 'rgba(72, 86, 98, 0.32)';
  ctx.fillRect(250, 14, 22, BASELINE_Y - 14);
  ctx.fillRect(247, 11, 28, 3);
  ctx.fillRect(252, 8, 18, 3);
  // White snow cap & tiny icicles hanging from roof eaves
  ctx.fillStyle = dark ? 'rgba(228, 240, 250, 0.42)' : 'rgba(248, 252, 255, 0.72)';
  ctx.fillRect(247, 10, 28, 1);
  ctx.fillRect(252, 7, 18, 1);
  ctx.fillRect(249, 14, 1, 2);
  ctx.fillRect(255, 14, 1, 3);
  ctx.fillRect(267, 14, 1, 2);
  // Frozen spoked mill wheel
  ctx.fillStyle = dark ? 'rgba(130, 148, 166, 0.48)' : 'rgba(84, 98, 112, 0.45)';
  ctx.fillRect(242, 22, 10, 10);
  ctx.fillStyle = dark ? '#111618' : '#ebe6da';
  ctx.fillRect(244, 24, 6, 6);
  ctx.fillStyle = dark ? 'rgba(154, 174, 192, 0.5)' : 'rgba(98, 114, 128, 0.5)';
  ctx.fillRect(246, 22, 2, 10);
  ctx.fillRect(242, 26, 10, 2);

  // Startled winter crow perched on watermill roof — flies up at the gunshot (Stage 2)!
  if (stage < 2) {
    ctx.fillStyle = dark ? '#2a3038' : '#262b30';
    ctx.fillRect(258, 5, 3, 2);
    ctx.fillRect(261, 6, 1, 1);
  } else if (stageElapsedMs < 2100) {
    const bp = stageElapsedMs / 2100;
    const bx = Math.floor(258 - bp * 120);
    const by = Math.floor(6 - bp * 5 + Math.sin(bp * 16) * 2);
    const wing = Math.floor(elapsedMs / 110) % 2;
    if (bx > 4 && by >= 1) {
      ctx.fillStyle = dark ? '#cfd9e2' : '#2c3238';
      ctx.fillRect(bx, by, 3, 1);
      ctx.fillRect(bx - 1, by + (wing === 0 ? -1 : 1), 1, 1);
      ctx.fillRect(bx + 3, by + (wing === 0 ? -1 : 1), 1, 1);
    }
  }

  // Two dropped cloaks marking the 32-pace barrier + open Lepage pistol box near Zaretsky
  ctx.fillStyle = dark ? '#2d353d' : '#65707a';
  ctx.fillRect(102, BASELINE_Y - 2, 10, 2);
  ctx.fillRect(166, BASELINE_Y - 2, 10, 2);
  // Wooden Lepage pistol case
  ctx.fillStyle = '#734a28';
  ctx.fillRect(126, BASELINE_Y - 3, 7, 3);
  ctx.fillStyle = '#c89b44';
  ctx.fillRect(128, BASELINE_Y - 2, 3, 1);

  // Zaretsky (the second) in center-background waving handkerchief noticeably at idle and dramatically at stage 1
  const zarPace = stage === 0 ? Math.round(Math.sin(tSec * 2.2) * 2) : 0;
  const zarX = 136 + zarPace;
  ctx.fillStyle = dark ? '#3c4650' : '#586470';
  ctx.fillRect(zarX, BASELINE_Y - 13, 5, 13);
  ctx.fillStyle = '#e8ceb8';
  ctx.fillRect(zarX + 1, BASELINE_Y - 16, 3, 3);
  ctx.fillStyle = '#252a30';
  ctx.fillRect(zarX, BASELINE_Y - 18, 5, 2);
  if (stage === 0 || (stage === 1 && stageElapsedMs < 1800)) {
    const waveY = Math.floor(elapsedMs / (stage === 1 ? 110 : 260)) % 2;
    ctx.fillStyle = '#faf5eb';
    ctx.fillRect(zarX + 5, BASELINE_Y - 16 - waveY * 2, 4, 2);
  }

  // Compute positions with smooth walking interpolation
  let oneginX = 36;
  let lenskyX = 224;
  let oneginFrame = 0;
  let lenskyFrame = 0;
  let oneginBob = stage === 0 && Math.floor(elapsedMs / 520) % 2 === 0 ? -1 : 0;
  let lenskyBob = stage === 0 && Math.floor((elapsedMs + 260) / 520) % 2 === 0 ? -1 : 0;

  if (stage === 1) {
    const walkP = easeOutCubic(stageElapsedMs / 1000);
    oneginX = 36 + walkP * 48;
    lenskyX = 224 - walkP * 44;
    const stride = walkP < 0.98 && Math.floor(elapsedMs / 140) % 2 === 1 ? 1 : 0;
    oneginFrame = stride;
    lenskyFrame = stride;
    oneginBob = stride ? -1 : 0;
    lenskyBob = stride ? -1 : 0;
  } else if (stage === 2) {
    oneginX = 84;
    lenskyX = 180;
    oneginFrame = 2;
    lenskyFrame = stageElapsedMs > 240 ? 2 : 0;
    oneginBob = stageElapsedMs < 180 ? -1 : 0;
    lenskyBob = 0;
  }

  // Crisp snow footprints left behind Onegin & Lensky as they pace inward
  if (stage >= 1) {
    ctx.fillStyle = dark ? 'rgba(130, 152, 174, 0.36)' : 'rgba(92, 112, 132, 0.34)';
    for (let fx = 42; fx < oneginX; fx += 7) {
      ctx.fillRect(fx, BASELINE_Y, 3, 1);
    }
    for (let fx = 226; fx > lenskyX + 12; fx -= 7) {
      ctx.fillRect(fx, BASELINE_Y, 3, 1);
    }
  }

  drawGroundShadow(ctx, oneginX + 2, 11, dark);
  drawSprite(ctx, ONEGIN_DUELIST, oneginFrame, oneginX, BASELINE_Y, oneginBob);

  drawGroundShadow(ctx, lenskyX + 3, 11, dark);
  drawSprite(ctx, LENSKY_DUELIST, lenskyFrame, lenskyX, BASELINE_Y, lenskyBob);

  // Visible freezing morning breath plumes before the shot
  if (stage < 2) {
    const breathCycle = (tSec * 2.4) % 2.4;
    if (breathCycle < 1.5) {
      const alpha = (1 - breathCycle / 1.5) * (dark ? 0.58 : 0.62);
      ctx.fillStyle = dark ? `rgba(224, 238, 250, ${alpha})` : `rgba(88, 102, 118, ${alpha})`;
      ctx.fillRect(Math.round(oneginX + 10 + breathCycle * 3.5), BASELINE_Y - 16 - Math.round(breathCycle), 3, 2);
      ctx.fillRect(Math.round(lenskyX + 1 - breathCycle * 3.5), BASELINE_Y - 16 - Math.round(breathCycle), 3, 2);
    }
  }

  // Dramatic muzzle flash & billowing pixel gunpowder smoke on Stage 2
  if (stage === 2) {
    if (stageElapsedMs < 240) {
      ctx.fillStyle = dark ? '#fff7c2' : '#ffd24c';
      ctx.fillRect(oneginX + 15, BASELINE_Y - 14, 8, 5);
      ctx.fillStyle = dark ? '#ff9a3c' : '#e85914';
      ctx.fillRect(oneginX + 17, BASELINE_Y - 16, 4, 9);
    }
    if (stageElapsedMs < 3000) {
      const sp = stageElapsedMs / 3000;
      for (let i = 0; i < 18; i += 1) {
        const sx = Math.floor(oneginX + 16 + sp * (28 + i * 6.5));
        const sy = Math.floor(BASELINE_Y - 14 - sp * (8 + (i % 4) * 3) + Math.sin(i * 1.4 + sp * 6) * 2.5);
        const alpha = Math.max(0, (1 - sp) * (dark ? 0.78 : 0.85));
        ctx.fillStyle = dark
          ? `rgba(228, 234, 240, ${alpha})`
          : `rgba(68, 80, 92, ${alpha})`;
        ctx.fillRect(sx, sy, 4 + (i % 2), 2 + (i % 2));
      }
    }
  }

  drawSnowLayer(ctx, tSec, dark, false, 24);
}

function renderTsoiIglaScene(
  ctx: CanvasRenderingContext2D,
  elapsedMs: number,
  stage: number,
  stageElapsedMs: number,
  dark: boolean,
): void {
  const tSec = elapsedMs / 1000;

  // Distant 1988 Alma-Ata Soviet apartment block silhouettes (панелька) spanning full panoramic width
  const bldgColor = dark ? 'rgba(30, 38, 46, 0.58)' : 'rgba(62, 76, 92, 0.42)';
  ctx.fillStyle = bldgColor;
  ctx.fillRect(4, 15, 26, BASELINE_Y - 15);
  ctx.fillRect(36, 10, 36, BASELINE_Y - 10);
  ctx.fillRect(156, 12, 42, BASELINE_Y - 12);
  ctx.fillRect(204, 16, 28, BASELINE_Y - 16);
  ctx.fillRect(238, 13, 36, BASELINE_Y - 13);
  // Warm yellow apartment windows glowing in the snow across the entire avenue
  const litWindows = [
    [9, 19], [19, 23],
    [42, 15], [52, 15], [60, 21], [44, 25],
    [162, 17], [174, 17], [186, 22], [166, 26],
    [212, 21], [222, 26],
    [245, 18], [257, 18], [264, 24],
  ];
  for (let i = 0; i < litWindows.length; i += 1) {
    const [wx, wy] = litWindows[i];
    ctx.fillStyle = i % 3 === 0
      ? (dark ? 'rgba(255, 216, 132, 0.34)' : 'rgba(248, 192, 56, 0.88)')
      : (dark ? 'rgba(220, 234, 246, 0.2)' : 'rgba(244, 248, 255, 0.65)');
    ctx.fillRect(wx, wy, 3, 2);
  }

  // Snow-dusted bare park trees & low cast-iron alley fence
  ctx.fillStyle = dark ? 'rgba(66, 78, 88, 0.38)' : 'rgba(62, 74, 86, 0.5)';
  ctx.fillRect(0, BASELINE_Y - 5, HORIZON_W, 1);
  for (let fx = 6; fx < HORIZON_W; fx += 14) {
    ctx.fillRect(fx, BASELINE_Y - 5, 1, 5);
  }
  for (const tx of [12, 92, 200]) {
    ctx.fillStyle = dark ? 'rgba(54, 62, 70, 0.5)' : 'rgba(54, 64, 76, 0.58)';
    ctx.fillRect(tx, 10, 2, BASELINE_Y - 10);
    ctx.fillRect(tx - 4, 14, 4, 1);
    ctx.fillRect(tx + 2, 12, 5, 1);
    ctx.fillRect(tx - 3, 19, 3, 1);
    // Snow resting on bare branches
    ctx.fillStyle = dark ? 'rgba(220, 234, 246, 0.35)' : 'rgba(255, 255, 255, 0.9)';
    ctx.fillRect(tx - 4, 13, 4, 1);
    ctx.fillRect(tx + 2, 11, 5, 1);
  }

  // Snow-capped Soviet wooden park bench under middle streetlamp (x=108..126)
  ctx.fillStyle = dark ? '#3e3530' : '#5e4c40';
  ctx.fillRect(108, BASELINE_Y - 7, 18, 2);
  ctx.fillRect(108, BASELINE_Y - 4, 18, 1);
  ctx.fillStyle = dark ? '#252a30' : '#3a424a';
  ctx.fillRect(110, BASELINE_Y - 6, 1, 6);
  ctx.fillRect(123, BASELINE_Y - 6, 1, 6);
  // Crisp snow cap on bench backrest & seat
  ctx.fillStyle = dark ? 'rgba(226, 238, 248, 0.55)' : 'rgba(255, 255, 255, 0.94)';
  ctx.fillRect(108, BASELINE_Y - 8, 18, 1);
  ctx.fillRect(109, BASELINE_Y - 5, 16, 1);

  // 3 vintage gooseneck Alma-Ata snowy night alley streetlamps with layered light cones
  for (const lx of [26, 140, 250]) {
    ctx.fillStyle = dark ? '#3c454f' : '#4a5562';
    ctx.fillRect(lx, 7, 2, BASELINE_Y - 7);
    ctx.fillRect(lx - 1, 5, 5, 2);
    ctx.fillRect(lx + 2, 6, 2, 1);
    ctx.fillStyle = dark ? '#fff2be' : '#ffcf48';
    ctx.fillRect(lx + 1, 7, 4, 2);
    // Soft widening streetlamp light cone
    ctx.fillStyle = dark ? 'rgba(255, 234, 174, 0.08)' : 'rgba(244, 188, 62, 0.28)';
    ctx.fillRect(lx - 6, 9, 18, BASELINE_Y - 9);
    ctx.fillStyle = dark ? 'rgba(255, 242, 196, 0.12)' : 'rgba(255, 224, 118, 0.26)';
    ctx.fillRect(lx - 2, 9, 10, 11);
  }

  // Determine Viktor Tsoi & Stranger positions + animation frames across stages 0..4
  let tsoiX = 62;
  let tsoiFrame = 0;
  let strangerX = 232;
  let strangerFrame = 0;
  let strangerAlpha = 1;

  if (stage === 1) {
    const p = easeOutCubic(stageElapsedMs / 850);
    strangerX = 232 - p * 74; // -> 158
    strangerFrame = p < 0.96 && Math.floor(elapsedMs / 150) % 2 === 1 ? 1 : 0;
  } else if (stage === 2) {
    const p = easeOutCubic(stageElapsedMs / 800);
    strangerX = 158 - p * 74; // -> 84
    strangerFrame = p < 0.96 ? (Math.floor(elapsedMs / 150) % 2 === 1 ? 1 : 0) : 2;
    tsoiFrame = p > 0.72 ? 1 : 0;
  } else if (stage === 3) {
    if (stageElapsedMs < 360) {
      strangerX = 84 - easeOutCubic(stageElapsedMs / 160) * 6;
      strangerFrame = 3;
      tsoiFrame = 1;
    } else {
      const retreatP = easeOutCubic((stageElapsedMs - 360) / 850);
      strangerX = 78 + retreatP * 172;
      strangerFrame = Math.floor(elapsedMs / 110) % 2 === 1 ? 1 : 0;
      strangerAlpha = Math.max(0.15, 1 - retreatP * 0.85);
      tsoiFrame = 2;
    }
  } else if (stage === 4) {
    strangerAlpha = 0;
    const walkAwayP = easeOutCubic(Math.max(0, stageElapsedMs - 320) / 1400);
    tsoiX = 62 + walkAwayP * 28;
    tsoiFrame = 3;
  }

  // Fresh snow footprints trailing behind the stranger's boots
  if (stage >= 1 && stage <= 3) {
    ctx.fillStyle = dark ? 'rgba(130, 148, 166, 0.35)' : 'rgba(92, 108, 124, 0.32)';
    const footStart = stage === 3 && stageElapsedMs >= 360 ? 84 : Math.round(strangerX + 10);
    for (let fx = 234; fx > footStart; fx -= 8) {
      ctx.fillRect(fx, BASELINE_Y, 3, 1);
    }
  }

  // Subtle crimson snow mark on Stage 3..4 (restrained artistic nod to «Группа крови»)
  if (stage === 3 && stageElapsedMs >= 360) {
    ctx.fillStyle = 'rgba(182, 42, 46, 0.78)';
    ctx.fillRect(tsoiX + 4, BASELINE_Y, 6, 2);
  } else if (stage === 4) {
    ctx.fillStyle = 'rgba(182, 42, 46, 0.52)';
    ctx.fillRect(66, BASELINE_Y, 6, 2);
  }

  // Draw Viktor Tsoi (noticeable breathing rhythm + rising smoky breath & cigarette ember at idle)
  const tsoiBob = stage === 0 && Math.floor(elapsedMs / 560) % 2 === 0 ? -1 : 0;
  drawGroundShadow(ctx, tsoiX + 2, 10, dark);
  drawSprite(ctx, VIKTOR_TSOI, tsoiFrame, tsoiX, BASELINE_Y, tsoiBob);

  // Visible winter smoke & warm breath curling upward even at Stage 0..1
  if (stage <= 1) {
    for (let i = 0; i < 3; i += 1) {
      const bc = (tSec * 2.4 + i * 0.9) % 2.7;
      const alpha = Math.max(0, (1 - bc / 2.7) * (dark ? 0.62 : 0.68));
      ctx.fillStyle = dark ? `rgba(226, 238, 250, ${alpha})` : `rgba(82, 96, 112, ${alpha})`;
      ctx.fillRect(Math.round(tsoiX + 10 + bc * 2.5 + Math.sin(tSec * 3 + i) * 1.5), Math.round(BASELINE_Y - 17 - bc * 3.5), 2, 2);
    }
  }

  // Warm lighter glow + flint sparks illuminating both coats on Stage 2
  if (stage === 2 && tsoiFrame === 1) {
    const flick = Math.floor(elapsedMs / 95) % 2;
    ctx.fillStyle = dark
      ? `rgba(255, 178, 72, ${flick === 0 ? 0.28 : 0.18})`
      : `rgba(236, 134, 28, ${flick === 0 ? 0.42 : 0.3})`;
    ctx.fillRect(tsoiX + 7, BASELINE_Y - 22, 14, 11);
    ctx.fillStyle = dark
      ? `rgba(255, 224, 132, ${flick === 0 ? 0.24 : 0.14})`
      : `rgba(255, 212, 84, ${flick === 0 ? 0.46 : 0.32})`;
    ctx.fillRect(tsoiX + 10, BASELINE_Y - 20, 7, 7);
    if (stageElapsedMs > 550 && stageElapsedMs < 1150) {
      const sp = (stageElapsedMs - 550) / 600;
      ctx.fillStyle = '#fff5b8';
      ctx.fillRect(Math.round(tsoiX + 13 + sp * 4), Math.round(BASELINE_Y - 19 - sp * 4), 1, 1);
      ctx.fillRect(Math.round(tsoiX + 11 - sp * 2), Math.round(BASELINE_Y - 20 - sp * 3), 1, 1);
    }
  }

  // Rising cigarette smoke + subtle stardust glints on boots («Звёздная пыль — на сапогах») on Stage 4
  if (stage === 4) {
    for (let i = 0; i < 5; i += 1) {
      const cy = (tSec * 8 + i * 3.2) % 15;
      const sx = Math.floor(tsoiX + 12 + Math.sin(tSec * 2.5 + i) * 1.8);
      const sy = Math.floor(BASELINE_Y - 18 - cy);
      const alpha = Math.max(0.12, (dark ? 0.65 : 0.75) * (1 - cy / 15));
      ctx.fillStyle = dark ? `rgba(226, 234, 240, ${alpha})` : `rgba(52, 64, 76, ${alpha})`;
      ctx.fillRect(sx, sy, 1, 2);
    }
    const dustPhase = Math.floor(elapsedMs / 240) % 2;
    ctx.fillStyle = dustPhase === 0 ? 'rgba(255, 236, 176, 0.72)' : 'rgba(186, 218, 255, 0.55)';
    ctx.fillRect(Math.round(tsoiX + 3), BASELINE_Y - 2, 1, 1);
    ctx.fillRect(Math.round(tsoiX + 10), BASELINE_Y - 1, 1, 1);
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
  midDist: number;
  farDist: number;
  gaitPhase: number;
}

export const TROIKA_CYCLE_SPAN = HORIZON_W + 96;
export const TROIKA_POST_SPAN = 95;
export const TROIKA_MID_SPAN = 140;
export const TROIKA_FAR_SPAN = 280;

/**
 * Pure frame-delta integrator for the 3-horse Troika and its 3-layer Russian steppe parallax.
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
  const nextPostDist = (state.postDist + speed * 0.82 * clampedDt) % TROIKA_POST_SPAN;
  const nextMidDist = (state.midDist + speed * 0.48 * clampedDt) % TROIKA_MID_SPAN;
  const nextFarDist = (state.farDist + speed * 0.16 * clampedDt) % TROIKA_FAR_SPAN;
  const nextGaitPhase = state.gaitPhase + (clampedDt * 1000) / cadenceMs;
  return {
    state: {
      dist: nextDist,
      postDist: nextPostDist,
      midDist: nextMidDist,
      farDist: nextFarDist,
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

  // 1) Far parallax layer: distant snowy pine ridge + Russian village onion-dome church silhouette
  const farShift = Math.floor(motion.farDist);
  const farColor = dark ? 'rgba(134, 152, 166, 0.16)' : 'rgba(64, 84, 104, 0.42)';
  ctx.fillStyle = farColor;
  const churchX = ((210 - farShift) % TROIKA_FAR_SPAN + TROIKA_FAR_SPAN) % TROIKA_FAR_SPAN - 16;
  ctx.fillRect(churchX, BASELINE_Y - 12, 12, 12);
  ctx.fillRect(churchX + 3, BASELINE_Y - 17, 6, 5);
  // Onion dome & tiny cross
  ctx.fillRect(churchX + 4, BASELINE_Y - 20, 4, 3);
  ctx.fillRect(churchX + 5, BASELINE_Y - 23, 2, 3);
  ctx.fillStyle = dark ? 'rgba(232, 198, 108, 0.28)' : 'rgba(196, 134, 20, 0.78)';
  ctx.fillRect(churchX + 5, BASELINE_Y - 22, 1, 2);

  // Distant rolling pine ridge
  ctx.fillStyle = farColor;
  for (let i = 0; i < 6; i += 1) {
    const rx = ((i * 48 + 20 - farShift) % TROIKA_FAR_SPAN + TROIKA_FAR_SPAN) % TROIKA_FAR_SPAN - 12;
    ctx.fillRect(rx, BASELINE_Y - 6, 10, 6);
    ctx.fillRect(rx + 2, BASELINE_Y - 9, 6, 3);
  }

  // 2) Midground parallax layer: rushing snowy birches & wooden roadside fence rails
  const midShift = Math.floor(motion.midDist);
  ctx.fillStyle = dark ? 'rgba(168, 184, 198, 0.2)' : 'rgba(68, 86, 104, 0.48)';
  for (let mx = HORIZON_W - midShift; mx > -24; mx -= TROIKA_MID_SPAN) {
    // Birch tree
    ctx.fillRect(mx, BASELINE_Y - 18, 2, 18);
    ctx.fillRect(mx - 3, BASELINE_Y - 14, 3, 1);
    ctx.fillRect(mx + 2, BASELINE_Y - 12, 4, 1);
    // Low wooden snow fence next to tree
    ctx.fillRect(mx + 14, BASELINE_Y - 5, 22, 1);
    ctx.fillRect(mx + 14, BASELINE_Y - 3, 22, 1);
    ctx.fillRect(mx + 16, BASELINE_Y - 6, 1, 6);
    ctx.fillRect(mx + 26, BASELINE_Y - 6, 1, 6);
    ctx.fillRect(mx + 34, BASELINE_Y - 6, 1, 6);
  }

  // Twin parallel sleigh-runner tracks carved along the snowy road
  ctx.fillStyle = dark ? 'rgba(186, 206, 224, 0.16)' : 'rgba(78, 98, 118, 0.34)';
  ctx.fillRect(0, BASELINE_Y, HORIZON_W, 1);

  // 3) Foreground parallax: rushing Russian striped verst milestone posts (верстовой столб)
  const postOffset = Math.floor(motion.postDist);
  for (let px = HORIZON_W - postOffset; px > -12; px -= TROIKA_POST_SPAN) {
    ctx.fillStyle = dark ? 'rgba(210, 218, 224, 0.36)' : 'rgba(56, 66, 76, 0.68)';
    ctx.fillRect(px, BASELINE_Y - 11, 3, 11);
    ctx.fillStyle = dark ? '#161a19' : '#f7f5ef';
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
  drawSprite(ctx, TROIKA_HORSE_WHITE, f2, horseWhiteX, BASELINE_Y - 3, f2 === 0 ? -1 : 0);
  drawSprite(ctx, TROIKA_HORSE_CHESTNUT, f1, horseChestnutX, BASELINE_Y - 1, f1 === 0 ? -1 : 0);

  const dugaX = horseChestnutX + 10;
  const dugaTopY = BASELINE_Y - 21;
  ctx.fillStyle = '#e5b244';
  ctx.fillRect(dugaX, dugaTopY, 5, 1);
  ctx.fillRect(dugaX - 1, dugaTopY + 1, 1, 7);
  ctx.fillRect(dugaX + 5, dugaTopY + 1, 1, 7);
  const bellSwing = f1 === 0 ? 0 : 1;
  ctx.fillStyle = '#ffe58c';
  ctx.fillRect(dugaX + 2 + bellSwing, dugaTopY + 2, 2, 2);

  drawSprite(ctx, TROIKA_HORSE_DARKBAY, f0, horseBayX, BASELINE_Y, f0 === 0 ? -1 : 0);
  drawSprite(ctx, TROIKA_SLEIGH, boosting ? f0 : 0, sleighX, BASELINE_Y + 1, 0);

  // Warm glowing brass sleigh lantern casting amber light onto the snow
  ctx.fillStyle = dark ? '#fff2a8' : '#ffb82e';
  ctx.fillRect(sleighX + 24, BASELINE_Y - 8, 2, 2);
  ctx.fillStyle = dark ? 'rgba(255, 210, 110, 0.16)' : 'rgba(232, 152, 24, 0.34)';
  ctx.fillRect(sleighX + 25, BASELINE_Y - 10, 8, 6);

  // Steaming white frost breath from all 3 galloping horses' nostrils!
  const breath = Math.floor(elapsedMs / 170) % 2;
  ctx.fillStyle = dark ? 'rgba(232, 242, 250, 0.55)' : 'rgba(255, 255, 255, 0.92)';
  ctx.fillRect(horseWhiteX + 21 + breath, BASELINE_Y - 14, 2, 1);
  ctx.fillRect(horseChestnutX + 21 + (1 - breath), BASELINE_Y - 12, 2, 1);
  ctx.fillRect(horseBayX + 21 + breath, BASELINE_Y - 11, 2, 1);

  // Flying snow spray behind sleigh runners and all 3 horses' hooves (exaggerated gallop plume!)
  for (let i = 0; i < (boosting ? 24 : 15); i += 1) {
    const sprayX = Math.floor(sleighX - 2 - (i * 3.5 + (elapsedMs / 28) % 12));
    const sprayY = Math.floor(BASELINE_Y - 2 - (i % 5) * 1.4 - (boosting ? 3 : 0));
    if (sprayX >= 0 && sprayX < HORIZON_W) {
      ctx.fillStyle = dark
        ? 'rgba(232, 240, 248, 0.78)'
        : (i % 2 === 0 ? 'rgba(255, 255, 255, 0.96)' : 'rgba(72, 92, 112, 0.68)');
      ctx.fillRect(sprayX, sprayY, i % 2 === 0 ? 2 : 1, i % 4 === 0 ? 2 : 1);
    }
  }

  // Golden speed wind-streaks, crisp whip-crack spark & Valdai bell chime notes when boosting
  if (boosting) {
    const p = stageElapsedMs / 2200;
    if (stageElapsedMs < 520 && Math.floor(elapsedMs / 80) % 2 === 0) {
      ctx.fillStyle = dark ? '#fff4a8' : '#d97706';
      ctx.fillRect(sleighX + 25, BASELINE_Y - 22, 5, 1);
      ctx.fillRect(sleighX + 27, BASELINE_Y - 24, 1, 5);
    }
    ctx.fillStyle = dark
      ? `rgba(246, 210, 114, ${0.58 * boostFactor})`
      : `rgba(198, 126, 16, ${0.76 * boostFactor})`;
    ctx.fillRect(Math.max(0, sleighX - 24), BASELINE_Y - 16, 18, 1);
    ctx.fillRect(Math.max(0, sleighX - 32), BASELINE_Y - 11, 22, 1);
    ctx.fillRect(Math.max(0, sleighX - 20), BASELINE_Y - 6, 14, 1);
    for (let i = 0; i < 6; i += 1) {
      const bx = Math.floor(dugaX + 2 - i * 4.5);
      const by = Math.floor(dugaTopY - 2 - ((p * 22 + i * 4) % 12));
      if (bx >= 2 && bx < HORIZON_W - 2 && by >= 1) {
        ctx.fillStyle = dark ? '#f5cf64' : '#b8720a';
        ctx.fillRect(bx, by, 2, 2);
      }
    }
  }

  drawSnowLayer(ctx, tSec, dark, true, boosting ? 24 : 18);
}

function renderCrimePunishmentScene(
  ctx: CanvasRenderingContext2D,
  elapsedMs: number,
  stage: number,
  stageElapsedMs: number,
  dark: boolean,
): void {
  const tSec = elapsedMs / 1000;
  const swingPhase = stage === 3 && stageElapsedMs < 160;
  const cutFlash = stage === 3 && stageElapsedMs >= 160 && stageElapsedMs < 320;
  const aftermath = stage === 3 && stageElapsedMs >= 320;

  // Subtle vertical yellow wallpaper accents & floorboard wainscoting
  ctx.fillStyle = aftermath
    ? (dark ? 'rgba(92, 114, 142, 0.07)' : 'rgba(66, 82, 102, 0.14)')
    : (dark ? 'rgba(210, 178, 104, 0.06)' : 'rgba(136, 98, 36, 0.16)');
  for (let wx = 36; wx < 240; wx += 18) {
    ctx.fillRect(wx, 6, 2, BASELINE_Y - 11);
  }
  ctx.fillStyle = dark ? 'rgba(136, 110, 70, 0.18)' : 'rgba(116, 86, 44, 0.36)';
  ctx.fillRect(10, BASELINE_Y - 5, 260, 1);

  // Left: tenement entrance door (x=10..30) slightly ajar in Stage 0..1 with ringing tin doorbell (колокольчик)
  ctx.fillStyle = dark ? '#2d231c' : '#6e5846';
  ctx.fillRect(10, 6, 18, BASELINE_Y - 6);
  ctx.fillStyle = dark ? '#3f3126' : '#8a705a';
  ctx.fillRect(12, 9, 14, 11);
  ctx.fillRect(12, 23, 14, 12);
  // Subtle dark stairwell crack along right door jamb
  if (stage <= 1) {
    ctx.fillStyle = dark ? '#0b0c10' : '#3a332e';
    ctx.fillRect(28, 6, stage === 1 && stageElapsedMs < 650 ? 3 : 1, BASELINE_Y - 6);
  }
  // Brass doorknob & tin doorbell
  ctx.fillStyle = '#d9b154';
  ctx.fillRect(24, 21, 2, 2);
  const bellShake =
    (stage === 1 && stageElapsedMs < 800) || (aftermath && stageElapsedMs > 520 && stageElapsedMs < 1400)
      ? (Math.floor(elapsedMs / 75) % 2 === 0 ? -1 : 1)
      : 0;
  ctx.fillStyle = '#c89b44';
  ctx.fillRect(27 + bellShake, 9, 3, 3);
  if (bellShake !== 0) {
    ctx.fillStyle = dark ? 'rgba(246, 214, 128, 0.72)' : 'rgba(168, 112, 20, 0.8)';
    ctx.fillRect(32, 9, 1, 2);
    ctx.fillRect(34, 8, 1, 4);
    ctx.fillRect(36, 9, 1, 2);
  }

  // Center-left: tall wall pendulum clock (slows in tense Stage 2, freezes completely in Stage 3!)
  ctx.fillStyle = dark ? '#3a2b20' : '#6c523c';
  ctx.fillRect(98, 5, 9, 15);
  ctx.fillStyle = '#ebe4d3';
  ctx.fillRect(100, 7, 5, 5);
  ctx.fillStyle = '#1d1a18';
  ctx.fillRect(102, 8, 1, 2);
  ctx.fillRect(102, 9, 2, 1);
  const pendRate = stage === 2 ? 2.1 : 4.2;
  const pendSwing = aftermath ? 0 : Math.round(Math.sin(tSec * pendRate));
  ctx.fillStyle = '#d9b154';
  ctx.fillRect(102 + pendSwing, 13, 1, 5);
  ctx.fillRect(101 + pendSwing, 17, 3, 2);

  // Corner brass icon lampada (лампада, authentic Dostoevsky room detail) glowing near right wall
  ctx.fillStyle = '#b9882c';
  ctx.fillRect(236, 4, 1, 4);
  ctx.fillRect(235, 8, 3, 2);
  const lampFlick = Math.floor(elapsedMs / (aftermath ? 90 : 210)) % 2;
  ctx.fillStyle = lampFlick === 0 ? '#ffcf5c' : '#ff9f38';
  ctx.fillRect(236, 7, 1, 1);
  ctx.fillStyle = dark ? 'rgba(255, 198, 92, 0.14)' : 'rgba(226, 148, 28, 0.24)';
  ctx.fillRect(234, 5, 5, 5);

  // Right: St. Petersburg apartment window & slanted July evening sunbeam
  ctx.fillStyle = dark ? '#2a333d' : '#5e6f80';
  ctx.fillRect(246, 4, 24, 22);
  ctx.fillStyle = aftermath
    ? (dark ? 'rgba(98, 124, 156, 0.34)' : 'rgba(116, 138, 164, 0.52)')
    : (dark ? 'rgba(246, 218, 148, 0.38)' : 'rgba(255, 242, 202, 0.85)');
  ctx.fillRect(248, 6, 9, 8);
  ctx.fillRect(259, 6, 9, 8);
  ctx.fillRect(248, 16, 9, 8);
  ctx.fillRect(259, 16, 9, 8);

  // Diagonal evening sunbeam slanting down across the pawnbroker's floor
  const beamAlpha = aftermath ? (dark ? 0.04 : 0.12) : stage === 2 ? (dark ? 0.14 : 0.34) : (dark ? 0.09 : 0.28);
  ctx.fillStyle = aftermath
    ? (dark ? `rgba(148, 178, 214, ${beamAlpha})` : `rgba(220, 234, 248, ${beamAlpha})`)
    : (dark ? `rgba(252, 222, 142, ${beamAlpha})` : `rgba(255, 244, 194, ${beamAlpha})`);
  for (let row = 0; row < 28; row += 2) {
    const bx = 244 - Math.round(row * 1.45);
    ctx.fillRect(bx, 10 + row, 24, 2);
  }

  // Floating dust motes inside the St. Petersburg light shaft
  for (let i = 0; i < 8; i += 1) {
    const s = SNOW_SEEDS[i];
    const mx = 204 + ((s.x + Math.floor(tSec * 2)) % 46);
    const my = 12 + ((s.y + Math.floor(tSec * 1.6)) % 24);
    ctx.fillStyle = aftermath
      ? (dark ? 'rgba(168, 192, 220, 0.24)' : 'rgba(72, 92, 114, 0.44)')
      : (dark ? 'rgba(255, 232, 166, 0.34)' : 'rgba(168, 110, 20, 0.56)');
    ctx.fillRect(mx, my, 1, 1);
  }

  // Pawn table with flickering brass candlestick + ironbound wooden chest (сундук)
  ctx.fillStyle = dark ? '#3e2d22' : '#6e503a';
  ctx.fillRect(200, BASELINE_Y - 9, 20, 2);
  ctx.fillRect(202, BASELINE_Y - 7, 2, 7);
  ctx.fillRect(216, BASELINE_Y - 7, 2, 7);
  ctx.fillStyle = '#d4a644';
  ctx.fillRect(208, BASELINE_Y - 12, 3, 3);
  ctx.fillStyle = '#f2ede0';
  ctx.fillRect(209, BASELINE_Y - 15, 1, 3);
  ctx.fillStyle = aftermath && lampFlick === 0 ? '#ff9f38' : '#ffe885';
  ctx.fillRect(209 + (aftermath ? lampFlick : 0), BASELINE_Y - 16, 1, 1);
  // Ironbound chest under window
  ctx.fillStyle = dark ? '#33251d' : '#5e4638';
  ctx.fillRect(226, BASELINE_Y - 8, 18, 8);
  ctx.fillStyle = '#737d85';
  ctx.fillRect(226, BASELINE_Y - 6, 18, 1);
  ctx.fillRect(234, BASELINE_Y - 5, 2, 2);

  // Rich multi-beat character choreography across stages 0..3
  let raskX = 42;
  let raskFrame = 0;
  let pawnX = 184;
  let pawnFrame = 0;
  let pawnAlpha = 1;
  let pawnTugY = 0;

  if (stage === 1) {
    // Raskolnikov steps in across creaking floorboards; Pawnbroker steps slightly forward, takes pledge, then turns to window light!
    const p = easeOutCubic(stageElapsedMs / 880);
    raskX = 42 + p * 90; // -> 132
    raskFrame = p < 0.94 && Math.floor(elapsedMs / 145) % 2 === 1 ? 1 : 0;
    if (stageElapsedMs < 760) {
      pawnX = 184 - easeOutCubic(stageElapsedMs / 550) * 6; // -> 178 cautious step forward
      pawnFrame = 0;
    } else {
      pawnX = 178 + easeOutCubic((stageElapsedMs - 760) / 360) * 6; // turns back toward sunlit window
      pawnFrame = 1;
      pawnTugY = Math.floor(elapsedMs / 240) % 2 === 0 ? 0 : -1;
    }
  } else if (stage === 2) {
    // Beat A (0..380ms): Reaches inside coat loop to draw hidden axe (frame 4)
    // Beat B (380..820ms): Creeps forward behind her back while she tugs the ribbon
    // Beat C (820ms+): Raises axe overhead (frame 2) with feverish heartbeat tension!
    pawnFrame = 1;
    pawnTugY = Math.floor(elapsedMs / 220) % 2 === 0 ? 0 : -1;
    if (stageElapsedMs < 380) {
      raskX = 132;
      raskFrame = 4;
    } else if (stageElapsedMs < 820) {
      const creepP = easeOutCubic((stageElapsedMs - 380) / 440);
      raskX = 132 + creepP * 32; // -> 164
      raskFrame = 4;
    } else {
      raskX = 164;
      raskFrame = 2;
    }
  } else if (stage === 3) {
    raskX = 162;
    if (swingPhase) {
      raskFrame = 5; // Non-graphic downward silhouette swing
      pawnFrame = 2;
    } else if (cutFlash) {
      raskFrame = 5;
      pawnFrame = 2;
      pawnAlpha = 0.75;
    } else {
      raskFrame = 3; // Hunched, lowered axe, shivering with guilt
      pawnFrame = 2;
      pawnAlpha = Math.max(0, 1 - (stageElapsedMs - 320) / 340);
    }
  }

  // Dramatic chiaroscuro shadow stretching behind Raskolnikov in Stages 2..3
  if (stage >= 2) {
    const shadowLen = stage === 2 && stageElapsedMs >= 820 ? 32 : 24;
    ctx.fillStyle = dark ? 'rgba(8, 10, 14, 0.54)' : 'rgba(26, 32, 42, 0.22)';
    ctx.fillRect(Math.round(raskX - shadowLen), BASELINE_Y - 1, shadowLen + 2, 2);
  }

  // Animated fallen brass key-ring & unwrapped wooden pledge on floor in Stage 3 (zero blood!)
  if (aftermath) {
    const dropP = easeOutCubic((stageElapsedMs - 320) / 320);
    const keyBounce = dropP < 1 ? -Math.round(Math.sin(dropP * Math.PI) * 5) : 0;
    if (!dark) {
      ctx.fillStyle = 'rgba(54, 62, 72, 0.45)';
      ctx.fillRect(pawnX + 3, BASELINE_Y, 6, 1);
      ctx.fillRect(pawnX + 11, BASELINE_Y, 5, 1);
    }
    ctx.fillStyle = dark ? '#e6c258' : '#c68a14';
    ctx.fillRect(pawnX + 3, BASELINE_Y - 2 + keyBounce, 3, 2);
    ctx.fillRect(pawnX + 6, BASELINE_Y - 1 + keyBounce, 2, 1);
    ctx.fillStyle = dark ? '#e5dfd1' : '#ffffff';
    ctx.fillRect(pawnX + 11, BASELINE_Y - 2, 5, 2);
    ctx.fillStyle = '#7b5330';
    ctx.fillRect(pawnX + 12, BASELINE_Y - 1, 3, 1);
  }

  // Draw Pawnbroker (tugging ribbon in Stages 1..2; fades quietly into shadow in Stage 3)
  if (pawnAlpha > 0.04) {
    ctx.save();
    ctx.globalAlpha = pawnAlpha;
    drawGroundShadow(ctx, pawnX + 2, 10, dark);
    drawSprite(ctx, PAWNBROKER_SPRITE, pawnFrame, pawnX, BASELINE_Y, pawnTugY);
    ctx.restore();
  }

  // Draw Raskolnikov (restless pacing at idle; shivers nervously in Stage 3 guilt aftermath)
  const shiverX = aftermath && Math.floor(elapsedMs / 150) % 2 === 0 ? 1 : 0;
  const idlePaceX = stage === 0 ? Math.round(Math.sin(tSec * 2.1) * 4) : 0;
  const idleBob = stage === 0 && Math.floor(elapsedMs / 360) % 2 === 0 ? -1 : 0;
  const effectiveRaskFrame = stage === 0 && Math.abs(Math.cos(tSec * 2.1)) > 0.45 && Math.floor(elapsedMs / 240) % 2 === 1 ? 1 : raskFrame;
  drawGroundShadow(ctx, raskX + idlePaceX + 2, 11, dark);
  drawSprite(ctx, RASKOLNIKOV_SPRITE, effectiveRaskFrame, raskX + idlePaceX + shiverX, BASELINE_Y, idleBob);

  // Vivid steel glint & dramatic feverish heartbeat pulse arcs when axe is raised (Stage 2, 820ms+)
  if (stage === 2 && stageElapsedMs >= 820) {
    if (Math.floor(elapsedMs / 130) % 2 === 0) {
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(Math.round(raskX + 9), BASELINE_Y - 21, 3, 1);
      ctx.fillRect(Math.round(raskX + 10), BASELINE_Y - 22, 1, 3);
    }
    const pulse = (tSec * 2.8) % 1;
    const pAlpha = Math.max(0, (1 - pulse) * (dark ? 0.72 : 0.84));
    ctx.fillStyle = dark ? `rgba(245, 198, 112, ${pAlpha})` : `rgba(176, 86, 18, ${pAlpha})`;
    ctx.fillRect(Math.round(raskX + 1 - pulse * 6), BASELINE_Y - 20, 2, 4);
    ctx.fillRect(Math.round(raskX + 13 + pulse * 6), BASELINE_Y - 20, 2, 4);
  }

  // Theatrical non-graphic monochrome silhouette flash (160ms..320ms — zero gore!)
  if (cutFlash) {
    const flashAlpha = 0.68 * (1 - (stageElapsedMs - 160) / 160);
    ctx.fillStyle = `rgba(12, 14, 20, ${flashAlpha})`;
    ctx.fillRect(0, 0, HORIZON_W, HORIZON_H);
    ctx.fillStyle = `rgba(235, 240, 248, ${flashAlpha * 0.9})`;
    for (let k = 0; k < 14; k += 1) {
      ctx.fillRect(Math.round(raskX + 8 + k), BASELINE_Y - 22 + k, 2, 1);
    }
  }
}

function renderDostoevskyStudyScene(
  ctx: CanvasRenderingContext2D,
  elapsedMs: number,
  stage: number,
  stageElapsedMs: number,
  dark: boolean,
): void {
  const tSec = elapsedMs / 1000;

  // Subtle 1881 Kuznechny Lane study floorboard line (seamless transparent backdrop!)
  ctx.fillStyle = dark ? 'rgba(96, 74, 52, 0.34)' : 'rgba(116, 92, 68, 0.22)';
  ctx.fillRect(10, BASELINE_Y - 1, 260, 2);

  // Left: frosted St. Petersburg winter window (x=14..42) with gently falling snow outside
  ctx.fillStyle = dark ? '#2a221c' : '#5b4636';
  ctx.fillRect(14, 4, 28, 22);
  ctx.fillStyle = dark ? '#111a26' : '#2d435a';
  ctx.fillRect(16, 6, 11, 8);
  ctx.fillRect(29, 6, 11, 8);
  ctx.fillRect(16, 16, 11, 8);
  ctx.fillRect(29, 16, 11, 8);
  // Tiny snowflakes drifting behind the window glass
  ctx.fillStyle = 'rgba(244, 250, 255, 0.92)';
  for (let i = 0; i < 6; i += 1) {
    const sx = 17 + ((i * 5 + Math.floor(tSec * 2)) % 22);
    const sy = 7 + ((i * 4 + Math.floor(tSec * 5)) % 16);
    if (sx !== 27 && sx !== 28 && sy !== 14 && sy !== 15) {
      ctx.fillRect(sx, sy, 1, 1);
    }
  }

  // Center-back dim study bookshelves (x=114..166)
  ctx.fillStyle = dark ? '#2b1e16' : '#6d5542';
  ctx.fillRect(114, 7, 50, BASELINE_Y - 7);
  ctx.fillStyle = dark ? '#1d140f' : '#533f30';
  ctx.fillRect(116, 9, 46, 6);
  ctx.fillRect(116, 17, 46, 6);
  ctx.fillRect(116, 25, 46, 6);
  const bookColors = ['#8c3430', '#2e5945', '#b88d3e', '#43556b', '#75442b'];
  for (let shelf = 0; shelf < 3; shelf += 1) {
    for (let b = 0; b < 10; b += 1) {
      ctx.fillStyle = bookColors[(shelf * 3 + b) % bookColors.length];
      ctx.fillRect(118 + b * 4, 10 + shelf * 8, 3, 5);
    }
  }

  // Wooden writer's chair behind the desk (x=50..60)
  ctx.fillStyle = dark ? '#4d3320' : '#7c583c';
  ctx.fillRect(50, BASELINE_Y - 12, 2, 12);
  ctx.fillRect(52, BASELINE_Y - 6, 8, 2);
  ctx.fillRect(58, BASELINE_Y - 6, 2, 6);

  // Writer's green-baize desk (x=68..104) with manuscripts, tea glass & green-shaded kerosene lamp
  ctx.fillStyle = dark ? '#4b2f1c' : '#785034';
  ctx.fillRect(68, BASELINE_Y - 10, 36, 2);
  ctx.fillRect(70, BASELINE_Y - 8, 3, 8);
  ctx.fillRect(99, BASELINE_Y - 8, 3, 8);
  // Green baize tabletop, inkwell (чернильница) & white manuscript sheets («Дневник писателя»)
  ctx.fillStyle = '#2d6247';
  ctx.fillRect(70, BASELINE_Y - 11, 32, 1);
  ctx.fillStyle = '#efe9d8';
  ctx.fillRect(73, BASELINE_Y - 12, 10, 2);
  ctx.fillStyle = '#6c747a';
  ctx.fillRect(75, BASELINE_Y - 12, 6, 1);
  // Dark glass inkwell right beside manuscript
  ctx.fillStyle = '#1b222c';
  ctx.fillRect(84, BASELINE_Y - 13, 2, 2);
  ctx.fillStyle = '#8fa4ba';
  ctx.fillRect(84, BASELINE_Y - 13, 1, 1);
  // Brass tea glass (подстаканник) with gentle steam
  ctx.fillStyle = '#d4a644';
  ctx.fillRect(87, BASELINE_Y - 14, 3, 3);
  ctx.fillStyle = '#dce8f0';
  ctx.fillRect(88, BASELINE_Y - 15, 2, 2);
  const steamRise = Math.floor(tSec * 4) % 4;
  ctx.fillStyle = dark ? 'rgba(225, 236, 244, 0.35)' : 'rgba(116, 130, 144, 0.35)';
  ctx.fillRect(88, BASELINE_Y - 17 - steamRise, 1, 1);

  // Classic Russian green-shaded kerosene desk lamp (x=94..101)
  ctx.fillStyle = dark ? '#cfa042' : '#b27c1a';
  ctx.fillRect(96, BASELINE_Y - 16, 2, 5);
  ctx.fillRect(95, BASELINE_Y - 12, 4, 1);
  ctx.fillStyle = dark ? '#2a8559' : '#1b7348';
  ctx.fillRect(93, BASELINE_Y - 19, 8, 3);
  ctx.fillStyle = dark ? '#52b884' : '#3ea371';
  ctx.fillRect(94, BASELINE_Y - 19, 6, 1);
  ctx.fillStyle = dark ? '#fff3b8' : '#ffd54a';
  ctx.fillRect(96, BASELINE_Y - 16, 2, 1);
  // Warm golden kerosene lamplight cone over the desk
  const lampFlick = Math.floor(elapsedMs / 170) % 2;
  const lampBoost = stage === 4 ? 0.07 : 0;
  ctx.fillStyle = dark
    ? `rgba(255, 224, 136, ${0.14 + lampBoost + (lampFlick === 0 ? 0.02 : 0)})`
    : `rgba(246, 188, 52, ${0.3 + lampBoost + (lampFlick === 0 ? 0.04 : 0)})`;
  ctx.fillRect(66, BASELINE_Y - 16, 38, 16);
  ctx.fillStyle = dark
    ? `rgba(255, 240, 178, ${0.11 + lampBoost})`
    : `rgba(255, 236, 148, ${0.34 + lampBoost})`;
  ctx.fillRect(72, BASELINE_Y - 15, 28, 8);

  // Compute Dostoevsky, Wardrobe & Fallen Pen state across stages 0..4
  const wardrobeX = 198;
  let wardrobeYOffset = 0;
  let wardrobeFrame = 0;
  let showGiant = false;
  let giantFrame = 0;
  let normalX = 56;
  let normalFrame = 0;
  let normalYOffset = 0;
  let penVisibleOnFloor = false;
  let penX = 205;
  let penYOffset = 0;
  let strainShake = 0;

  if (stage === 0) {
    // Calmly dipping ink & writing at desk
    normalX = 56;
    normalFrame = Math.floor(elapsedMs / 420) % 2 === 0 ? 0 : 4;
    normalYOffset = 0;
  } else if (stage === 1) {
    // Pen tumbles off desk with a crisp bounce arc before rolling under the heavy wardrobe!
    penVisibleOnFloor = true;
    if (stageElapsedMs < 260) {
      const fallP = stageElapsedMs / 260;
      penX = 82 + fallP * 24; // -> 106
      penYOffset = -Math.round((1 - fallP * fallP) * 11);
    } else if (stageElapsedMs < 440) {
      const bounceP = (stageElapsedMs - 260) / 180;
      penX = 106 + bounceP * 22; // -> 128
      penYOffset = -Math.round(Math.sin(bounceP * Math.PI) * 3);
    } else {
      const rollP = easeOutCubic((stageElapsedMs - 440) / 480);
      penX = 128 + rollP * 77; // -> 205 (right under wardrobe!)
      penYOffset = 0;
    }
    const walkP = easeOutCubic(Math.max(0, stageElapsedMs - 140) / 860);
    normalX = 58 + walkP * 118; // -> 176
    normalFrame = walkP < 0.92 ? (Math.floor(elapsedMs / 120) % 2 === 0 ? 1 : 5) : 2;
  } else if (stage === 2) {
    // Adaptation climax: Veins bulge (0..420ms) -> POP! Suddenly grows GIANT & hoists the wardrobe!
    penVisibleOnFloor = true;
    penX = 205;
    if (stageElapsedMs < 420) {
      normalX = 176;
      normalFrame = 2;
      strainShake = Math.floor(elapsedMs / 55) % 2 === 0 ? -1 : 1;
    } else {
      showGiant = true;
      const liftP = easeOutCubic(Math.max(0, stageElapsedMs - 560) / 360);
      giantFrame = stageElapsedMs < 620 ? 0 : 1;
      wardrobeYOffset = -Math.round(liftP * 8);
      wardrobeFrame = liftP > 0.35 ? 1 : 0;
      strainShake = stageElapsedMs < 950 && Math.floor(elapsedMs / 70) % 2 === 0 ? 1 : 0;
    }
  } else if (stage === 3) {
    // Wardrobe safely lowered; Dostoevsky bends to scoop up the pen (0..300ms) then raises it triumphantly!
    const dropP = easeOutCubic(stageElapsedMs / 320);
    wardrobeYOffset = -Math.round((1 - dropP) * 8);
    wardrobeFrame = dropP < 0.6 ? 1 : 0;
    normalX = 172;
    if (stageElapsedMs < 300) {
      penVisibleOnFloor = true;
      penX = 205 - easeOutCubic(stageElapsedMs / 300) * 18;
      normalFrame = 2;
    } else {
      normalFrame = 3;
    }
  } else if (stage === 4) {
    // Walks briskly back to desk with alternating stride legs & sits down to keep writing!
    const walkBackP = easeOutCubic(stageElapsedMs / 920);
    normalX = 172 - walkBackP * 116; // -> 56
    normalFrame =
      walkBackP < 0.95
        ? (Math.floor(elapsedMs / 130) % 2 === 0 ? 1 : 5)
        : (Math.floor(elapsedMs / 320) % 2 === 0 ? 0 : 4);
    normalYOffset = 0;
  }

  // Draw ground shadow & gleaming fallen pen (вставочка) beneath wardrobe
  drawGroundShadow(ctx, wardrobeX + 1, 20, dark);
  if (penVisibleOnFloor) {
    const px = Math.round(penX);
    const py = BASELINE_Y - 1 + penYOffset;
    ctx.fillStyle = '#6b4324';
    ctx.fillRect(px, py, 3, 1);
    ctx.fillStyle = '#f8d25c';
    ctx.fillRect(px + 3, py, 2, 1);
    // Tiny sparkle on brass nib once under wardrobe or revealed by lift
    if (px >= 200 && penYOffset === 0 && Math.floor(elapsedMs / 220) % 2 === 0) {
      ctx.fillStyle = '#fff6c4';
      ctx.fillRect(px + 3, py - 2, 1, 1);
      ctx.fillRect(px + 4, py - 1, 1, 1);
    }
  }

  // Draw the heavy mahogany wardrobe (lifted high in Stage 2!)
  drawSprite(
    ctx,
    DOSTOEVSKY_WARDROBE,
    wardrobeFrame,
    wardrobeX + (wardrobeYOffset < 0 ? strainShake : 0),
    BASELINE_Y,
    wardrobeYOffset,
  );

  // Draw either Normal Dostoevsky or GIANT Vein-Bulging Dostoevsky!
  if (showGiant) {
    const gx = 175 + strainShake;
    drawGroundShadow(ctx, gx + 4, 18, dark);
    // Energetic crimson-amber transformation aura pulse
    if (stageElapsedMs < 950) {
      const auraP = (stageElapsedMs - 420) / 530;
      const alpha = Math.max(0, 0.42 * (1 - auraP));
      ctx.fillStyle = `rgba(255, 92, 110, ${alpha})`;
      ctx.fillRect(gx - 2, BASELINE_Y - 33, 30, 32);
    }
    drawSprite(ctx, DOSTOEVSKY_GIANT, giantFrame, gx, BASELINE_Y, 0);

    // Throbbing crimson forehead vein cross (青筋暴起 ╬) right beside giant dome + shoulder steam puffs!
    const veinPulse = Math.floor(elapsedMs / 120) % 2;
    ctx.fillStyle = dark
      ? (veinPulse === 0 ? '#ff3b5c' : '#ff94a6')
      : (veinPulse === 0 ? '#cc1838' : '#f43f5e');
    ctx.fillRect(gx + 4, BASELINE_Y - 31, 1, 3);
    ctx.fillRect(gx + 3, BASELINE_Y - 30, 3, 1);
    // Shoulder power-steam puffs
    for (let i = 0; i < 4; i += 1) {
      const sp = ((tSec * 12 + i * 3) % 10);
      const sx = Math.floor(gx + (i % 2 === 0 ? 1 : 23) - (i % 2 === 0 ? sp * 0.4 : -sp * 0.4));
      const sy = Math.floor(BASELINE_Y - 20 - sp);
      if (sy >= 1) {
        const a = Math.max(0, (dark ? 0.7 : 0.85) - sp / 12);
        if (!dark) {
          ctx.fillStyle = `rgba(92, 76, 62, ${a * 0.5})`;
          ctx.fillRect(sx, sy + 1, 2, 1);
        }
        ctx.fillStyle = dark ? `rgba(255, 240, 224, ${a})` : `rgba(255, 255, 255, ${a})`;
        ctx.fillRect(sx, sy, 2, 1);
      }
    }
    // Dust clouds bursting out from under the lifted wardrobe
    if (wardrobeYOffset <= -4 && stageElapsedMs < 1400) {
      const dp = Math.min(1, (stageElapsedMs - 600) / 800);
      for (let i = 0; i < 6; i += 1) {
        const dx = Math.floor(wardrobeX + 2 + i * 3 + (i < 3 ? -dp * 8 : dp * 8));
        const dy = Math.floor(BASELINE_Y - 1 - (i % 2) * 2 - dp * 3);
        ctx.fillStyle = dark
          ? `rgba(222, 206, 178, ${Math.max(0, 0.7 * (1 - dp))})`
          : `rgba(104, 78, 52, ${Math.max(0, 0.72 * (1 - dp))})`;
        ctx.fillRect(dx, dy, 2, 1);
      }
    }
  } else {
    drawGroundShadow(ctx, normalX + 2, 11, dark);
    drawSprite(ctx, DOSTOEVSKY_NORMAL, normalFrame, normalX + strainShake, BASELINE_Y, normalYOffset);

    // Pre-growth pulsing crimson vein cross while straining against the cabinet (Stage 2, 0..420ms)
    if (stage === 2 && stageElapsedMs < 420) {
      ctx.fillStyle = dark
        ? (Math.floor(elapsedMs / 80) % 2 === 0 ? '#ff3b5c' : '#ff94a6')
        : (Math.floor(elapsedMs / 80) % 2 === 0 ? '#cc1838' : '#f43f5e');
      ctx.fillRect(normalX + 12, BASELINE_Y - 19, 3, 1);
      ctx.fillRect(normalX + 13, BASELINE_Y - 20, 1, 3);
    }

    // Celebratory golden glints around the recovered pen in Stage 3
    if (stage === 3) {
      const tw = Math.floor(elapsedMs / 170) % 2;
      ctx.fillStyle = dark
        ? (tw === 0 ? '#ffe680' : '#8ef0bc')
        : (tw === 0 ? '#c97b0a' : '#1b7a4c');
      ctx.fillRect(normalX + 14, BASELINE_Y - 22, 1, 1);
      ctx.fillRect(normalX + 16, BASELINE_Y - 19, 1, 1);
      ctx.fillRect(normalX + 11, BASELINE_Y - 21, 1, 1);
    }

    // Stage 4: Warm golden literary sparks rising from desk as Dostoevsky keeps writing!
    if (stage === 4 && stageElapsedMs >= 900) {
      for (let i = 0; i < 6; i += 1) {
        const rise = (tSec * 7 + i * 3.1) % 18;
        const sx = Math.floor(72 + i * 5 + Math.sin(tSec * 2 + i) * 2);
        const sy = Math.floor(BASELINE_Y - 13 - rise);
        if (sy >= 2) {
          const a = Math.max(0.14, 0.82 * (1 - rise / 18));
          ctx.fillStyle = dark
            ? `rgba(255, 224, 126, ${a})`
            : `rgba(186, 114, 14, ${a})`;
          ctx.fillRect(sx, sy, i % 2 === 0 ? 2 : 1, 1);
        }
      }
    }
  }
}

function renderChekhovSeagullScene(
  ctx: CanvasRenderingContext2D,
  elapsedMs: number,
  stage: number,
  stageElapsedMs: number,
  dark: boolean,
): void {
  const tSec = elapsedMs / 1000;
  const inStudyAct4 = stage >= 4;

  if (!inStudyAct4) {
    // =========================================================================
    // Acts I–III (Stages 0..3): Sorin's Enchanted Moonlit Estate Lake (колдовское озеро)
    // =========================================================================
    // Soft twilight horizon haze (blends seamlessly without hard outer rectangle)
    ctx.fillStyle =
      stage === 3
        ? (dark ? 'rgba(148, 126, 98, 0.06)' : 'rgba(156, 134, 102, 0.1)')
        : (dark ? 'rgba(116, 152, 192, 0.06)' : 'rgba(116, 146, 182, 0.09)');
    ctx.fillRect(20, BASELINE_Y - 12, 240, 8);

    // Silver moon above the lake (with crisp soft rim in Light Mode so it gleams vividly)
    const moonAlpha = stage <= 1 ? 0.96 : 0.62;
    if (!dark) {
      ctx.fillStyle = `rgba(68, 98, 130, ${stage <= 1 ? 0.28 : 0.2})`;
      ctx.fillRect(228, 4, 9, 7);
    }
    ctx.fillStyle = dark ? `rgba(238, 244, 252, ${moonAlpha})` : `rgba(255, 255, 255, ${moonAlpha})`;
    ctx.fillRect(230, 5, 5, 5);
    ctx.fillRect(231, 4, 3, 7);
    ctx.fillRect(229, 6, 7, 3);
    if (stage >= 2) {
      // Drifting somber cloud band partially crossing the moon
      ctx.fillStyle = dark ? 'rgba(34, 44, 56, 0.65)' : 'rgba(84, 102, 122, 0.58)';
      ctx.fillRect(222, 8, 18, 2);
      ctx.fillRect(226, 7, 11, 2);
    }

    // Shimmering lake water on right half (x=140..280) with lively animated moonlight ripples
    ctx.fillStyle = dark ? 'rgba(66, 98, 128, 0.36)' : 'rgba(62, 102, 140, 0.54)';
    ctx.fillRect(140, BASELINE_Y - 3, 140, 4);
    for (let r = 0; r < 6; r += 1) {
      const shift = Math.floor(Math.sin(tSec * 3.6 + r * 1.3) * 4);
      ctx.fillStyle = dark
        ? `rgba(226, 238, 250, ${stage <= 1 ? 0.56 : 0.28})`
        : `rgba(255, 255, 255, ${stage <= 1 ? 0.92 : 0.55})`;
      ctx.fillRect(222 + shift + (r % 2) * 4, BASELINE_Y - 3 + (r % 3), 10 - r, 1);
    }

    // Shoreline white birches & lakeside wooden bench
    for (const bx of [16, 82, 132]) {
      ctx.fillStyle = dark ? 'rgba(198, 210, 222, 0.34)' : 'rgba(244, 248, 252, 0.88)';
      ctx.fillRect(bx, 6, 3, BASELINE_Y - 6);
      ctx.fillStyle = dark ? 'rgba(26, 32, 38, 0.5)' : 'rgba(42, 52, 62, 0.72)';
      ctx.fillRect(bx, 12, 2, 1);
      ctx.fillRect(bx + 1, 19, 2, 1);
      ctx.fillRect(bx, 26, 2, 1);
    }

    // Makeshift lakeside open-air stage frame (эстрада, x=170..216)
    ctx.fillStyle = dark ? '#4a3d34' : '#5e4b3c';
    ctx.fillRect(170, 9, 2, BASELINE_Y - 9);
    ctx.fillRect(214, 9, 2, BASELINE_Y - 9);
    ctx.fillRect(168, 8, 50, 2);
    ctx.fillRect(168, BASELINE_Y - 4, 50, 2);
    // Stage curtains: bright & open in Act I, tattered/drooping in Acts II–III
    ctx.fillStyle = stage <= 1
      ? (dark ? 'rgba(218, 224, 232, 0.42)' : 'rgba(255, 255, 255, 0.72)')
      : (dark ? 'rgba(122, 132, 144, 0.25)' : 'rgba(84, 96, 110, 0.48)');
    ctx.fillRect(172, 10, 5, stage <= 1 ? 22 : 15);
    ctx.fillRect(209, 10, 5, stage <= 1 ? 22 : 12);
    if (stage === 1) {
      // Glowing little lakeside footlights during Konstantin's Act I premiere
      const footFlick = Math.floor(elapsedMs / 180) % 2;
      ctx.fillStyle = dark
        ? (footFlick === 0 ? '#ffe594' : '#ffd166')
        : (footFlick === 0 ? '#e58e0e' : '#ffb82e');
      for (const fx of [178, 188, 198, 206]) {
        ctx.fillRect(fx, BASELINE_Y - 5, 2, 1);
      }
    }

    // Gliding white seagulls sweeping broadly over the moonlit lake in Stages 0..1 + Nina gracefully performing on Act I stage!
    if (stage <= 1) {
      const gx = Math.floor(136 + ((tSec * 30) % 134));
      const gy = Math.floor(10 + Math.sin(tSec * 3.6) * 4);
      const wing = Math.floor(elapsedMs / 160) % 2;
      drawSeagullGlyph(ctx, gx, gy, wing === 0, dark);
      const gx2 = Math.floor(142 + (((tSec * 24) + 68) % 128));
      const gy2 = Math.floor(15 + Math.cos(tSec * 3.1) * 3);
      drawSeagullGlyph(ctx, gx2, gy2, wing === 1, dark);

      // Beloved Nina (NINA_SPRITE) reciting Konstantin's symbolist play right on the lakeside stage!
      const ninaBob = Math.floor(elapsedMs / (stage === 1 ? 360 : 540)) % 2 === 0 ? -1 : 0;
      drawSprite(ctx, NINA_SPRITE, 0, 186, BASELINE_Y - 4, ninaBob);
    }

    // Stage 2 (Act II): FULL shooting sequence! Aim rifle -> gunshot flash & smoke -> seagull shot down & flutters to Nina's feet!
    if (stage === 2) {
      const aimEnd = 380;
      const shotEnd = 540;
      const fallEnd = 1120;

      // Beloved Nina (NINA_SPRITE) stands on shore; gasps in shock as seagull drops, then turns sorrowfully away
      const ninaX = stageElapsedMs < fallEnd
        ? 188
        : 188 + easeOutCubic((stageElapsedMs - fallEnd) / 950) * 16;
      const ninaFrame = stageElapsedMs < 560 ? 0 : stageElapsedMs < fallEnd ? 1 : 2;
      drawGroundShadow(ctx, ninaX + 2, 10, dark);
      drawSprite(ctx, NINA_SPRITE, ninaFrame, ninaX, BASELINE_Y, 0);

      // Distant dark silhouette of Trigorin waiting further down the shore
      ctx.fillStyle = dark ? 'rgba(84, 96, 110, 0.5)' : 'rgba(46, 56, 68, 0.68)';
      ctx.fillRect(244, BASELINE_Y - 14, 5, 14);
      ctx.fillRect(245, BASELINE_Y - 17, 3, 3);

      // Seagull trajectory: flying overhead (0..540ms) -> shot & fluttering downward shedding feathers (540..1120ms) -> fallen at Nina's feet!
      if (stageElapsedMs < aimEnd) {
        const flyX = Math.floor(136 + (stageElapsedMs / aimEnd) * 24);
        const flyY = 9;
        drawSeagullGlyph(ctx, flyX, flyY, Math.floor(elapsedMs / 160) % 2 === 0, dark);
      } else if (stageElapsedMs < shotEnd) {
        // Impact flash & curling rifle smoke right at barrel tip!
        ctx.fillStyle = dark ? '#fff4b0' : '#ffaa22';
        ctx.fillRect(123, BASELINE_Y - 22, 4, 3);
        ctx.fillStyle = dark ? '#ff8a36' : '#e05310';
        ctx.fillRect(124, BASELINE_Y - 23, 2, 5);
        // Startled seagull hit midair
        drawSeagullGlyph(ctx, 160, 10, true, dark);
      } else if (stageElapsedMs < fallEnd) {
        const fp = (stageElapsedMs - shotEnd) / (fallEnd - shotEnd);
        const gx = Math.floor(160 + fp * 10);
        const gy = Math.floor(10 + fp * fp * (BASELINE_Y - 12));
        const wing = Math.floor(elapsedMs / 95) % 2 === 0;
        drawSeagullGlyph(ctx, gx, gy, wing, dark);
        // Drifting gunsmoke near barrel & shedding white feathers along the fall path!
        const smAlpha = Math.max(0, 0.65 * (1 - fp));
        ctx.fillStyle = dark ? `rgba(220, 228, 236, ${smAlpha})` : `rgba(62, 74, 88, ${smAlpha})`;
        ctx.fillRect(Math.floor(124 + fp * 10), Math.floor(BASELINE_Y - 22 - fp * 6), 3, 2);
        for (let f = 0; f < 3; f += 1) {
          const fx = Math.floor(158 + f * 5 + Math.sin(fp * 8 + f) * 2);
          const fy = Math.floor(13 + fp * 14 + f * 3);
          if (!dark) {
            ctx.fillStyle = 'rgba(54, 70, 88, 0.5)';
            ctx.fillRect(fx, fy + 1, 2, 1);
          }
          ctx.fillStyle = '#ffffff';
          ctx.fillRect(fx, fy, 2, 1);
        }
      } else {
        // Fallen white seagull resting at Nina's feet with drifting feather
        if (!dark) {
          ctx.fillStyle = 'rgba(54, 70, 88, 0.58)';
          ctx.fillRect(166, BASELINE_Y, 8, 1);
        }
        ctx.fillStyle = '#ffffff';
        ctx.fillRect(168, BASELINE_Y - 2, 5, 2);
        ctx.fillRect(166, BASELINE_Y - 1, 2, 1);
        ctx.fillStyle = '#c88b24';
        ctx.fillRect(173, BASELINE_Y - 1, 1, 1);
        const fRise = (tSec * 2.8) % 8;
        const fx = Math.floor(170 + Math.sin(tSec * 3) * 2);
        const fy = Math.floor(BASELINE_Y - 4 - fRise);
        if (!dark) {
          ctx.fillStyle = 'rgba(54, 70, 88, 0.5)';
          ctx.fillRect(fx, fy + 1, 2, 1);
        }
        ctx.fillStyle = dark ? 'rgba(244, 248, 252, 0.72)' : 'rgba(255, 255, 255, 0.95)';
        ctx.fillRect(fx, fy, 2, 1);
      }
    }

    // Stage 3 (Act III): Autumn leaves, clearly recognizable female Nina stepping away & aristocratic Arkadina!
    if (stage === 3) {
      for (let i = 0; i < 10; i += 1) {
        const s = SNOW_SEEDS[i];
        const lx = Math.floor(((s.x - tSec * 12) % HORIZON_W + HORIZON_W) % HORIZON_W);
        const ly = Math.floor((s.y + tSec * 6) % (BASELINE_Y - 2));
        ctx.fillStyle = dark
          ? (i % 2 === 0 ? 'rgba(218, 168, 72, 0.7)' : 'rgba(186, 116, 56, 0.62)')
          : (i % 2 === 0 ? 'rgba(184, 104, 18, 0.85)' : 'rgba(156, 63, 24, 0.82)');
        ctx.fillRect(lx, ly, 2, 1);
      }
      // Beloved Nina (NINA_SPRITE — unmistakable flowing hair, pink ribbon & ivory-rose long dress) stepping gently away!
      const driftP = easeOutCubic(stageElapsedMs / 1100);
      const ninaX = 148 + driftP * 18;
      drawGroundShadow(ctx, ninaX + 2, 10, dark);
      drawSprite(ctx, NINA_SPRITE, 2, ninaX, BASELINE_Y, 0);

      // Aristocratic actress mother Arkadina (ARKADINA_SPRITE — feathered updo, burgundy velvet gown & folding fan)
      const arkFrame = Math.floor(elapsedMs / 900) % 2;
      drawGroundShadow(ctx, 224, 11, dark);
      drawSprite(ctx, ARKADINA_SPRITE, arkFrame, 222, BASELINE_Y, 0);
    }

    // Draw Konstantin Treplev for Stages 0..3
    let trepX = 96;
    let trepFrame = 0;
    if (stage === 1) {
      trepX = 112;
      trepFrame = Math.floor(elapsedMs / 550) % 2 === 0 ? 1 : 0;
    } else if (stage === 2) {
      if (stageElapsedMs < 560) {
        trepX = 110 - (stageElapsedMs >= 380 && stageElapsedMs < 480 ? 1 : 0); // subtle rifle recoil!
        trepFrame = 6; // Aiming hunting rifle diagonally skyward at the seagull!
      } else if (stageElapsedMs < 1120) {
        trepX = 110;
        trepFrame = 2; // Lowers rifle watching the seagull fall
      } else {
        const walkP = easeOutCubic((stageElapsedMs - 1120) / 720);
        trepX = 110 + walkP * 32; // -> 142 walking quietly to the fallen seagull
        trepFrame = 2;
      }
    } else if (stage === 3) {
      trepX = 112;
      trepFrame = 3; // White temple bandage + longing outstretched hand toward Nina!
    }
    const idleBob = stage === 0 && elapsedMs % 1200 > 600 ? -1 : 0;
    drawGroundShadow(ctx, trepX + 2, 10, dark);
    drawSprite(ctx, TREPLEV_SPRITE, trepFrame, trepX, BASELINE_Y, idleBob);
  } else {
    // =========================================================================
    // Act IV (Stages 4..5): Stormy Autumn Night in Konstantin's Study (Two Years Later)
    // =========================================================================
    // Subtle study floorboard hairline & faint molding (blends seamlessly without hard outer box)
    ctx.fillStyle = dark ? 'rgba(72, 82, 94, 0.34)' : 'rgba(98, 108, 118, 0.22)';
    ctx.fillRect(10, BASELINE_Y - 1, 260, 2);
    ctx.fillStyle = dark ? 'rgba(92, 106, 122, 0.12)' : 'rgba(96, 110, 124, 0.14)';
    ctx.fillRect(14, BASELINE_Y - 6, 252, 1);

    // Tall rain-lashed mullioned window (x=182..236) showing stormy night sky
    ctx.fillStyle = dark ? '#2a323c' : '#4a5868';
    ctx.fillRect(182, 4, 52, 22);
    ctx.fillStyle = dark ? '#0d1520' : '#26384c';
    ctx.fillRect(184, 6, 23, 8);
    ctx.fillRect(209, 6, 23, 8);
    ctx.fillRect(184, 16, 23, 8);
    ctx.fillRect(209, 16, 23, 8);
    // Slanted storm rain streaks outside the window
    ctx.fillStyle = dark ? 'rgba(186, 212, 236, 0.48)' : 'rgba(214, 232, 250, 0.68)';
    for (let i = 0; i < 10; i += 1) {
      const rx = 186 + ((i * 7 + Math.floor(tSec * 20)) % 44);
      const ry = 7 + ((i * 5 + Math.floor(tSec * 28)) % 15);
      if (rx !== 207 && rx !== 208 && ry !== 14 && ry !== 15) {
        ctx.fillRect(rx, ry, 1, 2);
      }
    }

    // Dim shadowed side-room doorway alcove on far right (x=248..272)
    ctx.fillStyle = dark ? '#090c10' : '#232c36';
    ctx.fillRect(248, 6, 20, BASELINE_Y - 6);
    ctx.fillStyle = dark ? '#343c46' : '#4c5a68';
    ctx.fillRect(247, 5, 22, 1);
    ctx.fillRect(247, 5, 1, BASELINE_Y - 5);
    ctx.fillRect(268, 5, 1, BASELINE_Y - 5);

    // Study writing desk (x=114..152) with green shaded lamp
    ctx.fillStyle = dark ? '#3d2c20' : '#5e4330';
    ctx.fillRect(114, BASELINE_Y - 10, 38, 2);
    ctx.fillRect(116, BASELINE_Y - 8, 3, 8);
    ctx.fillRect(147, BASELINE_Y - 8, 3, 8);
    // Green desk lamp
    ctx.fillStyle = dark ? '#c89b44' : '#b27d1c';
    ctx.fillRect(140, BASELINE_Y - 16, 2, 6);
    ctx.fillStyle = dark ? '#2d7d57' : '#1b7348';
    ctx.fillRect(137, BASELINE_Y - 19, 8, 3);
    ctx.fillStyle = dark ? '#fff1b5' : '#ffd54a';
    ctx.fillRect(140, BASELINE_Y - 16, 2, 1);
    // Lonely amber lamp glow (flickers briefly at gunshot!)
    const lampDip = stage === 5 && stageElapsedMs >= 940 && stageElapsedMs < 1180 ? 0.06 : (dark ? 0.13 : 0.28);
    ctx.fillStyle = dark ? `rgba(255, 222, 140, ${lampDip})` : `rgba(246, 190, 56, ${lampDip})`;
    ctx.fillRect(110, BASELINE_Y - 16, 44, 16);

    // Scattered torn white manuscript scraps lying around desk floor (crisp shadow edge in Light Mode)
    const scraps = [
      [104, BASELINE_Y - 1], [110, BASELINE_Y - 2], [118, BASELINE_Y - 1],
      [126, BASELINE_Y - 2], [134, BASELINE_Y - 1], [142, BASELINE_Y - 2],
      [152, BASELINE_Y - 1], [122, BASELINE_Y - 11],
    ];
    for (const [sx, sy] of scraps) {
      if (!dark) {
        ctx.fillStyle = 'rgba(54, 68, 84, 0.55)';
        ctx.fillRect(sx, sy + 1, 3, 1);
      }
      ctx.fillStyle = dark ? '#e8e4da' : '#ffffff';
      ctx.fillRect(sx, sy, 3, 1);
    }

    if (stage === 4) {
      // Stage 4: Nina departs quietly into the stormy night (0..700ms); Konstantin tears manuscripts in animated two-hand motion!
      if (stageElapsedMs < 720) {
        const leaveP = easeOutCubic(stageElapsedMs / 720);
        const nx = 212 + leaveP * 38;
        ctx.save();
        ctx.globalAlpha = Math.max(0, 1 - leaveP);
        drawSprite(ctx, NINA_SPRITE, 2, nx, BASELINE_Y, 0);
        ctx.restore();
      }
      const trepX = 96;
      const tearFrame = Math.floor(elapsedMs / 260) % 2 === 0 ? 4 : 7;
      drawGroundShadow(ctx, trepX + 2, 10, dark);
      drawSprite(ctx, TREPLEV_SPRITE, tearFrame, trepX, BASELINE_Y, 0);

      for (let i = 0; i < 6; i += 1) {
        const fall = (tSec * 9 + i * 2.5) % 13;
        const px = Math.floor(109 + (i % 3) * 4 + Math.sin(tSec * 3.2 + i) * 2.2);
        const py = Math.floor(BASELINE_Y - 14 + fall);
        const a = Math.max(0.25, 1 - fall / 14);
        if (!dark) {
          ctx.fillStyle = `rgba(54, 68, 84, ${a * 0.5})`;
          ctx.fillRect(px, py + 1, 2, 1);
        }
        ctx.fillStyle = dark ? `rgba(238, 234, 224, ${a})` : `rgba(255, 255, 255, ${a})`;
        ctx.fillRect(px, py, 2, 1);
      }
    } else {
      // Stage 5: Final quiet Chekhovian exit — steps toward dim doorway -> brief flash -> white seagull rises
      const walkP = easeOutCubic(stageElapsedMs / 720);
      const trepX = 96 + walkP * 138; // -> 234 (right by shadowed alcove)
      const shotFlash = stageElapsedMs >= 940 && stageElapsedMs < 1120;
      const postShot = stageElapsedMs >= 1120;
      const trepAlpha = !postShot ? 1 : Math.max(0, 1 - (stageElapsedMs - 1120) / 380);

      if (trepAlpha > 0.04) {
        ctx.save();
        ctx.globalAlpha = trepAlpha;
        drawGroundShadow(ctx, trepX + 2, 10, dark);
        drawSprite(ctx, TREPLEV_SPRITE, walkP < 0.94 ? 0 : 5, trepX, BASELINE_Y, 0);
        ctx.restore();
      }

      // Brief sharp theatrical flash (180ms, zero gore!)
      if (shotFlash) {
        ctx.fillStyle = dark ? 'rgba(255, 246, 206, 0.85)' : 'rgba(255, 184, 48, 0.92)';
        ctx.fillRect(243, BASELINE_Y - 18, 6, 4);
        ctx.fillStyle = dark ? 'rgba(255, 255, 255, 0.16)' : 'rgba(255, 240, 186, 0.34)';
        ctx.fillRect(0, 0, HORIZON_W, HORIZON_H);
      }

      // Quiet pale gunsmoke wisp curling up from shadowed doorway & luminous white seagull rising outside the window
      if (postShot) {
        const sp = Math.min(1, (stageElapsedMs - 1120) / 2600);
        if (sp < 1) {
          for (let i = 0; i < 5; i += 1) {
            const sx = Math.floor(245 + Math.sin(tSec * 2 + i) * 2 + i);
            const sy = Math.floor(BASELINE_Y - 16 - sp * (8 + i * 2));
            ctx.fillStyle = dark
              ? `rgba(216, 224, 234, ${Math.max(0, 0.55 * (1 - sp))})`
              : `rgba(54, 68, 84, ${Math.max(0, 0.65 * (1 - sp))})`;
            ctx.fillRect(sx, sy, 2, 2);
          }
        }
        // Luminous white seagull gliding upward across the dark stormy window night
        const gSec = (stageElapsedMs - 1120) / 1000;
        const gx = Math.floor(188 + ((gSec * 12) % 40));
        const gy = Math.floor(18 - Math.min(10, gSec * 3.2) + Math.sin(gSec * 4) * 1.2);
        const wing = Math.floor(elapsedMs / 180) % 2;
        if (gx >= 185 && gx <= 230 && gy >= 7 && gy <= 23) {
          drawSeagullGlyph(ctx, gx, gy, wing === 0, dark, true);
        }
      }
    }
  }
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

function readDocumentDark(): boolean {
  if (typeof document === 'undefined') return false;
  const root = document.documentElement;
  if (root.dataset.theme === 'light') return false;
  if (root.dataset.theme === 'dark') return true;
  return root.classList.contains('dark');
}

export const HorizonPixelFrieze: React.FC = () => {
  const [sceneId, setSceneId] = useState<HorizonSceneId>(() =>
    getHorizonScene(preferences.getItem(HORIZON_SCENE_STORAGE_KEY)).id,
  );
  const [stage, setStage] = useState(0);
  const [isDark, setIsDark] = useState(readDocumentDark);

  const scene = getHorizonScene(sceneId);
  const activeDialogue = scene.dialogues[stage] ?? null;

  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const darkRef = useRef(isDark);
  darkRef.current = isDark;
  const stageRef = useRef(stage);
  stageRef.current = stage;
  const stageStartRef = useRef<number>(performance.now());
  const troikaMotionRef = useRef<TroikaMotionState>({
    dist: 150,
    postDist: 0,
    midDist: 0,
    farDist: 0,
    gaitPhase: 0,
  });
  const renderOnceRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    if (typeof document === 'undefined' || typeof MutationObserver === 'undefined') return;
    const root = document.documentElement;
    const sync = () => setIsDark(readDocumentDark());
    sync();
    const obs = new MutationObserver(sync);
    obs.observe(root, { attributes: true, attributeFilter: ['class', 'data-theme'] });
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
      drawLightBackdropPlate(ctx, scene.id, curStage, dark);

      ctx.save();
      ctx.translate(0, HORIZON_Y_PAD);
      if (scene.id === 'catherine_salute') {
        renderCatherineScene(ctx, elapsedMs, curStage, stageElapsedMs, dark);
      } else if (scene.id === 'onegin_duel') {
        renderOneginDuelScene(ctx, elapsedMs, curStage, stageElapsedMs, dark);
      } else if (scene.id === 'tsoi_igla') {
        renderTsoiIglaScene(ctx, elapsedMs, curStage, stageElapsedMs, dark);
      } else if (scene.id === 'crime_punishment') {
        renderCrimePunishmentScene(ctx, elapsedMs, curStage, stageElapsedMs, dark);
      } else if (scene.id === 'dostoevsky_study') {
        renderDostoevskyStudyScene(ctx, elapsedMs, curStage, stageElapsedMs, dark);
      } else if (scene.id === 'chekhov_seagull') {
        renderChekhovSeagullScene(ctx, elapsedMs, curStage, stageElapsedMs, dark);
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
      ctx.restore();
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
