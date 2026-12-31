import { resolveApiUrl } from '../api/session';
import type { MediaResolveResponse } from '../types';
import type { PlayerAdapter, PlayerErrorInfo, PlayerState } from './playerAdapter';

export type StreamMediaMode = 'audio' | 'video';

export interface StreamMediaOptions {
  videoId: number;
  title: string;
  channel?: string;
  coverUrl?: string;
  initialMode?: StreamMediaMode;
  resolveMedia: (mode: StreamMediaMode) => Promise<MediaResolveResponse>;
  onModeChange?: (mode: StreamMediaMode) => void;
  onDowngrade?: (reason: string) => void;
}

type Listener = (state: PlayerState, error?: PlayerErrorInfo) => void;
type RateListener = (rate: number) => void;
type SeekListener = (ms: number) => void;

export class StreamMediaAdapter implements PlayerAdapter {
  private wrapper = document.createElement('div');
  private media = document.createElement('video');
  private audioBanner = document.createElement('div');
  private loadingBanner = document.createElement('div');
  private listeners = new Set<Listener>();
  private rateListeners = new Set<RateListener>();
  private seekListeners = new Set<SeekListener>();
  private controller = new AbortController();
  private start = 0;
  private mode: StreamMediaMode;
  private options: StreamMediaOptions;
  private expiresAt = 0;
  private renewTimer: number | null = null;
  private lastErrorRenewAt = 0;
  private switching = false;
  private destroyed = false;

  constructor(container: HTMLElement, options: StreamMediaOptions) {
    this.options = options;
    this.mode = options.initialMode || 'audio';

    this.wrapper.className = 'stream-player-wrap';
    this.wrapper.dataset.mode = this.mode;
    this.wrapper.style.cssText = 'position:relative;width:100%;height:100%;background:#0a0e0e;overflow:hidden';

    const v = this.media;
    v.controls = true;
    v.playsInline = true;
    v.preload = 'metadata';
    v.crossOrigin = 'anonymous';
    v.style.cssText = 'width:100%;height:100%;object-fit:contain;background:#0a0e0e;display:block';
    v.setAttribute('aria-label', options.title || '托管音视频播放器');

    this.audioBanner.className = 'stream-audio-cover';
    this.renderAudioBanner();

    this.loadingBanner.className = 'stream-loading-cover';
    this.loadingBanner.style.cssText =
      'position:absolute;inset:0;display:none;align-items:center;justify-content:center;padding:16px;pointer-events:none;background:rgba(10,14,14,0.86);color:#e4e0d8;font-size:13px;letter-spacing:.02em';

    this.wrapper.append(v, this.audioBanner, this.loadingBanner);
    container.replaceChildren(this.wrapper);

    const opts = { signal: this.controller.signal };
    const map = { playing: 'playing', pause: 'paused', waiting: 'buffering', ended: 'ended' } as const;
    for (const [event, state] of Object.entries(map)) {
      v.addEventListener(event, () => {
        if (!this.switching) this.emit(state);
      }, opts);
    }
    v.addEventListener('ratechange', () => {
      if (!this.switching) this.emitRate(this.getPlaybackRate());
    }, opts);
    const onSeekEvent = () => {
      if (this.switching) return;
      const ms = this.getCurrentTime();
      this.start = ms;
      this.emitSeek(ms);
    };
    v.addEventListener('seeking', onSeekEvent, opts);
    v.addEventListener('seeked', onSeekEvent, opts);
    v.addEventListener('error', () => {
      if (this.switching || this.destroyed) return;
      void this.handleMediaError();
    }, opts);

    this.setupMediaSession();
  }

  private emit(state: PlayerState, error?: PlayerErrorInfo) {
    this.listeners.forEach((fn) => fn(state, error));
  }

  private emitRate(rate: number) {
    this.rateListeners.forEach((fn) => fn(rate));
  }

  private emitSeek(ms: number) {
    this.seekListeners.forEach((fn) => fn(ms));
  }

