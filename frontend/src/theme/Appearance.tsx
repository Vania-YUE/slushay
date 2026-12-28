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

const stills = [
  ['eye', 'Человек с киноаппаратом · 1929'], ['sky', 'Земля · 1930'],
  ['sailors', 'Броненосец Потёмкин · 1925'], ['bridge'], ['face'], ['street'],
  ['field'], ['camera'], ['lion'], ['city'], ['steps'], ['car'],
];

const ArchiveStrip = memo(function ArchiveStrip() {
  return <div className="edition-track">
    {[0, 1].map(copy => <div key={copy}>
      {stills.map(([name, title]) => <i key={name} style={{
        backgroundImage: `url("${new URL(`./archive/${name}.webp`, import.meta.url).href}")`,
      }}>{title && <small>{title}</small>}</i>)}
    </div>)}
  </div>;
});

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
    <span className="record-disc" aria-hidden="true" />
    <b lang="ru">СЛУШАЙ</b>
    <span className="signal-bars" aria-hidden="true">
      {Array.from({ length: 11 }, (_, i) => <i key={i} style={{ animationDelay: -i * 135 + 'ms' }} />)}
    </span>
    <span className="red-wedge" aria-hidden="true" />
  </button>;
});

export function EditionBand({ time }: { time?: string }) {
  const { edition } = useContext(Appearance);
  if (edition === 'classic') return null;
  if (edition === 'print') return <div className="edition-band"><SoundPoster /></div>;
  return <div className="edition-band" aria-hidden="true">
    <ArchiveStrip /><code>{time ? time + ' / 35MM' : '35MM'}</code>
  </div>;
}
