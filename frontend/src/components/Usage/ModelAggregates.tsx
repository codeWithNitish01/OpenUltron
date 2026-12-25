import type { ModelAggregate } from '../../types';

interface Props {
  aggregates: ModelAggregate[];
}

export function ModelAggregates({ aggregates }: Props) {
  if (aggregates.length === 0) {
    return (
      <div className="rounded-lg border border-dashed" style={{ borderColor: 'var(--color-border)', padding: '2rem', textAlign: 'center' }}>
        <p className="text-sm" style={{ color: 'var(--color-text-secondary)' }}>
          No model usage yet.
        </p>
      </div>
    );
  }

  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
      {aggregates.map((agg) => (
        <div
          key={agg.model}
          className="rounded-lg border p-4"
          style={{ borderColor: 'var(--color-border)', background: 'var(--color-bg-secondary)' }}
        >
          <div className="flex items-baseline gap-2 mb-1">
            <span className="font-semibold" style={{ color: 'var(--color-text)' }}>
              {agg.model}
            </span>
            <span className="text-[10px] rounded border px-1.5 py-0.5" style={{
              background: 'var(--color-bg-tertiary)',
              borderColor: 'var(--color-border)',
              color: 'var(--color-text-tertiary)',
            }}>
              {agg.provider}
            </span>
          </div>
          <div className="grid gap-y-2 text-[11px]">
            <div className="flex justify-between">
              <span style={{ color: 'var(--color-text-secondary)' }}>Attempts</span>
              <span className="font-mono" style={{ color: 'var(--color-text)' }}>{agg.n}</span>
            </div>
            <div className="flex justify-between">
              <span style={{ color: 'var(--color-text-secondary)' }}>Successful</span>
              <span className="font-mono" style={{ color: 'var(--color-text)' }}>{agg.successes}</span>
            </div>
            <div className="flex justify-between">
              <span style={{ color: 'var(--color-text-secondary)' }}>Avg latency</span>
              <span className="font-mono" style={{ color: 'var(--color-text)' }}>{Math.round(agg.avg_latency_ms)} ms</span>
            </div>
            <div className="flex justify-between">
              <span style={{ color: 'var(--color-text-secondary)' }}>Avg accuracy</span>
              <span className="font-mono" style={{ color: 'var(--color-text)' }}>
                {agg.avg_accuracy == null ? '—' : agg.avg_accuracy.toFixed(1)}
              </span>
              <span className="text-[10px]" style={{ color: 'var(--color-text-tertiary)' }}>
                ({agg.ratings_n} ratings)
              </span>
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
