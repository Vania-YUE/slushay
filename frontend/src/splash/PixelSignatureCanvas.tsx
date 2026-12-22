import React, { useEffect, useRef } from 'react';
import { SIGNATURE_STROKES, SIGNATURE_VIEWBOX, type SignatureStroke } from '../components/Brand';

export const PIXEL_SIG_WIDTH = 172;
export const PIXEL_SIG_HEIGHT = 72;
// Padding in SVG viewBox units so cursive capital С ascender (-80) and right flourish (>274.5) never clip
export const PIXEL_SIG_PAD_TOP = 16;
export const PIXEL_SIG_PAD_BOTTOM = 4;
export const PIXEL_SIG_PAD_LEFT = 4;
export const PIXEL_SIG_PAD_RIGHT = 12;
const VIEW_X = SIGNATURE_VIEWBOX.x - PIXEL_SIG_PAD_LEFT;
const VIEW_Y = SIGNATURE_VIEWBOX.y - PIXEL_SIG_PAD_TOP;
const VIEW_W = SIGNATURE_VIEWBOX.width + PIXEL_SIG_PAD_LEFT + PIXEL_SIG_PAD_RIGHT;
const VIEW_H = SIGNATURE_VIEWBOX.height + PIXEL_SIG_PAD_TOP + PIXEL_SIG_PAD_BOTTOM;
const SOURCE_TOTAL_MS = 2800;

interface Point {
  x: number;
  y: number;
}

interface SampledStroke {
  points: Point[];
  cumDist: number[];
  totalLen: number;
  startMs: number;
  endMs: number;
  ease: (t: number) => number;
}

function parseLinearEasing(expr: string): (t: number) => number {
  const m = expr.match(/^linear\((.*)\)$/);
  if (!m) {
    return (t) => t * t * (3 - 2 * t);
  }
  const rawStops = m[1].split(',').map((s) => s.trim()).filter(Boolean);
  const stops: Array<{ time: number; value: number }> = [];
  rawStops.forEach((token, idx) => {
    const parts = token.split(/\s+/);
    const value = Number(parts[0]);
    let time: number;
    if (parts[1] && parts[1].endsWith('%')) {
      time = Number(parts[1].slice(0, -1)) / 100;
    } else if (idx === 0) {
      time = 0;
    } else if (idx === rawStops.length - 1) {
      time = 1;
    } else {
      time = idx / Math.max(1, rawStops.length - 1);
    }
    if (Number.isFinite(value) && Number.isFinite(time)) {
      stops.push({ time, value });
    }
  });
  if (stops.length < 2) return (t) => t;
  return (t: number) => {
    if (t <= 0) return stops[0].value;
    if (t >= 1) return stops[stops.length - 1].value;
    for (let i = 1; i < stops.length; i += 1) {
      if (t <= stops[i].time) {
        const a = stops[i - 1];
        const b = stops[i];
        const span = b.time - a.time || 1;
        const local = (t - a.time) / span;
        return a.value + (b.value - a.value) * local;
      }
    }
    return stops[stops.length - 1].value;
  };
}

function parseCubicBezierEasing(expr: string): (t: number) => number {
  const m = expr.match(/^cubic-bezier\(\s*([\d.+-]+)\s*,\s*([\d.+-]+)\s*,\s*([\d.+-]+)\s*,\s*([\d.+-]+)\s*\)$/);
  if (!m) return parseLinearEasing(expr);
  const [, x1s, y1s, x2s, y2s] = m;
  const x1 = Number(x1s);
  const y1 = Number(y1s);
  const x2 = Number(x2s);
  const y2 = Number(y2s);
  const sampleX = (u: number) => 3 * (1 - u) * (1 - u) * u * x1 + 3 * (1 - u) * u * u * x2 + u * u * u;
  const sampleY = (u: number) => 3 * (1 - u) * (1 - u) * u * y1 + 3 * (1 - u) * u * u * y2 + u * u * u;
  return (t: number) => {
    if (t <= 0) return 0;
    if (t >= 1) return 1;
    let lo = 0;
    let hi = 1;
    for (let i = 0; i < 10; i += 1) {
      const mid = (lo + hi) * 0.5;
      if (sampleX(mid) < t) lo = mid;
      else hi = mid;
    }
    return sampleY((lo + hi) * 0.5);
  };
}

