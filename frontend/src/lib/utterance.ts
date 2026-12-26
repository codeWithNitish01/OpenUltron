/**
 * One spoken sentence for the local ears (Whisper), cut straight out of the mic's ring
 * buffer: no recorder to stop, encode and decode again, and the half second before the
 * voice was noticed is still there, so the first word isn't clipped.
 */
import { deviceTimeZone } from './timezone';

/** The last seconds of raw mic audio. `pos` counts every sample ever written. */
export type Ring = { buf: Float32Array; pos: number; rate: number; stop: () => void };

/** Samples [from, to) of the ring; what was already overwritten is left out. */
export function ringSlice(ring: Ring, from: number, to = ring.pos): Float32Array<ArrayBuffer> {
  const start = Math.max(0, Math.floor(from), Math.floor(to) - ring.buf.length);
  const out = new Float32Array(Math.max(0, Math.floor(to) - start));
  for (let i = 0; i < out.length; i++) out[i] = ring.buf[(start + i) % ring.buf.length];
  return out;
}

const toInt16 = (v: number) => Math.max(-1, Math.min(1, v)) * 32767;

/** 16 kHz mono WAV (what Whisper works in): a third of the upload of a 48 kHz one. */
export function toWav16k(samples: Float32Array, rate: number): Blob {
  const step = rate / 16000;
  const n = Math.floor(samples.length / step);
  const view = new DataView(new ArrayBuffer(44 + n * 2));
  const text = (at: number, s: string) => [...s].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
  text(0, 'RIFF');
  view.setUint32(4, 36 + n * 2, true);
  text(8, 'WAVEfmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, 16000, true);
  view.setUint32(28, 32000, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  text(36, 'data');
  view.setUint32(40, n * 2, true);
  for (let i = 0; i < n; i++) {
    // average the samples each one replaces, so high tones don't fold into speech
    const from = Math.floor(i * step);
    const to = Math.max(from + 1, Math.floor((i + 1) * step));
    let sum = 0;
    for (let j = from; j < to; j++) sum += samples[j];
    view.setInt16(44 + i * 2, toInt16(sum / (to - from)), true);
  }
  return new Blob([view.buffer as ArrayBuffer], { type: 'audio/wav' });
}

/** Words people stop on while thinking of the rest. */
const UNFINISHED = /\b(a|an|the|and|or|but|so|because|if|when|then|than|to|of|for|from|with|in|on|at|by|about|my|your|is|are|um+|uh+|er+|hmm+|like|maybe)\W*$/i;

/** Does this read as a whole sentence? Then there's no need to wait the full pause. */
export function soundsFinished(text: string): boolean {
  const t = text.trim();
  return /[.!?…।]["”']?$/.test(t) && !/(\.\.\.|…)["”']?$/.test(t) && !UNFINISHED.test(t);
}

/** The first part of a reply to say, if a long first sentence has a natural break: its
 *  voice is ready sooner than the whole sentence's. '' when there is none yet. */
export function firstClause(text: string): string {
  return text.match(/^[^.!?…।]{24,}?[^\d\s][,;:](?=\s)/)?.[0] ?? '';
}

/** How long to stay quiet before a finished sentence is answered: well under the pause
 *  set in Settings, which stays the limit for one that sounds unfinished. */
export const finishedPauseMs = (pauseMs: number): number => Math.max(500, pauseMs * 0.4);

/** Runs one job at a time. `run` starts at once when nothing is running, and otherwise
 *  waits its turn; check `busy` first for a job that isn't worth queueing. */
export function oneAtATime() {
  let last: Promise<unknown> | null = null;
  return {
    busy: () => last !== null,
    run<T>(job: () => Promise<T>): Promise<T> {
      const result = last ? last.then(job, job) : job(); // a failed job doesn't stop the next
      last = result;
      const done = () => {
        if (last === result) last = null;
      };
      result.then(done, done);
      return result;
    },
  };
}

/** Is this computer likely in India, or its user a Hindi speaker? Many there run in US
 *  English, so the main language alone doesn't tell. */
export function hindiLikely(
  languages: readonly string[] = navigator.languages,
  timeZone: string = deviceTimeZone(),
): boolean {
  return /^Asia\/(Kolkata|Calcutta)$/.test(timeZone) || languages.some((l) => /^hi\b|-IN$/i.test(l));
}

/**
 * The language Whisper should expect; '' lets it work that out, which takes as long as
 * writing the sentence down. en-IN is also what everybody starts with, so it only means
 * "maybe Hindi" where that is likely.
 */
export function sttLanguage(lang: string, maybeHindi: boolean): string {
  return lang === 'en-IN' && maybeHindi ? '' : lang.split('-')[0];
}
