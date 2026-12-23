import React, { useEffect, useRef, useState } from 'react';
import { RefreshCw, X } from 'lucide-react';
import { preferences } from '../../api/session';
import {
  RAIL_COMPANIONS,
  getRailCompanion,
  type RailCompanionId,
  type RailCompanionSpec,
} from './railCompanions';
import './railCompanion.css';

export const RAIL_STAGE_W = 80;
export const RAIL_STAGE_H = 56;
export const RAIL_COMPANION_STORAGE_KEY = 'slushay_rail_companion';

interface ParticleSeed {
  x: number;
  y: number;
  speed: number;
  drift: number;
  size: number;
  phase: number;
}

interface BurstParticle {
  x: number;
  y: number;
  vx: number;
  vy: number;
  lifeMs: number;
  color: string;
  size: number;
  kind: 'dot' | 'petal' | 'envelope' | 'glyph';
}

const AMBIENT_SEEDS: readonly ParticleSeed[] = [
  { x: 6, y: 4, speed: 7, drift: 2.1, size: 1, phase: 0.3 },
  { x: 15, y: 18, speed: 9, drift: 1.7, size: 2, phase: 1.4 },
  { x: 26, y: 9, speed: 6.5, drift: 2.4, size: 1, phase: 2.2 },
  { x: 38, y: 24, speed: 8.2, drift: 1.9, size: 1, phase: 0.8 },
  { x: 49, y: 6, speed: 7.5, drift: 2.3, size: 2, phase: 3.1 },
  { x: 60, y: 15, speed: 9.4, drift: 1.5, size: 1, phase: 4.2 },
  { x: 71, y: 11, speed: 6.8, drift: 2.0, size: 2, phase: 1.9 },
  { x: 12, y: 34, speed: 7.8, drift: 1.8, size: 1, phase: 2.7 },
  { x: 54, y: 31, speed: 8.6, drift: 2.2, size: 1, phase: 4.9 },
  { x: 68, y: 28, speed: 7.1, drift: 1.6, size: 1, phase: 3.6 },
];

function drawMatrix(
  ctx: CanvasRenderingContext2D,
  frame: readonly string[],
  palette: Record<string, string>,
  x: number,
  topY: number,
): void {
  for (let r = 0; r < frame.length; r += 1) {
    const row = frame[r];
    for (let c = 0; c < row.length; c += 1) {
      const ch = row[c];
      if (ch === '.') continue;
      const color = palette[ch];
      if (!color) continue;
      ctx.fillStyle = color;
      ctx.fillRect(x + c, topY + r, 1, 1);
    }
  }
}

function drawTinyZ(ctx: CanvasRenderingContext2D, x: number, y: number, color: string): void {
  ctx.fillStyle = color;
  ctx.fillRect(x, y, 3, 1);
  ctx.fillRect(x + 1, y + 1, 1, 1);
  ctx.fillRect(x, y + 2, 3, 1);
}

