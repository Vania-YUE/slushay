import { useEffect, useRef } from 'react';
import type { api } from '../api/client';
import type { DisplayMode, LearningLanguage } from '../types';
import { formatMs } from '../utils/time';

type Cues = NonNullable<Awaited<ReturnType<typeof api.getPipelineStatus>>['asr_preview']>;

export function activePreview(cues: Cues | undefined, time: number) {
  if (!cues?.length) return -1;
  let lo = 0;
  let hi = cues.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (cues[mid].start_ms <= time) lo = mid + 1;
    else hi = mid;
  }
  return lo && time < cues[lo - 1].end_ms ? lo - 1 : -1;
}

interface Props {
  cues: Cues;
  language: LearningLanguage;
  display: DisplayMode;
  active: number;
  offset: number;
  follow: boolean;
  fontSize: number;
  seek: (ms: number) => void;
}

export function LiveTranscript({ cues, language, display, active, follow, fontSize, seek, offset }: Props) {
  const current = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const row = current.current;
    const list = row?.parentElement?.parentElement;
    if (!follow || !row || !list) return;
    const bounds = row.getBoundingClientRect();
    const viewport = list.getBoundingClientRect();
    if (bounds.top < viewport.top || bounds.bottom > viewport.bottom) {
      list.scrollTop += bounds.top - viewport.top - list.clientHeight * .3;
    }
  }, [active, follow, cues, display]);

  const zh = display === 'source_zh' || display === 'all';
  const en = display === 'source_en' || display === 'all';
  return (
    <section aria-label="实时字幕">
      {cues.map((cue, index) => {
        const selected = index === active;
        const source = cue.language || language;
        return (
          <button key={index} type="button" ref={selected ? current : null}
            aria-current={selected ? 'true' : undefined}
            onClick={() => seek(cue.start_ms + offset)}
            className="flex w-full items-baseline gap-3 rounded px-2 py-2 text-left hover:bg-current/5 focus-visible:outline"
            style={{ background: selected ? 'var(--accent-soft)' : undefined,
              contentVisibility: 'auto', containIntrinsicSize: 'auto 88px' }}>
            <span className="shrink-0 text-xs tabular-nums opacity-70">{formatMs(cue.start_ms)}</span>
            <span className="min-w-0 break-words">
              <span lang={source} className="block leading-relaxed" style={{ fontSize }}>{cue.text}</span>
              {zh && cue.text_zh && <span lang="zh-CN" className="block text-sm leading-relaxed opacity-80">{cue.text_zh}</span>}
              {en && source !== 'en' && cue.text_en && <span lang="en" className="block text-sm leading-relaxed opacity-70">{cue.text_en}</span>}
            </span>
          </button>
        );
      })}
    </section>
  );
}