  private renderAudioBanner() {
    this.wrapper.dataset.mode = this.mode;
    this.audioBanner.hidden = this.mode !== 'audio';
    this.audioBanner.style.cssText =
      this.mode === 'audio'
        ? 'position:absolute;inset:0 0 46px 0;display:flex;align-items:center;justify-content:center;gap:14px;padding:16px;pointer-events:none;background:radial-gradient(circle at 50% 40%, rgba(146,226,197,0.14), rgba(10,14,14,0.92))'
        : 'display:none';
    this.audioBanner.replaceChildren();
    if (this.mode !== 'audio') return;

    if (this.options.coverUrl) {
      const img = document.createElement('img');
      img.referrerPolicy = 'no-referrer';
      img.src = resolveApiUrl(this.options.coverUrl);
      img.alt = '';
      img.style.cssText = 'width:84px;height:56px;object-fit:cover;border-radius:10px;flex:none;box-shadow:0 4px 16px rgba(0,0,0,0.45)';
      img.onerror = () => { img.hidden = true; };
      this.audioBanner.appendChild(img);
    }
    const info = document.createElement('div');
    info.style.cssText = 'min-width:0;max-width:72%;color:#f1f5f2';
    const badge = document.createElement('div');
    badge.textContent = '省流音频精听';
    badge.style.cssText = 'font-size:11px;font-weight:700;letter-spacing:.04em;color:#92e2c5;margin-bottom:4px';
    const heading = document.createElement('div');
    heading.textContent = this.options.title;
    heading.style.cssText = 'font-size:14px;font-weight:650;white-space:nowrap;overflow:hidden;text-overflow:ellipsis';
    info.append(badge, heading);
    if (this.options.channel) {
      const sub = document.createElement('div');
      sub.textContent = this.options.channel;
      sub.style.cssText = 'font-size:12px;color:#98aaa6;margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis';
      info.appendChild(sub);
    }
    this.audioBanner.appendChild(info);
  }

  private setupMediaSession() {
    if (typeof navigator === 'undefined' || !('mediaSession' in navigator)) return;
    try {
      const artwork = this.options.coverUrl
        ? [{ src: resolveApiUrl(this.options.coverUrl), sizes: '512x512', type: 'image/jpeg' }]
        : [];
      if (typeof MediaMetadata !== 'undefined') {
        navigator.mediaSession.metadata = new MediaMetadata({
          title: this.options.title || 'Слушай',
          artist: this.options.channel || 'Слушай 精听',
          artwork,
        });
      }
      navigator.mediaSession.setActionHandler('play', () => this.play());
      navigator.mediaSession.setActionHandler('pause', () => this.pause());
      navigator.mediaSession.setActionHandler('seekbackward', (details) => {
        const stepMs = (details?.seekOffset || 5) * 1000;
        this.seek(Math.max(0, this.getCurrentTime() - stepMs));
      });
      navigator.mediaSession.setActionHandler('seekforward', (details) => {
        const stepMs = (details?.seekOffset || 5) * 1000;
        this.seek(this.getCurrentTime() + stepMs);
      });
      navigator.mediaSession.setActionHandler('seekto', (details) => {
        if (typeof details?.seekTime === 'number') {
          this.seek(details.seekTime * 1000);
        }
      });
    } catch {
      // Ignore MediaSession errors in environments that restrict it
    }
  }

  private scheduleRenewal(expiresInSec: number) {
    if (this.renewTimer) {
      window.clearTimeout(this.renewTimer);
      this.renewTimer = null;
    }
    if (!expiresInSec || expiresInSec <= 0) {
      this.expiresAt = 0;
      return;
    }
    this.expiresAt = Date.now() + expiresInSec * 1000;
    const renewDelayMs = Math.max(30_000, (expiresInSec - 300) * 1000);
    this.renewTimer = window.setTimeout(() => {
      if (this.destroyed) return;
      void this.renewPresignedUrl();
    }, renewDelayMs);
  }

  private async handleMediaError() {
    const now = Date.now();
    // Attempt one silent URL renewal if signature may have expired
    if (now - this.lastErrorRenewAt > 20_000) {
      this.lastErrorRenewAt = now;
      const renewed = await this.renewPresignedUrl();
      if (renewed) return;
    }
    this.emit('error', {
      code: -6,
      embedBlocked: false,
      message: '媒体流加载失败或签名已过期，请点击重试或切换省流音频模式。',
    });
  }

  async renewPresignedUrl(): Promise<boolean> {
    if (this.destroyed || this.switching) return false;
    const posMs = this.getCurrentTime();
    const rate = this.getPlaybackRate();
    const wasPlaying = !this.media.paused && !this.media.ended;
    try {
      await this.loadModeInternal(this.mode, posMs, rate, wasPlaying);
      return true;
    } catch {
      return false;
    }
  }

