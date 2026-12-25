/**
 * The HUD's mode pairs and the small transitions between them.
 *
 * Two binary pairs exist:
 *   agent-chat      Agent mode is on (Pilot: Ultron may act on this PC) or off
 *                   (plain chat). The server owns Pilot, so the HUD only mirrors
 *                   it; the switch asks the server, never fakes the state.
 *   globe-windowed  The look: the orb core (the "globe") or the humanoid sentinel,
 *                   which is rendered in its own sandboxed window/frame.
 *
 * Only moving between the modes lives here. Nothing in this file starts or stops
 * the agent, the camera or the mic, and nothing changes what a mode means.
 *
 * Shortcuts follow the HUD's convention of bare keys (Space talks, Esc leaves):
 * P and L. A key press with any modifier held is left alone, and the page ignores
 * them while a field has focus.
 */

export type HudPair = 'agent-chat' | 'globe-windowed';
export type HudMode = 'agent' | 'chat' | 'globe' | 'windowed';
export type HudLook = 'orb' | 'humanoid';

/** Just enough of Storage for a browser, a test double, or nothing at all. */
export type StorageLike = Pick<Storage, 'getItem' | 'setItem'>;
/** Just enough of a KeyboardEvent to read a shortcut. */
export type KeyLike = {
  key: string;
  ctrlKey?: boolean;
  metaKey?: boolean;
  altKey?: boolean;
  shiftKey?: boolean;
};

export type HudPairSpec = {
  /** The two modes, the resting one first. */
  modes: readonly [HudMode, HudMode];
  /** localStorage key: the last mode survives a restart. */
  storageKey: string;
  /** The bare key that switches it, in the HUD's Space/Esc style. */
  key: string;
};

export const HUD_PAIRS: Record<HudPair, HudPairSpec> = {
  'agent-chat': { modes: ['chat', 'agent'], storageKey: 'ultron.hud.agent', key: 'p' },
  'globe-windowed': { modes: ['globe', 'windowed'], storageKey: 'ultron.hud.look', key: 'l' },
};

const PAIR_OF: Record<HudMode, HudPair> = {
  agent: 'agent-chat',
  chat: 'agent-chat',
  globe: 'globe-windowed',
  windowed: 'globe-windowed',
};

/** The pair a mode belongs to. */
export const pairOf = (mode: HudMode): HudPair => PAIR_OF[mode];

/** The other mode of the same pair: the whole transition in one function. */
export const nextMode = (mode: HudMode): HudMode => {
  const [a, b] = HUD_PAIRS[PAIR_OF[mode]].modes;
  return mode === a ? b : a;
};

/** The pair a key press switches, or null when it is not a HUD mode key. */
export const shortcutPair = (e: KeyLike): HudPair | null => {
  if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return null;
  const key = e.key.toLowerCase();
  return (Object.keys(HUD_PAIRS) as HudPair[]).find((p) => HUD_PAIRS[p].key === key) ?? null;
};

/** The key as it is shown in a tip: "P". */
export const shortcutLabel = (pair: HudPair): string => HUD_PAIRS[pair].key.toUpperCase();

/** The mode saved last time, or the pair's resting mode. Never throws. */
export const loadMode = (storage: StorageLike | null | undefined, pair: HudPair): HudMode => {
  const { modes, storageKey } = HUD_PAIRS[pair];
  try {
    const saved = storage?.getItem(storageKey) as HudMode | null | undefined;
    return saved && modes.includes(saved) ? saved : modes[0];
  } catch {
    return modes[0]; // private mode: nothing saved, nothing lost
  }
};

/** Remember a mode for the next visit. Never throws. */
export const saveMode = (storage: StorageLike | null | undefined, mode: HudMode): void => {
  try {
    storage?.setItem(HUD_PAIRS[PAIR_OF[mode]].storageKey, mode);
  } catch {
    /* private mode: the switch still works, it just is not remembered */
  }
};

/** The HUD look a mode means: the orb, or the humanoid sentinel (only windowed is not the orb). */
export const lookOf = (mode: HudMode): HudLook => (mode === 'windowed' ? 'humanoid' : 'orb');

/** The look-mode a HUD look means: its other half. */
export const modeOfLook = (look: HudLook): 'globe' | 'windowed' => (look === 'humanoid' ? 'windowed' : 'globe');
