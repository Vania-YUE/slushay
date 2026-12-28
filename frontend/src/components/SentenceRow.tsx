import React, { useRef } from 'react';
import {
  BookOpen,
  Bookmark,
  Check,
  Copy,
  Edit3,
  Eye,
  EyeOff,
  HeartHandshake,
  Play,
  Repeat,
  StickyNote,
  Volume2,
} from 'lucide-react';
import type {
  DisplayMode,
  LearningLanguage,
  SentenceItem,
  StressMode,
  TokenOccurrence,
} from '../types';
import { formatMsPrecise } from '../utils/time';

export interface EditDraftState {
  text_ru: string;
  text_zh: string;
  text_en: string;
  start_ms: number;
  end_ms: number;
}

interface SentenceRowProps {
  sentence: SentenceItem;
  nextSentence: SentenceItem | null;
  videoLang: LearningLanguage;
  isActive: boolean;
  activeTokenIndex: number;
  focusedTokenId: number | null;
  wordLoopActive: boolean;
  singleLoopActive: boolean;
  playbackRate: number;
  isEditing: boolean;
  editDraft: EditDraftState;
  isNoteOpen: boolean;
  noteDraft: string;
  noteBusy: boolean;
  displayMode: DisplayMode;
  isRevealed: boolean;
  isTranslationCollapsed: boolean;
  stressMode: StressMode;
  showAmbiguousHint: boolean;
  copyWithStress: boolean;
  showMasteryColors: boolean;
  ruFontSize: number;
  setElRef: (id: number, el: HTMLDivElement | null) => void;
  onPlaySentence: (s: SentenceItem) => void;
  onCopySentence: (s: SentenceItem, withStress: boolean) => void;
  onClickWord: (tok: TokenOccurrence, s: SentenceItem) => void;
  onOpenWordContextMenu: (e: React.MouseEvent, tok: TokenOccurrence, s: SentenceItem) => void;
  onPlayWordOnly: (tok: TokenOccurrence, s: SentenceItem) => void;
  onToggleWordLoop: (tok: TokenOccurrence, s: SentenceItem) => void;
  onPlayWordContext: (tok: TokenOccurrence, s: SentenceItem) => void;
  onToggleSentenceLoop: (sentenceId: number) => void;
  onChangeDrillRate: (rate: number) => void;
  onQuickSaveWord: (tok: TokenOccurrence, s: SentenceItem) => void;
  onOpenWordInspector: (tok: TokenOccurrence, s: SentenceItem) => void;
  onDismissFocusedWord: () => void;
  onHoverStart: (e: React.MouseEvent, tok: TokenOccurrence) => void;
  onHoverEnd: () => void;
  onDismissHover: () => void;
  onPhraseMouseUp: (s: SentenceItem, el: HTMLElement) => void;
  onToggleBookmark: (s: SentenceItem) => void;
  onToggleSentenceTranslation: (sentenceId: number) => void;
  onOpenNote: (s: SentenceItem) => void;
  onCloseNote: () => void;
  onChangeNoteDraft: (val: string) => void;
  onSaveNote: (s: SentenceItem) => void;
  onStartEdit: (s: SentenceItem) => void;
  onChangeEditDraft: React.Dispatch<React.SetStateAction<EditDraftState>>;
  onSaveEdit: (s: SentenceItem) => void;
  onMergeNext: (s: SentenceItem, next: SentenceItem) => void;
  onRestoreOriginal: (s: SentenceItem) => void;
}

