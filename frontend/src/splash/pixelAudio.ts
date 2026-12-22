// Native Web Audio API 8-bit sound synthesizer for the literary pixel splash.
// Zero external audio assets; soft, restrained volume; instant clean mute/cancel.

type AudioCtxCtor = typeof AudioContext;

let sharedCtx: AudioContext | null = null;
let activeNodes: Array<{ stop?: (when?: number) => void; disconnect?: () => void }> = [];

function getAudioCtor(): AudioCtxCtor | null {
  if (typeof window === 'undefined') return null;
  const w = window as Window & { webkitAudioContext?: AudioCtxCtor };
  return window.AudioContext ?? w.webkitAudioContext ?? null;
}

function ensureContext(): AudioContext | null {
  const Ctor = getAudioCtor();
  if (!Ctor) return null;
  if (!sharedCtx || sharedCtx.state === 'closed') {
    try {
      sharedCtx = new Ctor();
    } catch {
      return null;
    }
  }
  return sharedCtx;
}

/**
 * Must be invoked synchronously inside the user's click handler when opening a video
 * so browsers unlock Web Audio playback cleanly without autoplay blocks.
 */
export function primeSplashAudio(enabled: boolean): void {
  if (!enabled) return;
  const ctx = ensureContext();
  if (!ctx) return;
  if (ctx.state === 'suspended') {
    void ctx.resume().catch(() => {});
  }
}

export function stopSplashAudio(): void {
  for (const node of activeNodes) {
    try {
      node.stop?.();
    } catch {
      // already stopped
    }
    try {
      node.disconnect?.();
    } catch {
      // already disconnected
    }
  }
  activeNodes = [];
}

// Gentle, warm pentatonic fountain-pen 8-bit frequencies (Hz)
const PEN_TICK_NOTES = [523.25, 587.33, 659.25, 783.99, 659.25, 880.0, 783.99, 987.77];

/**
 * Play a feather-light 8-bit rhythmic pen-stroke tick during writing.
 */
export function playPenTick(stepIndex: number, enabled: boolean): void {
  if (!enabled) return;
  const ctx = ensureContext();
  if (!ctx || ctx.state !== 'running') return;

  const now = ctx.currentTime;
  const freq = PEN_TICK_NOTES[stepIndex % PEN_TICK_NOTES.length];

  try {
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = 'triangle';
    osc.frequency.setValueAtTime(freq, now);
    osc.frequency.exponentialRampToValueAtTime(freq * 1.04, now + 0.032);

    gain.gain.setValueAtTime(0.0001, now);
    gain.gain.linearRampToValueAtTime(0.022, now + 0.006);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.048);

    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.055);
    activeNodes.push(osc, gain);
    osc.onended = () => {
      activeNodes = activeNodes.filter((n) => n !== osc && n !== gain);
    };
  } catch {
    // non-fatal
  }
}

/**
 * Play a soft, crystalline 8-bit confirmation chord when the final breve lands,
 * then smoothly fade out.
 */
export function playSignatureCompleteChord(enabled: boolean): void {
  if (!enabled) return;
  const ctx = ensureContext();
  if (!ctx || ctx.state !== 'running') return;

  const now = ctx.currentTime;
  // Warm emerald major-9th arpeggio: E5 -> G#5 -> B5 -> E6
  const notes = [
    { freq: 659.25, offset: 0.0, dur: 0.36, peak: 0.032, type: 'triangle' as OscillatorType },
    { freq: 830.61, offset: 0.045, dur: 0.36, peak: 0.028, type: 'triangle' as OscillatorType },
    { freq: 987.77, offset: 0.09, dur: 0.38, peak: 0.026, type: 'triangle' as OscillatorType },
    { freq: 1318.51, offset: 0.135, dur: 0.42, peak: 0.018, type: 'square' as OscillatorType },
  ];

  for (const n of notes) {
    try {
      const osc = ctx.createOscillator();
      const filter = ctx.createBiquadFilter();
      const gain = ctx.createGain();

      osc.type = n.type;
      osc.frequency.setValueAtTime(n.freq, now + n.offset);

      filter.type = 'lowpass';
      filter.frequency.setValueAtTime(n.type === 'square' ? 2400 : 3600, now + n.offset);

      const start = now + n.offset;
      const end = start + n.dur;
      gain.gain.setValueAtTime(0.0001, start);
      gain.gain.linearRampToValueAtTime(n.peak, start + 0.014);
      gain.gain.exponentialRampToValueAtTime(0.0001, end);

      osc.connect(filter);
      filter.connect(gain);
      gain.connect(ctx.destination);

      osc.start(start);
      osc.stop(end + 0.02);
      activeNodes.push(osc, filter, gain);
      osc.onended = () => {
        activeNodes = activeNodes.filter((item) => item !== osc && item !== filter && item !== gain);
      };
    } catch {
      // non-fatal
    }
  }
}
