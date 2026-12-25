import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { AttemptsTable } from './AttemptsTable';
import type { Attempt } from '../../types';

const attempts: Attempt[] = [
  {
    id: 'a1',
    run_id: 'r1',
    model: 'qwen3.5:4b',
    provider: 'ollama',
    tokens: 1250,
    latency_ms: 3420,
    outcome: 'success',
    created_at: 1_700_000_000_000,
  },
  {
    id: 'a2',
    run_id: 'r1',
    model: 'deepseek-r1:8b',
    provider: 'ollama',
    tokens: 890,
    latency_ms: 2100,
    outcome: 'refused',
    created_at: 1_700_000_001_000,
  },
];

describe('AttemptsTable', () => {
  it('renders one row per attempt with model, provider, tokens, latency, outcome', () => {
    const html = renderToStaticMarkup(<AttemptsTable attempts={attempts} />);
    expect(html).toContain('qwen3.5:4b');
    expect(html).toContain('deepseek-r1:8b');
    expect(html).toContain('ollama');
    expect(html).toContain('1,250');
    expect(html).toContain('3420 ms');
    expect(html).toContain('success');
    expect(html).toContain('refused');
  });

  it('renders an empty state with no attempts', () => {
    const html = renderToStaticMarkup(<AttemptsTable attempts={[]} />);
    expect(html).toContain('No attempts recorded yet');
  });
});
