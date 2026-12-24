import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { TranscriptText } from './TranscriptText';

describe('TranscriptText', () => {
  it('renders a real anchor for a URL in a brain failure message', () => {
    const html = renderToStaticMarkup(
      <TranscriptText text="I've reached my AI provider's usage limit on custom provider (https://api.moonshot.ai/v1). Try again later. Open Ultron: http://127.0.0.1:8010/v1/ultron/ui" />,
    );
    expect(html).toContain(
      '<a href="http://127.0.0.1:8010/v1/ultron/ui" target="_blank" rel="noopener noreferrer" class="jv-link">http://127.0.0.1:8010/v1/ultron/ui</a>',
    );
    expect(html).toContain(
      '<a href="https://api.moonshot.ai/v1" target="_blank" rel="noopener noreferrer" class="jv-link">https://api.moonshot.ai/v1</a>',
    );
    expect(html).not.toContain('&lt;a');
  });

  it('keeps plain text as text, without links', () => {
    const html = renderToStaticMarkup(<TranscriptText text="Done, sir." />);
    expect(html).toBe('<span>Done, sir.</span>');
  });
});