  getMode(): StreamMediaMode {
    return this.mode;
  }

  async switchMode(nextMode: StreamMediaMode): Promise<void> {
    if (this.destroyed || nextMode === this.mode || this.switching) return;
    const prevMode = this.mode;
    const prevSrc = this.media.currentSrc || this.media.src || '';
    const posMs = this.getCurrentTime();
    const rate = this.getPlaybackRate();
    const wasPlaying = !this.media.paused && !this.media.ended;
    try {
      await this.loadModeInternal(nextMode, posMs, rate, wasPlaying);
    } catch (err) {
      if (!this.destroyed) {
        this.mode = prevMode;
        this.renderAudioBanner();
        this.options.onModeChange?.(prevMode);
        if (prevSrc && this.media.src !== prevSrc) {
          this.switching = true;
          this.attachSource(prevSrc, posMs, rate, wasPlaying)
            .catch(() => {})
            .finally(() => {
              this.switching = false;
            });
        }
      }
      throw err;
    }
  }

  private setLoadingHint(text: string | null) {
    if (!text) {
      this.loadingBanner.style.display = 'none';
      this.loadingBanner.textContent = '';
      return;
    }
    this.loadingBanner.textContent = text;
    this.loadingBanner.style.display = 'flex';
  }

  private async loadModeInternal(
    mode: StreamMediaMode,
    startMs: number,
    rate: number,
    autoResume: boolean,
  ): Promise<void> {
    this.switching = true;
    this.setLoadingHint(mode === 'video' ? '正在缓冲视频流，请稍候…' : '正在缓冲音频流，请稍候…');
    try {
      const resolved = await this.options.resolveMedia(mode);
      if (this.destroyed) return;
      const effectiveMode: StreamMediaMode =
        resolved.mode === 'audio' || resolved.mode === 'video' ? resolved.mode : mode;
      const srcUrl = resolveApiUrl(resolved.url);
      this.scheduleRenewal(resolved.expires_in);
      await this.attachSource(srcUrl, startMs, rate, autoResume);
      if (this.destroyed) return;
      const modeChanged = effectiveMode !== this.mode;
      this.mode = effectiveMode;
      this.renderAudioBanner();
      if (modeChanged) {
        this.options.onModeChange?.(effectiveMode);
      }
      if (mode === 'video' && effectiveMode === 'audio') {
        this.options.onDowngrade?.(
          resolved.downgrade_reason || '当前课程暂无可用视频画面流，已自动切换为省流音频模式',
        );
      }
    } finally {
      this.switching = false;
      this.setLoadingHint(null);
    }
  }

  private attachSource(srcUrl: string, startMs: number, rate: number, autoResume: boolean): Promise<void> {
    this.start = Math.max(0, Math.round(startMs));
    const v = this.media;
    return new Promise<void>((resolve, reject) => {
      let settled = false;
      const timeoutId = window.setTimeout(() => {
        if (settled) return;
        settled = true;
        cleanup();
        reject(new Error('媒体流缓冲超时，请稍后重试或切换省流音频模式。'));
      }, 25_000);
      const onMeta = () => {
        if (settled) return;
        settled = true;
        cleanup();
        this.seek(this.start);
        if (Number.isFinite(rate) && rate > 0) v.playbackRate = rate;
        this.emit('cued');
        if (autoResume) {
          v.play().catch(() => {});
        }
        resolve();
      };
      const onErr = () => {
        if (settled) return;
        settled = true;
        cleanup();
        reject(new Error('media load error'));
      };
      const cleanup = () => {
        window.clearTimeout(timeoutId);
        v.removeEventListener('loadedmetadata', onMeta);
        v.removeEventListener('error', onErr);
      };
      v.addEventListener('loadedmetadata', onMeta, { once: true, signal: this.controller.signal });
      v.addEventListener('error', onErr, { once: true, signal: this.controller.signal });
      v.src = srcUrl;
      v.load();
    });
  }

