import { Appearance } from '../theme/Appearance';
import { useContext, useEffect, useId, useState } from 'react';
import './brand.css';

export interface SignatureStroke {
  d: string;
  start: number;
  end: number;
  easing: string;
}

export const SIGNATURE_VIEWBOX = {
  x: 0,
  y: -71,
  width: 274.5,
  height: 100,
} as const;

// Pen centre lines in the 100-unit em of the bundled Слушай wordmark.
// The easing stops follow bends in each path. Gaps are lifts, including
// the return to underline ш and the final breve over й.
export const SIGNATURE_STROKES: readonly SignatureStroke[] = [
  { d:'M19 -80 C10 -10 89 -28 83 -60 C78 -94 5 -74 10 -16 C12 16 53 18 76 -13',
    start:0, end:590, easing:'linear(0, .025 7%, .26 24%, .34 34%, .38 41%, .45 49%, .71 66%, .86 83%, .97 94%, 1)' },
  { d:'M77 -13 C65 6 83 0 88 -14 S111 -43 105 -30 C87 5 99 6 112 -10 L131 -35',
    start:665, end:925, easing:'linear(0, .09 16%, .37 36%, .42 47%, .61 61%, .68 73%, .95 92%, 1)' },
  { d:'M130 -35 C100 12 126 7 142 -28 L149 -35 C135 -21 128 32 104 31 C94 31 98 16 119 9 S147 1 155 -12 L171 -35',
    start:925, end:1400, easing:'linear(0, .12 13%, .15 19%, .28 29%, .31 35%, .55 52%, .61 61%, .65 69%, .95 93%, 1)' },
  { d:'M170 -35 C140 13 162 6 177 -15 L188 -35 C160 13 181 5 196 -15 L206 -35 C178 8 200 1 210 -10',
    start:1400, end:1750, easing:'linear(0, .14 13%, .18 21%, .35 33%, .39 41%, .52 51%, .56 59%, .73 71%, .77 79%, .9 89%, 1)' },
  { d:'M238 -29 C234 -44 208 -23 209 -5 C212 9 229 -11 237 -26 L241 -28 C218 10 235 5 246 -11 L260 -35',
    start:1835, end:2120, easing:'linear(0, .05 11%, .26 27%, .32 39%, .51 52%, .55 61%, .7 72%, .74 80%, 1)' },
  { d:'M260 -35 C232 12 252 5 265 -15 L277 -35 C253 8 270 8 281 -20',
    start:2120, end:2350, easing:'linear(0, .22 18%, .28 31%, .54 49%, .58 57%, .8 73%, .84 83%, .98 95%, 1)' },
  { d:'M151 14 C157 0 184 20 195 4',
    start:2470, end:2580, easing:'cubic-bezier(.32, .03, .52, 1)' },
  { d:'M265 -53 C255 -42 272 -37 280 -50',
    start:2710, end:2800, easing:'cubic-bezier(.25, .05, .36, 1)' },
];

const strokes = SIGNATURE_STROKES;

function Signature({onFinish}: {onFinish: () => void}) {
  const maskId = useId();
  const paths = strokes.map(({d, start, end, easing}, i) => (
    <path key={start} d={d} pathLength={1}
      data-land={!i || start > strokes[i-1].end}
      data-lift={!strokes[i+1] || end < strokes[i+1].start}
      style={{animationDelay:start + 'ms', animationDuration:(end - start) + 'ms', animationTimingFunction:easing}}/>
  ));
  return (
    <svg className="signature" viewBox="0 -71 274.5 100" strokeLinecap="round" aria-hidden="true">
      <mask id={maskId} maskUnits="userSpaceOnUse" x="-10" y="-95" width="310" height="145">
        <g fill="none" stroke="white" strokeWidth="10">{paths}</g>
      </mask>
      <text mask={`url(#${maskId})`}>Слушай</text>
      <g className="pen-tip" fill="none" strokeWidth="7" onAnimationEnd={event => {
        if (event.target === event.currentTarget.lastElementChild) onFinish();
      }}>{paths}</g>
    </svg>
  );
}

// Square brush strokes in reading order, in a 24 × 32 grid.
const blockLetters = [
  'M19 12V9H5V28H19V25',
  'M3 28H6L9 9H19V28',
  'M5 9L11 21H15M19 9L12 28H7',
  'M4 9V28H20V9M12 9V28',
  'M4 28L10 9H14L20 28M7 21H17',
  'M5 9V28L19 9V28M9 2H15',
];

export interface BrandProps {
  compact?: boolean;
  as?: 'h1' | 'span';
  anchorId?: string;
  dockHidden?: boolean;
  dockLanded?: boolean;
}

