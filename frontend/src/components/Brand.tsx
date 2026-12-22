import { useState } from 'react';
import './brand.css';

// Two seamless, offset traces. The SVG viewport crops the travelling waves.
const trace = 'M-24 18 q6 -26 12 0 t12 0 t12 0 t12 0 t12 0 t12 0 t12 0 t12 0';

export function Brand() {
  const [pulse, setPulse] = useState(false);
  return (
    <h1 className="brand" lang="ru" data-pulse={pulse}
      onPointerUp={event => {
        if (event.pointerType === 'touch' && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
          setPulse(true);
        }
      }}
      onAnimationEnd={() => setPulse(false)}>
      <svg viewBox="0 0 48 36" fill="none" stroke="currentColor" strokeWidth="3.6"
        strokeLinecap="round" aria-hidden="true">
        <g>
          <path className="wave-echo" d={trace}/>
          <path className="wave-lead" d={trace}/>
        </g>
      </svg>
      <span>Слушай</span>
    </h1>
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
