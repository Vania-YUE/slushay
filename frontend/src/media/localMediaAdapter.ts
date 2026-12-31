import type { PlayerAdapter, PlayerState, PlayerErrorInfo } from './playerAdapter';

type Listener = (state: PlayerState, error?: PlayerErrorInfo) => void;
type RateListener = (rate: number) => void;
type SeekListener = (ms: number) => void;

export class LocalMediaAdapter implements PlayerAdapter {
  private media = document.createElement('video');
  private listeners = new Set<Listener>();
  private rateListeners = new Set<RateListener>();
  private seekListeners = new Set<SeekListener>();
  private controller = new AbortController();
  private start = 0;
  private emit(state: PlayerState, error?: PlayerErrorInfo) {
    this.listeners.forEach(fn => fn(state, error));
  }
  private emitRate(rate: number) {
    this.rateListeners.forEach(fn => fn(rate));
  }
  private emitSeek(ms: number) {
    this.seekListeners.forEach(fn => fn(ms));
  }

  constructor(container: HTMLElement) {
    const v = this.media;
    v.controls = v.playsInline = true;
    v.style.cssText = 'width:100%;height:100%;object-fit:contain;background:#080a0a';
    v.setAttribute('aria-label', '本地音视频');
    container.replaceChildren(v);
    const opts = { signal: this.controller.signal };
    const map = { playing:'playing', pause:'paused', waiting:'buffering', ended:'ended' } as const;
    for (const [event,state] of Object.entries(map))
      v.addEventListener(event, () => this.emit(state), opts);
    v.addEventListener('ratechange', () => {
      this.emitRate(this.getPlaybackRate());
    }, opts);
    const onSeekEvent = () => {
      const ms = this.getCurrentTime();
      this.start = ms;
      this.emitSeek(ms);
    };
    v.addEventListener('seeking', onSeekEvent, opts);
    v.addEventListener('seeked', onSeekEvent, opts);
  }

  load(source: string, startMs = 0) {
    this.start = Math.max(0, Math.round(startMs));
    const v = this.media;
    return new Promise<void>(resolve => {
      const opts = {once:true, signal:this.controller.signal};
      v.addEventListener('loadedmetadata', () => {
        this.seek(this.start);
        this.emit('cued');
        resolve();
      },opts);
      v.addEventListener('error', () => {
        this.emit('error', {code:-4, embedBlocked:false,message:'无法解码本地媒体，请选择浏览器支持的 MP4、WebM 或音频文件。'});
        resolve();
      },opts);
      v.src = source;
    });
  }
  play() {
    this.media.play().catch(e => {
      if(e.name !== 'AbortError') this.emit('error',{code:-5, embedBlocked:false,message:'播放被阻止，请使用原生播放键重试。'});
    });
  }
  pause() { this.media.pause(); }
  seek(ms: number) {
    const clamped = Math.min(this.getDuration() || Infinity, Math.max(ms, 0));
    this.start = Math.round(clamped);
    this.media.currentTime = clamped / 1000;
  }
  getCurrentTime() {
    return this.media.readyState > 0 && Number.isFinite(this.media.currentTime)
      ? Math.round(this.media.currentTime * 1000)
      : this.start;
  }
  getDuration() { return Number.isFinite(this.media.duration) ? Math.round(this.media.duration*1000) : 0; }
  getPlaybackRate() { return Number.isFinite(this.media.playbackRate) && this.media.playbackRate > 0 ? this.media.playbackRate : 1; }
  getAvailablePlaybackRates() { return [.5,.75,1,1.25,1.5,1.75,2]; }
  setPlaybackRate(rate:number) { if (Number.isFinite(rate) && rate > 0) this.media.playbackRate = rate; }
  getVolume() { return Math.round(this.media.volume*100); }
  setVolume(v:number) { this.media.volume = Math.max(0, Math.min(1,v/100)); this.media.muted = v===0; }
  mute() { this.media.muted = true; }
  unMute() { this.media.muted = false; }
  isMuted() { return this.media.muted; }
  isMediaReady() { return this.media.readyState >= 1 && !this.media.error; }
  onStateChange(fn:Listener) { this.listeners.add(fn); return () => { this.listeners.delete(fn); }; }
  onRateChange(fn:RateListener) { this.rateListeners.add(fn); return () => { this.rateListeners.delete(fn); }; }
  onSeek(fn:SeekListener) { this.seekListeners.add(fn); return () => { this.seekListeners.delete(fn); }; }
  resetClockAnchor() {
    if (this.media.readyState > 0 && Number.isFinite(this.media.currentTime)) {
      this.start = Math.round(this.media.currentTime * 1000);
    }
  }
  destroy() {
    this.controller.abort();
    this.listeners.clear();
    this.rateListeners.clear();
    this.seekListeners.clear();
    this.media.pause();
    this.media.removeAttribute('src');
    this.media.load();
    this.media.remove();
  }
}
