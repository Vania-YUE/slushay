import React, { useEffect, useRef } from 'react';
import type { LiteraryTheme, PixelSpriteSpec } from './literaryThemes';

export const PIXEL_STAGE_WIDTH = 136;
export const PIXEL_STAGE_HEIGHT = 48;
const BASELINE_Y = 39;

interface ParticleSeed {
  x: number;
  y: number;
  speed: number;
  drift: number;
  size: number;
  phase: number;
}

const SNOW_SEEDS: readonly ParticleSeed[] = [
  { x: 10, y: 3, speed: 9, drift: 2.2, size: 1, phase: 0.2 },
  { x: 24, y: 12, speed: 7, drift: 1.8, size: 2, phase: 1.4 },
  { x: 38, y: 5, speed: 11, drift: 2.6, size: 1, phase: 2.1 },
  { x: 52, y: 18, speed: 8, drift: 1.6, size: 1, phase: 0.9 },
  { x: 67, y: 2, speed: 10, drift: 2.4, size: 2, phase: 3.1 },
  { x: 82, y: 14, speed: 7.5, drift: 1.9, size: 1, phase: 4.0 },
  { x: 96, y: 6, speed: 9.5, drift: 2.1, size: 2, phase: 1.9 },
  { x: 110, y: 16, speed: 8.5, drift: 1.7, size: 1, phase: 2.8 },
  { x: 124, y: 8, speed: 10.5, drift: 2.5, size: 1, phase: 0.5 },
  { x: 46, y: 28, speed: 7.2, drift: 1.5, size: 1, phase: 3.7 },
  { x: 89, y: 25, speed: 8.2, drift: 2.0, size: 1, phase: 5.1 },
  { x: 16, y: 24, speed: 9.2, drift: 1.9, size: 1, phase: 4.4 },
];

const SPARK_SEEDS: readonly ParticleSeed[] = [
  { x: 18, y: 34, speed: 9, drift: 2.2, size: 1, phase: 0.3 },
  { x: 34, y: 26, speed: 11, drift: 1.9, size: 2, phase: 1.7 },
  { x: 49, y: 36, speed: 8, drift: 2.5, size: 1, phase: 2.5 },
  { x: 63, y: 20, speed: 10, drift: 1.6, size: 1, phase: 0.8 },
  { x: 77, y: 32, speed: 12, drift: 2.0, size: 2, phase: 3.3 },
  { x: 92, y: 24, speed: 9.5, drift: 2.3, size: 1, phase: 4.2 },
  { x: 108, y: 35, speed: 8.5, drift: 1.8, size: 2, phase: 1.1 },
  { x: 120, y: 27, speed: 10.5, drift: 2.1, size: 1, phase: 2.9 },
  { x: 42, y: 14, speed: 7.5, drift: 1.5, size: 1, phase: 5.0 },
  { x: 84, y: 15, speed: 8.8, drift: 1.7, size: 1, phase: 3.9 },
];

function drawSprite(
  ctx: CanvasRenderingContext2D,
  sprite: PixelSpriteSpec,
  elapsedMs: number,
): void {
  // Subtle 1px RPG breathing bob, staggered per sprite
  const bobPhase = (elapsedMs + sprite.phaseOffsetMs) % 920;
  const bobY = bobPhase > 460 ? -1 : 0;

  let frame = sprite.frameA;
  if (sprite.frameB && sprite.blinkIntervalMs && sprite.blinkIntervalMs > 0) {
    const t = (elapsedMs + sprite.phaseOffsetMs) % sprite.blinkIntervalMs;
    if (sprite.continuousAltFrame) {
      if (t > sprite.blinkIntervalMs * 0.5) frame = sprite.frameB;
    } else if (t > sprite.blinkIntervalMs - 140) {
      frame = sprite.frameB;
    }
  }

  const rows = frame.length;
  const cols = frame[0]?.length ?? 0;
  const baseTop = BASELINE_Y - rows + (sprite.yOffset ?? 0) + bobY;

  // Soft pixel ground shadow
  ctx.fillStyle = 'rgba(20, 48, 40, 0.13)';
  ctx.fillRect(sprite.x + 3, BASELINE_Y + 1, Math.max(8, cols - 6), 2);
  ctx.fillStyle = 'rgba(20, 48, 40, 0.08)';
  ctx.fillRect(sprite.x + 2, BASELINE_Y + 1, 1, 1);
  ctx.fillRect(sprite.x + cols - 3, BASELINE_Y + 1, 1, 1);

  for (let r = 0; r < rows; r += 1) {
    const line = frame[r];
    for (let c = 0; c < line.length; c += 1) {
      const ch = line[c];
      if (ch === '.') continue;
      const color = sprite.palette[ch];
      if (!color) continue;
      ctx.fillStyle = color;
      ctx.fillRect(sprite.x + c, baseTop + r, 1, 1);
    }
  }
}

