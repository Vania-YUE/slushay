export type PlayerState =
  | 'unstarted'
  | 'ended'
  | 'playing'
  | 'paused'
  | 'buffering'
  | 'cued'
  | 'error';

export interface PlayerErrorInfo {
  code: number;
  message: string;
  embedBlocked: boolean;
}

export interface PlayerAdapter {
  load(videoId: string, startMs?: number): Promise<void>;
  play(): void;
  pause(): void;
  seek(ms: number): void;
  getCurrentTime(): number;
  getDuration(): number;
  getPlaybackRate(): number;
  getAvailablePlaybackRates(): number[];
  setPlaybackRate(rate: number): void;
  getVolume(): number;
  setVolume(volume: number): void;
  mute(): void;
  unMute(): void;
  isMuted(): boolean;
  isMediaReady?(): boolean;
  onStateChange(cb: (state: PlayerState, error?: PlayerErrorInfo) => void): () => void;
  onRateChange?(cb: (rate: number) => void): () => void;
  onSeek?(cb: (ms: number) => void): () => void;
  resetClockAnchor?(): void;
  destroy(): void;
}

declare global {
  interface Window {
    YT?: {
      Player: new (
        element: HTMLElement | string,
        options: Record<string, unknown>,
      ) => YTPlayerInstance;
      PlayerState: {
        UNSTARTED: number;
        ENDED: number;
        PLAYING: number;
        PAUSED: number;
        BUFFERING: number;
        CUED: number;
      };
    };
    onYouTubeIframeAPIReady?: () => void;
  }
}

interface YTPlayerInstance {
  loadVideoById(opts: { videoId: string; startSeconds?: number }): void;
  cueVideoById(opts: { videoId: string; startSeconds?: number }): void;
  playVideo(): void;
  pauseVideo(): void;
  seekTo(seconds: number, allowSeekAhead?: boolean): void;
  getCurrentTime(): number;
  getDuration(): number;
  getPlaybackRate(): number;
  getAvailablePlaybackRates(): number[];
  setPlaybackRate(rate: number): void;
  getVolume(): number;
  setVolume(volume: number): void;
  mute(): void;
  unMute(): void;
  isMuted(): boolean;
  destroy(): void;
}

let ytApiPromise: Promise<void> | null = null;

export function loadYouTubeIframeAPI(): Promise<void> {
  if (typeof window === 'undefined') return Promise.resolve();
  if (window.YT && window.YT.Player) return Promise.resolve();
  if (ytApiPromise) return ytApiPromise;

  ytApiPromise = new Promise<void>((resolve, reject) => {
    const existing = document.querySelector('script[src*="youtube.com/iframe_api"]');
    const timeout = window.setTimeout(() => {
      ytApiPromise = null;
      document.querySelector('script[src*="youtube.com/iframe_api"]')?.remove();
      reject(new Error('YouTube IFrame API 加载超时（请检查网络或代理设置）'));
    }, 12000);

    const prevCallback = window.onYouTubeIframeAPIReady;
    window.onYouTubeIframeAPIReady = () => {
      window.clearTimeout(timeout);
      prevCallback?.();
      resolve();
    };

    if (!existing) {
      const tag = document.createElement('script');
      tag.src = 'https://www.youtube.com/iframe_api';
      tag.async = true;
      tag.onerror = () => {
        window.clearTimeout(timeout);
        tag.remove();
        ytApiPromise = null;
        reject(new Error('无法加载 YouTube IFrame API 脚本（网络受限或离线）'));
      };
      document.head.appendChild(tag);
    }
  });

  return ytApiPromise;
}

const accessDenials = new Set(['REQUEST_BLOCKED', 'LOGIN_REQUIRED', 'RATE_LIMITED']);

export function shouldRetryYouTubeTransport(code: number, captionError?: string | null): boolean {
  // -1 is an API script failure. A mounted iframe timing out (-3) may
  // already be waiting for user verification.
  return code === -1 && !accessDenials.has(captionError || '') &&
    captionError !== 'VIDEO_UNAVAILABLE' && captionError !== 'PRIVATE_VIDEO';
}

export function youtubeWatchUrl(videoId: string, timeMs: number): string {
  const url = new URL('https://www.youtube.com/watch');
  url.searchParams.set('v', videoId);
  if (Number.isFinite(timeMs) && timeMs >= 1000) url.searchParams.set('t', String(Math.floor(timeMs / 1000)));
  return url.href;
}