export const SentenceRow: React.FC<SentenceRowProps> = React.memo(({
  sentence: s,
  nextSentence,
  videoLang,
  isActive,
  activeTokenIndex,
  focusedTokenId,
  wordLoopActive,
  singleLoopActive,
  playbackRate,
  isEditing,
  editDraft,
  isNoteOpen,
  noteDraft,
  noteBusy,
  displayMode,
  isRevealed,
  isTranslationCollapsed,
  stressMode,
  showAmbiguousHint,
  copyWithStress,
  showMasteryColors,
  ruFontSize,
  setElRef,
  onPlaySentence,
  onCopySentence,
  onClickWord,
  onOpenWordContextMenu,
  onPlayWordOnly,
  onToggleWordLoop,
  onPlayWordContext,
  onToggleSentenceLoop,
  onChangeDrillRate,
  onQuickSaveWord,
  onOpenWordInspector,
  onDismissFocusedWord,
  onHoverStart,
  onHoverEnd,
  onDismissHover,
  onPhraseMouseUp,
  onToggleBookmark,
  onToggleSentenceTranslation,
  onOpenNote,
  onCloseNote,
  onChangeNoteDraft,
  onSaveNote,
  onStartEdit,
  onChangeEditDraft,
  onSaveEdit,
  onMergeNext,
  onRestoreOriginal,
}) => {
  const pointerDownXY = useRef<{ x: number; y: number } | null>(null);

  const isBlindConcealed = displayMode === 'blind' && !isRevealed;
  const showSource = !isBlindConcealed;
  const isEnglish = videoLang === 'en';
  const showZh =
    displayMode === 'blind'
      ? isRevealed
      : displayMode === 'source_only' || (isEnglish && displayMode === 'source_en')
        ? isRevealed
        : (displayMode === 'all' || displayMode === 'source_zh') && !isTranslationCollapsed;
  const showEn =
    isEnglish
      ? false
      : displayMode === 'blind'
        ? isRevealed
        : displayMode === 'source_only'
          ? isRevealed
          : (displayMode === 'all' || displayMode === 'source_en') && !isTranslationCollapsed;

  const focusedToken =
    focusedTokenId !== null ? s.tokens?.find((t) => t.id === focusedTokenId && !t.is_punctuation) ?? null : null;

  const isVerifiedStress = (tok: TokenOccurrence) => {
    if (videoLang !== 'ru' || tok.is_punctuation || !tok.stressed_form) return false;
    const conf = (tok.stress_confidence || '').toLowerCase();
    return conf === 'verified' || conf === 'high' || conf === 'context';
  };

  const hasStressHint = (tok: TokenOccurrence) => {
    if (videoLang !== 'ru' || !showAmbiguousHint || tok.is_punctuation) return false;
    const conf = (tok.stress_confidence || '').toLowerCase();
    return conf === 'ambiguous' || conf === 'multiple_accepted';
  };

  const tokenDisplayText = (tok: TokenOccurrence) => {
    if (videoLang !== 'ru' || tok.is_punctuation || stressMode === 'off') return tok.surface;
    if (!isVerifiedStress(tok)) return tok.surface;
    if (stressMode === 'new_only') {
      return !tok.mastery_status || tok.mastery_status === 'New' || tok.mastery_status === 'Learning'
        ? (tok.stressed_form || tok.surface)
        : tok.surface;
    }
    return tok.stressed_form || tok.surface;
  };

  const tokenBgColor = (tok: TokenOccurrence) => {
    if (!showMasteryColors || tok.is_punctuation || !tok.mastery_status) return undefined;
    if (tok.mastery_status === 'New') return 'var(--status-new)';
    if (tok.mastery_status === 'Learning') return 'var(--status-learning)';
    if (tok.mastery_status === 'Reviewing') return 'var(--status-reviewing)';
    return undefined;
  };

  const timingBadgeText = (tok: TokenOccurrence) => {
    if (tok.timing_source === 'caption') return '词轴';
    if (tok.timing_source === 'aligned') return '对齐';
    if (tok.timing_source === 'asr') return '语音轴';
    return '估算';
  };

  return (
    <div
      ref={(el) => setElRef(s.id, el)}
      className="study-cue group py-3 px-4 rounded-md border-l-2 transition-colors"
      role="group" aria-label={`字幕 ${formatMsPrecise(s.start_ms)}`}
      data-sentence-id={s.id}
      aria-current={isActive ? 'true' : undefined}
      style={{
        backgroundColor: isActive ? 'var(--bg-active)' : 'transparent',
        borderLeftColor: isActive ? 'var(--accent)' : 'transparent',
      }}
    >
      {/* Top micro row: Play button + Timestamp + Actions */}
      <div className="flex items-center justify-between gap-2 mb-1">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => onPlaySentence(s)}
            className="study-ts-btn px-2 py-0.5 rounded text-xs font-mono flex items-center gap-1 cursor-pointer"
            style={{
              backgroundColor: isActive ? 'var(--accent)' : 'transparent',
              color: isActive ? 'var(--study-on-accent)' : 'var(--text-muted)',
            }}
            aria-label={`从句首播放 ${formatMsPrecise(s.start_ms)}`} data-tip="从句首播放"
          >
            <Play size={10} />
            {formatMsPrecise(s.start_ms).replace(/\.000$/, '')}
          </button>
          {s.is_edited ? (
            <span className="text-[10px]" style={{ color: 'var(--text-muted)' }}>已编辑</span>
          ) : null}
        </div>

        <div className="flex items-center gap-1 opacity-65 group-hover:opacity-100 transition-opacity">
          <button
            type="button"
            aria-expanded={displayMode === 'blind' || displayMode === 'source_only' ? isRevealed : !isTranslationCollapsed}
            onClick={() => onToggleSentenceTranslation(s.id)}
            className="p-1 rounded cursor-pointer hover:bg-[var(--bg-subtle)]"
            style={{
              color:
                (displayMode === 'blind' || displayMode === 'source_only') && isRevealed
                  ? 'var(--accent)'
                  : isTranslationCollapsed
                    ? 'var(--accent)'
                    : 'var(--text-muted)',
            }}
            title={
              displayMode === 'blind' || displayMode === 'source_only'
                ? isRevealed ? '隐藏本句内容' : '显示本句内容与译文'
                : isTranslationCollapsed ? '展开本句翻译' : '收起本句翻译'
            }
          >
            {(displayMode === 'blind' || displayMode === 'source_only') && !isRevealed ? (
              <Eye size={14} />
            ) : (
              <EyeOff size={14} />
            )}
          </button>

          <button
            type="button"
            aria-pressed={Boolean(s.bookmarked)}
            onClick={() => onToggleBookmark(s)}
            className="p-1 rounded cursor-pointer hover:bg-[var(--bg-subtle)]"
            style={{ color: s.bookmarked ? 'var(--accent)' : 'var(--text-muted)' }}
            aria-label="收藏句子到语料库" title="收藏句子到语料库"
          >
            <Bookmark size={14} fill={s.bookmarked ? 'currentColor' : 'none'} />
          </button>

          <button
            type="button"
            aria-label="句子笔记" title="句子笔记"
            aria-expanded={isNoteOpen}
            className="p-1 rounded cursor-pointer"
            style={{ color: s.note ? 'var(--accent)' : 'var(--text-muted)' }}
            onClick={() => (isNoteOpen ? onCloseNote() : onOpenNote(s))}
          >
            <StickyNote size={15} />
          </button>

          <button
            type="button"
            onClick={() => onCopySentence(s, videoLang === 'ru' && copyWithStress)}
            className="p-1 rounded cursor-pointer hover:bg-[var(--bg-subtle)]"
            style={{ color: 'var(--text-muted)' }}
            title={
              videoLang === 'ru'
                ? copyWithStress
                  ? '复制带重音原文'
                  : '复制纯原文（不含重音符号）'
                : '复制原句'
            }
            aria-label={videoLang === 'ru' && copyWithStress ? '复制带重音原文' : '复制原句'}
          >
            <Copy size={13} />
          </button>

          <button
            type="button"
            onClick={() => onStartEdit(s)}
            className="p-1 rounded cursor-pointer hover:bg-[var(--bg-subtle)]"
            style={{ color: 'var(--text-muted)' }}
            aria-label="编辑字幕" title="编辑字幕和时间"
          >
            <Edit3 size={14} />
          </button>
        </div>
      </div>

      {/* Sentence Content OR Inline Editor */}
      {isEditing ? (
        <div className="space-y-2 mt-2 text-xs">
          <textarea
            aria-label="字幕原文" lang={videoLang} value={editDraft.text_ru}
            onChange={(e) => onChangeEditDraft((d) => ({ ...d, text_ru: e.target.value }))}
            rows={2}
            className="w-full p-2 rounded border ru-text text-sm"
            style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
          />
          <input
            value={editDraft.text_zh}
            onChange={(e) => onChangeEditDraft((d) => ({ ...d, text_zh: e.target.value }))}
            aria-label="中文翻译" placeholder="中文翻译"
            className="w-full px-2 py-1 rounded border"
            style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
          />
          {!isEnglish && (
            <input
              value={editDraft.text_en}
              onChange={(e) => onChangeEditDraft((d) => ({ ...d, text_en: e.target.value }))}
              aria-label="英文翻译" placeholder="英文翻译"
              className="w-full px-2 py-1 rounded border"
              style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
            />
          )}
          <div className="flex items-center gap-2 flex-wrap">
            <label className="flex items-center gap-1">
              起(ms):
              <input
                type="number"
                value={editDraft.start_ms}
                onChange={(e) => onChangeEditDraft((d) => ({ ...d, start_ms: Number(e.target.value) }))}
                className="w-24 px-1.5 py-0.5 rounded border"
                style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
              />
            </label>
            <label className="flex items-center gap-1">
              止(ms):
              <input
                type="number"
                value={editDraft.end_ms}
                onChange={(e) => onChangeEditDraft((d) => ({ ...d, end_ms: Number(e.target.value) }))}
                className="w-24 px-1.5 py-0.5 rounded border"
                style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
              />
            </label>
            <button
              type="button"
              onClick={() => onSaveEdit(s)}
              className="px-2.5 py-1 rounded text-white flex items-center gap-1 cursor-pointer"
              style={{ backgroundColor: 'var(--accent)' }}
            >
              <Check size={12} />
              保存
            </button>
            {nextSentence && (
              <button
                type="button"
                onClick={() => onMergeNext(s, nextSentence)}
                className="px-2 py-1 rounded border cursor-pointer"
                style={{ borderColor: 'var(--border-subtle)' }}
              >
                与下一句合并
              </button>
            )}
            {s.is_edited ? (
              <button
                type="button"
                onClick={() => onRestoreOriginal(s)}
                className="px-2 py-1 rounded border cursor-pointer"
                style={{ borderColor: 'var(--border-subtle)' }}
              >
                恢复原文
              </button>
            ) : null}
          </div>
        </div>
      ) : (
        <div className="study-copy">
          {showSource ? (
            <div
              lang={videoLang}
              onPointerDown={(e) => {
                pointerDownXY.current = { x: e.clientX, y: e.clientY };
              }}
              onCopy={(e) => {
                if (videoLang === 'ru' && !copyWithStress) {
                  const sel = window.getSelection()?.toString() || '';
                  if (sel.includes('\u0301')) {
                    e.preventDefault();
                    e.clipboardData.setData('text/plain', sel.replace(/\u0301/g, ''));
                  }
                }
              }}
              onMouseUp={(e) => onPhraseMouseUp(s, e.currentTarget)}
              className="ru-text select-text"
              style={{ fontSize: `${ruFontSize}px` }}
            >
              {s.tokens && s.tokens.length > 0 ? (
                s.tokens.map((tok, i) => {
                  const prev = i > 0 ? s.tokens[i - 1] : null;
                  const needSpace = prev && tok.start_char > prev.end_char;
                  if (tok.is_punctuation) {
                    return (
                      <React.Fragment key={tok.id}>
                        {needSpace ? ' ' : ''}
                        <span>{tok.surface}</span>
                      </React.Fragment>
                    );
                  }

                  const isSpeaking = isActive && activeTokenIndex === i;
                  const isSpoken = isActive && activeTokenIndex >= 0 && i < activeTokenIndex;
                  const isUpcoming = isActive && activeTokenIndex >= 0 && i > activeTokenIndex;
                  const isFocused = focusedTokenId === tok.id;

                  const hintStress = hasStressHint(tok);
                  const cls = [
                    'word-token',
                    isSpeaking ? 'is-speaking' : '',
                    isSpoken ? 'is-spoken' : '',
                    isUpcoming ? 'is-upcoming' : '',
                    isFocused ? 'is-focused' : '',
                    hintStress ? 'has-stress-hint' : '',
                  ]
                    .filter(Boolean)
                    .join(' ');

                  const bg = tokenBgColor(tok);

                  return (
                    <React.Fragment key={tok.id}>
                      {needSpace ? ' ' : ''}
                      <span
                        aria-pressed={isFocused}
                        data-token-id={tok.id}
                        role="button"
                        tabIndex={isActive ? 0 : -1}
                        onKeyDown={e => {
                          if (e.key === 'Enter' || e.key === ' ') {
                            e.preventDefault();
                            e.stopPropagation();
                            onClickWord(tok, s);
                          }
                        }}
                        data-timing-source={tok.timing_source || 'estimated'}
                        data-start-ms={tok.start_ms ?? s.start_ms}
                        data-stress-confidence={(tok.stress_confidence || 'unknown').toLowerCase()}
                        onMouseDown={onDismissHover}
                        onMouseEnter={(e) => onHoverStart(e, tok)}
                        onMouseLeave={onHoverEnd}
                        onContextMenu={(e) => {
                          e.preventDefault();
                          e.stopPropagation();
                          onOpenWordContextMenu(e, tok, s);
                        }}
                        onClick={(e) => {
                          e.stopPropagation();
                          const down = pointerDownXY.current;
                          const dragged =
                            down !== null && Math.hypot(e.clientX - down.x, e.clientY - down.y) > 5;
                          const selText = window.getSelection()?.toString().trim() || '';
                          if (dragged || (selText && selText.length > tok.surface.length + 1 && selText.includes(' '))) {
                            return;
                          }
                          onClickWord(tok, s);
                        }}
                        className={cls}
                        style={bg ? { backgroundColor: bg } : undefined}
                        title={
                          hintStress
                            ? `重音有歧义 · ${tok.start_ms != null ? `${formatMsPrecise(tok.start_ms)} · ${timingBadgeText(tok)}` : '点击查看'}`
                            : tok.start_ms != null
                              ? `精听 (${formatMsPrecise(tok.start_ms)} · ${timingBadgeText(tok)}) · 右键更多操作`
                              : '精听并查词'
                        }
                      >
                        {tokenDisplayText(tok)}
                      </span>
                    </React.Fragment>
                  );
                })
              ) : (
                <span>{s.text_ru}</span>
              )}
            </div>
          ) : (
            <button
              type="button"
              aria-expanded={displayMode === 'blind' || displayMode === 'source_only' ? isRevealed : !isTranslationCollapsed}
            onClick={() => onToggleSentenceTranslation(s.id)}
              className="study-blind-mask"
            >
              <Eye size={14} />
              显示本句原文与译文
            </button>
          )}

          {showZh && s.text_zh && (
            <div
              lang="zh-CN" className="study-zh mt-1 leading-relaxed"
              style={{ fontSize: `${Math.max(14, ruFontSize - 5)}px`, color: 'var(--text-secondary)' }}
            >
              {s.text_zh}
            </div>
          )}

          {showEn && s.text_en && (
            <div
              lang="en" className="study-en mt-0.5 leading-relaxed"
              style={{ fontSize: `${Math.max(13, ruFontSize - 6)}px`, color: 'var(--text-muted)' }}
            >
              {s.text_en}
            </div>
          )}

          {/* Lightweight Word Intensive-Listening Drill Strip */}
          {focusedToken && (
            <div role="group" aria-label="单词精听" className="word-drill-bar" onClick={(e) => e.stopPropagation()}>
              <span className="word-drill-chip">
                <strong>{focusedToken.surface}</strong>
                <small>{timingBadgeText(focusedToken)}</small>
              </span>
              <button type="button" onClick={() => onClickWord(focusedToken, s)} title="从该词起播（可连续重复点击）">
                <Volume2 size={13} />
                重听该词
              </button>
              <button type="button" onClick={() => onPlayWordOnly(focusedToken, s)} title="仅播放该词发音窗口后暂停">
                <Play size={12} />
                只听该词
              </button>
              <button
                type="button"
                aria-pressed={wordLoopActive} className={wordLoopActive ? 'is-on' : ''}
                onClick={() => onToggleWordLoop(focusedToken, s)}
                title="循环精听当前单词"
              >
                <Repeat size={12} />
                单词循环
              </button>
              <button type="button" onClick={() => onPlayWordContext(focusedToken, s)} title="播放该词及前后语境">
                词+语境
              </button>
              <button
                type="button"
                aria-pressed={singleLoopActive} className={singleLoopActive ? 'is-on' : ''}
                onClick={() => onToggleSentenceLoop(s.id)}
                title="单句循环"
              >
                循环本句
              </button>
              <span className="word-drill-speeds">
                {[0.5, 0.75, 1].map((r) => (
                  <button
                    key={r}
                    type="button"
                    aria-pressed={Math.abs(playbackRate - r) < 0.02}
                    className={Math.abs(playbackRate - r) < 0.02 ? 'is-on' : ''}
                    onClick={() => onChangeDrillRate(r)}
                  >
                    {r}x
                  </button>
                ))}
              </span>
              <button type="button" onClick={() => onQuickSaveWord(focusedToken, s)} title="收藏当前词">
                <HeartHandshake size={12} />
                收藏
              </button>
              <button
                type="button"
                onClick={() => onOpenWordInspector(focusedToken, s)}
                title={isEnglish ? '查看释义与英语词典' : '查看词形/语法/词典'}
              >
                <BookOpen size={12} />
                释义
              </button>
              <button type="button" onClick={onDismissFocusedWord} aria-label="收起精听条">
                ×
              </button>
            </div>
          )}
        </div>
      )}

      {isNoteOpen ? (
        <NoteEditor onClose={onCloseNote}>
          <form
            className="study-note"
            onSubmit={(e) => {
              e.preventDefault();
              onSaveNote(s);
            }}
          >
            <textarea
              autoFocus
              aria-label="句子笔记"
              placeholder="记下用法、搭配或疑问…"
              value={noteDraft}
              onChange={(e) => onChangeNoteDraft(e.target.value)}
              rows={2}
            />
            <button type="button" onClick={onCloseNote}>取消</button>
            <button disabled={noteBusy} type="submit">保存笔记</button>
          </form>
        </NoteEditor>
      ) : (
        s.note && <p className="study-note-text">{s.note}</p>
      )}
    </div>
  );
});

function NoteEditor({ onClose, children }: React.PropsWithChildren<{ onClose: () => void }>) {
  const [sheet] = React.useState(() => matchMedia('(max-width: 600px) and (orientation: portrait)').matches);
  const dialog = useRef<HTMLDialogElement>(null);
  React.useLayoutEffect(() => {
    const node = dialog.current;
    if (!node) return;
    node.showModal();
    node.querySelector('textarea')?.focus();
    const viewport = window.visualViewport;
    const adjust = () => {
      if (viewport) node.style.bottom = Math.max(0, window.innerHeight - viewport.height - viewport.offsetTop) + 'px';
    };
    adjust();
    viewport?.addEventListener('resize', adjust);
    return () => {
      viewport?.removeEventListener('resize', adjust);
      node.close();
    };
  }, []);
  if (!sheet) return children;
  return (
    <dialog ref={dialog} className="note-sheet" aria-label="句子笔记"
      onCancel={e => { e.preventDefault(); onClose(); }}>
      <strong>句子笔记</strong>
      {children}
    </dialog>
  );
}
