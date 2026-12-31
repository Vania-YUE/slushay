import React, { useContext, useEffect, useId, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Check, RotateCcw, X } from 'lucide-react';
import { Appearance } from './Appearance';
import {
  DEFAULT_FILM_REEL_IDS,
  FILM_CATALOG,
  FILM_CLIP_MAP,
  getReelPosterUrl,
  getReelVideoUrl,
  replaceReelSlot,
  type FilmClip,
  type FilmClipId,
} from './filmCatalog';

/**
 * Realistic sculpted vintage 35mm cinema projector silhouette for the homepage topbar.
 * Integrates organically with the dark silver-gelatin film edition (no boxy pill frame).
 */
export function FilmProjectorSculpture({ compact = false }: { compact?: boolean }) {
  const uid = useId().replace(/:/g, '');
  const bodyGrad = `proj-body-${uid}`;
  const metalGrad = `proj-metal-${uid}`;
  const beamGrad = `proj-beam-${uid}`;

  return (
    <svg
      width={compact ? 26 : 48}
      height={compact ? 20 : 34}
      viewBox="0 0 64 44"
      fill="none"
      aria-hidden="true"
      className="projector-sculpture"
    >
      <defs>
        <linearGradient id={bodyGrad} x1="12" y1="16" x2="44" y2="38" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#3a3630" />
          <stop offset="52%" stopColor="#201e1b" />
          <stop offset="100%" stopColor="#121110" />
        </linearGradient>
        <linearGradient id={metalGrad} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stopColor="#f5ebd1" />
          <stop offset="55%" stopColor="#bfb398" />
          <stop offset="100%" stopColor="#7a7160" />
        </linearGradient>
        <linearGradient id={beamGrad} x1="48" y1="26" x2="64" y2="26" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#fff4cf" stopOpacity="0.68" />
          <stop offset="100%" stopColor="#fff4cf" stopOpacity="0" />
        </linearGradient>
      </defs>

      {/* Subtle volumetric light beam emerging from the lens on hover */}
      <polygon
        className="proj-btn-beam"
        points="49,22.5 64,14.5 64,37.5 49,29.5"
        fill={`url(#${beamGrad})`}
      />

      {/* Angled reel arms connecting spools to the body */}
      <path d="M18 13L22 20M36 14L33 20" stroke={`url(#${metalGrad})`} strokeWidth="2.1" strokeLinecap="round" />

      {/* Left (supply) 35mm reel */}
      <g className="projector-reel reel-left">
        <circle cx="17" cy="11.5" r="8.6" fill="#141311" stroke={`url(#${metalGrad})`} strokeWidth="1.5" />
        <circle cx="17" cy="11.5" r="6.3" fill="none" stroke="#6f6758" strokeWidth="1.3" strokeDasharray="3.8 2.4" />
        <path d="M17 3.8v4.6M17 14.6v4.6M9.3 11.5h4.6M20.1 11.5h4.6" stroke="#d9ccb0" strokeWidth="1.15" />
        <circle cx="17" cy="11.5" r="2.2" fill={`url(#${metalGrad})`} />
        <circle cx="17" cy="11.5" r="0.8" fill="#141311" />
      </g>

      {/* Right (take-up) 35mm reel */}
      <g className="projector-reel reel-right">
        <circle cx="36.5" cy="13" r="7.2" fill="#141311" stroke={`url(#${metalGrad})`} strokeWidth="1.45" />
        <circle cx="36.5" cy="13" r="5" fill="none" stroke="#6f6758" strokeWidth="1.2" strokeDasharray="3.2 2.1" />
        <path d="M36.5 6.4v3.8M36.5 15.8v3.8M29.9 13h3.8M39.3 13h3.8" stroke="#d9ccb0" strokeWidth="1.05" />
        <circle cx="36.5" cy="13" r="1.9" fill={`url(#${metalGrad})`} />
        <circle cx="36.5" cy="13" r="0.7" fill="#141311" />
      </g>

      {/* Film loop entering top gate */}
      <path d="M23.5 17.5C26.5 19.6 29.5 19.6 32.5 18" stroke="#e5d7b5" strokeWidth="1.1" strokeDasharray="2 1.2" />

      {/* Lamp house & mechanical chassis */}
      <rect x="9.5" y="19.5" width="31.5" height="16.2" rx="2.6" fill={`url(#${bodyGrad})`} stroke={`url(#${metalGrad})`} strokeWidth="1.35" />
      {/* Rear lamp ventilation louvers */}
      <path d="M13 23.2h8.5M13 26.2h8.5M13 29.2h8.5M13 32.2h8.5" stroke="#7d7463" strokeWidth="1.1" strokeLinecap="round" />
      {/* Mechanical control dial */}
      <circle cx="26.5" cy="30.6" r="2.2" fill="#151412" stroke="#cfc2a5" strokeWidth="1.1" />
      {/* Illuminated 35mm film gate window */}
      <rect x="31.2" y="22.8" width="6.4" height="6.4" rx="1" fill="#f7e5b4" stroke="#d7c9a8" strokeWidth="0.9" className="proj-btn-gate" />

      {/* Stepped cinema lens barrel */}
      <rect x="41" y="23.2" width="3.8" height="7.6" rx="0.8" fill="#2c2924" stroke="#cfc2a5" strokeWidth="1.1" />
      <path d="M44.8 23.5L50 20.6V33.4L44.8 30.5Z" fill="#221f1b" stroke={`url(#${metalGrad})`} strokeWidth="1.25" strokeLinejoin="round" />
      <ellipse cx="50" cy="27" rx="1.4" ry="5.6" fill="#fff2cc" className="proj-btn-lens" />

      {/* Vintage tripod pedestal base */}
      <path d="M16 35.8L11.5 42M34 35.8L38.5 42M25 35.8V41.5" stroke={`url(#${metalGrad})`} strokeWidth="1.75" strokeLinecap="round" />
      <path d="M14.5 39.2H35.5" stroke="#857b69" strokeWidth="1.1" />
    </svg>
  );
}