export function mapYouTubeError(code: number): PlayerErrorInfo {
  if (code === 101 || code === 150 || code === 152 || code === 153) {
    return {
      code,
      embedBlocked: true,
      message: code === 153
        ? 'YouTube 未收到播放器来源信息（153）。请检查浏览器的来源信息设置。'
        : code === 152
          ? 'YouTube 未允许本次嵌入播放（152）。'
          : `YouTube 暂未允许本次播放（${code}）。请在同一浏览器打开原视频，按提示登录或完成验证后回来重试。若原站限制嵌入，可在原站继续观看。`,
    };
  }
  if (code === 100) {
    return {
      code,
      embedBlocked: false,
      message: '视频不存在或已被设为私享（错误码 100）。',
    };
  }
  if (code === 2) {
    return {
      code,
      embedBlocked: false,
      message: '无效的 YouTube 视频 ID（错误码 2）。',
    };
  }
  return {
    code,
    embedBlocked: false,
    message: `YouTube 播放器发生错误（错误码 ${code}）。`,
  };
}

export function maxClockExtrapolationMs(rate: number): number {
  const safeRate = Number.isFinite(rate) && rate > 0 ? rate : 1;
  return Math.min(280 * Math.max(0.5, safeRate), 360);
}

/**
 * Bounded micro-extrapolation clock anchor for coarse iframe player ticks (e.g. YouTube 200-250ms ticks).
 * - Extrapolates only while playing and while rawMs is unchanged from the last raw sample.
 * - Strictly clamps extrapolation to Math.min(280 * Math.max(0.5, rate), 360) ms so silent buffering never runs away.
 * - Resets immediately on any rawMs change (even 1ms), rate change, seek, or state change for zero cumulative drift.
 */
export class PlaybackClockAnchor {
  private anchorPlayerMs = 0;
  private anchorPerfMs = 0;
  private anchorRate = 1;
  private playing = false;
  private lastRawMs: number | null = null;

  private now(perfNowMs?: number): number {
    if (perfNowMs !== undefined) return perfNowMs;
    return typeof performance !== 'undefined' && typeof performance.now === 'function'
      ? performance.now()
      : Date.now();
  }

  reset(playerMs: number, rate = this.anchorRate, playing = this.playing, perfNowMs?: number): void {
    const safeMs = Number.isFinite(playerMs) && playerMs >= 0 ? Math.round(playerMs) : 0;
    const safeRate = Number.isFinite(rate) && rate > 0 ? rate : 1;
    this.anchorPlayerMs = safeMs;
    this.anchorPerfMs = this.now(perfNowMs);
    this.anchorRate = safeRate;
    this.playing = playing;
    this.lastRawMs = safeMs;
  }

  sample(rawMs: number, rate = this.anchorRate, perfNowMs?: number): number {
    const safeRawMs = Number.isFinite(rawMs) && rawMs >= 0 ? Math.round(rawMs) : this.anchorPlayerMs;
    const safeRate = Number.isFinite(rate) && rate > 0 ? rate : 1;
    const nowPerf = this.now(perfNowMs);

    if (
      !this.playing ||
      this.lastRawMs === null ||
      safeRawMs !== this.lastRawMs ||
      safeRate !== this.anchorRate
    ) {
      this.anchorPlayerMs = safeRawMs;
      this.anchorPerfMs = nowPerf;
      this.anchorRate = safeRate;
      this.lastRawMs = safeRawMs;
      return safeRawMs;
    }

    const elapsedPerfMs = Math.max(0, nowPerf - this.anchorPerfMs);
    const deltaMs = Math.min(elapsedPerfMs * safeRate, maxClockExtrapolationMs(safeRate));
    return Math.round(this.anchorPlayerMs + deltaMs);
  }

  getSnapshot(): {
    anchorPlayerMs: number;
    anchorPerfMs: number;
    anchorRate: number;
    playing: boolean;
  } {
    return {
      anchorPlayerMs: this.anchorPlayerMs,
      anchorPerfMs: this.anchorPerfMs,
      anchorRate: this.anchorRate,
      playing: this.playing,
    };
  }
}

