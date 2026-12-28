import { createContext, memo, useContext, useId, useLayoutEffect, useState, type CSSProperties, type ReactNode } from 'react';
import { Palette } from 'lucide-react';
import { preferences } from '../api/session';
import './editions.css';

const editions = { classic: '经典', print: '苏联构成主义', film: '苏联黑白 35mm 电影' };
const filters = { auto: '跟随主题', original: '原色', vintage: '复古低饱和', mono: '黑白', warm: '暖胶片', duo: '双色' };
type Edition = keyof typeof editions;
type Filter = keyof typeof filters;

function saved<T extends string>(key: string, options: Record<T, string>, fallback: T): T {
  const value = preferences.getItem(key);
  return value && Object.hasOwn(options, value) ? value as T : fallback;
}

export const Appearance = createContext({
  edition: 'classic' as Edition, filter: 'auto' as Filter,
  choose: (_: Edition) => {}, changeFilter: (_: Filter) => {},
});

export function AppearanceProvider({ children, setDark }: { children: ReactNode; setDark: (dark: boolean) => void }) {
  const [edition, setEdition] = useState(() => saved<Edition>('studio_edition', editions, 'classic'));
  const [filter, changeFilter] = useState(() => saved<Filter>('studio_cover', filters, 'auto'));
  useLayoutEffect(() => {
    const root = document.documentElement;
    root.dataset.edition = edition;
    root.dataset.cover = filter;
    preferences.setItem('studio_edition', edition);
    preferences.setItem('studio_cover', filter);
    if (edition !== 'classic') setDark(edition === 'film');
    return () => {
      delete root.dataset.edition;
      delete root.dataset.cover;
    };
  }, [edition, filter, setDark]);
  return <Appearance.Provider value={{ edition, filter, choose: setEdition, changeFilter }}>{children}</Appearance.Provider>;
}