function VintageProjectorRig({ spinning = true }: { spinning?: boolean }) {
  return (
    <svg
      viewBox="0 0 180 128"
      className={`projector-rig ${spinning ? 'is-spinning' : ''}`}
      aria-hidden="true"
    >
      <g className="rig-reel rig-reel-back">
        <circle cx="52" cy="34" r="24" fill="#171614" stroke="#e4dac2" strokeWidth="2.6" />
        <circle cx="52" cy="34" r="18" fill="none" stroke="#8b8270" strokeWidth="1.2" strokeDasharray="7 5" />
        <circle cx="52" cy="34" r="5" fill="#e4dac2" />
        <path d="M52 10v14M52 44v14M28 34h14M62 34h14" stroke="#d5cab0" strokeWidth="2" />
      </g>
      <g className="rig-reel rig-reel-front">
        <circle cx="104" cy="38" r="20" fill="#171614" stroke="#e4dac2" strokeWidth="2.4" />
        <circle cx="104" cy="38" r="14" fill="none" stroke="#8b8270" strokeWidth="1.1" strokeDasharray="6 4" />
        <circle cx="104" cy="38" r="4.5" fill="#e4dac2" />
        <path d="M104 18v11M104 47v11M84 38h11M113 38h11" stroke="#d5cab0" strokeWidth="1.8" />
      </g>
      <path d="M68 52c8 6 14 7 24 4" fill="none" stroke="#f0e4c8" strokeWidth="2" strokeDasharray="3 2" />
      <rect x="26" y="58" width="96" height="48" rx="7" fill="#1d1b18" stroke="#cfc5ae" strokeWidth="2.2" />
      <rect x="36" y="68" width="44" height="28" rx="3" fill="#0f0e0d" stroke="#5d574c" strokeWidth="1.4" />
      <rect x="88" y="69" width="24" height="24" rx="2.5" fill="#111" stroke="#e7dbb9" strokeWidth="1.6" />
      <rect x="92" y="73" width="16" height="16" rx="1" fill="#f7e8be" className="rig-gate-glow" />
      <path d="M122 69h18l16-8v40l-16-8h-18z" fill="#25221e" stroke="#dfd4bc" strokeWidth="2" strokeLinejoin="round" />
      <ellipse cx="156" cy="81" rx="4.5" ry="18" fill="#fbf0cf" opacity="0.88" className="rig-lens-glow" />
      <path d="M48 106l-12 18M98 106l12 18M73 106v18" stroke="#a39a88" strokeWidth="3" strokeLinecap="round" />
    </svg>
  );
}