function drawKeroseneLamp(ctx: CanvasRenderingContext2D, elapsedMs: number): void {
  // Placed right beside Dostoevsky's hand (x=76..81, resting near waist/lantern post)
  const lx = 78;
  const ly = 29;
  const flick = Math.floor(elapsedMs / 110) % 4;

  // Warm dithered glow halo
  const haloAlpha = flick % 2 === 0 ? 0.18 : 0.12;
  ctx.fillStyle = `rgba(244, 174, 58, ${haloAlpha})`;
  ctx.fillRect(lx - 3, ly - 5, 9, 9);
  ctx.fillStyle = `rgba(255, 214, 102, ${haloAlpha + 0.08})`;
  ctx.fillRect(lx - 1, ly - 3, 5, 5);

  // Brass lamp base & glass chimney
  ctx.fillStyle = '#755427';
  ctx.fillRect(lx, ly + 4, 3, 2);
  ctx.fillStyle = '#b5893d';
  ctx.fillRect(lx - 1, ly + 5, 5, 1);
  ctx.fillRect(lx, ly - 4, 3, 1);
  ctx.fillStyle = 'rgba(255, 248, 224, 0.55)';
  ctx.fillRect(lx - 1, ly - 3, 5, 6);

  // Flickering 16-bit flame
  const tipOffset = flick === 1 ? -1 : flick === 3 ? 1 : 0;
  ctx.fillStyle = '#e56f22';
  ctx.fillRect(lx, ly, 3, 3);
  ctx.fillRect(lx + 1 + tipOffset, ly - 2, 1, 2);
  ctx.fillStyle = '#ffd452';
  ctx.fillRect(lx + 1, ly, 1, 2);
  ctx.fillStyle = '#fff9d6';
  ctx.fillRect(lx + 1, ly + 1, 1, 1);

  // Tiny warm spark drifting above chimney
  const sparkY = ly - 5 - (Math.floor(elapsedMs / 180) % 5);
  ctx.fillStyle = 'rgba(235, 148, 42, 0.7)';
  ctx.fillRect(lx + 1 + (flick === 2 ? 1 : 0), sparkY, 1, 1);
}

function drawSnowflakes(ctx: CanvasRenderingContext2D, elapsedMs: number): void {
  const sec = elapsedMs / 1000;
  for (const seed of SNOW_SEEDS) {
    const y = Math.floor((seed.y + sec * seed.speed) % (PIXEL_STAGE_HEIGHT - 4));
    const sway = Math.round(Math.sin(sec * 2.2 + seed.phase) * seed.drift);
    const x = ((Math.round(seed.x) + sway) % PIXEL_STAGE_WIDTH + PIXEL_STAGE_WIDTH) % PIXEL_STAGE_WIDTH;
    ctx.fillStyle = seed.size === 2 ? '#8bb5cb' : '#aecfdb';
    ctx.fillRect(x, y, 1, 1);
    if (seed.size === 2) {
      ctx.fillStyle = '#d3e7f0';
      ctx.fillRect(x - 1, y, 1, 1);
      ctx.fillRect(x + 1, y, 1, 1);
      ctx.fillRect(x, y - 1, 1, 1);
      ctx.fillRect(x, y + 1, 1, 1);
    }
  }
}