function drawPixelBackdrop(
  ctx: CanvasRenderingContext2D,
  spec: RailCompanionSpec,
  dark: boolean,
  elapsedMs: number,
  hovered: boolean,
  reacting: boolean,
): void {
  // Base sky / room backdrop
  ctx.fillStyle = dark ? spec.stageBgDark : spec.stageBgLight;
  ctx.fillRect(0, 0, RAIL_STAGE_W, RAIL_STAGE_H);

  // Floor strip
  ctx.fillStyle = dark ? spec.floorDark : spec.floorLight;
  ctx.fillRect(0, spec.floorY, RAIL_STAGE_W, RAIL_STAGE_H - spec.floorY);
  ctx.fillStyle = dark ? 'rgba(255,255,255,0.06)' : 'rgba(26,29,27,0.08)';
  ctx.fillRect(0, spec.floorY, RAIL_STAGE_W, 1);

  if (spec.ambient === 'primus_sparks') {
    // Cozy Moscow fireplace mantelpiece backdrop
    ctx.fillStyle = dark ? '#171f1c' : '#e1d9c9';
    ctx.fillRect(8, 12, 64, spec.floorY - 12);
    ctx.fillStyle = dark ? '#202a26' : '#d2c7b4';
    ctx.fillRect(6, 10, 68, 2);
    ctx.fillStyle = dark ? '#0d1210' : '#cec2ad';
    ctx.fillRect(14, 18, 52, spec.floorY - 18);

    // Subtle warm firelight bounce behind Behemoth
    const flick = Math.floor(elapsedMs / 110) % 4;
    const glow = reacting ? 0.24 : hovered ? 0.18 : flick % 2 === 0 ? 0.13 : 0.09;
    ctx.fillStyle = `rgba(232, 162, 62, ${glow})`;
    ctx.fillRect(26, 22, 26, 22);
    ctx.fillStyle = `rgba(116, 198, 255, ${reacting ? 0.22 : 0.11})`;
    ctx.fillRect(32, 28, 14, 10);
  } else if (spec.ambient === 'afternoon_motes') {
    // Warm diagonal afternoon sunbeam from upper-left window
    ctx.fillStyle = dark ? 'rgba(232, 193, 122, 0.07)' : 'rgba(255, 245, 210, 0.45)';
    for (let i = 0; i < 24; i += 1) {
      ctx.fillRect(6 + i, 2 + Math.floor(i * 1.4), 16, 2);
    }
    // Side table + warm teacup at right
    ctx.fillStyle = dark ? '#4d3724' : '#856241';
    ctx.fillRect(58, 39, 13, 2);
    ctx.fillRect(60, 41, 2, 8);
    ctx.fillRect(67, 41, 2, 8);
    // Porcelain cup
    ctx.fillStyle = '#e7e2d6';
    ctx.fillRect(62, 35, 5, 4);
    ctx.fillStyle = '#9b5a34';
    ctx.fillRect(63, 35, 3, 1);
    ctx.fillStyle = '#a39c8f';
    ctx.fillRect(67, 36, 1, 2);
  } else if (spec.ambient === 'petersburg_blizzard') {
    // Distant St. Petersburg canal streetlamp at left
    ctx.fillStyle = dark ? '#2a333d' : '#7f8c99';
    ctx.fillRect(10, 14, 2, spec.floorY - 14);
    ctx.fillRect(8, 12, 6, 2);
    ctx.fillRect(9, 10, 4, 2);
    const lampAlpha = hovered || reacting ? 0.28 : 0.16 + 0.04 * Math.sin(elapsedMs / 320);
    ctx.fillStyle = `rgba(255, 224, 140, ${lampAlpha})`;
    ctx.fillRect(5, 8, 12, 10);
    ctx.fillStyle = '#ffe9a8';
    ctx.fillRect(10, 12, 2, 2);
  } else if (spec.ambient === 'winter_candlelight') {
    // Arched frosty window on left showing winter night sky + silver moon
    ctx.fillStyle = dark ? '#1a2333' : '#6c819b';
    ctx.fillRect(7, 7, 19, 25);
    ctx.fillStyle = dark ? '#344154' : '#c5d0dc';
    ctx.fillRect(6, 6, 21, 1);
    ctx.fillRect(6, 32, 21, 2);
    ctx.fillRect(6, 6, 1, 27);
    ctx.fillRect(26, 6, 1, 27);
    ctx.fillRect(16, 7, 1, 25);
    ctx.fillRect(7, 19, 19, 1);
    // Silver crescent moon
    ctx.fillStyle = '#eef4ff';
    ctx.fillRect(10, 10, 3, 3);
    ctx.fillStyle = dark ? '#1a2333' : '#6c819b';
    ctx.fillRect(11, 10, 2, 2);

    // Brass candlestick on right desk corner
    ctx.fillStyle = '#a8833e';
    ctx.fillRect(57, 45, 7, 2);
    ctx.fillRect(59, 43, 3, 2);
    ctx.fillStyle = '#f2ede0';
    ctx.fillRect(60, 38, 2, 5);
    const flick = Math.floor(elapsedMs / 120) % 3;
    const halo = reacting ? 0.25 : hovered ? 0.2 : 0.14;
    ctx.fillStyle = `rgba(255, 211, 107, ${halo})`;
    ctx.fillRect(56, 32, 10, 10);
    ctx.fillStyle = '#f29938';
    ctx.fillRect(60, 35 - (flick === 1 ? 1 : 0), 2, 3);
    ctx.fillStyle = '#fff9d6';
    ctx.fillRect(60, 36, 1, 2);
  } else if (spec.ambient === 'cherry_petals') {
    // Veranda wooden rail
    ctx.fillStyle = dark ? '#2d332e' : '#c8beae';
    ctx.fillRect(0, 36, RAIL_STAGE_W, 2);
    for (let rx = 6; rx < RAIL_STAGE_W; rx += 12) {
      ctx.fillRect(rx, 38, 2, spec.floorY - 38);
    }
    // Arching cherry blossom branch across top-left
    ctx.fillStyle = dark ? '#4d3b31' : '#6e5243';
    ctx.fillRect(0, 8, 16, 2);
    ctx.fillRect(14, 9, 14, 2);
    ctx.fillRect(26, 11, 10, 1);
    ctx.fillRect(8, 6, 6, 2);
    // Blossom clusters on branch
    const blossoms = [
      [5, 6], [11, 5], [16, 7], [21, 8], [27, 9], [33, 10], [13, 11], [24, 12],
    ];
    for (let i = 0; i < blossoms.length; i += 1) {
      const [bx, by] = blossoms[i];
      ctx.fillStyle = i % 2 === 0 ? '#fdf7f8' : '#f2c8d0';
      ctx.fillRect(bx, by, 3, 2);
      ctx.fillStyle = '#e59cac';
      ctx.fillRect(bx + 1, by + 1, 1, 1);
    }
  }
}

