import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router';
import {
  fetchAttempts,
  fetchModelAggregates,
  fetchPromptHistory,
} from '../lib/ratings-api';
import type { Attempt, ModelAggregate, PromptHistoryEntry } from '../types';
import { AttemptsTable } from '../components/Usage/AttemptsTable';
import { ModelAggregates } from '../components/Usage/ModelAggregates';
import { PromptHistory } from '../components/Usage/PromptHistory';
import { BruteForceConsent } from '../components/Consent/BruteForceConsent';

export function UsagePage() {
  const navigate = useNavigate();
  const [attempts, setAttempts] = useState<Attempt[]>([]);
  const [aggregates, setAggregates] = useState<ModelAggregate[]>([]);
  const [prompts, setPrompts] = useState<PromptHistoryEntry[]>([]);
  const [loading, setLoading] = useState(true);

  const load = async () => {
    try {
      const [attemptsData, aggregatesData, promptsData] = await Promise.all([
        fetchAttempts().catch(() => [] as Attempt[]),
        fetchModelAggregates().catch(() => [] as ModelAggregate[]),
        fetchPromptHistory().catch(() => [] as PromptHistoryEntry[]),
      ]);
      setAttempts(attemptsData);
      setAggregates(aggregatesData);
      setPrompts(promptsData);
    } catch {
      // The ratings backend (feat/attempt-ledger) isn't merged yet; the page
      // still renders empty states and the standalone consent UI.
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  if (loading) {
    return (
      <div className="flex-1 overflow-y-auto px-6 py-10">
        <div className="max-w-5xl mx-auto">
          <h1 className="text-lg font-semibold" style={{ color: 'var(--color-text)' }}>
            Usage
          </h1>
          <p className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
            Loading…
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex-1 overflow-y-auto px-6 py-10">
      <div className="max-w-5xl mx-auto">
        <header className="mb-6 flex items-center justify-between">
          <div>
            <h1 className="text-lg font-semibold" style={{ color: 'var(--color-text)' }}>
              Usage
            </h1>
            <p className="text-sm mt-1 max-w-2xl" style={{ color: 'var(--color-text-secondary)' }}>
              Per-run attempts, per-model rollups, prompt history, and
              brute-force consent. Data comes from the attempt ledger backend;
              when it is not available, tables are empty and consent state is
              kept locally.
            </p>
          </div>
          <button
            onClick={() => navigate('/')}
            className="text-sm underline cursor-pointer"
            style={{ color: 'var(--color-accent)' }}
          >
            Back to chat
          </button>
        </header>

        <section className="mb-6">
          <h2 className="text-sm font-semibold mb-3" style={{ color: 'var(--color-text)' }}>
            Per-run attempts
          </h2>
          <AttemptsTable attempts={attempts} />
        </section>

        <section className="mb-6">
          <h2 className="text-sm font-semibold mb-3" style={{ color: 'var(--color-text)' }}>
            Per-model aggregates
          </h2>
          <ModelAggregates aggregates={aggregates} />
        </section>

        <section className="mb-6">
          <h2 className="text-sm font-semibold mb-3" style={{ color: 'var(--color-text)' }}>
            Prompt history
          </h2>
          <PromptHistory entries={prompts} />
        </section>

        <section>
          <h2 className="text-sm font-semibold mb-3" style={{ color: 'var(--color-text)' }}>
            Brute-force consent
          </h2>
          <BruteForceConsent attempts={attempts} />
        </section>
      </div>
    </div>
  );
}