/**
 * Pure math parser for SVG M / L / C / S path commands used by SIGNATURE_STROKES.
 */
function sampleSvgPath(d: string): { points: Point[]; cumDist: number[]; totalLen: number } {
  const tokens = d.match(/[MLCS]|-?\d*\.?\d+/g) ?? [];
  const points: Point[] = [];
  let i = 0;
  let cmd = '';
  let cx = 0;
  let cy = 0;
  let lastCpX = 0;
  let lastCpY = 0;
  let lastWasCubic = false;

  const pushPoint = (x: number, y: number) => {
    const prev = points[points.length - 1];
    if (!prev || Math.hypot(x - prev.x, y - prev.y) > 0.25) {
      points.push({ x, y });
    }
  };

  const sampleCubic = (x0: number, y0: number, x1: number, y1: number, x2: number, y2: number, x3: number, y3: number) => {
    const steps = 24;
    for (let s = 1; s <= steps; s += 1) {
      const t = s / steps;
      const mt = 1 - t;
      const x = mt * mt * mt * x0 + 3 * mt * mt * t * x1 + 3 * mt * t * t * x2 + t * t * t * x3;
      const y = mt * mt * mt * y0 + 3 * mt * mt * t * y1 + 3 * mt * t * t * y2 + t * t * t * y3;
      pushPoint(x, y);
    }
  };

  while (i < tokens.length) {
    const tok = tokens[i];
    if (/^[MLCS]$/.test(tok)) {
      cmd = tok;
      i += 1;
    }
    if (cmd === 'M') {
      cx = Number(tokens[i++]);
      cy = Number(tokens[i++]);
      pushPoint(cx, cy);
      lastWasCubic = false;
      cmd = 'L';
    } else if (cmd === 'L') {
      const nx = Number(tokens[i++]);
      const ny = Number(tokens[i++]);
      const steps = Math.max(4, Math.ceil(Math.hypot(nx - cx, ny - cy) / 3));
      for (let s = 1; s <= steps; s += 1) {
        const t = s / steps;
        pushPoint(cx + (nx - cx) * t, cy + (ny - cy) * t);
      }
      cx = nx;
      cy = ny;
      lastWasCubic = false;
    } else if (cmd === 'C') {
      const x1 = Number(tokens[i++]);
      const y1 = Number(tokens[i++]);
      const x2 = Number(tokens[i++]);
      const y2 = Number(tokens[i++]);
      const x3 = Number(tokens[i++]);
      const y3 = Number(tokens[i++]);
      sampleCubic(cx, cy, x1, y1, x2, y2, x3, y3);
      lastCpX = x2;
      lastCpY = y2;
      cx = x3;
      cy = y3;
      lastWasCubic = true;
    } else if (cmd === 'S') {
      const x1 = lastWasCubic ? 2 * cx - lastCpX : cx;
      const y1 = lastWasCubic ? 2 * cy - lastCpY : cy;
      const x2 = Number(tokens[i++]);
      const y2 = Number(tokens[i++]);
      const x3 = Number(tokens[i++]);
      const y3 = Number(tokens[i++]);
      sampleCubic(cx, cy, x1, y1, x2, y2, x3, y3);
      lastCpX = x2;
      lastCpY = y2;
      cx = x3;
      cy = y3;
      lastWasCubic = true;
    } else {
      i += 1;
    }
  }

  const cumDist: number[] = [0];
  let totalLen = 0;
  for (let p = 1; p < points.length; p += 1) {
    totalLen += Math.hypot(points[p].x - points[p - 1].x, points[p].y - points[p - 1].y);
    cumDist.push(totalLen);
  }
  return { points, cumDist, totalLen };
}

