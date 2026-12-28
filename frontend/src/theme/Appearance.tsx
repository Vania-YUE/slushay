import { createContext, memo, useContext, useId, useLayoutEffect, useState, type CSSProperties, type ReactNode } from 'react';
import { ArrowUpRight, AudioLines, Cog, Megaphone, Palette, RadioTower } from 'lucide-react';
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

const motifs = [Cog, RadioTower, Megaphone, AudioLines, ArrowUpRight];
export const EditionBand = memo(function EditionBand({ time }: { time?: string }) {
  const { edition } = useContext(Appearance);
  if (edition === 'classic') return null;
  return <div className="edition-band" aria-hidden="true">
    {edition === 'print' && <div className="broadcast"><b>СЛУШАЙ</b></div>}
    <div className="edition-track">
      {[0, 1].map(copy => <div key={copy}>
        {edition === 'film' ? Array.from({ length: 12 }, (_, i) =>
          <i key={i} style={{
            '--row': Math.floor(i / 3),
            backgroundPositionX: (i % 3) * 50 + '%',
          } as CSSProperties} />) :
          Array.from({ length: 6 }, (_, i) => motifs.map((Icon, j) => <Icon key={i * 5 + j} strokeWidth={2.7} />))}
      </div>)}
    </div>
    {edition === 'film' && <code>{time ? time + ' / 35MM' : '35MM / 24FPS'}</code>}
  </div>;
});