function drawForegroundEffects(
  ctx: CanvasRenderingContext2D,
  spec: RailCompanionSpec,
  dark: boolean,
  elapsedMs: number,
  hovered: boolean,
  reacting: boolean,
  bursts: BurstParticle[],
  nowMs: number,
  burstStartMs: number,
): void {
  const tSec = elapsedMs / 1000;

  if (spec.ambient === 'primus_sparks') {
    // Primus blue-orange flame right above Behemoth's brass stove
    const fx = spec.anchorX + 10;
    const fy = spec.floorY - 12;
    const flick = Math.floor(elapsedMs / 95) % 4;
    const extraH = reacting ? 3 : hovered ? 1 : 0;

    ctx.fillStyle = '#5ec4ff';
    ctx.fillRect(fx - 1, fy - 1, 4, 2);
    ctx.fillStyle = '#ff9436';
    ctx.fillRect(fx, fy - 3 - extraH + (flick % 2), 2, 2 + extraH);
    ctx.fillStyle = '#fff5b8';
    ctx.fillRect(fx + (flick === 2 ? 1 : 0), fy - 2 - Math.min(1, extraH), 1, 2);

    // Rising embers
    for (let i = 0; i < 6; i += 1) {
      const s = AMBIENT_SEEDS[i];
      const py = Math.floor(
        ((spec.floorY - 14) - ((tSec * (s.speed + 2) + s.y) % 28) + 28) % 28 + 4,
      );
      const px = Math.floor(fx + Math.sin(tSec * 2.4 + s.phase) * 7 + (i - 2.5) * 2.5);
      if (px >= 1 && px < RAIL_STAGE_W - 1 && py >= 1 && py < spec.floorY - 2) {
        ctx.fillStyle = i % 3 === 0 ? '#7ad4ff' : '#ffd26b';
        ctx.fillRect(px, py, 1, 1);
      }
    }
  } else if (spec.ambient === 'afternoon_motes') {
    // Warm rising tea steam over side table cup (x=64, y=34)
    for (let i = 0; i < 3; i += 1) {
      const cycle = ((tSec * 7 + i * 5) % 14);
      const sy = Math.floor(33 - cycle);
      const sx = Math.floor(64 + Math.sin(tSec * 2 + i * 2) * 1.4);
      const alpha = Math.max(0.12, (hovered ? 0.55 : 0.36) * (1 - cycle / 14));
      ctx.fillStyle = dark ? `rgba(235, 228, 214, ${alpha})` : `rgba(120, 108, 92, ${alpha})`;
      ctx.fillRect(sx, sy, 1, 2);
    }
    // Floating golden dust motes
    for (let i = 0; i < 7; i += 1) {
      const s = AMBIENT_SEEDS[i];
      const mx = Math.floor((s.x + tSec * 1.4 + Math.sin(tSec + s.phase) * 2) % (RAIL_STAGE_W - 4)) + 2;
      const my = Math.floor((s.y + Math.cos(tSec * 0.8 + s.phase) * 3) % (spec.floorY - 10)) + 4;
      const alpha = 0.25 + 0.2 * Math.sin(tSec * 2 + s.phase);
      ctx.fillStyle = dark ? `rgba(244, 210, 134, ${alpha})` : `rgba(176, 132, 54, ${alpha})`;
      ctx.fillRect(mx, my, 1, 1);
    }
    // Sleepy floating 'z' while peacefully idle
    if (!hovered && !reacting) {
      const zCycle = (tSec * 4.5) % 12;
      const zx = Math.floor(spec.anchorX + 12 + Math.sin(tSec * 1.8) * 1.5);
      const zy = Math.floor(24 - zCycle);
      const zAlpha = Math.max(0.12, 0.72 * (1 - zCycle / 12));
      drawTinyZ(
        ctx,
        zx,
        zy,
        dark ? `rgba(235, 226, 206, ${zAlpha})` : `rgba(88, 76, 62, ${zAlpha})`,
      );
    } else if (reacting) {
      // Surprised '!' pixel mark above head
      ctx.fillStyle = '#e8a23e';
      ctx.fillRect(spec.anchorX + 14, 16, 2, 4);
      ctx.fillRect(spec.anchorX + 14, 21, 2, 1);
    }
  } else if (spec.ambient === 'petersburg_blizzard') {
    const speedBoost = reacting ? 1.8 : hovered ? 0.75 : 1;
    for (let i = 0; i < AMBIENT_SEEDS.length; i += 1) {
      const s = AMBIENT_SEEDS[i];
      const py = Math.floor((s.y + tSec * s.speed * 1.35 * speedBoost) % (spec.floorY - 2));
      const px = Math.floor(
        ((s.x - tSec * (s.speed * 0.9 * speedBoost)) % RAIL_STAGE_W + RAIL_STAGE_W) % RAIL_STAGE_W,
      );
      ctx.fillStyle = dark ? 'rgba(220, 236, 248, 0.75)' : 'rgba(98, 122, 146, 0.55)';
      ctx.fillRect(px, py, s.size === 2 ? 2 : 1, 1);
    }
    // Tiny warm quill sparkle when writing
    if (Math.floor(elapsedMs / 360) % 2 === 0) {
      ctx.fillStyle = '#f7d87c';
      ctx.fillRect(spec.anchorX + 17, spec.floorY - 12, 1, 1);
    }
  } else if (spec.ambient === 'winter_candlelight') {
    for (let i = 0; i < 8; i += 1) {
      const s = AMBIENT_SEEDS[i];
      const py = Math.floor((s.y + tSec * s.speed * 0.65) % (spec.floorY - 4));
      const px = Math.floor((s.x + Math.sin(tSec * 1.3 + s.phase) * s.drift + RAIL_STAGE_W) % RAIL_STAGE_W);
      ctx.fillStyle = dark ? 'rgba(230, 240, 255, 0.72)' : 'rgba(104, 126, 150, 0.45)';
      ctx.fillRect(px, py, 1, 1);
      if (s.size === 2) {
        ctx.fillRect(px + 1, py, 1, 1);
      }
    }
  } else if (spec.ambient === 'cherry_petals') {
    // Gentle falling cherry blossom petals
    for (let i = 0; i < 8; i += 1) {
      const s = AMBIENT_SEEDS[i];
      const py = Math.floor((s.y + tSec * s.speed * 0.72) % (spec.floorY - 2));
      const px = Math.floor((s.x + tSec * 4.2 + Math.sin(tSec * 1.7 + s.phase) * 2.6) % RAIL_STAGE_W);
      ctx.fillStyle = i % 2 === 0 ? '#fdecf0' : '#f2b8c6';
      ctx.fillRect(px, py, s.size === 2 ? 2 : 1, 1);
      if (s.size === 2) {
        ctx.fillStyle = '#e59cac';
        ctx.fillRect(px, py + 1, 1, 1);
      }
    }
    // Delicate tea steam above Chekhov's podstakannik glass
    const cupX = reacting ? spec.anchorX + 19 : spec.anchorX + 18;
    const cupY = reacting ? spec.floorY - 19 : spec.floorY - 11;
    for (let i = 0; i < 2; i += 1) {
      const cycle = (tSec * 6.5 + i * 4.5) % 10;
      const sy = Math.floor(cupY - cycle);
      const sx = Math.floor(cupX + Math.sin(tSec * 2.3 + i) * 1.1);
      const alpha = Math.max(0.12, 0.42 * (1 - cycle / 10));
      ctx.fillStyle = dark ? `rgba(235, 240, 238, ${alpha})` : `rgba(110, 118, 114, ${alpha})`;
      ctx.fillRect(sx, sy, 1, 1);
    }
  }

  // Render active click-burst particles
  if (bursts.length > 0 && burstStartMs > 0) {
    const dtSec = Math.max(0, (nowMs - burstStartMs) / 1000);
    for (let i = 0; i < bursts.length; i += 1) {
      const b = bursts[i];
      const age = nowMs - burstStartMs;
      if (age >= b.lifeMs) continue;
      const progress = age / b.lifeMs;
      const bx = Math.floor(b.x + b.vx * dtSec);
      const by = Math.floor(b.y + b.vy * dtSec + (b.kind === 'petal' ? Math.sin(dtSec * 7 + i) * 2 : 0));
      if (bx < 0 || bx >= RAIL_STAGE_W || by < 0 || by >= RAIL_STAGE_H) continue;

      ctx.globalAlpha = Math.max(0, 1 - progress * progress);
      if (b.kind === 'envelope') {
        // Folded 5x4 pixel love letter floating upward
        ctx.fillStyle = '#faf5e8';
        ctx.fillRect(bx, by, 5, 4);
        ctx.fillStyle = '#c58f65';
        ctx.fillRect(bx + 1, by + 1, 1, 1);
        ctx.fillRect(bx + 2, by + 2, 1, 1);
        ctx.fillRect(bx + 3, by + 1, 1, 1);
      } else if (b.kind === 'glyph') {
        ctx.fillStyle = b.color;
        ctx.fillRect(bx, by, 2, 1);
        ctx.fillRect(bx, by + 1, 1, 2);
      } else {
        ctx.fillStyle = b.color;
        ctx.fillRect(bx, by, b.size, b.size);
      }
      ctx.globalAlpha = 1;
    }
  }
}

