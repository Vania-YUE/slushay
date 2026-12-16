import type { PlayerAdapter, PlayerState, PlayerErrorInfo } from './playerAdapter';

type Listener = (state: PlayerState, error?: PlayerErrorInfo) => void;

export class LocalMediaAdapter implements PlayerAdapter {
  private media = document.createElement('video');
  private listeners = new Set<Listener>();
  private controller = new AbortController();
  private start = 0;
  private emit(state: PlayerState, error?: PlayerErrorInfo) {
    this.listeners.forEach(fn => fn(state, error));
  }

  constructor(container: HTMLElement) {
    const v = this.media;
    v.controls = v.playsInline = true;
    v.style.cssText = 'width:100%;height:100%;object-fit:contain;background:#080a0a';
    v.setAttribute('aria-label', '本地音视频');
    container.replaceChildren(v);
    const map = { playing:'playing', pause:'paused', waiting:'buffering', ended:'ended' } as const;
    for (const [event,state] of Object.entries(map))
      v.addEventListener(event, () => this.emit(state), { signal:this.controller.signal });
  }

  load(source: string, startMs = 0) {
    this.start = startMs;
    const v = this.media;
    return new Promise<void>(resolve => {
      const opts = {once:true, signal:this.controller.signal};
      v.addEventListener('loadedmetadata', () => {
        this.seek(startMs);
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
  seek(ms: number) { this.media.currentTime = Math.min(this.getDuration() || Infinity,Math.max(ms,0))/1000; }
  getCurrentTime() { return this.media.readyState ? Math.round(this.media.currentTime*1000) : this.start; }
  getDuration() { return Number.isFinite(this.media.duration) ? Math.round(this.media.duration*1000) : 0; }
  getPlaybackRate() { return this.media.playbackRate; }
  getAvailablePlaybackRates() { return [.5,.75,1,1.25,1.5,1.75,2]; }
  setPlaybackRate(rate:number) { this.media.playbackRate = rate; }
  getVolume() { return Math.round(this.media.volume*100); }
  setVolume(v:number) { this.media.volume = Math.max(0, Math.min(1,v/100)); this.media.muted = v===0; }
  mute() { this.media.muted = true; }
  unMute() { this.media.muted = false; }
  isMuted() { return this.media.muted; }
  onStateChange(fn:Listener) { this.listeners.add(fn); return () => { this.listeners.delete(fn); }; }
  destroy() {
    this.controller.abort();
    this.listeners.clear();
    this.media.pause();
    this.media.removeAttribute('src');
    this.media.load();
    this.media.remove();
  }
}
