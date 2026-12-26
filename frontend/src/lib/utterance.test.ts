import { describe, expect, it } from 'vitest';
import { finishedPauseMs, firstClause, ringSlice, soundsFinished, sttLanguage, toWav16k, type Ring } from './utterance';

const ring = (size: number, written: number): Ring => {
  const r: Ring = { buf: new Float32Array(size), pos: written, rate: 16000, stop: () => undefined };
  for (let i = 0; i < written; i++) r.buf[i % size] = i;
  return r;
};

describe('ringSlice', () => {
  it('reads across the wrap', () => expect([...ringSlice(ring(8, 11), 6)]).toEqual([6, 7, 8, 9, 10]));
  it('leaves out what was overwritten', () => expect([...ringSlice(ring(4, 10), 0)]).toEqual([6, 7, 8, 9]));
  it('starts at the first sample', () => expect([...ringSlice(ring(8, 3), -5)]).toEqual([0, 1, 2]));
});

it.each([48000, 44100, 16000])('writes a second of %i Hz audio as a second of 16 kHz WAV', async (rate) => {
  const wav = new DataView(await toWav16k(new Float32Array(rate).fill(0.5), rate).arrayBuffer());
  expect(wav.byteLength).toBe(44 + 16000 * 2);
  expect(wav.getUint32(24, true)).toBe(16000);
  expect(wav.getUint32(40, true)).toBe(32000);
  expect(wav.getInt16(44 + 31998, true)).toBe(16383);
});

describe('soundsFinished', () => {
  it.each(['What time is it?', 'Open Safari.', 'Yes!', 'आज मौसम कैसा है।'])('answers at once: %s', (t) =>
    expect(soundsFinished(t)).toBe(true),
  );
  it.each(['Remind me to.', 'I want to open...', 'Tell me about the', 'So, um.', ''])('waits for the rest: %s', (t) =>
    expect(soundsFinished(t)).toBe(false),
  );
});

it('starts a long reply at its first natural break', () => {
  expect(firstClause('A rainbow forms when sunlight hits raindrops, and it splits')).toBe('A rainbow forms when sunlight hits raindrops,');
  expect(firstClause('Yes, sir, the door is')).toBe(''); // too short to be worth a break
  expect(firstClause('It is sunny in Phoenix today. Tomorrow, rain')).toBe('');
  expect(firstClause('The total distance is about 384, 400 km')).toBe('');
});

it('keeps the pause from Settings in charge', () => {
  expect(finishedPauseMs(1600)).toBe(640);
  expect(finishedPauseMs(800)).toBe(500);
  expect(finishedPauseMs(3000)).toBe(1200);
});

it('lets Whisper guess the language only where Hindi is likely', () => {
  expect(sttLanguage('en-IN', 'en-US')).toBe('en');
  expect(sttLanguage('en-IN', 'en-IN')).toBe('');
  expect(sttLanguage('pt-BR', 'en-US')).toBe('pt');
});
