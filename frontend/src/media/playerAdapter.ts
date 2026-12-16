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
  onStateChange(cb: (state: PlayerState, error?: PlayerErrorInfo) => void): () => void;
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

export function mapYouTubeError(code: number): PlayerErrorInfo {
  if (code === 101 || code === 150) {
    return {
      code,
      embedBlocked: true,
      message: '该 YouTube 视频的版权方禁止在第三方页面中嵌入播放（错误码 101/150）。您仍可在右侧精读字幕、查词和收藏，或点击上方链接在 YouTube 原站打开。',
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

export class YouTubeAdapter implements PlayerAdapter {
  private container: HTMLElement;
  private player: YTPlayerInstance | null = null;
  private ready = false;
  private disposed = false;
  private pendingPlay = false;
  private watchdog = 0;
  private listeners = new Set<(state: PlayerState, error?: PlayerErrorInfo) => void>();
  private lastKnownTimeMs = 0;
  private lastKnownDurationMs = 0;
  private desiredVolume = 100;
  private desiredMuted = false;

  constructor(container: HTMLElement) {
    this.container = container;
  }

  private emit(state: PlayerState, error?: PlayerErrorInfo): void {
    for (const cb of this.listeners) {
      cb(state, error);
    }
  }

  async load(videoId: string, startMs = 0): Promise<void> {
    this.lastKnownTimeMs = startMs;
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

    const startSeconds = Math.max(0, startMs / 1000);
    if (this.player && this.ready) {
      this.player.cueVideoById({ videoId, startSeconds });
      this.lastKnownTimeMs = startMs;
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
            this.emit('cued');
            if(this.pendingPlay) this.play();
            resolve();
          },
          onStateChange: (ev: { data: number }) => {
            const S = window.YT?.PlayerState;
            if (!S) return;
            switch (ev.data) {
              case S.PLAYING:
                this.emit('playing');
                break;
              case S.PAUSED:
                this.emit('paused');
                break;
              case S.BUFFERING:
                this.emit('buffering');
                break;
              case S.ENDED:
                this.emit('ended');
                break;
              case S.CUED:
                this.emit('cued');
                break;
              default:
                this.emit('unstarted');
            }
          },
          onError: (ev: { data: number }) => {
            clearTimeout(this.watchdog);
            this.emit('error', mapYouTubeError(ev.data));
            resolve();
          },
        },
      });

      const iframe = this.container.querySelector('iframe');
      if (iframe) {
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
    const safeMs = Math.max(0, ms);
    this.lastKnownTimeMs = safeMs;
    if (!this.ready || !this.player) return;
    try {
      this.player.seekTo(safeMs / 1000, true);
    } catch {
      // ignore
    }
  }

  getCurrentTime(): number {
    if (!this.ready || !this.player) return this.lastKnownTimeMs;
    try {
      const sec = this.player.getCurrentTime();
      if (Number.isFinite(sec) && sec >= 0) {
        this.lastKnownTimeMs = Math.round(sec * 1000);
      }
    } catch {
      // ignore
    }
    return this.lastKnownTimeMs;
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
    if (!this.ready || !this.player) return 1;
    try {
      return this.player.getPlaybackRate() || 1;
    } catch {
      return 1;
    }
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
    if (!this.ready || !this.player) return;
    try {
      this.player.setPlaybackRate(rate);
    } catch {
      // ignore
    }
  }

  getVolume(): number {
    if (!this.ready || !this.player) return this.desiredVolume;
    try {
      const vol = this.player.getVolume();
      if (Number.isFinite(vol)) return Math.max(0, Math.min(100, Math.round(vol)));
    } catch {
      // ignore
    }
    return this.desiredVolume;
  }

  setVolume(volume: number): void {
    const clamped = Math.max(0, Math.min(100, Math.round(volume)));
    this.desiredVolume = clamped;
    if (clamped > 0 && this.desiredMuted) {
      this.desiredMuted = false;
    } else if (clamped === 0) {
      this.desiredMuted = true;
    }
    if (!this.ready || !this.player) return;
    try {
      if (clamped > 0) {
        this.player.unMute();
      } else {
        this.player.mute();
      }
      this.player.setVolume(clamped);
    } catch {
      // ignore
    }
  }

  mute(): void {
    this.desiredMuted = true;
    if (!this.ready || !this.player) return;
    try {
      this.player.mute();
    } catch {
      // ignore
    }
  }

  unMute(): void {
    this.desiredMuted = false;
    if (!this.ready || !this.player) return;
    try {
      this.player.unMute();
      this.player.setVolume(this.desiredVolume);
    } catch {
      // ignore
    }
  }

  isMuted(): boolean {
    if (!this.ready || !this.player) return this.desiredMuted;
    try {
      return Boolean(this.player.isMuted());
    } catch {
      return this.desiredMuted;
    }
  }

  onStateChange(cb: (state: PlayerState, error?: PlayerErrorInfo) => void): () => void {
    this.listeners.add(cb);
    return () => {
      this.listeners.delete(cb);
    };
  }

  destroy(): void {
    this.disposed = true;
    clearTimeout(this.watchdog);
    this.listeners.clear();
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