type ModalStage = 'boot' | 'library' | 'loading';

function ClipLibraryCard({
  clip,
  isCurrentSlotClip,
  usedSlots,
  activeSlotIndex,
  onPick,
}: {
  clip: FilmClip;
  isCurrentSlotClip: boolean;
  usedSlots: number[];
  activeSlotIndex: number;
  onPick: (id: FilmClipId) => void;
}) {
  const [hovered, setHovered] = useState(false);
  const timerRef = useRef<number | null>(null);
  const reducedMotion = useMemo(
    () => typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches,
    [],
  );

  useEffect(() => () => {
    if (timerRef.current !== null) window.clearTimeout(timerRef.current);
  }, []);

  return (
    <button
      type="button"
      className={`proj-clip-card ${isCurrentSlotClip ? 'is-selected' : ''}`}
      aria-pressed={isCurrentSlotClip}
      aria-label={`将第 ${activeSlotIndex + 1} 格替换为 ${clip.filmTitle}（${clip.shotTitle}）`}
      onClick={() => onPick(clip.id as FilmClipId)}
      onPointerEnter={(e) => {
        if (e.pointerType !== 'mouse' || reducedMotion) return;
        if (timerRef.current !== null) window.clearTimeout(timerRef.current);
        timerRef.current = window.setTimeout(() => {
          timerRef.current = null;
          setHovered(true);
        }, 160);
      }}
      onPointerLeave={() => {
        if (timerRef.current !== null) {
          window.clearTimeout(timerRef.current);
          timerRef.current = null;
        }
        setHovered(false);
      }}
    >
      <span className="proj-clip-thumb">
        <img src={getReelPosterUrl(clip.id)} alt={`${clip.filmTitle} · ${clip.shotTitle}`} loading="lazy" />
        {hovered && (
          <video
            muted
            autoPlay
            loop
            playsInline
            aria-hidden="true"
            src={getReelVideoUrl(clip.id)}
          />
        )}
        {clip.isNew && <span className="proj-badge-new">新收录</span>}
        {isCurrentSlotClip ? (
          <span className="proj-clip-check is-current" aria-hidden="true">
            <Check size={12} strokeWidth={2.8} />
            <em>第 {activeSlotIndex + 1} 格</em>
          </span>
        ) : usedSlots.length > 0 ? (
          <span className="proj-clip-check is-used" aria-hidden="true">
            <em>#{usedSlots.map((n) => n + 1).join(',')}</em>
          </span>
        ) : (
          <span className="proj-clip-check" aria-hidden="true">
            <em>替换此格</em>
          </span>
        )}
      </span>
      <span className="proj-clip-meta">
        <strong>{clip.filmTitle}</strong>
        <span className="proj-clip-shot">{clip.shotTitle}</span>
        <span className="proj-clip-sub">{clip.director} · {clip.year}</span>
      </span>
    </button>
  );
}

