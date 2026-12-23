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

  // Winter Palace St. George Hall fluted Baroque colonnade arches in subtle background
  const archFill = dark ? 'rgba(218, 206, 178, 0.08)' : 'rgba(92, 78, 56, 0.1)';
  const capFill = dark ? 'rgba(228, 186, 92, 0.22)' : 'rgba(176, 132, 46, 0.26)';
  for (const cx of [54, 96, 152, 266]) {
    ctx.fillStyle = archFill;
    ctx.fillRect(cx, 6, 5, BASELINE_Y - 6);
    ctx.fillStyle = capFill;
    ctx.fillRect(cx - 1, 5, 7, 2);
    ctx.fillRect(cx - 1, BASELINE_Y - 2, 7, 2);
  }
  // Subtle ceiling frieze molding
  ctx.fillStyle = dark ? 'rgba(216, 176, 86, 0.12)' : 'rgba(154, 118, 48, 0.16)';
  ctx.fillRect(46, 3, 228, 1);

  // Two sparkling Winter Palace crystal-and-gold chandeliers (x=76, x=212)
  const twinkle = Math.floor(elapsedMs / 180) % 2;
  for (const chX of [76, 212]) {
    ctx.fillStyle = '#b98b34';
    ctx.fillRect(chX, 0, 1, 5);
    ctx.fillRect(chX - 4, 5, 9, 1);
    ctx.fillRect(chX - 2, 6, 5, 1);
    // Tiny crystal droplets & flickering candle sparks
    ctx.fillStyle = dark ? 'rgba(235, 244, 255, 0.55)' : 'rgba(140, 156, 174, 0.55)';
    ctx.fillRect(chX - 3, 7, 1, 2);
    ctx.fillRect(chX, 7, 1, 2);
    ctx.fillRect(chX + 3, 7, 1, 2);
    ctx.fillStyle = twinkle === 0 ? '#fff3b0' : '#ffd166';
    ctx.fillRect(chX - 4, 4, 1, 1);
    ctx.fillRect(chX + 4, 4, 1, 1);
    ctx.fillStyle = dark ? 'rgba(255, 232, 158, 0.08)' : 'rgba(214, 168, 66, 0.11)';
    ctx.fillRect(chX - 8, 3, 17, 8);
  }

  // Imperial crimson-and-gold baldachin drapery behind the throne (x=4..42)
  ctx.fillStyle = dark ? 'rgba(116, 22, 32, 0.38)' : 'rgba(136, 28, 38, 0.2)';
  ctx.fillRect(6, 2, 30, BASELINE_Y - 2);
  ctx.fillStyle = dark ? 'rgba(224, 178, 76, 0.34)' : 'rgba(182, 134, 42, 0.36)';
  ctx.fillRect(6, 2, 30, 1);
  ctx.fillRect(6, 2, 1, BASELINE_Y - 2);
  ctx.fillRect(35, 2, 1, BASELINE_Y - 2);

  // Crimson imperial carpet leading from throne to guard formation
  ctx.fillStyle = dark ? 'rgba(140, 34, 42, 0.56)' : 'rgba(154, 42, 50, 0.36)';
  ctx.fillRect(10, BASELINE_Y, 256, 2);
  ctx.fillStyle = dark ? 'rgba(222, 174, 72, 0.5)' : 'rgba(190, 140, 42, 0.48)';
  ctx.fillRect(10, BASELINE_Y - 1, 256, 1);

  // Golden velvet stanchion rope beside throne dais
  ctx.fillStyle = '#c9932e';
  ctx.fillRect(42, BASELINE_Y - 8, 1, 8);
  ctx.fillRect(50, BASELINE_Y - 8, 1, 8);
  ctx.fillStyle = '#a82a34';
  ctx.fillRect(43, BASELINE_Y - 6, 7, 1);
  ctx.fillRect(45, BASELINE_Y - 5, 3, 1);

  // Subtle Winter Palace golden chandelier dust motes
  for (let i = 0; i < 12; i += 1) {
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

  // 18th-century Regimental Drummer (барабанщик) at x=108 beating a brisk roll during salute
  const drumX = 108 - Math.round(stepRatio * 3);
  const drumBeat = saluting ? Math.floor(elapsedMs / 95) % 2 : 0;
  drawGroundShadow(ctx, drumX, 8, dark);
  // Tricorne + head + green-red coat
  ctx.fillStyle = '#1c2020';
  ctx.fillRect(drumX + 1, BASELINE_Y - 16, 6, 2);
  ctx.fillStyle = '#f0d3be';
  ctx.fillRect(drumX + 2, BASELINE_Y - 14, 4, 3);
  ctx.fillStyle = '#1f543b';
  ctx.fillRect(drumX + 1, BASELINE_Y - 11, 6, 6);
  ctx.fillStyle = '#b53438';
  ctx.fillRect(drumX + 1, BASELINE_Y - 11, 1, 4);
  ctx.fillStyle = '#e8e4d8';
  ctx.fillRect(drumX + 2, BASELINE_Y - 5, 2, 3);
  ctx.fillRect(drumX + 5, BASELINE_Y - 5, 2, 3);
  ctx.fillStyle = '#1c2020';
  ctx.fillRect(drumX + 2, BASELINE_Y - 2, 2, 2);
  ctx.fillRect(drumX + 5, BASELINE_Y - 2, 2, 2);
  // Brass regimental snare drum strapped at waist + animated drumsticks
  ctx.fillStyle = '#d9a43e';
  ctx.fillRect(drumX - 3, BASELINE_Y - 9, 5, 4);
  ctx.fillStyle = '#f2ead8';
  ctx.fillRect(drumX - 3, BASELINE_Y - 9, 5, 1);
  ctx.fillStyle = '#8c222a';
  ctx.fillRect(drumX - 2, BASELINE_Y - 8, 1, 2);
  ctx.fillRect(drumX, BASELINE_Y - 8, 1, 2);
  // Drumsticks alternating rapidly when saluting
  ctx.fillStyle = '#e8d8b5';
  ctx.fillRect(drumX - 2, BASELINE_Y - 11 + drumBeat, 3, 1);
  ctx.fillRect(drumX, BASELINE_Y - 10 - drumBeat, 2, 1);

  // Center-right: Imperial 18th-century regimental flag-bearer
  const flagX = 136 - Math.round(stepRatio * 4);
  const wave = Math.floor(elapsedMs / 180) % 2;
  ctx.fillStyle = '#a87d36';
  ctx.fillRect(flagX + 2, 4, 1, BASELINE_Y - 4);
  ctx.fillStyle = '#f4d374';
  ctx.fillRect(flagX + 1, 2, 3, 2);
  const flagDrop = saluting ? 2 : 0;
  ctx.fillStyle = '#202226';
  ctx.fillRect(flagX + 3, 5 + flagDrop, 12, 2);
  ctx.fillRect(flagX + 15, 5 + flagDrop + wave, 6, 2);
  ctx.fillStyle = '#e5b54b';
  ctx.fillRect(flagX + 3, 7 + flagDrop, 12, 2);
  ctx.fillRect(flagX + 15, 7 + flagDrop + wave, 6, 2);
  // Miniature black eagle emblem on the gold stripe
  ctx.fillStyle = '#1b1d20';
  ctx.fillRect(flagX + 7, 7 + flagDrop, 3, 2);
  ctx.fillStyle = '#ebe7dc';
  ctx.fillRect(flagX + 3, 9 + flagDrop, 12, 2);
  ctx.fillRect(flagX + 15, 9 + flagDrop + wave, 6, 2);
  // Golden banner tassel
  ctx.fillStyle = '#f7d979';
  ctx.fillRect(flagX + 21, 9 + flagDrop + wave, 1, 2);

  drawGroundShadow(ctx, flagX - 2, 10, dark);
  drawSprite(ctx, GUARD_SOLDIER, 0, flagX - 5, BASELINE_Y, 0);

  // Right: 3 Imperial Guard soldiers (Preobrazhensky regiment)
  const soldierXs = [174, 206, 238];
  for (let i = 0; i < soldierXs.length; i += 1) {
    const sx = soldierXs[i] - Math.round(stepRatio * 6);
    const bob = !saluting && (elapsedMs + i * 240) % 1200 > 600 ? -1 : 0;
    drawGroundShadow(ctx, sx + 2, 10, dark);
    drawSprite(ctx, GUARD_SOLDIER, saluting ? 1 : 0, sx, BASELINE_Y, bob);
    // Crisp metallic glint along raised bayonet during «На караул!»
    if (saluting && stageElapsedMs > 220 && stageElapsedMs < 900) {
      const glintY = Math.floor(((stageElapsedMs - 220) / 680) * 6);
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(sx + 5, BASELINE_Y - 21 + glintY, 1, 1);
    }
  }

  // Celebratory golden salute sparks above soldiers during «Ура!»
  if (saluting && stageElapsedMs < 1300) {
    const p = stageElapsedMs / 1300;
    for (let i = 0; i < 14; i += 1) {
      const sx = Math.floor(154 + i * 8 + Math.sin(p * 6 + i) * 3);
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
  const pineColor = dark ? 'rgba(66, 94, 88, 0.34)' : 'rgba(72, 98, 92, 0.28)';
  for (const px of [26, 94, 158, 224]) {
    ctx.fillStyle = pineColor;
    ctx.fillRect(px, BASELINE_Y - 14, 2, 14);
    ctx.fillRect(px - 2, BASELINE_Y - 11, 6, 2);
    ctx.fillRect(px - 3, BASELINE_Y - 8, 8, 2);
    ctx.fillRect(px - 4, BASELINE_Y - 5, 10, 2);
    // Snow dusted on pine tips
    ctx.fillStyle = dark ? 'rgba(225, 238, 250, 0.26)' : 'rgba(255, 255, 255, 0.55)';
    ctx.fillRect(px - 1, BASELINE_Y - 12, 4, 1);
    ctx.fillRect(px - 2, BASELINE_Y - 9, 6, 1);
  }

  // White-barked Russian birches (берёзы) with horizontal black bark flecks
  for (const bx of [14, 110, 198]) {
    ctx.fillStyle = dark ? 'rgba(212, 222, 230, 0.32)' : 'rgba(130, 140, 148, 0.32)';
    ctx.fillRect(bx, 5, 3, BASELINE_Y - 5);
    ctx.fillStyle = dark ? 'rgba(24, 30, 34, 0.55)' : 'rgba(42, 48, 54, 0.45)';
    ctx.fillRect(bx, 11, 2, 1);
    ctx.fillRect(bx + 1, 17, 2, 1);
    ctx.fillRect(bx, 24, 2, 1);
    ctx.fillStyle = dark ? 'rgba(200, 214, 226, 0.24)' : 'rgba(110, 124, 136, 0.25)';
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

  // Zaretsky (the second) in center-background waving handkerchief at stage >= 1
  ctx.fillStyle = dark ? '#3c4650' : '#586470';
  ctx.fillRect(136, BASELINE_Y - 13, 5, 13);
  ctx.fillStyle = '#e8ceb8';
  ctx.fillRect(137, BASELINE_Y - 16, 3, 3);
  ctx.fillStyle = '#252a30';
  ctx.fillRect(136, BASELINE_Y - 18, 5, 2);
  if (stage === 1 && stageElapsedMs < 1400) {
    const waveY = Math.floor(elapsedMs / 140) % 2;
    ctx.fillStyle = '#f5f2ea';
    ctx.fillRect(141, BASELINE_Y - 16 - waveY, 3, 2);
  }

  // Compute positions with smooth walking interpolation
  let oneginX = 36;
  let lenskyX = 224;
  let oneginFrame = 0;
  let lenskyFrame = 0;

  if (stage === 1) {
    const walkP = easeOutCubic(stageElapsedMs / 1000);
    oneginX = 36 + walkP * 48;
    lenskyX = 224 - walkP * 44;
    const stride = walkP < 0.98 && Math.floor(elapsedMs / 150) % 2 === 1 ? 1 : 0;
    oneginFrame = stride;
    lenskyFrame = stride;
  } else if (stage === 2) {
    oneginX = 84;
    lenskyX = 180;
    oneginFrame = 2;
    lenskyFrame = stageElapsedMs > 260 ? 2 : 0;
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
  drawSprite(ctx, ONEGIN_DUELIST, oneginFrame, oneginX, BASELINE_Y, 0);

  drawGroundShadow(ctx, lenskyX + 3, 11, dark);
  drawSprite(ctx, LENSKY_DUELIST, lenskyFrame, lenskyX, BASELINE_Y, 0);

  // Subtle freezing morning breath mist before the shot
  if (stage < 2) {
    const breathCycle = (tSec * 2.2) % 3;
    if (breathCycle < 1.4) {
      const alpha = (1 - breathCycle / 1.4) * 0.38;
      ctx.fillStyle = dark ? `rgba(224, 238, 250, ${alpha})` : `rgba(116, 132, 148, ${alpha})`;
      ctx.fillRect(Math.round(oneginX + 10 + breathCycle * 2), BASELINE_Y - 15, 2, 1);
      ctx.fillRect(Math.round(lenskyX + 2 - breathCycle * 2), BASELINE_Y - 15, 2, 1);
    }
  }

  // Muzzle flash & drifting pixel gunpowder smoke on Stage 2
  if (stage === 2) {
    if (stageElapsedMs < 180) {
      ctx.fillStyle = '#fff5b8';
      ctx.fillRect(oneginX + 15, BASELINE_Y - 13, 5, 3);
      ctx.fillStyle = '#ff9a3c';
      ctx.fillRect(oneginX + 16, BASELINE_Y - 14, 3, 5);
    }
    if (stageElapsedMs < 2600) {
      const sp = stageElapsedMs / 2600;
      for (let i = 0; i < 10; i += 1) {
        const sx = Math.floor(oneginX + 16 + sp * (24 + i * 7));
        const sy = Math.floor(BASELINE_Y - 13 - sp * (6 + (i % 3) * 3) + Math.sin(i * 1.4) * 2);
        const alpha = Math.max(0, (1 - sp) * 0.68);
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

  // Distant 1988 Alma-Ata Soviet apartment block silhouettes (панелька) with warm lit windows
  const bldgColor = dark ? 'rgba(30, 38, 46, 0.58)' : 'rgba(116, 126, 138, 0.16)';
  ctx.fillStyle = bldgColor;
  ctx.fillRect(36, 12, 34, BASELINE_Y - 12);
  ctx.fillRect(156, 14, 42, BASELINE_Y - 14);
  ctx.fillRect(204, 18, 28, BASELINE_Y - 18);
  // Tiny warm yellow apartment windows glowing in the snow
  const litWindows = [
    [42, 16], [52, 16], [60, 21], [44, 25],
    [162, 18], [174, 18], [186, 22], [166, 26],
    [212, 22], [222, 26],
  ];
  for (let i = 0; i < litWindows.length; i += 1) {
    const [wx, wy] = litWindows[i];
    ctx.fillStyle = i % 3 === 0
      ? (dark ? 'rgba(255, 216, 132, 0.34)' : 'rgba(202, 152, 62, 0.26)')
      : (dark ? 'rgba(220, 234, 246, 0.2)' : 'rgba(118, 136, 154, 0.2)');
    ctx.fillRect(wx, wy, 3, 2);
  }

  // Snow-dusted bare park trees & low cast-iron alley fence
  ctx.fillStyle = dark ? 'rgba(66, 78, 88, 0.38)' : 'rgba(92, 102, 114, 0.28)';
  ctx.fillRect(0, BASELINE_Y - 5, HORIZON_W, 1);
  for (let fx = 6; fx < HORIZON_W; fx += 14) {
    ctx.fillRect(fx, BASELINE_Y - 5, 1, 5);
  }
  for (const tx of [12, 92, 200]) {
    ctx.fillStyle = dark ? 'rgba(54, 62, 70, 0.5)' : 'rgba(84, 92, 102, 0.34)';
    ctx.fillRect(tx, 10, 2, BASELINE_Y - 10);
    ctx.fillRect(tx - 4, 14, 4, 1);
    ctx.fillRect(tx + 2, 12, 5, 1);
    ctx.fillRect(tx - 3, 19, 3, 1);
    // Snow resting on bare branches
    ctx.fillStyle = dark ? 'rgba(220, 234, 246, 0.35)' : 'rgba(248, 252, 255, 0.65)';
    ctx.fillRect(tx - 4, 13, 4, 1);
    ctx.fillRect(tx + 2, 11, 5, 1);
  }

  // Snow-capped Soviet wooden park bench under middle streetlamp (x=108..126)
  ctx.fillStyle = dark ? '#3e3530' : '#73655b';
  ctx.fillRect(108, BASELINE_Y - 7, 18, 2);
  ctx.fillRect(108, BASELINE_Y - 4, 18, 1);
  ctx.fillStyle = dark ? '#252a30' : '#4e565e';
  ctx.fillRect(110, BASELINE_Y - 6, 1, 6);
  ctx.fillRect(123, BASELINE_Y - 6, 1, 6);
  // Crisp snow cap on bench backrest & seat
  ctx.fillStyle = dark ? 'rgba(226, 238, 248, 0.55)' : 'rgba(248, 252, 255, 0.85)';
  ctx.fillRect(108, BASELINE_Y - 8, 18, 1);
  ctx.fillRect(109, BASELINE_Y - 5, 16, 1);

  // 3 vintage gooseneck Alma-Ata snowy night alley streetlamps with layered light cones
  for (const lx of [26, 140, 250]) {
    ctx.fillStyle = dark ? '#3c454f' : '#727d87';
    ctx.fillRect(lx, 7, 2, BASELINE_Y - 7);
    ctx.fillRect(lx - 1, 5, 5, 2);
    ctx.fillRect(lx + 2, 6, 2, 1);
    ctx.fillStyle = '#fff2be';
    ctx.fillRect(lx + 1, 7, 4, 2);
    // Soft widening streetlamp light cone
    ctx.fillStyle = dark ? 'rgba(255, 234, 174, 0.08)' : 'rgba(220, 178, 84, 0.14)';
    ctx.fillRect(lx - 6, 9, 18, BASELINE_Y - 9);
    ctx.fillStyle = dark ? 'rgba(255, 242, 196, 0.12)' : 'rgba(220, 178, 84, 0.12)';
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

  // Draw Viktor Tsoi
  const tsoiBob = stage === 0 && elapsedMs % 1100 > 550 ? -1 : 0;
  drawGroundShadow(ctx, tsoiX + 2, 10, dark);
  drawSprite(ctx, VIKTOR_TSOI, tsoiFrame, tsoiX, BASELINE_Y, tsoiBob);

  // Freezing winter breath mist when Tsoi waits quietly at Stage 0..1
  if (stage <= 1) {
    const bc = (tSec * 2.1) % 3.2;
    if (bc < 1.3) {
      const alpha = (1 - bc / 1.3) * 0.42;
      ctx.fillStyle = dark ? `rgba(224, 238, 250, ${alpha})` : `rgba(116, 132, 148, ${alpha})`;
      ctx.fillRect(Math.round(tsoiX + 10 + bc * 2), BASELINE_Y - 17, 2, 1);
    }
  }

  // Warm lighter glow illuminating both coats & nearby snowflakes on Stage 2
  if (stage === 2 && tsoiFrame === 1) {
    const flick = Math.floor(elapsedMs / 95) % 2;
    ctx.fillStyle = `rgba(255, 178, 72, ${flick === 0 ? 0.28 : 0.18})`;
    ctx.fillRect(tsoiX + 7, BASELINE_Y - 22, 14, 11);
    ctx.fillStyle = `rgba(255, 224, 132, ${flick === 0 ? 0.24 : 0.14})`;
    ctx.fillRect(tsoiX + 10, BASELINE_Y - 20, 7, 7);
  }

  // Rising cigarette smoke + subtle stardust glints on boots («Звёздная пыль — на сапогах») on Stage 4
  if (stage === 4) {
    for (let i = 0; i < 5; i += 1) {
      const cy = (tSec * 8 + i * 3.2) % 15;
      const sx = Math.floor(tsoiX + 12 + Math.sin(tSec * 2.5 + i) * 1.8);
      const sy = Math.floor(BASELINE_Y - 18 - cy);
      const alpha = Math.max(0.1, 0.65 * (1 - cy / 15));
      ctx.fillStyle = dark ? `rgba(226, 234, 240, ${alpha})` : `rgba(104, 114, 122, ${alpha})`;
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
  const farColor = dark ? 'rgba(134, 152, 166, 0.16)' : 'rgba(96, 112, 126, 0.16)';
  ctx.fillStyle = farColor;
  const churchX = ((210 - farShift) % TROIKA_FAR_SPAN + TROIKA_FAR_SPAN) % TROIKA_FAR_SPAN - 16;
  ctx.fillRect(churchX, BASELINE_Y - 12, 12, 12);
  ctx.fillRect(churchX + 3, BASELINE_Y - 17, 6, 5);
  // Onion dome & tiny cross
  ctx.fillRect(churchX + 4, BASELINE_Y - 20, 4, 3);
  ctx.fillRect(churchX + 5, BASELINE_Y - 23, 2, 3);
  ctx.fillStyle = dark ? 'rgba(232, 198, 108, 0.28)' : 'rgba(182, 142, 48, 0.34)';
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
  ctx.fillStyle = dark ? 'rgba(168, 184, 198, 0.2)' : 'rgba(98, 114, 128, 0.22)';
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
  ctx.fillStyle = dark ? 'rgba(186, 206, 224, 0.16)' : 'rgba(116, 134, 152, 0.2)';
  ctx.fillRect(0, BASELINE_Y, HORIZON_W, 1);

  // 3) Foreground parallax: rushing Russian striped verst milestone posts (верстовой столб)
  const postOffset = Math.floor(motion.postDist);
  for (let px = HORIZON_W - postOffset; px > -12; px -= TROIKA_POST_SPAN) {
    ctx.fillStyle = dark ? 'rgba(210, 218, 224, 0.36)' : 'rgba(74, 84, 92, 0.38)';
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
  ctx.fillStyle = '#fff2a8';
  ctx.fillRect(sleighX + 24, BASELINE_Y - 8, 2, 2);
  ctx.fillStyle = dark ? 'rgba(255, 210, 110, 0.16)' : 'rgba(220, 168, 58, 0.18)';
  ctx.fillRect(sleighX + 25, BASELINE_Y - 10, 8, 6);

  // Steaming white frost breath from all 3 galloping horses' nostrils!
  const breath = Math.floor(elapsedMs / 170) % 2;
  ctx.fillStyle = dark ? 'rgba(232, 242, 250, 0.55)' : 'rgba(130, 146, 162, 0.45)';
  ctx.fillRect(horseWhiteX + 21 + breath, BASELINE_Y - 14, 2, 1);
  ctx.fillRect(horseChestnutX + 21 + (1 - breath), BASELINE_Y - 12, 2, 1);
  ctx.fillRect(horseBayX + 21 + breath, BASELINE_Y - 11, 2, 1);

  // Flying snow spray behind sleigh runners and all 3 horses' hooves
  for (let i = 0; i < (boosting ? 15 : 9); i += 1) {
    const sprayX = Math.floor(sleighX - 2 - (i * 4 + (elapsedMs / 35) % 10));
    const sprayY = Math.floor(BASELINE_Y - 2 - (i % 4) - (boosting ? 2 : 0));
    if (sprayX >= 0 && sprayX < HORIZON_W) {
      ctx.fillStyle = dark ? 'rgba(232, 240, 248, 0.7)' : 'rgba(116, 130, 144, 0.52)';
      ctx.fillRect(sprayX, sprayY, i % 3 === 0 ? 2 : 1, 1);
    }
  }

  // Golden speed wind-streaks & Valdai bell chime notes above the duga arch when boosting
  if (boosting) {
    const p = stageElapsedMs / 2200;
    ctx.fillStyle = `rgba(246, 210, 114, ${0.42 * boostFactor})`;
    ctx.fillRect(Math.max(0, sleighX - 18), BASELINE_Y - 14, 12, 1);
    ctx.fillRect(Math.max(0, sleighX - 24), BASELINE_Y - 9, 16, 1);
    for (let i = 0; i < 4; i += 1) {
      const bx = Math.floor(dugaX + 2 - i * 4);
      const by = Math.floor(dugaTopY - 2 - ((p * 18 + i * 4) % 9));
      if (bx >= 2 && bx < HORIZON_W - 2 && by >= 1) {
        ctx.fillStyle = '#f2c85b';
        ctx.fillRect(bx, by, 2, 1);
      }
    }
  }

  drawSnowLayer(ctx, tSec, dark, true, boosting ? 22 : 13);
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
