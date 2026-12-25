import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import { HudModeToggles } from './HudModeToggles';

const show = (agent: boolean, windowed: boolean) =>
  renderToStaticMarkup(
    <HudModeToggles agent={agent} windowed={windowed} onAgent={vi.fn()} onWindowed={vi.fn()} />,
  );

describe('HudModeToggles', () => {
  it('offers both switches, each with its state and shortcut', () => {
    const html = show(false, false);

    expect(html).toContain('Switch to agent mode');
    expect(html).toContain('Switch to the sentinel look');
    expect(html.match(/aria-pressed="false"/g)).toHaveLength(2);
    expect(html).toMatch(/Agent mode:[^<]*\(P\)/);
    expect(html).toMatch(/in its window \(L\)/);
  });

  it('says what the click will do once a mode is on', () => {
    const html = show(true, true);

    expect(html).toContain('Switch to chat mode');
    expect(html).toContain('Switch to the orb look');
    expect(html.match(/aria-pressed="true"/g)).toHaveLength(2);
  });
});