function drawAutumnMotes(ctx: CanvasRenderingContext2D, elapsedMs: number): void {
  const sec = elapsedMs / 1000;
  for (let i = 0; i < 8; i += 1) {
    const seed = SPARK_SEEDS[i];
    const x = Math.round((seed.x + sec * 3.5) % PIXEL_STAGE_WIDTH);
    const y = Math.round(seed.y + Math.sin(sec * 1.9 + seed.phase) * 2.5);
    const twinkle = Math.floor(elapsedMs / 240 + i) % 3 !== 0;
    ctx.fillStyle = twinkle ? 'rgba(196, 152, 62, 0.55)' : 'rgba(220, 189, 118, 0.35)';
    ctx.fillRect(x, y, 1, 1);
  }
  // Subtle lens glint on Pierre's spectacles
  const glintPhase = Math.floor(elapsedMs / 220) % 7;
  if (glintPhase === 0) {
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(100, 21, 1, 1);
    ctx.fillRect(104, 21, 1, 1);
  }
}

function drawGoldenSparks(ctx: CanvasRenderingContext2D, elapsedMs: number): void {
  const sec = elapsedMs / 1000;
  for (let i = 0; i < SPARK_SEEDS.length; i += 1) {
    const seed = SPARK_SEEDS[i];
    const rawY = seed.y - sec * seed.speed;
    const y = ((Math.floor(rawY) % 38) + 38) % 38 + 2;
    const x = Math.round(seed.x + Math.sin(sec * 2.8 + seed.phase) * seed.drift);
    const bright = Math.floor(elapsedMs / 140 + i) % 2 === 0;
    ctx.fillStyle = bright ? '#f2bd33' : '#d68a1c';
    ctx.fillRect(x, y, 1, 1);
    if (seed.size === 2 && bright) {
      ctx.fillStyle = '#fff0a8';
      ctx.fillRect(x, y - 1, 1, 1);
      ctx.fillStyle = 'rgba(242, 189, 51, 0.45)';
      ctx.fillRect(x - 1, y, 1, 1);
      ctx.fillRect(x + 1, y, 1, 1);
    }
  }
}

function drawSweatDrop(ctx: CanvasRenderingContext2D, elapsedMs: number): void {
  // Officer Ochumelov stands at x=24..42, head around y=18..25
  const cycle = elapsedMs % 960;
  const sx = 39;
  if (cycle < 240) {
    // Small bead forming at temple
    ctx.fillStyle = '#6db6d8';
    ctx.fillRect(sx, 20, 2, 2);
    ctx.fillStyle = '#eaf8ff';
    ctx.fillRect(sx, 20, 1, 1);
  } else if (cycle < 760) {
    // Teardrop sliding down
    const drop = Math.floor(((cycle - 240) / 520) * 6);
    const y = 20 + drop;
    ctx.fillStyle = '#5da7cc';
    ctx.fillRect(sx + 1, y - 1, 1, 1);
    ctx.fillRect(sx, y, 3, 2);
    ctx.fillRect(sx + 1, y + 2, 1, 1);
    ctx.fillStyle = '#eaf8ff';
    ctx.fillRect(sx, y, 1, 1);
  } else {
    // Tiny splash puff
    ctx.fillStyle = '#97cee6';
    ctx.fillRect(sx - 1, 27, 1, 1);
    ctx.fillRect(sx + 3, 27, 1, 1);
  }
}