function createBurstParticles(spec: RailCompanionSpec): BurstParticle[] {
  const cx = spec.anchorX + 11;
  const cy = spec.floorY - 14;
  if (spec.ambient === 'primus_sparks') {
    return Array.from({ length: 12 }, (_, i) => ({
      x: cx + (i % 3) - 1,
      y: cy + 2,
      vx: ((i % 5) - 2) * 8 + (i % 2 === 0 ? 2 : -2),
      vy: -(16 + (i % 4) * 7),
      lifeMs: 720 + (i % 3) * 180,
      color: i % 3 === 0 ? '#6cd4ff' : i % 2 === 0 ? '#ffe066' : '#ff8c38',
      size: i % 4 === 0 ? 2 : 1,
      kind: 'dot',
    }));
  }
  if (spec.ambient === 'winter_candlelight') {
    return [
      { x: cx + 5, y: cy - 3, vx: 6, vy: -14, lifeMs: 1150, color: '#faf5e8', size: 1, kind: 'envelope' },
      ...Array.from({ length: 8 }, (_, i) => ({
        x: cx + (i - 4) * 4,
        y: 6 + (i % 3) * 4,
        vx: (i % 2 === 0 ? 4 : -3),
        vy: 12 + (i % 3) * 5,
        lifeMs: 1050,
        color: '#e5f1ff',
        size: i % 3 === 0 ? 2 : 1,
        kind: 'dot' as const,
      })),
    ];
  }
  if (spec.ambient === 'cherry_petals') {
    return Array.from({ length: 14 }, (_, i) => ({
      x: 4 + (i * 5) % 60,
      y: 6 + (i % 4) * 3,
      vx: 10 + (i % 4) * 4,
      vy: 14 + (i % 3) * 5,
      lifeMs: 1200,
      color: i % 2 === 0 ? '#fff2f5' : '#f2a8b8',
      size: i % 3 === 0 ? 2 : 1,
      kind: 'petal',
    }));
  }
  if (spec.ambient === 'petersburg_blizzard') {
    return Array.from({ length: 9 }, (_, i) => ({
      x: cx + 4 + (i % 3) * 2,
      y: cy + 3,
      vx: ((i % 5) - 2) * 6,
      vy: -(11 + (i % 3) * 5),
      lifeMs: 950,
      color: i % 2 === 0 ? '#f7dc84' : '#c6ddf2',
      size: 1,
      kind: i % 2 === 0 ? 'glyph' : 'dot',
    }));
  }
  // Oblomov: warm sunlit sparkles + tea puff
  return Array.from({ length: 8 }, (_, i) => ({
    x: 63 + (i % 3) - 1,
    y: 33,
    vx: ((i % 3) - 1) * 5,
    vy: -(10 + (i % 4) * 4),
    lifeMs: 900,
    color: i % 2 === 0 ? '#f5dca4' : '#e8e2d5',
    size: 1,
    kind: 'dot',
  }));
}

