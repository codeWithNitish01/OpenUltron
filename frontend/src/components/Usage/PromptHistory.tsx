import type { PromptHistoryEntry, RatingKind } from '../../types';

interface Props {
  entries: PromptHistoryEntry[];
}

const ratingLabel = (entry: PromptHistoryEntry): string => {
  if (!entry.rating) return 'Not rated';
  if (entry.rating.kind === 'up') return '👍 Helpful';
  const parts = ['👎 Not helpful'];
  if (entry.rating.accuracy != null) parts.push(`Accuracy ${entry.rating.accuracy}/5`);
  if (entry.rating.tags.length) parts.push(`Tags: ${entry.rating.tags.join(', ')}`);
  return parts.join(' · ');
};

export function PromptHistory({ entries }: Props) {
  if (entries.length === 0) {
    return (
      <div className="rounded-lg border border-dashed" style={{ borderColor: 'var(--color-border)', padding: '2rem', textAlign: 'center' }}>
        <p className="text-sm" style={{ color: 'var(--color-text-secondary)' }}>
          No prompt history yet.
        </p>
      </div>
    );
  }

  return (
    <div className="divide-y" style={{ borderColor: 'var(--color-border)' }}>
      {[...entries].sort((a, b) => b.updatedAt - a.updatedAt).map((entry) => (
        <div key={entry.prompt + entry.updatedAt} className="p-4">
          <p className="text-sm mb-2" style={{ color: 'var(--color-text)', whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>
            {entry.prompt}
          </p>
          <div className="flex items-center gap-2 mb-1">
            {entry.models.map((model) => (
              <span
                key={model}
                className="rounded border px-2 py-0.5 text-[10px]"
                style={{
                  borderColor: 'var(--color-border)',
                  background: 'var(--color-bg-secondary)',
                  color: 'var(--color-text-secondary)',
                }}
              >
                {model}
              </span>
            ))}
          </div>
          <p className="text-[10px]" style={{ color: 'var(--color-text-tertiary)' }}>
            {ratingLabel(entry)}
          </p>
        </div>
      ))}
    </div>
  );
}
