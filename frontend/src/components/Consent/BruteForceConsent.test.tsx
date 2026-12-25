import { renderToStaticMarkup } from 'react-dom/server';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  fetchTaskConsents: vi.fn(),
  recordConsent: vi.fn(),
}));
vi.mock('../../lib/ratings-api', () => ({
  fetchTaskConsents: mocks.fetchTaskConsents,
  recordConsent: mocks.recordConsent,
}));

import { ConsentPanel, BruteForceConsent } from './BruteForceConsent';
import type { Attempt, TaskTypeConsent } from '../../types';

const consents: TaskTypeConsent[] = [
  {
    id: 'chat',
    label: 'Chat',
    candidates: ['qwen3.5:4b', 'deepseek-r1:8b', 'llama-3.3-70b'],
    worstCaseTokens: 40_000,
    consented: false,
    confirmedAt: null,
  },
  {
    id: 'vision',
    label: 'Vision',
    candidates: ['qwen2.5-vl:7b'],
    worstCaseTokens: 16_000,
    consented: true,
    confirmedAt: 1_700_000_000_000,
  },
];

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
];

beforeEach(() => {
  mocks.fetchTaskConsents.mockReset();
  mocks.recordConsent.mockReset();
});

describe('ConsentPanel', () => {
  it('shows candidates, worst-case tokens, and a checkbox + confirm per non-consented task', () => {
    const html = renderToStaticMarkup(
      <ConsentPanel consents={consents} attempts={[]} onConfirm={vi.fn()} />,
    );
    expect(html).toContain('Chat tasks');
    expect(html).toContain('Vision tasks');
    expect(html).toContain('qwen3.5:4b');
    expect(html).toContain('deepseek-r1:8b');
    expect(html).toContain('llama-3.3-70b');
    expect(html).toContain('→');
    expect(html).toContain('40,000 tokens');
    expect(html).toContain('type="checkbox"');
    expect(html).toContain('Confirm');
    // Consented tasks show a badge instead of the checkbox/confirm
    expect(html).toContain('Consented');
  });

  it('shows tokens used per attempt and which providers/models were called once a run exists', () => {
    const html = renderToStaticMarkup(
      <ConsentPanel consents={consents} attempts={attempts} onConfirm={vi.fn()} />,
    );
    expect(html).toContain('Last run — attempts');
    expect(html).toContain('qwen3.5:4b');
    expect(html).toContain('via ollama');
    expect(html).toContain('1,250 tokens');
  });

  it('hides the run section when there are no attempts', () => {
    const html = renderToStaticMarkup(
      <ConsentPanel consents={consents} attempts={[]} onConfirm={vi.fn()} />,
    );
    expect(html).not.toContain('Last run — attempts');
  });
});

describe('BruteForceConsent (connected)', () => {
  it('renders a loading skeleton until consent state loads', () => {
    const html = renderToStaticMarkup(<BruteForceConsent attempts={[]} />);
    expect(html).toContain('Loading consent settings…');
  });
});
