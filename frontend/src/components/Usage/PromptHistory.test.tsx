import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { PromptHistory } from './PromptHistory';
import type { MessageRating, PromptHistoryEntry } from '../../types';

const entries: PromptHistoryEntry[] = [
  {
    prompt: 'Summarize the meeting notes',
    models: ['qwen3.5:4b', 'deepseek-r1:8b'],
    rating: { kind: 'up', accuracy: 5, tags: [], ratedAt: 1 },
    updatedAt: 1_700_000_000_000,
  },
  {
    prompt: 'What is in this image?',
    models: ['qwen2.5-vl:7b'],
    rating: null,
    updatedAt: 1_700_000_001_000,
  },
];

describe('PromptHistory', () => {
  it('renders each prompt with the models that answered and its rating', () => {
    const html = renderToStaticMarkup(<PromptHistory entries={entries} />);
    expect(html).toContain('Summarize the meeting notes');
    expect(html).toContain('What is in this image?');
    expect(html).toContain('qwen3.5:4b');
    expect(html).toContain('deepseek-r1:8b');
    expect(html).toContain('qwen2.5-vl:7b');
    expect(html).toContain('👍 Helpful');
    expect(html).toContain('Not rated');
  });
});
