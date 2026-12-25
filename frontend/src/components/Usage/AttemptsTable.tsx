import type { Attempt } from '../../types';

const outcomeStyle = (outcome: Attempt['outcome']): React.CSSProperties => {
  if (outcome === 'success') return { color: 'var(--color-success)' };
  if (outcome === 'refused') return { color: 'var(--color-warn)' };
  return { color: 'var(--color-error)' };
};

interface Props {
  attempts: Attempt[];
}

export function AttemptsTable({ attempts }: Props) {
  if (attempts.length === 0) {
    return (
      <div className="rounded-lg border border-dashed" style={{ borderColor: 'var(--color-border)', padding: '2rem', textAlign: 'center' }}>
        <p className="text-sm" style={{ color: 'var(--color-text-secondary)' }}>
          No attempts recorded yet.
        </p>
      </div>
    );
  }

  return (
    <div className="rounded-lg border" style={{ borderColor: 'var(--color-border)' }}>
      <table className="w-full text-sm border-collapse">
        <thead>
          <tr style={{ borderBottom: '1px solid var(--color-border)' }}>
            <th className="text-left pb-2 pr-4" style={{ color: 'var(--color-text-secondary)', fontWeight: 500 }}>
              Model
            </th>
            <th className="text-left pb-2 pr-4" style={{ color: 'var(--color-text-secondary)', fontWeight: 500 }}>
              Provider
            </th>
            <th className="text-right pb-2 pr-4" style={{ color: 'var(--color-text-secondary)', fontWeight: 500 }}>
              Tokens
            </th>
            <th className="text-right pb-2 pr-4" style={{ color: 'var(--color-text-secondary)', fontWeight: 500 }}>
              Latency
            </th>
            <th className="text-left pb-2 pr-4" style={{ color: 'var(--color-text-secondary)', fontWeight: 500 }}>
              Outcome
            </th>
            <th className="text-left pb-2" style={{ color: 'var(--color-text-secondary)', fontWeight: 500 }}>
              Time
            </th>
          </tr>
        </thead>
        <tbody>
          {[...attempts].sort((a, b) => b.created_at - a.created_at).map((attempt) => (
            <tr key={attempt.id} style={{ borderBottom: '1px solid color-mix(in srgb, var(--color-border) 50%, transparent)' }}>
              <td className="pb-2 pr-4 font-mono text-[11px]" style={{ color: 'var(--color-text)' }}>
                {attempt.model}
              </td>
              <td className="pb-2 pr-4 text-[11px]" style={{ color: 'var(--color-text-secondary)' }}>
                {attempt.provider}
              </td>
              <td className="text-right pb-2 pr-4 text-[11px] font-mono" style={{ color: 'var(--color-text-secondary)' }}>
                {attempt.tokens.toLocaleString()}
              </td>
              <td className="text-right pb-2 pr-4 text-[11px] font-mono" style={{ color: 'var(--color-text-secondary)' }}>
                {attempt.latency_ms} ms
              </td>
              <td className="pb-2 pr-4 text-[11px] font-medium" style={outcomeStyle(attempt.outcome)}>
                {attempt.outcome}
              </td>
              <td className="pb-2 text-[11px]" style={{ color: 'var(--color-text-tertiary)' }}>
                {new Date(attempt.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
