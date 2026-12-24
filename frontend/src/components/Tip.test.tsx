import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { Tip } from './Tip';

describe('Tip', () => {
  it('renders the trigger and an accessible tooltip bubble', () => {
    const html = renderToStaticMarkup(
      <Tip text="Vision mode: show Ultron anything through your webcam">
        <button type="button">Vision mode</button>
      </Tip>,
    );
    expect(html).toContain('Vision mode');
    expect(html).toContain('role="tooltip"');
    expect(html).toContain('Vision mode: show Ultron anything through your webcam');
    expect(html).toContain('data-tip="Vision mode: show Ultron anything through your webcam"');
    expect(html).toContain('jv-tip jv-tip-top');
  });

  it('supports placing the bubble on every side', () => {
    for (const side of ['top', 'bottom', 'left', 'right'] as const) {
      const html = renderToStaticMarkup(
        <Tip text="hello" side={side}>
          <span>x</span>
        </Tip>,
      );
      expect(html).toContain(`jv-tip jv-tip-${side}`);
    }
  });

  it('keeps children interactive (wraps, does not replace them)', () => {
    const html = renderToStaticMarkup(
      <Tip text="Settings">
        <button aria-label="Settings" className="jv-icon">
          S
        </button>
      </Tip>,
    );
    expect(html).toContain('<button aria-label="Settings" class="jv-icon">S</button>');
    expect(html).toContain('<span class="jv-tip-bubble" role="tooltip">Settings</span>');
  });
});