export function FilmProjectorModal({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const { filmReel, setFilmReel } = useContext(Appearance);
  const filmReelRef = useRef(filmReel);
  filmReelRef.current = filmReel;

  const [initialReel, setInitialReel] = useState<FilmClipId[]>(filmReel);
  const [draft, setDraft] = useState<FilmClipId[]>(filmReel);
  const [activeSlot, setActiveSlot] = useState(0);
  const [justReplacedSlot, setJustReplacedSlot] = useState<number | null>(null);
  const [stage, setStage] = useState<ModalStage>('boot');
  const [stageNotice, setStageNotice] = useState('');
  const timersRef = useRef<number[]>([]);

  const clearAllTimers = () => {
    for (const t of timersRef.current) window.clearTimeout(t);
    timersRef.current = [];
  };

  useEffect(() => {
    if (!open) {
      clearAllTimers();
      return;
    }
    const base = [...filmReelRef.current];
    setInitialReel(base);
    setDraft(base);
    setActiveSlot(0);
    setJustReplacedSlot(null);
    setStageNotice('');
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    if (reduced) {
      setStage('library');
      return;
    }
    setStage('boot');
    const t = window.setTimeout(() => setStage('library'), 860);
    timersRef.current.push(t);
    return clearAllTimers;
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && stage !== 'loading') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, stage, onClose]);

  const worldClips = useMemo(() => FILM_CATALOG.filter((c) => c.group === 'world'), []);
  const sovietClips = useMemo(() => FILM_CATALOG.filter((c) => c.group === 'soviet'), []);

  const changedIndices = useMemo(() => {
    const out: number[] = [];
    for (let i = 0; i < draft.length; i++) {
      if (draft[i] !== initialReel[i]) out.push(i);
    }
    return out;
  }, [draft, initialReel]);

  const handleReplaceSingleSlot = (clipId: FilmClipId) => {
    const next = replaceReelSlot(draft, activeSlot, clipId);
    setDraft(next);
    const clip = FILM_CLIP_MAP.get(clipId);
    setStageNotice(clip ? `已将第 ${activeSlot + 1} 格换为《${clip.filmTitle}》· ${clip.shotTitle}` : '');
    setJustReplacedSlot(activeSlot);
    const t = window.setTimeout(() => setJustReplacedSlot((cur) => (cur === activeSlot ? null : cur)), 650);
    timersRef.current.push(t);
  };

  const handleRevertSlot = (idx: number) => {
    if (idx < 0 || idx >= initialReel.length) return;
    setDraft((prev) => replaceReelSlot(prev, idx, initialReel[idx]));
    setStageNotice(`已还原第 ${idx + 1} 格`);
  };

  const handleResetDefault = () => {
    setDraft([...DEFAULT_FILM_REEL_IDS]);
    setActiveSlot(0);
    setStageNotice('已恢复默认 12 格胶片');
  };

  const handleLoadIntoProjector = () => {
    if (draft.length === 0 || stage === 'loading') return;
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    if (reduced) {
      setFilmReel(draft);
      onClose();
      return;
    }
    clearAllTimers();
    setStage('loading');
    const applyTimer = window.setTimeout(() => {
      setFilmReel(draft);
    }, 980);
    const closeTimer = window.setTimeout(() => {
      onClose();
    }, 1680);
    timersRef.current.push(applyTimer, closeTimer);
  };

  // For the loading projection animation, highlight the newly replaced clip(s) first!
  const featuredClips = useMemo(() => {
    const ids = changedIndices.length > 0 ? changedIndices.map((i) => draft[i]) : draft.slice(0, 6);
    const unique: FilmClip[] = [];
    for (const id of ids) {
      const c = FILM_CLIP_MAP.get(id);
      if (c) unique.push(c);
    }
    return unique.length > 0 ? unique : [FILM_CATALOG[0]];
  }, [changedIndices, draft]);

  if (!open) return null;

  const previewHero = featuredClips[0];
  const ribbonClips = (changedIndices.length > 0
    ? [...featuredClips, ...draft.slice(0, 4).map((id) => FILM_CLIP_MAP.get(id)).filter((c): c is FilmClip => Boolean(c))]
    : draft.slice(0, 6).map((id) => FILM_CLIP_MAP.get(id)).filter((c): c is FilmClip => Boolean(c))
  ).slice(0, 6);

  const activeSlotClip = FILM_CLIP_MAP.get(draft[activeSlot]);

  return createPortal(
    <div
      className="projector-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="电影放映机与单格胶片切片库"
      onClick={(e) => {
        if (e.target === e.currentTarget && stage !== 'loading') onClose();
      }}
    >
      <div className={`projector-dialog stage-${stage}`}>
        {stage === 'boot' && (
          <div className="projector-stage-screen" aria-live="polite">
            <div className="projector-boot-assembly">
              <div className="projector-boot-cartridge" aria-hidden="true">
                <span>35MM</span>
              </div>
              <VintageProjectorRig spinning />
              <div className="projector-light-cone" aria-hidden="true" />
            </div>
            <div className="projector-stage-caption">
              <strong>35MM 放映室启机</strong>
              <span>正在展开当前胶卷与切片库…</span>
            </div>
          </div>
        )}

        {stage === 'loading' && (
          <div className="projector-stage-screen is-projecting" aria-live="polite">
            <div className="projector-thread-theater">
              <div className="projector-feed-ribbon" aria-hidden="true">
                <div className="projector-feed-track">
                  {ribbonClips.map((clip, i) => (
                    <span key={`${clip.id}-${i}`} className="projector-feed-cell">
                      <img src={getReelPosterUrl(clip.id)} alt="" />
                    </span>
                  ))}
                </div>
              </div>

              <VintageProjectorRig spinning />

              <div className="projector-output-beam" aria-hidden="true" />
              <div className="projector-silver-screen">
                <video
                  muted
                  autoPlay
                  loop
                  playsInline
                  poster={getReelPosterUrl(previewHero.id)}
                  src={getReelVideoUrl(previewHero.id)}
                />
                <span className="projector-screen-gate" aria-hidden="true">35MM · NOW SCREENING</span>
                <span className="projector-screen-title">
                  {previewHero.filmTitle} · {previewHero.shotTitle}
                </span>
              </div>
            </div>
            <div className="projector-stage-caption">
              <strong>
                {changedIndices.length > 0
                  ? `正在将新替换的 ${changedIndices.length} 个切片装入放映机`
                  : '正在重新装入 35mm 胶卷'}
              </strong>
              <span>
                {featuredClips.slice(0, 3).map((c) => `《${c.filmTitle}》`).join(' · ')}
                {featuredClips.length > 3 ? ' …' : ''}
              </span>
            </div>
          </div>
        )}

        {stage === 'library' && (
          <>
            <header className="projector-head">
              <div className="projector-head-title">
                <FilmProjectorSculpture compact />
                <div>
                  <h2>电影放映机 · 单格换片台</h2>
                  <p>先点选上方胶片条中的任意一格，再从下方切片库挑一部电影单独替换</p>
                </div>
              </div>
              <button
                type="button"
                className="projector-close"
                aria-label="关闭电影放映机"
                onClick={onClose}
              >
                <X size={18} />
              </button>
            </header>

            {/* Current 35mm reel slots: click ANY single slot to replace just that slot */}
            <section className="projector-slot-bar" aria-label="当前胶片槽位（点击单格选择替换位置）">
              <div className="projector-slot-bar-head">
                <span className="projector-slot-focus-label">
                  当前替换：<strong>第 {activeSlot + 1} 格</strong>
                  {activeSlotClip && (
                    <em>（{activeSlotClip.filmTitle} · {activeSlotClip.shotTitle}）</em>
                  )}
                </span>
                {changedIndices.includes(activeSlot) && (
                  <button
                    type="button"
                    className="projector-slot-undo"
                    onClick={() => handleRevertSlot(activeSlot)}
                  >
                    还原第 {activeSlot + 1} 格
                  </button>
                )}
              </div>

              <div className="projector-slot-strip" role="listbox" aria-label="35mm 胶片槽位列表">
                {draft.map((clipId, idx) => {
                  const clip = FILM_CLIP_MAP.get(clipId);
                  if (!clip) return null;
                  const isFocused = idx === activeSlot;
                  const isChanged = clipId !== initialReel[idx];
                  const isPulsing = idx === justReplacedSlot;
                  return (
                    <button
                      key={idx}
                      type="button"
                      role="option"
                      aria-selected={isFocused}
                      className={[
                        'projector-slot-cell',
                        isFocused ? 'is-focused' : '',
                        isChanged ? 'is-changed' : '',
                        isPulsing ? 'is-pulsing' : '',
                      ].filter(Boolean).join(' ')}
                      onClick={() => {
                        setActiveSlot(idx);
                        setStageNotice('');
                      }}
                    >
                      <span className="projector-slot-num">#{idx + 1}</span>
                      {isChanged && <span className="projector-slot-dot" title="已替换" />}
                      <img src={getReelPosterUrl(clip.id)} alt={`第 ${idx + 1} 格：${clip.filmTitle}`} />
                      <span className="projector-slot-name">{clip.filmTitle}</span>
                    </button>
                  );
                })}
              </div>
            </section>

            <div className="projector-body">
              <section className="projector-section" aria-label="世界电影艺术新收录">
                <div className="projector-section-head">
                  <h3>世界电影艺术（新收录）</h3>
                  <span>悬停试映 · 点击即替换第 {activeSlot + 1} 格</span>
                </div>
                <div className="projector-grid">
                  {worldClips.map((clip) => {
                    const usedSlots = draft
                      .map((id, i) => (id === clip.id ? i : -1))
                      .filter((i) => i >= 0);
                    return (
                      <ClipLibraryCard
                        key={clip.id}
                        clip={clip}
                        isCurrentSlotClip={draft[activeSlot] === clip.id}
                        usedSlots={usedSlots}
                        activeSlotIndex={activeSlot}
                        onPick={handleReplaceSingleSlot}
                      />
                    );
                  })}
                </div>
              </section>

              <section className="projector-section" aria-label="早期 35mm 蒙太奇档案">
                <div className="projector-section-head">
                  <h3>早期 35mm 蒙太奇档案</h3>
                  <span>维尔托夫 · 杜甫仁科 · 爱森斯坦</span>
                </div>
                <div className="projector-grid">
                  {sovietClips.map((clip) => {
                    const usedSlots = draft
                      .map((id, i) => (id === clip.id ? i : -1))
                      .filter((i) => i >= 0);
                    return (
                      <ClipLibraryCard
                        key={clip.id}
                        clip={clip}
                        isCurrentSlotClip={draft[activeSlot] === clip.id}
                        usedSlots={usedSlots}
                        activeSlotIndex={activeSlot}
                        onPick={handleReplaceSingleSlot}
                      />
                    );
                  })}
                </div>
              </section>
            </div>

            <footer className="projector-footer">
              <div className="projector-queue">
                <span className="projector-queue-count">
                  {changedIndices.length > 0 ? (
                    <>本次已单独更换 <strong>{changedIndices.length}</strong> 格</>
                  ) : (
                    <>共 <strong>{draft.length}</strong> 格 · 可单格自由替换</>
                  )}
                </span>
                {stageNotice && <span className="projector-notice" role="status">{stageNotice}</span>}
              </div>

              <div className="projector-footer-actions">
                <button
                  type="button"
                  className="projector-btn-ghost"
                  onClick={handleResetDefault}
                >
                  <RotateCcw size={14} />
                  恢复默认
                </button>
                <button
                  type="button"
                  className="projector-btn-primary"
                  onClick={handleLoadIntoProjector}
                >
                  <FilmProjectorSculpture compact />
                  装卷放映
                </button>
              </div>
            </footer>
          </>
        )}
      </div>
    </div>,
    document.body,
  );
}

export function FilmProjectorButton({ className = '' }: { className?: string }) {
  const { edition } = useContext(Appearance);
  const [open, setOpen] = useState(false);

  if (edition !== 'film') return null;

  return (
    <>
      <button
        type="button"
        className={`projector-trigger ${className}`.trim()}
        aria-label="放映机 · 打开电影切片库，单格定制胶片条"
        data-tip="打开放映机 · 自由替换单格电影切片"
        onClick={() => setOpen(true)}
      >
        <FilmProjectorSculpture />
        <span className="projector-trigger-label">放映机</span>
      </button>
      <FilmProjectorModal open={open} onClose={() => setOpen(false)} />
    </>
  );
}