export const RailLiteraryCompanion: React.FC = () => {
  const [companionId, setCompanionId] = useState<RailCompanionId>(() =>
    getRailCompanion(preferences.getItem(RAIL_COMPANION_STORAGE_KEY)).id,
  );
  const [hovered, setHovered] = useState(false);
  const [quoteOpen, setQuoteOpen] = useState(false);
  const [quoteIdx, setQuoteIdx] = useState(0);
  const [isDark, setIsDark] = useState(() =>
    typeof document !== 'undefined' ? document.documentElement.classList.contains('dark') : false,
  );

  const spec = getRailCompanion(companionId);
  const activeQuote = spec.quotes[quoteIdx % spec.quotes.length];

  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const hoveredRef = useRef(hovered);
  hoveredRef.current = hovered;
  const darkRef = useRef(isDark);
  darkRef.current = isDark;
  const burstStartRef = useRef<number>(0);
  const burstsRef = useRef<BurstParticle[]>([]);

  // Observe light/dark theme toggle on <html>
  useEffect(() => {
    if (typeof document === 'undefined' || typeof MutationObserver === 'undefined') return;
    const root = document.documentElement;
    const sync = () => setIsDark(root.classList.contains('dark'));
    sync();
    const obs = new MutationObserver(sync);
    obs.observe(root, { attributes: true, attributeFilter: ['class'] });
    return () => obs.disconnect();
  }, []);

  // Main 16-bit animation loop (unmounted cleanly whenever sidebar collapses!)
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
    let rafId = 0;

    const renderFrame = (nowMs: number) => {
      const elapsedMs = nowMs - startMs;
      const dark = darkRef.current;
      const isHover = hoveredRef.current;
      const burstAge = burstStartRef.current > 0 ? nowMs - burstStartRef.current : Infinity;
      const isReacting = burstAge < 950;

      ctx.imageSmoothingEnabled = false;
      ctx.clearRect(0, 0, RAIL_STAGE_W, RAIL_STAGE_H);

      drawPixelBackdrop(ctx, spec, dark, elapsedMs, isHover, isReacting);

      // Select active sprite frame
      let frame = spec.frameIdle;
      if (isReacting) {
        frame = spec.frameReact;
      } else if (isHover) {
        frame = spec.frameHover;
      } else if (!reducedMotion && spec.altCycleMs > 0) {
        const phase = elapsedMs % spec.altCycleMs;
        if (spec.continuousAlt) {
          if (phase > spec.altCycleMs * 0.5) frame = spec.frameAlt;
        } else if (phase > spec.altCycleMs - 160) {
          frame = spec.frameAlt;
        }
      }

      // Soft breathing bob (paused during click pop)
      const bobY = reducedMotion
        ? 0
        : isReacting
          ? -1
          : elapsedMs % 960 > 480
            ? -1
            : 0;
      const topY = spec.floorY - frame.length + bobY;

      // Ground shadow
      const cols = frame[0]?.length ?? 20;
      ctx.fillStyle = dark ? 'rgba(0, 0, 0, 0.38)' : 'rgba(22, 34, 30, 0.14)';
      ctx.fillRect(spec.anchorX + 3, spec.floorY + 1, Math.max(10, cols - 6), 2);

      drawMatrix(ctx, frame, spec.palette, spec.anchorX, topY);
      drawForegroundEffects(
        ctx,
        spec,
        dark,
        elapsedMs,
        isHover,
        isReacting,
        burstsRef.current,
        nowMs,
        burstStartRef.current,
      );

      if (!reducedMotion) {
        rafId = window.requestAnimationFrame(renderFrame);
      }
    };

    renderFrame(startMs);
    return () => {
      if (rafId) window.cancelAnimationFrame(rafId);
    };
  }, [spec, isDark]);

  const handleInteract = () => {
    burstStartRef.current = performance.now();
    burstsRef.current = createBurstParticles(spec);
    if (quoteOpen) {
      setQuoteIdx((idx) => (idx + 1) % spec.quotes.length);
    } else {
      setQuoteOpen(true);
    }
  };

  const handleSwitchCompanion = () => {
    const currentIndex = RAIL_COMPANIONS.findIndex((c) => c.id === spec.id);
    const next = RAIL_COMPANIONS[(currentIndex + 1) % RAIL_COMPANIONS.length];
    setCompanionId(next.id);
    preferences.setItem(RAIL_COMPANION_STORAGE_KEY, next.id);
    setQuoteIdx(0);
    setQuoteOpen(false);
    burstStartRef.current = performance.now();
    burstsRef.current = createBurstParticles(next);
  };

  return (
    <section
      className="rail-companion"
      aria-label={`俄罗斯文学伴读：${spec.nameZh}`}
      style={{ '--companion-accent': spec.accent } as React.CSSProperties}
    >
      <div className="rail-companion-speech" data-open={quoteOpen ? 'true' : 'false'}>
        <div className="rail-companion-speech-inner">
          <div className="rail-companion-bubble">
            <button
              type="button"
              className="rail-companion-dismiss"
              aria-label="收起台词"
              onClick={() => setQuoteOpen(false)}
            >
              <X />
            </button>
            <p className="rail-companion-ru" lang="ru">
              {activeQuote.ru}
            </p>
            <p className="rail-companion-zh">{activeQuote.zh}</p>
          </div>
        </div>
      </div>

      <button
        type="button"
        className="rail-companion-stage-btn"
        aria-label={`${spec.nameZh}（${spec.workZh}）· ${spec.actionHintZh}`}
        title={spec.actionHintZh}
        onMouseEnter={() => setHovered(true)}
        onMouseLeave={() => setHovered(false)}
        onFocus={() => setHovered(true)}
        onBlur={() => setHovered(false)}
        onClick={handleInteract}
      >
        <canvas
          ref={canvasRef}
          width={RAIL_STAGE_W}
          height={RAIL_STAGE_H}
          className="rail-companion-canvas"
          aria-hidden="true"
        />
      </button>

      <div className="rail-companion-foot">
        <div className="rail-companion-meta">
          <strong>{spec.nameZh}</strong>
          <small>{spec.workZh}</small>
        </div>
        <button
          type="button"
          className="rail-companion-switch"
          aria-label="切换文学伙伴"
          title="换一位俄罗斯文学伙伴"
          onClick={handleSwitchCompanion}
        >
          <RefreshCw />
        </button>
      </div>
    </section>
  );
};
