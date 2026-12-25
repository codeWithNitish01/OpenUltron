import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { ModelAggregates } from './ModelAggregates';
import type { ModelAggregate } from '../../types';

const aggregates: ModelAggregate[] = [
  {
    model: 'qwen3.5:4b',
    provider: 'ollama',
    n: 12,
    successes: 9,
    ratings_n: 4,
    avg_latency_ms: 3420,
    avg_accuracy: 4.25,
  },
  {
    model: 'deepseek-r1:8b',
    provider: 'ollama',
    n: 5,
    successes: 3,
    ratings_n: 0,
    avg_latency_ms: 8100,
    avg_accuracy: null,
  },
];

describe('ModelAggregates', () => {
  it('renders one card per model with n, successes, latency, accuracy', () => {
    const html = renderToStaticMarkup(<ModelAggregates aggregates={aggregates} />);
    expect(html).toContain('qwen3.5:4b');
    expect(html).toContain('deepseek-r1:8b');
    expect(html).toContain('ollama');
    expect(html).toContain('12');
    expect(html).toContain('3420 ms');
    expect(html).toContain('4.3');
    expect(html).toContain('4 ratings');
    expect(html).toContain('—'); // no accuracy yet
  });

  it('renders an empty state with no aggregates', () => {
    const html = renderToStaticMarkup(<ModelAggregates aggregates={[]} />);
    expect(html).toContain('No model usage yet');
  });
});