export function Brand({ compact = false, as = 'h1', anchorId, dockHidden = false, dockLanded = false }: BrandProps = {}) {
  const { edition } = useContext(Appearance);
  const [writing, setWriting] = useState(false);
  const start = () => {
    if (!matchMedia('(prefers-reduced-motion: reduce)').matches) setWriting(true);
  };

  // A change to reduced motion cancels CSS animations without an animationend.
  useEffect(() => {
    const motion = matchMedia('(prefers-reduced-motion: reduce)');
    const stop = () => setWriting(false);
    motion.addEventListener('change', stop);
    return () => motion.removeEventListener('change', stop);
  }, []);

  const Tag = as;
  return (
    <Tag
      className={compact ? 'brand brand-compact' : 'brand'}
      lang="ru"
      aria-label="Слушай"
      data-writing={writing}
      data-slushay-brand-anchor={anchorId}
      data-dock-hidden={dockHidden || undefined}
      data-dock-landed={dockLanded || undefined}
      onPointerEnter={event => { if (event.pointerType !== 'touch') start(); }}
      onPointerUp={event => { if (event.pointerType === 'touch') start(); }}>
      {edition === 'classic' ? <Signature onFinish={() => setWriting(false)}/> :
        <span className="edition-logo" aria-hidden="true">
          {edition === 'film' ? <span>СЛУШАЙ</span> : blockLetters.map((d, i) =>
            <svg key={d} viewBox="0 0 24 32">
              <path d={d} pathLength="1" style={{ animationDelay: i * 260 + 'ms' }} />
            </svg>)}
        </span>}
    </Tag>
  );
}

// A miniature Moscow skyline for the Russian library.
export function Moscow() {
  return (
    <svg className="moscow" aria-hidden="true" viewBox="0 0 76 48" fill="none">
      <path fill="#edb34e" d="M5 42Q35 23 70 42Z"/>
      <path stroke="#da9536" strokeWidth="1.8" strokeLinecap="round" d="M20 14v7m18-18v6m18 4v7"/>
      <path fill="#c84b3f" d="M13 44V31H27V44zm36 0V31H63V44z"/>
      <path fill="#ffe5ae" d="M16 44V34h2v10zm6 0V34h2v10zm30 0V34h2v10zm6 0V34h2v10z"/>
      <path fill="#21a88e" d="M14 31C6 25 17 22 20 16c4 6 14 9 6 15Z"/>
      <path stroke="#c8f0d5" strokeWidth="2" d="M13 29q2-1 8-10m-3 12 7-8m-1 8 4-5"/>
      <path fill="#edac37" d="M50 31c-8-6 3-9 6-15 4 6 14 9 6 15Z"/>
      <path stroke="#e25c43" strokeWidth="2.4" d="M49 25q4 4 9 5m-5-9q4 4 10 6"/>
      <path fill="#1c8476" d="M28 44V25h20v19z"/>
      <path fill="#ffda91" d="M33 44v-8q5-11 10 0v8Z"/>
      <path className="moscow-window" fill="#19473f" d="M36 44v-7q2-5 4 0v7Z"/>
      <path fill="#eb5947" d="M30 26C20 16 34 14 38 6c4 8 18 10 8 20Z"/>
      <path stroke="#ffe8bb" strokeWidth="2.5" d="M28 21q9-5 11-12m-7 16q9-5 12-12m-4 13 9-8"/>
      <path stroke="currentColor" strokeLinecap="round" strokeWidth="2.5" d="M5 44h66M30 27h16"/>
      <g fill="#ebb14c">
        <path className="twinkle" d="m6 14 1.5 4L11 19.5 7.5 21 6 25l-1.5-4L1 19.5 4.5 18Z"/>
        <path className="twinkle" d="M68 3l1.5 4L73 8.5 69.5 10 68 14l-1.5-4L63 8.5 66.5 7Z"/>
        <path className="twinkle" opacity="0" d="M38 -3l1.5 4.5L44 3l-4.5 1.5L38 9l-1.5-4.5L32 3l4.5-1.5Z"/>
      </g>
    </svg>
  );
}

// Built-in Russian lesson art. External courses keep their own thumbnails.
export function Matryoshka() {
  return (
    <svg className="matryoshka" aria-hidden="true" viewBox="0 0 56 52">
      <circle cx="28" cy="26" r="23" fill="#f4c96f" opacity=".5"/>
      <path fill="#ce4536" d="M16 23C10 11 18 3 28 3s18 8 12 20q14 26-12 26T16 23"/>
      <path fill="#eb6050" d="M14 33q13 0 14-9 2 9 14 9-3 13-14 13T14 33"/>
      <ellipse cx="28" cy="17" rx="11" ry="10" fill="#ffe3bd"/>
      <path fill="#633427" d="M17 16q1-11 13-9-4 7-13 9M29 7q8 0 10 8-10-2-10-8"/>
      <path stroke="#562d24" strokeWidth="2.3" strokeLinecap="round" d="M24 17v1m8-1v1"/>
      <path stroke="#b6433b" fill="none" strokeLinecap="round" d="M26 22q2 2 4 0"/>
      <circle cx="21" cy="21" r="1.8" fill="#ff9e88"/>
      <circle cx="35" cy="21" r="1.8" fill="#ff9e88"/>
      <path fill="#087760" d="M27 43q0-8-9-8 1 8 9 8m2 0q0-8 9-8-1 8-9 8"/>
      <path fill="#ffdc80" d="M28 40q-6-4-5-8l3 1 2-4 2 4 3-1q1 4-5 8"/>
    </svg>
  );
}
