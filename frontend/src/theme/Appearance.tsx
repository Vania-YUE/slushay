import { createContext, memo, useContext, useId, useLayoutEffect, useState, type ReactNode } from 'react';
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

const ArchiveStrip = memo(function ArchiveStrip() {
  const [playing, setPlaying] = useState<string | null>(null);
  return <div className="edition-track" data-playing={!!playing}
    onBlur={event => {
      if (!event.currentTarget.contains(event.relatedTarget) && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
        event.currentTarget.parentElement?.scrollTo(0, 0);
      }
    }}
    onKeyDown={event => { if (event.key === 'Escape') setPlaying(null); }}>
    {[0, 1].map(copy => <div key={copy}>
      {shots.map(([name, film], index) => {
        const id = copy + name;
        const active = id === playing;
        const stop = () => setPlaying(current => current === id ? null : current);
        return <button type="button" key={name} tabIndex={copy ? -1 : 0}
          aria-label={`${active ? '停止' : '播放'} ${films[film]} · 镜头 ${index + 1}`}
          aria-pressed={active}
          style={{ backgroundImage: `url("${new URL(`./reels/${name}.webp`, import.meta.url).href}")` }}
          onFocus={event => {
            if (event.currentTarget.matches(':focus-visible')) {
              event.currentTarget.scrollIntoView({ block: 'nearest', inline: 'nearest' });
            }
          }}
          onClick={() => setPlaying(active ? null : id)}>
          {active && <video muted playsInline autoPlay aria-hidden="true"
            src={new URL(`./reels/${name}.mp4`, import.meta.url).href}
            onEnded={stop} onError={stop} />}
          {index < 3 && !active && <small>{films[film]}</small>}
        </button>;
      })}
    </div>)}
  </div>;
});

function Herald({ right = false }: { right?: boolean }) {
  return <span className={right ? 'herald east' : 'herald west'} aria-hidden="true">
    <svg viewBox="0 0 176 120" fill="var(--ink)">
      <circle cx="47" cy="62" r="55" fill="var(--stock)" />
      <path d="M0 120V97L34 78 31 60 17 45 28 17 59 11 73 25 74 39 84 51 76 54 79 61 75 65 76 73 58 79 62 88 91 120Z"/>
      <path fill="var(--stock)" d="M49 32 70 26 71 41 79 49 70 50 74 56 57 59 65 51 51 47Z"/>
      <path d="m55 39 15-3-5 5zM51 30l22-5 12 3-28 6z"/>
      {right ? <path fill="var(--red)" d="M0 74 15 28Q20 3 58 6L72 23 37 39 25 74 38 98 6 79 1 107Z"/> :
        <path fill="var(--red)" d="M9 25 55 2 86 13 73 25 18 39Z"/>}
      <path fill="var(--red)" d="M12 120 42 83 51 111 62 89 76 120Z"/>
      <path d="M70 56 94 52 159 16 171 92 95 66 70 64Z" stroke="var(--stock)" strokeWidth="3"/>
      <path fill="var(--red)" d="m94 56 62-34 4 27-66 12z"/>
      <ellipse cx="164" cy="54" rx="8" ry="38" transform="rotate(-9 164 54)" fill="var(--stock)" stroke="var(--ink)" strokeWidth="4"/>
      <path d="m82 120 19-37-8-11 4-10 6 4 4-5 15 10-5 14-11 7-4 28Z" stroke="var(--stock)" strokeWidth="3"/>
      <path fill="none" stroke="var(--stock)" strokeWidth="2" d="m105 68 12 6m-15 0 12 6"/>
    </svg>
    <span lang="ru">{right ? 'СЛОВО' : 'ГОЛОС'}</span>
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
    <b lang="ru">СЛУШАЙ</b>
    <span className="signal-bars" aria-hidden="true">
      {Array.from({ length: 11 }, (_, i) => <i key={i} style={{ animationDelay: -i * 135 + 'ms' }} />)}
    </span>

  </button>;
});

export function EditionBand({ time }: { time?: string }) {
  const { edition } = useContext(Appearance);
  if (edition === 'classic') return null;
  if (edition === 'print') return <div className="edition-band"><SoundPoster /></div>;
  return <div className="edition-band">
    <ArchiveStrip /><code aria-hidden="true">{time ? time + ' / 35MM' : '35MM'}</code>
  </div>;
}
