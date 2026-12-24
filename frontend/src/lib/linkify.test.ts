import { describe, expect, it } from 'vitest';
import { splitLinks } from './linkify';

describe('splitLinks', () => {
  it('leaves plain text alone', () => {
    expect(splitLinks('Sorry, something went wrong there.')).toEqual([
      { type: 'text', value: 'Sorry, something went wrong there.' },
    ]);
  });

  it('finds one URL in the middle of a sentence', () => {
    expect(
      splitLinks(
        "I've reached my AI provider's usage limit. Open Ultron: http://127.0.0.1:8010/v1/ultron/ui",
      ),
    ).toEqual([
      { type: 'text', value: "I've reached my AI provider's usage limit. Open Ultron: " },
      { type: 'url', value: 'http://127.0.0.1:8010/v1/ultron/ui', href: 'http://127.0.0.1:8010/v1/ultron/ui' },
    ]);
  });

  it('finds multiple URLs', () => {
    const out = splitLinks('see https://a.example/x and http://b.example:11434/y?q=1&z=2 now');
    expect(out).toEqual([
      { type: 'text', value: 'see ' },
      { type: 'url', value: 'https://a.example/x', href: 'https://a.example/x' },
      { type: 'text', value: ' and ' },
      { type: 'url', value: 'http://b.example:11434/y?q=1&z=2', href: 'http://b.example:11434/y?q=1&z=2' },
      { type: 'text', value: ' now' },
    ]);
  });

  it('keeps trailing punctuation outside the link', () => {
    expect(splitLinks('Open http://127.0.0.1:8010/v1/ultron/ui.')).toEqual([
      { type: 'text', value: 'Open ' },
      { type: 'url', value: 'http://127.0.0.1:8010/v1/ultron/ui', href: 'http://127.0.0.1:8010/v1/ultron/ui' },
      { type: 'text', value: '.' },
    ]);
  });

  it('only links http(s), never javascript: or data:', () => {
    expect(splitLinks('javascript:alert(1) data:text/html,x')).toEqual([
      { type: 'text', value: 'javascript:alert(1) data:text/html,x' },
    ]);
  });

  it('handles empty text', () => {
    expect(splitLinks('')).toEqual([{ type: 'text', value: '' }]);
  });
});