function drawDonRiverAndPipeSmoke(ctx: CanvasRenderingContext2D, elapsedMs: number): void {
  // 1. Shimmering Don River pixel water waves at bottom strip (y=42..47)
  const shift = Math.floor(elapsedMs / 170);
  ctx.fillStyle = '#8bc1d1';
  ctx.fillRect(4, 43, PIXEL_STAGE_WIDTH - 8, 4);
  ctx.fillStyle = '#6ba7ba';
  ctx.fillRect(8, 45, PIXEL_STAGE_WIDTH - 16, 2);

  for (let x = 6; x < PIXEL_STAGE_WIDTH - 8; x += 9) {
    const wx = 6 + ((x + shift) % (PIXEL_STAGE_WIDTH - 14));
    ctx.fillStyle = '#d7eef4';
    ctx.fillRect(wx, 43, 4, 1);
    const wx2 = 6 + ((x + 4 - shift + 120) % (PIXEL_STAGE_WIDTH - 14));
    ctx.fillStyle = '#bce0ea';
    ctx.fillRect(wx2, 45, 3, 1);
  }

  // 2. Pipe smoke curling softly upward from Sholokhov's pipe (x=72, y=24)
  const puffs = [0, 0.33, 0.66];
  for (const offset of puffs) {
    const p = ((elapsedMs / 1350) + offset) % 1;
    const py = Math.round(23 - p * 14);
    const px = Math.round(72 + Math.sin(p * Math.PI * 2) * 2.2 + p * 3);
    const alpha = Math.max(0.15, (1 - p) * 0.72);
    ctx.fillStyle = `rgba(145, 162, 158, ${alpha.toFixed(2)})`;
    ctx.fillRect(px, py, p > 0.45 ? 3 : 2, p > 0.45 ? 2 : 1);
    if (p > 0.25 && p < 0.85) {
      ctx.fillStyle = `rgba(210, 222, 218, ${(alpha * 0.9).toFixed(2)})`;
      ctx.fillRect(px + 1, py - 1, 1, 1);
    }
  }
}

function drawRubyEmbers(ctx: CanvasRenderingContext2D, elapsedMs: number): void {
  // Fountain-like ruby wine & amber rocket sparks rising gently around Tsvetaeva
  const sec = elapsedMs / 1000;
  for (let i = 0; i < SPARK_SEEDS.length; i += 1) {
    const seed = SPARK_SEEDS[i];
    const rawY = seed.y - sec * (seed.speed * 0.95);
    const y = ((Math.floor(rawY) % 36) + 36) % 36 + 3;
    const x = Math.round(seed.x + Math.sin(sec * 2.4 + seed.phase) * seed.drift);
    const pulse = Math.floor(elapsedMs / 160 + i) % 3;
    ctx.fillStyle = pulse === 0 ? '#b53048' : pulse === 1 ? '#e39c3b' : '#d65d6e';
    ctx.fillRect(x, y, 1, 1);
    if (seed.size === 2 && pulse !== 2) {
      ctx.fillStyle = 'rgba(227, 156, 59, 0.48)';
      ctx.fillRect(x, y - 1, 1, 1);
      ctx.fillRect(x + 1, y, 1, 1);
    }
  }
}

function drawAutumnMaple(ctx: CanvasRenderingContext2D, elapsedMs: number): void {
  // Autumn maple leaves swaying gently downward around Akhmatova
  const sec = elapsedMs / 1000;
  for (let i = 0; i < 10; i += 1) {
    const seed = SNOW_SEEDS[i];
    const y = Math.floor((seed.y + sec * (seed.speed * 0.72)) % (PIXEL_STAGE_HEIGHT - 6));
    const sway = Math.round(Math.sin(sec * 2.1 + seed.phase) * (seed.drift + 1.2));
    const x = ((Math.round(seed.x) + sway) % (PIXEL_STAGE_WIDTH - 4) + (PIXEL_STAGE_WIDTH - 4)) % (PIXEL_STAGE_WIDTH - 4) + 2;
    const flip = Math.floor(elapsedMs / 240 + i) % 2 === 0;
    ctx.fillStyle = i % 3 === 0 ? '#c94c2e' : i % 3 === 1 ? '#de862e' : '#b83c2c';
    ctx.fillRect(x, y, 2, 1);
    ctx.fillRect(flip ? x + 1 : x, y + 1, 1, 1);
    if (seed.size === 2) {
      ctx.fillStyle = '#f0b84d';
      ctx.fillRect(x, y, 1, 1);
    }
  }
}