  async load(_source: string, startMs = 0): Promise<void> {
    const rate = this.getPlaybackRate();
    const formatError = (err: unknown): string => {
      if (err instanceof Error && err.message && err.message !== 'media load error') {
        return err.message;
      }
      return '该课程暂无可播放的托管媒体流，请检查网络或使用本地音视频文件。';
    };
    try {
      await this.loadModeInternal(this.mode, startMs, rate, false);
    } catch (firstErr) {
      // Backend /media?mode=video already downgrades format gaps to audio; skip duplicate audio request on definitive backend failures (403/502/503)
      const status = typeof firstErr === 'object' && firstErr !== null && 'status' in firstErr
        ? Number((firstErr as { status?: unknown }).status)
        : 0;
      const shouldTryAudioFallback =
        this.mode === 'video' && status !== 403 && status !== 502 && status !== 503;
      if (shouldTryAudioFallback) {
        try {
          await this.loadModeInternal('audio', startMs, rate, false);
          this.options.onDowngrade?.('当前视频流加载失败，已自动切换为省流音频模式');
          return;
        } catch (audioErr) {
          this.audioBanner.hidden = true;
          this.audioBanner.style.display = 'none';
          this.emit('error', {
            code: -6,
            embedBlocked: false,
            message: formatError(audioErr),
          });
          return;
        }
      }
      this.audioBanner.hidden = true;
      this.audioBanner.style.display = 'none';
      this.emit('error', {
        code: -6,
        embedBlocked: false,
        message: formatError(firstErr),
      });
    }
  }

  play() {
    if (this.expiresAt && Date.now() >= this.expiresAt - 15_000) {
      void this.renewPresignedUrl();
      return;
    }
    this.media.play().catch((e) => {
      if (e?.name !== 'AbortError') {
        this.emit('error', { code: -5, embedBlocked: false, message: '播放被浏览器阻止，请点击播放键重试。' });
      }
    });
  }

  pause() {
    this.media.pause();
  }

  seek(ms: number) {
    const clamped = Math.min(this.getDuration() || Infinity, Math.max(ms, 0));
    this.start = Math.round(clamped);
    if (Number.isFinite(clamped)) {
      try {
        this.media.currentTime = clamped / 1000;
      } catch {
        // ignore if media not seekable yet
      }
    }
  }

  getCurrentTime() {
    return this.media.readyState > 0 && Number.isFinite(this.media.currentTime)
      ? Math.round(this.media.currentTime * 1000)
      : this.start;
  }

  getDuration() {
    return Number.isFinite(this.media.duration) ? Math.round(this.media.duration * 1000) : 0;
  }

  getPlaybackRate() {
    return Number.isFinite(this.media.playbackRate) && this.media.playbackRate > 0 ? this.media.playbackRate : 1;
  }

  getAvailablePlaybackRates() {
    return [0.5, 0.75, 1, 1.25, 1.5, 1.75, 2];
  }

  setPlaybackRate(rate: number) {
    if (Number.isFinite(rate) && rate > 0) this.media.playbackRate = rate;
  }

  getVolume() {
    return Math.round(this.media.volume * 100);
  }

  setVolume(v: number) {
    this.media.volume = Math.max(0, Math.min(1, v / 100));
    this.media.muted = v === 0;
  }

  mute() {
    this.media.muted = true;
  }

  unMute() {
    this.media.muted = false;
  }

  isMuted() {
    return this.media.muted;
  }

  isMediaReady() {
    return !this.destroyed && this.media.readyState >= 1 && !this.media.error;
  }

  onStateChange(fn: Listener) {
    this.listeners.add(fn);
    return () => {
      this.listeners.delete(fn);
    };
  }

  onRateChange(fn: RateListener) {
    this.rateListeners.add(fn);
    return () => {
      this.rateListeners.delete(fn);
    };
  }

  onSeek(fn: SeekListener) {
    this.seekListeners.add(fn);
    return () => {
      this.seekListeners.delete(fn);
    };
  }

  resetClockAnchor() {
    if (this.media.readyState > 0 && Number.isFinite(this.media.currentTime)) {
      this.start = Math.round(this.media.currentTime * 1000);
    }
  }

  destroy() {
    this.destroyed = true;
    if (this.renewTimer) {
      window.clearTimeout(this.renewTimer);
      this.renewTimer = null;
    }
    this.controller.abort();
    this.listeners.clear();
    this.rateListeners.clear();
    this.seekListeners.clear();
    this.media.pause();
    this.media.removeAttribute('src');
    this.media.load();
    this.wrapper.remove();
  }
}
