import { createContext, memo, useCallback, useContext, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react';
import { Palette } from 'lucide-react';
import { preferences } from '../api/session';
import { trackUsageEvent } from '../utils/telemetry';
import {
  buildTrackShots,
  DEFAULT_FILM_REEL_IDS,
  getReelPosterUrl,
  getReelVideoUrl,
  loadSavedFilmReel,
  saveFilmReel,
  type FilmClipId,
} from './filmCatalog';
import './editions.css';

const editions = { classic: '经典', print: '苏联构成主义', film: '电影艺术' };
const filters = { auto: '跟随主题', original: '原色', vintage: '复古低饱和', mono: '黑白', warm: '暖胶片', duo: '双色' };
type Edition = keyof typeof editions;
type Filter = keyof typeof filters;

function saved<T extends string>(key: string, options: Record<T, string>, fallback: T): T {
  const value = preferences.getItem(key);
  return value && Object.hasOwn(options, value) ? value as T : fallback;
}

export const Appearance = createContext({
  edition: 'classic' as Edition,
  filter: 'auto' as Filter,
  choose: (_: Edition) => {},
  changeFilter: (_: Filter) => {},
  filmReel: [...DEFAULT_FILM_REEL_IDS] as FilmClipId[],
  setFilmReel: (_: FilmClipId[]) => {},
  reelRevision: 0,
});

export function AppearanceProvider({ children, setDark }: { children: ReactNode; setDark: (dark: boolean) => void }) {
  const [edition, setEdition] = useState(() => saved<Edition>('studio_edition', editions, 'classic'));
  const [filter, changeFilter] = useState(() => saved<Filter>('studio_cover', filters, 'auto'));
  const [filmReel, setFilmReelState] = useState<FilmClipId[]>(() => loadSavedFilmReel());
  const [reelRevision, setReelRevision] = useState(0);

  const setFilmReel = useCallback((next: FilmClipId[]) => {
    const clean = saveFilmReel(next);
    setFilmReelState(clean);
    setReelRevision((rev) => rev + 1);
  }, []);

  const chooseEdition = useCallback((next: Edition) => {
    setEdition(next);
    trackUsageEvent(undefined, { theme: next });
  }, []);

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
  return (
    <Appearance.Provider value={{ edition, filter, choose: chooseEdition, changeFilter, filmReel, setFilmReel, reelRevision }}>
      {children}
    </Appearance.Provider>
  );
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

export const FILM_HOVER_OPEN_MS = 150;
export const FILM_HOVER_LEAVE_MS = 120;
export const FILM_SHIFT_GUARD_MS = 420;

export type FilmPlaySource = 'mouse' | 'tap' | 'keyboard';

export function computeProjectionBounds(input: {
  x: number;
  offsetWidth: number;
  offsetHeight: number;
  bandWidth: number;
  viewportHeight: number;
  pointerX?: number;
  bandLeft?: number;
  aspectRatio?: number;
  maxHeight?: number;
}) {
  const {
    x,
    offsetWidth,
    offsetHeight,
    bandWidth,
    viewportHeight,
    pointerX,
    bandLeft = 0,
    aspectRatio,
    maxHeight,
  } = input;
  const aspect = aspectRatio && Number.isFinite(aspectRatio) && aspectRatio > 0 ? aspectRatio : 4 / 3;
  let width = Math.max(offsetWidth, Math.min(bandWidth * .87, viewportHeight * .42, 400));
  if (maxHeight && Number.isFinite(maxHeight) && maxHeight > offsetHeight) {
    const innerRatio = Math.max(0.5, (offsetWidth - 6) / offsetWidth);
    const maxWidthForHeight = (maxHeight * aspect) / innerRatio;
    width = Math.max(offsetWidth, Math.min(width, maxWidthForHeight));
  }
  const extra = width - offsetWidth;
  const maxLeft = Math.max(0, bandWidth - width);
  let targetLeft = Math.max(0, Math.min(x - extra / 2, maxLeft));
  if (pointerX !== undefined && Number.isFinite(pointerX)) {
    const px = pointerX - bandLeft;
    const pad = Math.min(56, width * .2);
    if (px > targetLeft + width - pad) {
      targetLeft = Math.max(0, Math.min(maxLeft, px - width + pad));
    } else if (px < targetLeft + pad) {
      targetLeft = Math.max(0, Math.min(maxLeft, px - pad));
    }
  }
  const shift = x - targetLeft;
  const scale = width / offsetWidth;
  const innerWidth = Math.max(1, width - 6 * scale); // Exclude the two scaled 3px borders.
  const height = Math.max(offsetHeight, innerWidth / aspect);
  return {
    targetLeft,
    width,
    height,
    shift,
    extra,
    scale,
    heightScale: height / offsetHeight,
    growth: height - offsetHeight,
  };
}

// Keep the moving track at its original width so it resumes at the same frame.
function projection(button: HTMLButtonElement, index: number, pointerX?: number, aspectRatio?: number) {
  const band = button.closest('.edition-band')!.getBoundingClientRect();
  const frame = button.getBoundingClientRect();
  const isCompactStudy = Boolean(button.closest('.study'));
  // A neighboring frame may still be sliding back from the last preview.
  const matrix = new DOMMatrixReadOnly(getComputedStyle(button).transform.replace('none', ''));
  const x = frame.left - band.left - matrix.m41;
  const bounds = computeProjectionBounds({
    x,
    offsetWidth: button.offsetWidth,
    offsetHeight: button.offsetHeight,
    bandWidth: band.width,
    viewportHeight: window.innerHeight,
    pointerX,
    bandLeft: band.left,
    aspectRatio,
    maxHeight: isCompactStudy ? Math.min(window.innerHeight * .28, 220) : undefined,
  });
  return {
    index,
    shift: bounds.shift,
    extra: bounds.extra,
    scale: bounds.scale,
    heightScale: bounds.heightScale,
    growth: bounds.growth,
  };
}

export function createFilmHoverController(options: {
  openDelayMs?: number;
  leaveDelayMs?: number;
  shiftGuardMs?: number;
  now?: () => number;
  onActivate: (id: number, source: FilmPlaySource, pointerX: number, pointerY: number) => void;
  onStop: () => void;
}) {
  const openDelayMs = options.openDelayMs ?? FILM_HOVER_OPEN_MS;
  const leaveDelayMs = options.leaveDelayMs ?? FILM_HOVER_LEAVE_MS;
  const shiftGuardMs = options.shiftGuardMs ?? FILM_SHIFT_GUARD_MS;
  const now = options.now ?? (() => (typeof performance !== 'undefined' ? performance.now() : Date.now()));

  let activeId: number | null = null;
  let activeSource: FilmPlaySource | null = null;
  let pendingId: number | null = null;
  let openTimer: ReturnType<typeof setTimeout> | null = null;
  let leaveTimer: ReturnType<typeof setTimeout> | null = null;
  let lastPointer = { x: NaN, y: NaN, type: '' };
  let triggerPoint: { x: number; y: number; until: number } | null = null;

  const clearTimers = () => {
    if (openTimer !== null) {
      clearTimeout(openTimer);
      openTimer = null;
    }
    if (leaveTimer !== null) {
      clearTimeout(leaveTimer);
      leaveTimer = null;
    }
    pendingId = null;
  };

  const stop = (keepShiftGuard = false) => {
    clearTimers();
    if (keepShiftGuard && activeSource === 'mouse' && Number.isFinite(lastPointer.x) && Number.isFinite(lastPointer.y)) {
      triggerPoint = { x: lastPointer.x, y: lastPointer.y, until: now() + shiftGuardMs };
    } else {
      triggerPoint = null;
    }
    activeId = null;
    activeSource = null;
    options.onStop();
  };

  const armMouseOpen = (id: number) => {
    if (pendingId === id && openTimer !== null) return;
    if (openTimer !== null) {
      clearTimeout(openTimer);
      openTimer = null;
    }
    pendingId = id;
    openTimer = setTimeout(() => {
      openTimer = null;
      if (pendingId !== id) return;
      pendingId = null;
      activateNow(id, 'mouse', lastPointer.x, lastPointer.y);
    }, openDelayMs);
  };

  const isGuardedStationary = (x: number, y: number) =>
    Boolean(triggerPoint && now() < triggerPoint.until && Math.hypot(x - triggerPoint.x, y - triggerPoint.y) < 8);

  const activateNow = (id: number, source: FilmPlaySource, x = lastPointer.x, y = lastPointer.y) => {
    clearTimers();
    activeId = id;
    activeSource = source;
    if (source === 'mouse' && Number.isFinite(x) && Number.isFinite(y)) {
      triggerPoint = { x, y, until: now() + shiftGuardMs };
    } else {
      triggerPoint = null;
    }
    options.onActivate(id, source, x, y);
  };

  return {
    getState: () => ({ activeId, activeSource, pendingId }),
    onPointerDown(pointerType: string, x: number, y: number) {
      lastPointer = { x, y, type: pointerType };
    },
    onBandPointerMove(pointerType: string, x: number, y: number) {
      if (pointerType === 'mouse') {
        lastPointer = { x, y, type: 'mouse' };
      }
    },
    onFramePointerEnter(id: number, pointerType: string, x: number, y: number) {
      if (pointerType !== 'mouse') return;
      lastPointer = { x, y, type: 'mouse' };
      if (leaveTimer !== null) {
        clearTimeout(leaveTimer);
        leaveTimer = null;
      }
      if (activeId === id) return;
      // Ignore synthetic enter events fired while frames expand, switch, or collapse under a stationary cursor.
      if (isGuardedStationary(x, y)) {
        return;
      }
      armMouseOpen(id);
    },
    onFramePointerMove(id: number, pointerType: string, x: number, y: number) {
      if (pointerType !== 'mouse') return;
      lastPointer = { x, y, type: 'mouse' };
      if (activeId === id) return;
      if (isGuardedStationary(x, y)) return;
      if (leaveTimer !== null) {
        clearTimeout(leaveTimer);
        leaveTimer = null;
      }
      armMouseOpen(id);
    },
    onFramePointerLeave(id: number, pointerType: string) {
      if (pointerType !== 'mouse') return;
      if (pendingId === id && openTimer !== null) {
        clearTimeout(openTimer);
        openTimer = null;
        pendingId = null;
      }
      if (activeId === id && activeSource === 'mouse') {
        if (leaveTimer !== null) clearTimeout(leaveTimer);
        leaveTimer = setTimeout(() => {
          leaveTimer = null;
          if (activeId === id && pendingId === null) {
            stop(true);
          }
        }, leaveDelayMs);
      }
    },
    onBandPointerLeave(pointerType: string) {
      if (pointerType !== 'mouse') return;
      clearTimers();
      triggerPoint = null;
      if (activeSource !== 'keyboard') {
        activeId = null;
        activeSource = null;
        options.onStop();
      }
    },
    onFrameClick(id: number, detail: number, x: number, y: number) {
      const isKeyboard = detail === 0;
      const isMouse = !isKeyboard && lastPointer.type === 'mouse';
      clearTimers();
      if (isMouse) {
        if (activeId !== id) activateNow(id, 'mouse', x, y);
        return;
      }
      if (activeId === id) {
        stop();
      } else {
        activateNow(id, isKeyboard ? 'keyboard' : 'tap', x, y);
      }
    },
    onTrackBlur() {
      if (activeSource === 'keyboard') stop();
    },
    onEscape() {
      stop();
    },
    onVideoError(id: number) {
      if (activeId === id) stop();
    },
    reset: () => stop(false),
    dispose: clearTimers,
  };
}

export const ArchiveStrip = memo(function ArchiveStrip({ time }: { time?: string }) {
  const { filmReel, reelRevision } = useContext(Appearance);
  const trackShots = useMemo(() => buildTrackShots(filmReel, 12), [filmReel]);
  const trackShotsRef = useRef(trackShots);
  trackShotsRef.current = trackShots;
  const [playing, setPlaying] = useState<ReturnType<typeof projection> | null>(null);
  const [flashLoad, setFlashLoad] = useState(false);
  const buttonsRef = useRef<Map<number, HTMLButtonElement>>(new Map());
  const controllerRef = useRef<ReturnType<typeof createFilmHoverController> | null>(null);

  if (!controllerRef.current) {
    controllerRef.current = createFilmHoverController({
      onActivate: (id, source, x) => {
        const btn = buttonsRef.current.get(id);
        if (!btn || !btn.isConnected) return;
        const shots = trackShotsRef.current;
        const aspectRatio = shots.length > 0 ? shots[id % shots.length]?.aspectRatio : undefined;
        setPlaying(projection(btn, id, source === 'mouse' ? x : undefined, aspectRatio));
      },
      onStop: () => setPlaying(null),
    });
  }
  const controller = controllerRef.current;

  useEffect(() => () => controller.dispose(), [controller]);

  useEffect(() => {
    controller.reset();
    if (reelRevision === 0) return;
    setFlashLoad(true);
    const t = window.setTimeout(() => setFlashLoad(false), 760);
    return () => window.clearTimeout(t);
  }, [controller, reelRevision]);

  useLayoutEffect(() => {
    const reset = () => controller.reset();
    window.addEventListener('resize', reset);
    return () => window.removeEventListener('resize', reset);
  }, [controller]);

  const distinctShown = Math.min(3, filmReel.length);

  return <div className={`edition-band ${flashLoad ? 'is-reel-loaded' : ''}`.trim()} style={{ '--growth': (playing?.growth ?? 0) + 'px' } as CSSProperties}
    onPointerMove={event => controller.onBandPointerMove(event.pointerType, event.clientX, event.clientY)}
    onPointerLeave={event => controller.onBandPointerLeave(event.pointerType)}>
  <div key={reelRevision} className="edition-track" data-playing={!!playing}
    style={{ '--holes': trackShots.length * 4 } as CSSProperties}
    onBlur={event => {
      if (!event.currentTarget.contains(event.relatedTarget)) {
        controller.onTrackBlur();
        if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
          event.currentTarget.parentElement?.scrollTo(0, 0);
        }
      }
    }}
    onKeyDown={event => { if (event.key === 'Escape') controller.onEscape(); }}>
    {[0, 1].map(copy => <div key={copy}>
      {trackShots.map((clip, index) => {
        const id = copy * trackShots.length + index;
        const active = id === playing?.index;
        return <button type="button" key={`${clip.id}-${index}`} tabIndex={copy ? -1 : 0}
          ref={el => {
            if (el) buttonsRef.current.set(id, el);
            else buttonsRef.current.delete(id);
          }}
          data-clip-id={clip.id}
          aria-label={`${active ? '停止' : '播放'} ${clip.filmTitle}（${clip.shotTitle}）· 镜头 ${index + 1}`}
          aria-pressed={active}
          style={{
            transform: playing ? `translateX(${(id > playing.index ? playing.extra : 0) - playing.shift}px) scale(${active ? playing.scale : 1}, ${active ? playing.heightScale : 1})` : undefined,
            backgroundImage: `url("${getReelPosterUrl(clip.id)}")`,
            ...(active && playing ? { '--sx': String(playing.scale), '--sy': String(playing.heightScale) } : {}),
          } as CSSProperties}
          onFocus={event => {
            if (event.currentTarget.matches(':focus-visible')) {
              event.currentTarget.scrollIntoView({ block: 'nearest', inline: 'nearest' });
            }
          }}
          onPointerDown={event => controller.onPointerDown(event.pointerType, event.clientX, event.clientY)}
          onPointerEnter={event => controller.onFramePointerEnter(id, event.pointerType, event.clientX, event.clientY)}
          onPointerMove={event => controller.onFramePointerMove(id, event.pointerType, event.clientX, event.clientY)}
          onPointerLeave={event => controller.onFramePointerLeave(id, event.pointerType)}
          onClick={event => controller.onFrameClick(id, event.detail, event.clientX, event.clientY)}>
          {active && <span className="edition-frame-media" aria-hidden="true">
            <img src={getReelPosterUrl(clip.id)} alt="" draggable={false} />
            <video muted playsInline autoPlay loop
              src={getReelVideoUrl(clip.id)}
              onError={() => controller.onVideoError(id)} />
          </span>}
          {index < distinctShown && !active && <small>{clip.filmTitle} · {clip.year}</small>}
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