export function AppearanceButton({ className }: { className: string }) {
  const id = useId();
  const { edition, filter, choose, changeFilter } = useContext(Appearance);
  return <>
    <button type="button" className={className} aria-label="外观与封面" data-tip="外观与封面" popoverTarget={id}>
      <Palette size={17} />
    </button>
    <div id={id} popover="auto" className="edition-picker">
      <label>界面主题<select aria-label="界面主题" value={edition} onChange={e => choose(e.target.value as Edition)}>
        {Object.entries(editions).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
      </select></label>
      <label>视频封面<select aria-label="视频封面" value={filter} onChange={e => changeFilter(e.target.value as Filter)}>
        {Object.entries(filters).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
      </select></label>
    </div>
  </>;
}

const films = [
  'Человек с киноаппаратом · 1929', 'Земля · 1930', 'Броненосец Потёмкин · 1925',
];
const shots = [
  ['eye', 0], ['sky', 1], ['sailors', 2], ['bridge', 0], ['face', 2], ['street', 0],
  ['field', 1], ['camera', 0], ['lion', 2], ['city', 0], ['steps', 2], ['car', 0],
] as const;

// Keep the moving track at its original width so it resumes at the same frame.
function projection(button: HTMLButtonElement, index: number) {
  const band = button.closest('.edition-band')!.getBoundingClientRect();
  const frame = button.getBoundingClientRect();
  // A neighboring frame may still be sliding back from the last preview.
  const matrix = new DOMMatrixReadOnly(getComputedStyle(button).transform.replace('none', ''));
  const x = frame.left - band.left - matrix.m41;
  const width = Math.max(button.offsetWidth, Math.min(band.width * .87, window.innerHeight * .42, 400));
  const extra = width - button.offsetWidth;
  const shift = x - Math.max(0, Math.min(x - extra / 2, band.width - width));
  const scale = width / button.offsetWidth;
  const height = (width - 6 * scale) * .75; // Exclude the two scaled 3px borders.
  return { index, shift, extra, scale, heightScale: height / button.offsetHeight,
    growth: height - button.offsetHeight };
}

const ArchiveStrip = memo(function ArchiveStrip({ time }: { time?: string }) {
  const [playing, setPlaying] = useState<ReturnType<typeof projection> | null>(null);
  useLayoutEffect(() => {
    const reset = () => setPlaying(null);
    window.addEventListener('resize', reset);
    return () => window.removeEventListener('resize', reset);
  }, []);
  return <div className="edition-band" style={{ '--growth': (playing?.growth ?? 0) + 'px' } as CSSProperties}>
  <div className="edition-track" data-playing={!!playing}
    onBlur={event => {
      if (!event.currentTarget.contains(event.relatedTarget) && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
        event.currentTarget.parentElement?.scrollTo(0, 0);
      }
    }}
    onKeyDown={event => { if (event.key === 'Escape') setPlaying(null); }}>
    {[0, 1].map(copy => <div key={copy}>
      {shots.map(([name, film], index) => {
        const id = copy * shots.length + index;
        const active = id === playing?.index;
        const stop = () => setPlaying(current => current?.index === id ? null : current);
        return <button type="button" key={name} tabIndex={copy ? -1 : 0}
          aria-label={`${active ? '停止' : '播放'} ${films[film]} · 镜头 ${index + 1}`}
          aria-pressed={active}
          style={{
            transform: playing ? `translateX(${(id > playing.index ? playing.extra : 0) - playing.shift}px) scale(${active ? playing.scale : 1}, ${active ? playing.heightScale : 1})` : undefined,
            backgroundImage: `url("${new URL(`./reels/${name}.webp`, import.meta.url).href}")` }}
          onFocus={event => {
            if (event.currentTarget.matches(':focus-visible')) {
              event.currentTarget.scrollIntoView({ block: 'nearest', inline: 'nearest' });
            }
          }}
          onPointerLeave={event => { if (active && event.pointerType === 'mouse') stop(); }}
          onClick={event => setPlaying(active ? null : projection(event.currentTarget, id))}>
          {active && <video muted playsInline autoPlay loop aria-hidden="true"
            src={new URL(`./reels/${name}.mp4`, import.meta.url).href}
            onError={stop} />}
          {index < 3 && !active && <small>{films[film]}</small>}
        </button>;
      })}
    </div>)}
  </div>
  <code aria-hidden="true">{time ? time + ' / 35MM' : '35MM'}</code>
  </div>;
});

function Herald({ right = false }: { right?: boolean }) {
  return <span className={right ? 'herald east' : 'herald west'} aria-hidden="true">
    <span lang="ru">{right ? 'СЛОВО' : 'ГОЛОС'}</span>
  </span>;
}

export function PaperLetters() {
  return <span className="paper-letters" aria-hidden="true">
    {['s', 'l', 'u', 'sh', 'a', 'y'].map((letter, i) =>
      <i key={letter} style={{ animationDelay: i * 175 + 'ms' }}>
        <img src={new URL(`./paper/${letter}.webp`, import.meta.url).href} alt="" draggable={false} />
      </i>)}
  </span>;
}

const SoundPoster = memo(function SoundPoster() {
  const [alternate, setAlternate] = useState(false);
  return <button type="button" className="sound-poster" aria-label="切换构成主义海报构图"
    aria-pressed={alternate}
    onClick={() => setAlternate(value => !value)}
    onPointerMove={event => {
      if (event.pointerType !== 'mouse' || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
      const poster = event.currentTarget;
      const bounds = poster.getBoundingClientRect();
      poster.style.setProperty('--pan', String((event.clientX - bounds.left) / bounds.width - .5));
      poster.style.setProperty('--rise', String((event.clientY - bounds.top) / bounds.height - .5));
    }}
    onPointerLeave={event => {
      event.currentTarget.style.removeProperty('--pan');
      event.currentTarget.style.removeProperty('--rise');
    }}>
    <Herald />
    <Herald right />
    <span className="record-disc" aria-hidden="true" />
    <b lang="ru"><PaperLetters /></b>
    <span className="signal-bars" aria-hidden="true">
      {Array.from({ length: 11 }, (_, i) => <i key={i} style={{ animationDelay: -i * 135 + 'ms' }} />)}
    </span>
  </button>;
});

export function EditionBand({ time }: { time?: string }) {
  const { edition } = useContext(Appearance);
  if (edition === 'classic') return null;
  if (edition === 'print') return <div className="edition-band"><SoundPoster /></div>;
  return <ArchiveStrip time={time} />;
}
