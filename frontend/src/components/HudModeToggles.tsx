import { Crosshair, Orbit } from 'lucide-react';
import { Tip } from './Tip';
import { shortcutLabel } from '../lib/hudModes';

/**
 * One-click switches for the HUD's two mode pairs, kept in the header so a mode
 * is never buried in Settings. Each button is its own toggle: the label says
 * what the click will do, the tip carries the shortcut.
 *
 * It only moves between modes. The page owns the state (and, for Pilot, the
 * server does), so this stays a dumb pair of buttons that a test can render.
 */
export function HudModeToggles({
  agent,
  windowed,
  onAgent,
  onWindowed,
}: {
  /** Agent (Pilot) mode is on, rather than plain chat. */
  agent: boolean;
  /** The humanoid sentinel is shown, rather than the orb. */
  windowed: boolean;
  onAgent: () => void;
  onWindowed: () => void;
}) {
  return (
    <>
      <Tip
        text={`Agent mode: Ultron acts on this PC for you. Off, the same HUD is plain chat (${shortcutLabel('agent-chat')}).`}
        side="bottom"
      >
        <button
          className={`jv-icon ${agent ? 'jv-icon-on' : ''}`}
          onClick={onAgent}
          aria-pressed={agent}
          aria-label={agent ? 'Switch to chat mode' : 'Switch to agent mode'}
        >
          <Crosshair size={18} />
        </button>
      </Tip>
      <Tip
        text={`Look: the orb, or the humanoid sentinel in its window (${shortcutLabel('globe-windowed')}).`}
        side="bottom"
      >
        <button
          className={`jv-icon ${windowed ? 'jv-icon-on' : ''}`}
          onClick={onWindowed}
          aria-pressed={windowed}
          aria-label={windowed ? 'Switch to the orb look' : 'Switch to the sentinel look'}
        >
          <Orbit size={18} />
        </button>
      </Tip>
    </>
  );
}

export default HudModeToggles;