export class YouTubeAdapter implements PlayerAdapter {
  private parked = false;
  private container: HTMLElement;
  private player: YTPlayerInstance | null = null;
  private ready = false;
  private disposed = false;
  private pendingPlay = false;
  private watchdog = 0;
  private listeners = new Set<(state: PlayerState, error?: PlayerErrorInfo) => void>();
  private rateListeners = new Set<(rate: number) => void>();
  private seekListeners = new Set<(ms: number) => void>();
  private clock = new PlaybackClockAnchor();
  private currentState: PlayerState = 'unstarted';
  private currentRate = 1;
  private lastKnownTimeMs = 0;
  private lastKnownDurationMs = 0;
  private desiredVolume = 100;
  private desiredMuted = false;
  private lastVolumeWriteAt = -Infinity;
  private pendingSeekTargetMs: number | null = null;
  private pendingSeekUntilPerf = -Infinity;
  private static readonly VOLUME_SETTLE_MS = 650;
  private static readonly SEEK_SETTLE_WINDOW_MS = 650;
  private static readonly SEEK_SETTLE_TOLERANCE_MS = 750;

  private perfNow(): number {
    return typeof performance !== 'undefined' && typeof performance.now === 'function'
      ? performance.now()
      : Date.now();
  }

  private withinVolumeSettleWindow(): boolean {
    return this.perfNow() - this.lastVolumeWriteAt < YouTubeAdapter.VOLUME_SETTLE_MS;
  }

  private clearPendingSeek(): void {
    this.pendingSeekTargetMs = null;
    this.pendingSeekUntilPerf = -Infinity;
  }

  private resolveSeekProtectedTimeMs(rawMs: number): {
    timeMs: number;
    guarded: boolean;
    justSettled: boolean;
  } {
    if (this.pendingSeekTargetMs === null) {
      return { timeMs: rawMs, guarded: false, justSettled: false };
    }
    const targetMs = this.pendingSeekTargetMs;
    if (this.perfNow() < this.pendingSeekUntilPerf) {
      if (Math.abs(rawMs - targetMs) > YouTubeAdapter.SEEK_SETTLE_TOLERANCE_MS) {
        return { timeMs: targetMs, guarded: true, justSettled: false };
      }
    }
    this.clearPendingSeek();
    return { timeMs: rawMs, guarded: false, justSettled: true };
  }

  constructor(container: HTMLElement) {
    this.container = container;
  }

  // A normal appendChild reloads the cross-origin iframe. Only keep a working
  // player when the browser supports state-preserving DOM moves.
  moveFrame(target: HTMLElement, park: boolean): boolean {
    const frame = this.container.querySelector('iframe');
    const dest = target as HTMLElement & { moveBefore?: (node: Node, before: Node | null) => void };
    if (!frame || !dest.moveBefore || !this.ready || this.disposed ||
        !['playing', 'paused'].includes(this.currentState)) return false;
    this.pause();
    try {
      dest.moveBefore(frame, null);
    } catch {
      return false;
    }
    this.container = target;
    this.parked = park;
    return true;
  }

  resumePaused(startMs: number): void {
    this.currentState = 'paused';
    this.seek(startMs);
    this.emit('paused');
  }

  private emit(state: PlayerState, error?: PlayerErrorInfo): void {
    for (const cb of this.listeners) {
      cb(state, error);
    }
  }

  private emitRate(rate: number): void {
    for (const cb of this.rateListeners) {
      cb(rate);
    }
  }

  private readRawPlayerTimeMs(): number {
    if (!this.ready || !this.player) return this.lastKnownTimeMs;
    try {
      const sec = this.player.getCurrentTime();
      if (Number.isFinite(sec) && sec >= 0) {
        return Math.round(sec * 1000);
      }
    } catch {
      // ignore
    }
    return this.lastKnownTimeMs;
  }

  private readRawPlaybackRate(): number {
    if (!this.ready || !this.player) return this.currentRate;
    try {
      const rate = this.player.getPlaybackRate();
      if (Number.isFinite(rate) && rate > 0) {
        return rate;
      }
    } catch {
      // ignore
    }
    return this.currentRate;
  }

  resetClockAnchor(): void {
    const rawMs = this.readRawPlayerTimeMs();
    const rate = this.readRawPlaybackRate();
    const { timeMs } = this.resolveSeekProtectedTimeMs(rawMs);
    this.lastKnownTimeMs = timeMs;
    this.currentRate = rate;
    this.clock.reset(timeMs, rate, this.currentState === 'playing');
  }