const STAR_POSITIONS: ReadonlyArray<{ x: number; y: number; delayMs: number; large: boolean }> = [
  { x: 16, y: 7, delayMs: 0, large: true },
  { x: 35, y: 4, delayMs: 260, large: false },
  { x: 52, y: 9, delayMs: 520, large: true },
  { x: 74, y: 5, delayMs: 180, large: false },
  { x: 88, y: 8, delayMs: 420, large: true },
  { x: 108, y: 4, delayMs: 680, large: false },
  { x: 122, y: 10, delayMs: 320, large: true },
  { x: 26, y: 13, delayMs: 780, large: false },
  { x: 100, y: 12, delayMs: 600, large: false },
];

function drawStarlightIgnite(ctx: CanvasRenderingContext2D, elapsedMs: number): void {
  // Golden pixel stars igniting one by one across the upper sky for Mayakovsky's «Послушайте!»
  for (let i = 0; i < STAR_POSITIONS.length; i += 1) {
    const star = STAR_POSITIONS[i];
    if (elapsedMs < star.delayMs) continue;
    const age = elapsedMs - star.delayMs;
    const twinkle = Math.floor(age / 240 + i) % 3;
    ctx.fillStyle = twinkle === 0 ? '#fff2a6' : '#eab52b';
    ctx.fillRect(star.x, star.y, 1, 1);
    if (star.large && twinkle !== 2) {
      ctx.fillStyle = twinkle === 0 ? '#f0be3c' : 'rgba(234, 181, 43, 0.55)';
      ctx.fillRect(star.x - 1, star.y, 1, 1);
      ctx.fillRect(star.x + 1, star.y, 1, 1);
      ctx.fillRect(star.x, star.y - 1, 1, 1);
      ctx.fillRect(star.x, star.y + 1, 1, 1);
    } else if (!star.large && twinkle === 0) {
      ctx.fillStyle = 'rgba(240, 190, 60, 0.5)';
      ctx.fillRect(star.x, star.y - 1, 1, 1);
    }
  }
}

export interface PixelSceneCanvasProps {
  theme: LiteraryTheme;
  className?: string;
}

export const PixelSceneCanvas: React.FC<PixelSceneCanvasProps> = ({ theme, className }) => {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let rafId = 0;
    let cancelled = false;
    const startPerf = performance.now();

    const draw = (now: number) => {
      if (cancelled) return;
      const elapsed = Math.max(0, now - startPerf);
      ctx.clearRect(0, 0, PIXEL_STAGE_WIDTH, PIXEL_STAGE_HEIGHT);
      ctx.imageSmoothingEnabled = false;

      // Subtle pixel stage ground strip
      ctx.fillStyle = theme.groundTint;
      ctx.fillRect(12, BASELINE_Y + 2, PIXEL_STAGE_WIDTH - 24, 1);

      // Draw all 3 characters (left character, center author, right character)
      for (const sprite of theme.sprites) {
        drawSprite(ctx, sprite, elapsed);
      }

      // Draw theme-specific ambient 16-bit props & particles
      switch (theme.effect) {
        case 'kerosene_lamp':
          drawKeroseneLamp(ctx, elapsed);
          break;
        case 'snowflakes':
          drawSnowflakes(ctx, elapsed);
          break;
        case 'autumn_motes':
          drawAutumnMotes(ctx, elapsed);
          break;
        case 'golden_sparks':
          drawGoldenSparks(ctx, elapsed);
          break;
        case 'sweat_drop':
          drawSweatDrop(ctx, elapsed);
          break;
        case 'don_river_smoke':
          drawDonRiverAndPipeSmoke(ctx, elapsed);
          break;
        case 'ruby_embers':
          drawRubyEmbers(ctx, elapsed);
          break;
        case 'autumn_maple':
          drawAutumnMaple(ctx, elapsed);
          break;
        case 'starlight_ignite':
          drawStarlightIgnite(ctx, elapsed);
          break;
      }

      rafId = requestAnimationFrame(draw);
    };

    rafId = requestAnimationFrame(draw);
    return () => {
      cancelled = true;
      cancelAnimationFrame(rafId);
    };
  }, [theme]);

  return (
    <canvas
      ref={canvasRef}
      width={PIXEL_STAGE_WIDTH}
      height={PIXEL_STAGE_HEIGHT}
      className={className}
      aria-hidden="true"
    />
  );
};
