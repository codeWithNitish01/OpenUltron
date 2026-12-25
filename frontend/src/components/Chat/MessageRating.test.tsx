import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { MessageRating } from './MessageRating';
import type { MessageRating as MsgRating } from '../../types';

const show = (rating: MsgRating | null = null) =>
  renderToStaticMarkup(<MessageRating rating={rating} onChange={() => {}} />);

describe('MessageRating', () => {
  it('renders thumbs up/down and hides accuracy until a downvote', () => {
    const html = show(null);
    expect(html).toContain('aria-label="Rate helpful"');
    expect(html).toContain('aria-label="Rate not helpful"');
    expect(html).not.toContain('Accuracy');
  });

  it('shows the optional 1-5 accuracy after a downvote', () => {
    const html = show({ kind: 'down', accuracy: 2, tags: [], ratedAt: 0 });
    expect(html).toContain('Accuracy');
  });

  it('renders quick tags and marks the active ones', () => {
    const html = show({
      kind: 'up',
      accuracy: null,
      tags: ['wrong'],
      ratedAt: 0,
    });
    expect(html).toContain('Wrong');
    expect(html).toContain('Slow');
    expect(html).toContain('Too many attempts');
    expect(html).toContain('background:var(--color-accent)');
  });
});