  async load(videoId: string, startMs = 0): Promise<void> {
    const safeStartMs = Math.max(0, Math.round(startMs));
    this.clearPendingSeek();
    this.lastKnownTimeMs = safeStartMs;
    this.currentState = 'unstarted';
    this.clock.reset(safeStartMs, this.currentRate, false);
    try {
      await loadYouTubeIframeAPI();
      if (this.disposed) return;
    } catch (err) {
      this.emit('error', {
        code: -1,
        embedBlocked: false,
        message: err instanceof Error ? err.message : 'YouTube API 加载失败',
      });
      return;
    }

    const startSeconds = Math.max(0, safeStartMs / 1000);
    if (this.player && this.ready) {
      this.player.cueVideoById({ videoId, startSeconds });
      this.lastKnownTimeMs = safeStartMs;
      this.currentState = 'cued';
      this.clock.reset(safeStartMs, this.currentRate, false);
      return;
    }

    if (!window.YT?.Player) {
      this.emit('error', {
        code: -2,
        embedBlocked: false,
        message: 'YouTube Player 构造器不可用',
      });
      return;
    }

    await new Promise<void>((resolve) => {
      this.container.innerHTML = '';
      const mount = document.createElement('div');
      mount.style.width = '100%';
      mount.style.height = '100%';
      this.container.appendChild(mount);

      this.watchdog = window.setTimeout(() => {
        if (!this.ready && !this.disposed) this.emit('error', {code:-3, embedBlocked:false, message:'YouTube 连接超时，请检查网络，或选择本地媒体继续学习。'});
        resolve();
      }, 16000);
      this.player = new window.YT!.Player(mount, {
        videoId,
        width: '100%',
        height: '100%',
        playerVars: {
          controls: 1,
          mute: 0,
          rel: 0,
          modestbranding: 1,
          playsinline: 1,
          enablejsapi: 1,
          start: Math.floor(startSeconds),
          origin: window.location.origin,
        },
        events: {
          onReady: () => {
            clearTimeout(this.watchdog);
            this.ready = true;
            try {
              this.player?.setVolume(this.desiredVolume);
              if (this.desiredMuted) {
                this.player?.mute();
              } else {
                this.player?.unMute();
              }
            } catch {
              // ignore
            }
            if (this.lastKnownTimeMs > 0) {
              try {
                this.player?.seekTo(this.lastKnownTimeMs / 1000, true);
              } catch {
                // ignore
              }
            }
            this.currentRate = this.readRawPlaybackRate();
            this.currentState = 'cued';
            this.clock.reset(this.lastKnownTimeMs, this.currentRate, false);
            this.emit('cued');
            if(this.pendingPlay) this.play();
            resolve();
          },
          onStateChange: (ev: { data: number }) => {
            const S = window.YT?.PlayerState;
            if (!S) return;
            let nextState: PlayerState = 'unstarted';
            switch (ev.data) {
              case S.PLAYING:
                if (this.parked) {
                  this.pause();
                  return;
                }
                nextState = 'playing';
                break;
              case S.PAUSED:
                nextState = 'paused';
                break;
              case S.BUFFERING:
                nextState = 'buffering';
                break;
              case S.ENDED:
                nextState = 'ended';
                break;
              case S.CUED:
                nextState = 'cued';
                break;
              default:
                nextState = 'unstarted';
            }
            this.currentState = nextState;
            const rawMs = this.readRawPlayerTimeMs();
            const rate = this.readRawPlaybackRate();
            const { timeMs } = this.resolveSeekProtectedTimeMs(rawMs);
            this.lastKnownTimeMs = timeMs;
            this.currentRate = rate;
            this.clock.reset(timeMs, rate, nextState === 'playing');
            this.emit(nextState);
          },
          onPlaybackRateChange: (ev: { data: number }) => {
            const nextRate =
              Number.isFinite(ev?.data) && ev.data > 0 ? ev.data : this.readRawPlaybackRate();
            this.currentRate = nextRate;
            const rawMs = this.readRawPlayerTimeMs();
            const { timeMs } = this.resolveSeekProtectedTimeMs(rawMs);
            this.lastKnownTimeMs = timeMs;
            this.clock.reset(timeMs, nextRate, this.currentState === 'playing');
            this.emitRate(nextRate);
          },
          onError: (ev: { data: number }) => {
            clearTimeout(this.watchdog);
            this.currentState = 'error';
            this.clock.reset(this.lastKnownTimeMs, this.currentRate, false);
            this.emit('error', mapYouTubeError(ev.data));
            resolve();
          },
        },
      });

      const iframe = this.container.querySelector('iframe');
      if (iframe) {
        iframe.referrerPolicy = 'strict-origin-when-cross-origin';
        iframe.setAttribute('referrerpolicy', 'strict-origin-when-cross-origin');
        iframe.setAttribute(
          'allow',
          'accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; fullscreen',
        );
      }
    });
  }