function buildSampledStrokes(durationMs: number): SampledStroke[] {
  const scale = durationMs / SOURCE_TOTAL_MS;
  return SIGNATURE_STROKES.map((s: SignatureStroke) => {
    const sampled = sampleSvgPath(s.d);
    const ease = s.easing.startsWith('cubic-bezier')
      ? parseCubicBezierEasing(s.easing)
      : parseLinearEasing(s.easing);
    return {
      ...sampled,
      startMs: s.start * scale,
      endMs: s.end * scale,
      ease,
    };
  });
}

function toCanvasCoords(pt: Point): Point {
  const sx = PIXEL_SIG_WIDTH / VIEW_W;
  const sy = PIXEL_SIG_HEIGHT / VIEW_H;
  return {
    x: (pt.x - VIEW_X) * sx,
    y: (pt.y - VIEW_Y) * sy,
  };
}

function renderPixelGlyphBitmap(inkColor: string): HTMLCanvasElement | null {
  if (typeof document === 'undefined') return null;
  const c = document.createElement('canvas');
  c.width = PIXEL_SIG_WIDTH;
  c.height = PIXEL_SIG_HEIGHT;
  const ctx = c.getContext('2d', { willReadFrequently: true });
  if (!ctx) return null;

  const sx = PIXEL_SIG_WIDTH / VIEW_W;
  const sy = PIXEL_SIG_HEIGHT / VIEW_H;

  ctx.clearRect(0, 0, PIXEL_SIG_WIDTH, PIXEL_SIG_HEIGHT);
  ctx.save();
  ctx.scale(sx, sy);
  ctx.translate(-VIEW_X, -VIEW_Y);
  ctx.font = '400 100px "Slushay Signature", cursive';
  ctx.textBaseline = 'alphabetic';
  ctx.fillStyle = inkColor;
  ctx.strokeStyle = inkColor;
  ctx.lineWidth = 1.6;
  ctx.fillText('Слушай', 0, 0);
  ctx.strokeText('Слушай', 0, 0);
  ctx.restore();

  // Quantize to crisp 16-bit ink pixels (zero blurry anti-aliasing)
  const img = ctx.getImageData(0, 0, PIXEL_SIG_WIDTH, PIXEL_SIG_HEIGHT);
  const data = img.data;
  const rgb = hexToRgb(inkColor);
  let nonZero = 0;
  for (let idx = 0; idx < data.length; idx += 4) {
    if (data[idx + 3] >= 92) {
      data[idx] = rgb.r;
      data[idx + 1] = rgb.g;
      data[idx + 2] = rgb.b;
      data[idx + 3] = 255;
      nonZero += 1;
    } else {
      data[idx + 3] = 0;
    }
  }
  ctx.putImageData(img, 0, 0);
  return nonZero > 40 ? c : null;
}

function hexToRgb(hex: string): { r: number; g: number; b: number } {
  const clean = hex.replace('#', '');
  const num = parseInt(clean.length === 3
    ? clean.split('').map((ch) => ch + ch).join('')
    : clean, 16);
  return {
    r: (num >> 16) & 255,
    g: (num >> 8) & 255,
    b: num & 255,
  };
}

export interface PixelSignatureCanvasProps {
  /** Total stroke-by-stroke writing duration in ms (e.g. 1480ms) */
  durationMs: number;
  /** Ink color matching the site's ink-pine brand logo */
  inkColor?: string;
  /** Nib accent glow color while writing */
  nibColor?: string;
  /** Called periodically as individual strokes land/advance for 8-bit pen ticks */
  onPenTick?: (step: number) => void;
  /** Called once when the final breve stroke finishes */
  onComplete?: () => void;
  className?: string;
}

