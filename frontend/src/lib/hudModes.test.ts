import { describe, expect, it } from 'vitest';
import {
  HUD_PAIRS,
  loadMode,
  lookOf,
  modeOfLook,
  nextMode,
  pairOf,
  saveMode,
  shortcutLabel,
  shortcutPair,
  type StorageLike,
} from './hudModes';

/** A Storage stand-in, so a mode can be remembered without a browser. */
const memory = (): StorageLike => {
  const saved = new Map<string, string>();
  return {
    getItem: (key) => saved.get(key) ?? null,
    setItem: (key, value) => void saved.set(key, value),
  };
};

describe('HUD mode transitions', () => {
  it('toggles each pair both ways', () => {
    expect(nextMode('chat')).toBe('agent');
    expect(nextMode('agent')).toBe('chat');
    expect(nextMode('globe')).toBe('windowed');
    expect(nextMode('windowed')).toBe('globe');
  });

  it('keeps every mode in its own pair', () => {
    expect(pairOf('agent')).toBe('agent-chat');
    expect(pairOf('chat')).toBe('agent-chat');
    expect(pairOf('globe')).toBe('globe-windowed');
    expect(pairOf('windowed')).toBe('globe-windowed');
  });

  it('maps the look modes to the HUD look and back', () => {
    expect(lookOf('globe')).toBe('orb');
    expect(lookOf('windowed')).toBe('humanoid');
    expect(modeOfLook('orb')).toBe('globe');
    expect(modeOfLook('humanoid')).toBe('windowed');
  });

  it('switches on a bare key, in any case, and leaves modified keys alone', () => {
    expect(shortcutPair({ key: 'p' })).toBe('agent-chat');
    expect(shortcutPair({ key: 'L' })).toBe('globe-windowed');
    expect(shortcutPair({ key: 'p', ctrlKey: true })).toBeNull();
    expect(shortcutPair({ key: 'l', altKey: true })).toBeNull();
    expect(shortcutPair({ key: 'p', metaKey: true })).toBeNull();
    expect(shortcutPair({ key: 'l', shiftKey: true })).toBeNull();
    expect(shortcutPair({ key: 'x' })).toBeNull();
    expect(shortcutPair({ key: 'Escape' })).toBeNull();
    expect(shortcutPair({ key: ' ' })).toBeNull();
  });

  it('remembers the last mode and falls back when nothing valid is saved', () => {
    const storage = memory();
    expect(loadMode(storage, 'globe-windowed')).toBe('globe');
    saveMode(storage, 'windowed');
    expect(loadMode(storage, 'globe-windowed')).toBe('windowed');
    // A mode from the other pair (or junk) is not a remembered look.
    storage.setItem(HUD_PAIRS['globe-windowed'].storageKey, 'agent');
    expect(loadMode(storage, 'globe-windowed')).toBe('globe');
    expect(loadMode(null, 'agent-chat')).toBe('chat');
  });

  it('keeps each pair in its own slot', () => {
    const storage = memory();
    saveMode(storage, 'agent');
    saveMode(storage, 'windowed');
    expect(loadMode(storage, 'agent-chat')).toBe('agent');
    expect(loadMode(storage, 'globe-windowed')).toBe('windowed');
  });

  it('survives storage that refuses to work (private mode)', () => {
    const broken: StorageLike = {
      getItem: () => {
        throw new Error('denied');
      },
      setItem: () => {
        throw new Error('denied');
      },
    };
    expect(loadMode(broken, 'agent-chat')).toBe('chat');
    expect(() => saveMode(broken, 'agent')).not.toThrow();
  });

  it('labels the shortcut it shows in the tip', () => {
    expect(shortcutLabel('agent-chat')).toBe('P');
    expect(shortcutLabel('globe-windowed')).toBe('L');
  });
});