  play(): void {
    this.pendingPlay = !this.ready;
    if (!this.ready || !this.player) return;
    try {
      if (!this.desiredMuted) {
        this.player.unMute();
        this.player.setVolume(this.desiredVolume);
      }
      this.player.playVideo();
    } catch {
      // ignore
    }
  }

  pause(): void {
    this.pendingPlay = false;
    if (!this.ready || !this.player) return;
    try {
      this.player.pauseVideo();
    } catch {
      // ignore
    }
  }

  seek(ms: number): void {
    const safeMs = Math.max(0, Math.round(ms));
    this.pendingSeekTargetMs = safeMs;
    this.pendingSeekUntilPerf = this.perfNow() + YouTubeAdapter.SEEK_SETTLE_WINDOW_MS;
    this.lastKnownTimeMs = safeMs;
    this.clock.reset(safeMs, this.currentRate, this.currentState === 'playing');
    if (!this.ready || !this.player) return;
    try {
      this.player.seekTo(safeMs / 1000, true);
    } catch {
      // ignore
    }
  }

  getCurrentTime(): number {
    if (!this.ready || !this.player) return this.lastKnownTimeMs;
    const rawMs = this.readRawPlayerTimeMs();
    const rate = this.readRawPlaybackRate();
    this.currentRate = rate;
    const { timeMs, guarded, justSettled } = this.resolveSeekProtectedTimeMs(rawMs);
    if (guarded) {
      this.lastKnownTimeMs = timeMs;
      return timeMs;
    }
    if (justSettled) {
      this.clock.reset(timeMs, rate, this.currentState === 'playing');
    }
    const sampledMs = this.clock.sample(timeMs, rate);
    this.lastKnownTimeMs = sampledMs;
    return sampledMs;
  }

  getDuration(): number {
    if (!this.ready || !this.player) return this.lastKnownDurationMs;
    try {
      const sec = this.player.getDuration();
      if (Number.isFinite(sec) && sec > 0) {
        this.lastKnownDurationMs = Math.round(sec * 1000);
      }
    } catch {
      // ignore
    }
    return this.lastKnownDurationMs;
  }

  getPlaybackRate(): number {
    const rate = this.readRawPlaybackRate();
    this.currentRate = rate;
    return rate;
  }

  getAvailablePlaybackRates(): number[] {
    if (!this.ready || !this.player) return [0.5, 0.75, 1, 1.25, 1.5, 2];
    try {
      const rates = this.player.getAvailablePlaybackRates();
      return rates && rates.length > 0 ? rates : [0.5, 0.75, 1, 1.25, 1.5, 2];
    } catch {
      return [0.5, 0.75, 1, 1.25, 1.5, 2];
    }
  }

  setPlaybackRate(rate: number): void {
    if (!Number.isFinite(rate) || rate <= 0) return;
    this.currentRate = rate;
    const rawMs = this.readRawPlayerTimeMs();
    const { timeMs } = this.resolveSeekProtectedTimeMs(rawMs);
    this.lastKnownTimeMs = timeMs;
    this.clock.reset(timeMs, rate, this.currentState === 'playing');
    if (!this.ready || !this.player) return;
    try {
      this.player.setPlaybackRate(rate);
    } catch {
      // ignore
    }
  }

  getVolume(): number {
    if (!this.ready || !this.player || this.withinVolumeSettleWindow()) {
      return this.desiredVolume;
    }
    try {
      const vol = this.player.getVolume();
      if (Number.isFinite(vol)) {
        const clamped = Math.max(0, Math.min(100, Math.round(vol)));
        this.desiredVolume = clamped;
        return clamped;
      }
    } catch {
      // ignore
    }
    return this.desiredVolume;
  }