export const PixelSignatureCanvas: React.FC<PixelSignatureCanvasProps> = ({
  durationMs,
  inkColor = '#12463a',
  nibColor = '#0c8a69',
  onPenTick,
  onComplete,
  className,
}) => {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const onPenTickRef = useRef(onPenTick);
  const onCompleteRef = useRef(onComplete);
  onPenTickRef.current = onPenTick;
  onCompleteRef.current = onComplete;

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d', { willReadFrequently: true });
    if (!ctx) return;

    const maskCanvas = document.createElement('canvas');
    maskCanvas.width = PIXEL_SIG_WIDTH;
    maskCanvas.height = PIXEL_SIG_HEIGHT;
    const maskCtx = maskCanvas.getContext('2d');
    if (!maskCtx) return;

    const sampledStrokes = buildSampledStrokes(durationMs);
    let glyphBitmap: HTMLCanvasElement | null = renderPixelGlyphBitmap(inkColor);
    let fontLoaded = false;
    let rafId = 0;
    let cancelled = false;
    let completed = false;
    let lastTickSlot = -1;
    const startPerf = performance.now();

    // Ensure the bundled local Signature.woff2 font is rasterized as soon as available
    const fontsApi = typeof document !== 'undefined' ? document.fonts : undefined;
    if (fontsApi && typeof fontsApi.load === 'function') {
      void fontsApi.load('400 100px "Slushay Signature"').then(() => {
        if (cancelled) return;
        fontLoaded = true;
        glyphBitmap = renderPixelGlyphBitmap(inkColor);
      }).catch(() => {});
    }

    const drawStrokeSlice = (
      target: CanvasRenderingContext2D,
      stroke: SampledStroke,
      progress: number,
      lineWidth: number,
      color: string,
    ): Point | null => {
      if (progress <= 0 || stroke.points.length === 0) return null;
      const targetLen = stroke.totalLen * Math.min(1, progress);
      target.strokeStyle = color;
      target.lineWidth = lineWidth;
      target.lineCap = 'round';
      target.lineJoin = 'round';
      target.beginPath();

      const first = toCanvasCoords(stroke.points[0]);
      target.moveTo(first.x, first.y);
      let tip: Point = first;

      for (let i = 1; i < stroke.points.length; i += 1) {
        const dPrev = stroke.cumDist[i - 1];
        const dCurr = stroke.cumDist[i];
        if (dCurr <= targetLen) {
          const p = toCanvasCoords(stroke.points[i]);
          target.lineTo(p.x, p.y);
          tip = p;
        } else {
          const seg = dCurr - dPrev || 1;
          const frac = Math.max(0, Math.min(1, (targetLen - dPrev) / seg));
          const p0 = stroke.points[i - 1];
          const p1 = stroke.points[i];
          const interp = toCanvasCoords({
            x: p0.x + (p1.x - p0.x) * frac,
            y: p0.y + (p1.y - p0.y) * frac,
          });
          target.lineTo(interp.x, interp.y);
          tip = interp;
          break;
        }
      }
      target.stroke();
      return tip;
    };

    const renderFrame = (now: number) => {
      if (cancelled) return;
      const elapsed = Math.max(0, now - startPerf);

      // Re-sample glyph once if font became ready mid-flight
      if (!fontLoaded && fontsApi && typeof fontsApi.check === 'function' && fontsApi.check('400 100px "Slushay Signature"')) {
        fontLoaded = true;
        glyphBitmap = renderPixelGlyphBitmap(inkColor);
      }

      maskCtx.clearRect(0, 0, PIXEL_SIG_WIDTH, PIXEL_SIG_HEIGHT);
      ctx.clearRect(0, 0, PIXEL_SIG_WIDTH, PIXEL_SIG_HEIGHT);

      let activeTip: Point | null = null;
      let activeStrokeIndex = -1;

      for (let i = 0; i < sampledStrokes.length; i += 1) {
        const st = sampledStrokes[i];
        if (elapsed < st.startMs) continue;
        const rawT = st.endMs > st.startMs ? (elapsed - st.startMs) / (st.endMs - st.startMs) : 1;
        const clampedT = Math.max(0, Math.min(1, rawT));
        const eased = st.ease(clampedT);
        const maskWidth = i >= 6 ? 7.4 : 6.6;
        const tip = drawStrokeSlice(maskCtx, st, eased, maskWidth, '#ffffff');
        if (rawT >= 0 && rawT < 1 && tip) {
          activeTip = tip;
          activeStrokeIndex = i;
        }
      }

      // Subtle rhythmic 8-bit fountain pen ticks while pen is moving on paper
      if (activeStrokeIndex >= 0 && !completed) {
        const tickSlot = Math.floor(elapsed / 185);
        if (tickSlot > lastTickSlot) {
          lastTickSlot = tickSlot;
          onPenTickRef.current?.(tickSlot);
        }
      }

      if (glyphBitmap) {
        // Reveal the authentic pixelated "Слушай" glyph through the stroke mask
        ctx.save();
        ctx.imageSmoothingEnabled = false;
        ctx.drawImage(maskCanvas, 0, 0);
        ctx.globalCompositeOperation = 'source-in';
        ctx.drawImage(glyphBitmap, 0, 0);
        ctx.restore();

        // Enforce crisp 16-bit alpha edges on every revealed pixel
        const frame = ctx.getImageData(0, 0, PIXEL_SIG_WIDTH, PIXEL_SIG_HEIGHT);
        const d = frame.data;
        const inkRgb = hexToRgb(inkColor);
        for (let p = 0; p < d.length; p += 4) {
          if (d[p + 3] >= 90) {
            d[p] = inkRgb.r;
            d[p + 1] = inkRgb.g;
            d[p + 2] = inkRgb.b;
            d[p + 3] = 255;
          } else {
            d[p + 3] = 0;
          }
        }
        ctx.putImageData(frame, 0, 0);
      } else {
        // Fallback direct pixel stroke if webfont is still loading
        ctx.save();
        ctx.imageSmoothingEnabled = false;
        for (let i = 0; i < sampledStrokes.length; i += 1) {
          const st = sampledStrokes[i];
          if (elapsed < st.startMs) continue;
          const rawT = st.endMs > st.startMs ? (elapsed - st.startMs) / (st.endMs - st.startMs) : 1;
          drawStrokeSlice(ctx, st, st.ease(Math.min(1, rawT)), 2.5, inkColor);
        }
        ctx.restore();
      }

      // Crisp 16-bit fountain-pen nib pixel highlight at the live stroke tip
      if (activeTip && elapsed < durationMs) {
        const nx = Math.round(activeTip.x);
        const ny = Math.round(activeTip.y);
        ctx.fillStyle = nibColor;
        ctx.fillRect(nx - 1, ny - 1, 3, 3);
        ctx.fillStyle = '#7fe5c6';
        ctx.fillRect(nx, ny, 1, 1);
      }

      if (elapsed >= durationMs) {
        if (!completed) {
          completed = true;
          // Final crisp pass showing 100% of the authentic pixel glyph
          if (glyphBitmap) {
            ctx.clearRect(0, 0, PIXEL_SIG_WIDTH, PIXEL_SIG_HEIGHT);
            ctx.imageSmoothingEnabled = false;
            ctx.drawImage(glyphBitmap, 0, 0);
          }
          onCompleteRef.current?.();
        }
        return;
      }

      rafId = requestAnimationFrame(renderFrame);
    };

    rafId = requestAnimationFrame(renderFrame);
    return () => {
      cancelled = true;
      cancelAnimationFrame(rafId);
    };
  }, [durationMs, inkColor, nibColor]);

  return (
    <canvas
      ref={canvasRef}
      width={PIXEL_SIG_WIDTH}
      height={PIXEL_SIG_HEIGHT}
      className={className}
      aria-hidden="true"
    />
  );
};