  setVolume(volume: number): void {
    const clamped = Math.max(0, Math.min(100, Math.round(volume)));
    const wasMuted = this.desiredMuted;
    this.desiredVolume = clamped;
    this.desiredMuted = clamped === 0;
    this.lastVolumeWriteAt = this.perfNow();
    if (!this.ready || !this.player) return;
    try {
      if (clamped === 0) {
        this.player.setVolume(0);
        this.player.mute();
      } else {
        if (wasMuted || this.player.isMuted()) {
          this.player.unMute();
        }
        this.player.setVolume(clamped);
      }
    } catch {
      // ignore
    }
  }

  mute(): void {
    this.desiredMuted = true;
    this.lastVolumeWriteAt = this.perfNow();
    if (!this.ready || !this.player) return;
    try {
      this.player.mute();
    } catch {
      // ignore
    }
  }

  unMute(): void {
    this.desiredMuted = false;
    this.lastVolumeWriteAt = this.perfNow();
    if (!this.ready || !this.player) return;
    try {
      this.player.unMute();
      this.player.setVolume(this.desiredVolume);
    } catch {
      // ignore
    }
  }

  isMuted(): boolean {
    if (!this.ready || !this.player || this.withinVolumeSettleWindow()) {
      return this.desiredMuted;
    }
    try {
      const m = Boolean(this.player.isMuted());
      this.desiredMuted = m;
      return m;
    } catch {
      return this.desiredMuted;
    }
  }

  isMediaReady(): boolean {
    if (!this.ready || this.disposed) return false;
    if (this.currentState === 'playing' || this.currentState === 'paused' || this.currentState === 'ended') {
      return true;
    }
    return this.currentState === 'cued' && this.getDuration() > 0;
  }

  onStateChange(cb: (state: PlayerState, error?: PlayerErrorInfo) => void): () => void {
    this.listeners.add(cb);
    return () => {
      this.listeners.delete(cb);
    };
  }

  onRateChange(cb: (rate: number) => void): () => void {
    this.rateListeners.add(cb);
    return () => {
      this.rateListeners.delete(cb);
    };
  }

  onSeek(cb: (ms: number) => void): () => void {
    this.seekListeners.add(cb);
    return () => {
      this.seekListeners.delete(cb);
    };
  }

  destroy(): void {
    this.disposed = true;
    this.clearPendingSeek();
    clearTimeout(this.watchdog);
    this.listeners.clear();
    this.rateListeners.clear();
    this.seekListeners.clear();
    this.currentState = 'unstarted';
    this.clock.reset(0, 1, false);
    if (this.player) {
      try {
        this.player.destroy();
      } catch {
        // ignore
      }
      this.player = null;
    }
    this.ready = false;
  }
}

/** One paused iframe per signed-in app, only for a short trip to the shelf. */
export class YouTubeShelf {
  private fallbackBlockedUntil = 0;

  noteRestriction(reason?: string | null): void {
    if (reason && (accessDenials.has(reason) || /人机验证|需要登录|暂时限流|\b429\b/.test(reason))) {
      this.fallbackBlockedUntil = Date.now() + 10 * 60_000;
    }
  }

  canAutoFallback(code: number, captionError?: string | null): boolean {
    return Date.now() >= this.fallbackBlockedUntil && shouldRetryYouTubeTransport(code, captionError);
  }

  private entry?: { key: string; adapter: YouTubeAdapter; host: HTMLElement; timer: number };

  store(key: string, adapter: YouTubeAdapter): boolean {
    this.clear();
    const host = document.createElement('div');
    host.hidden = true;
    document.body.appendChild(host);
    if (!adapter.moveFrame(host, true)) {
      host.remove();
      return false;
    }
    this.entry = { key, adapter, host, timer: window.setTimeout(() => this.clear(), 120_000) };
    return true;
  }

  take(key: string, container: HTMLElement): YouTubeAdapter | undefined {
    const entry = this.entry;
    if (!entry) return;
    if (key !== entry.key || !entry.adapter.moveFrame(container, false)) {
      this.clear();
      return;
    }
    this.entry = undefined;
    window.clearTimeout(entry.timer);
    entry.host.remove();
    return entry.adapter;
  }

  clear(): void {
    if (!this.entry) return;
    window.clearTimeout(this.entry.timer);
    this.entry.adapter.destroy();
    this.entry.host.remove();
    this.entry = undefined;
  }
}
