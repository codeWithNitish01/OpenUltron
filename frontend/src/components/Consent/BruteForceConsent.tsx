import { useEffect, useState } from 'react';
import { Loader2, ShieldCheck } from 'lucide-react';
import { Button } from '../ui/button';
import { fetchTaskConsents, recordConsent } from '../../lib/ratings-api';
import type { Attempt, TaskTypeConsent, TaskTypeId } from '../../types';

const CONSENT_KEY = 'ultron-consent-v1';

const DEFAULT_TASKS: Record<TaskTypeId, { label: string; candidates: string[]; worstCaseTokens: number }> = {
  chat: { label: 'Chat', candidates: ['qwen3.5:4b', 'deepseek-r1:8b', 'llama-3.3-70b'], worstCaseTokens: 40_000 },
  vision: { label: 'Vision', candidates: ['qwen2.5-vl:7b', 'llama-3.2-vision:11b'], worstCaseTokens: 16_000 },
  'screen-control': { label: 'Screen control', candidates: ['qwen2.5-vl:7b', 'computer-use-demo'], worstCaseTokens: 24_000 },
  monitoring: { label: 'Monitoring', candidates: ['qwen3.5:4b'], worstCaseTokens: 8_000 },
};

function loadLocalConsents(): Record<string, { consented: boolean; confirmedAt: number }> {
  try {
    const raw = localStorage.getItem(CONSENT_KEY);
    if (!raw) return {};
    return JSON.parse(raw);
  } catch {
    return {};
  }
}

function saveLocalConsent(taskType: TaskTypeId, consented: boolean, confirmedAt: number): void {
  try {
    const stored = loadLocalConsents();
    stored[taskType] = { consented, confirmedAt };
    localStorage.setItem(CONSENT_KEY, JSON.stringify(stored));
  } catch {
    // localStorage unavailable — consent state just won't persist this session
  }
}

// ---------------------------------------------------------------------------
// Presentational panel: fully renderable in static markup for tests.
// ---------------------------------------------------------------------------

interface ConsentPanelProps {
  consents: TaskTypeConsent[];
  /** Attempts from the most recent run: tokens used per attempt and which providers/models were called. */
  attempts: Attempt[];
  onConfirm: (taskType: TaskTypeId) => void;
}

export function ConsentPanel({ consents, attempts, onConfirm }: ConsentPanelProps) {
  const [checked, setChecked] = useState<Record<string, boolean>>({});
  const [confirming, setConfirming] = useState<TaskTypeId | null>(null);

  const handleConfirm = (taskType: TaskTypeId) => () => {
    setConfirming(taskType);
    onConfirm(taskType);
  };

  return (
    <div className="space-y-3">
      <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text)' }}>
        Brute-force consent
      </h2>
      <p className="text-xs mb-4" style={{ color: 'var(--color-text-secondary)' }}>
        Before a task type runs, Ultron may try up to three candidate models in
        order until one succeeds. Consent is required per task type, and a
        worst-case token estimate is shown up front.
      </p>

      {consents.map((task) => (
        <div
          key={task.id}
          className="rounded-lg border p-4"
          style={{ borderColor: 'var(--color-border)', background: 'var(--color-bg-secondary)' }}
        >
          <div className="flex items-center justify-between mb-2">
            <span className="font-medium" style={{ color: 'var(--color-text)' }}>
              {task.label} tasks
            </span>
            {task.consented && (
              <span className="flex items-center gap-1 text-[10px]" style={{ color: 'var(--color-success)' }}>
                <ShieldCheck size={12} />
                Consented{' '}
                {task.confirmedAt ? new Date(task.confirmedAt).toLocaleDateString() : ''}
              </span>
            )}
          </div>

          <div className="flex items-center gap-2 mb-1">
            <span className="text-[10px]" style={{ color: 'var(--color-text-secondary)' }}>
              Models to try:
            </span>
            {task.candidates.map((model, i) => (
              <span key={model} className="text-[10px] font-mono" style={{ color: 'var(--color-text-secondary)' }}>
                {model}{i < task.candidates.length - 1 ? ' → ' : ''}
              </span>
            ))}
          </div>
          <div className="flex items-center gap-2 mb-3">
            <span className="text-[10px]" style={{ color: 'var(--color-text-secondary)' }}>
              Worst-case estimate:
            </span>
            <span className="text-[10px] font-mono" style={{ color: 'var(--color-text)' }}>
              {task.worstCaseTokens.toLocaleString()} tokens
            </span>
          </div>

          {!task.consented && (
            <div className="flex items-center gap-3">
              <input
                type="checkbox"
                id={`consent-${task.id}`}
                checked={checked[task.id] ?? false}
                onChange={() =>
                  setChecked((prev) => ({ ...prev, [task.id]: !prev[task.id] }))
                }
                className="w-4 h-4 shrink-0 rounded"
                style={{
                  accentColor: 'var(--color-accent)',
                  borderColor: 'var(--color-border)',
                  background: 'var(--color-bg-secondary)',
                }}
              />
              <label
                htmlFor={`consent-${task.id}`}
                className="text-xs cursor-pointer select-none"
                style={{ color: 'var(--color-text-secondary)' }}
              >
                I consent to trying these models for <b>{task.label}</b> tasks
              </label>
              <Button
                disabled={!checked[task.id]}
                onClick={handleConfirm(task.id)}
                variant={confirming === task.id ? 'default' : 'outline'}
                size="xs"
                className="ml-auto"
              >
                {confirming === task.id ? <Loader2 size={12} /> : 'Confirm'}
              </Button>
            </div>
          )}
        </div>
      ))}

      {attempts.length > 0 && (
        <div className="rounded-lg border p-4 mt-2" style={{ borderColor: 'var(--color-border)', background: 'var(--color-bg-secondary)' }}>
          <h3 className="text-xs font-semibold mb-2" style={{ color: 'var(--color-text)' }}>
            Last run — attempts
          </h3>
          <div className="space-y-1">
            {[...attempts].reverse().map((attempt) => (
              <div key={attempt.id} className="flex items-center gap-2 text-[10px]">
                <span className="font-mono" style={{ color: 'var(--color-text-secondary)' }}>
                  {attempt.model}
                </span>
                <span className="text-[10px]" style={{ color: 'var(--color-text-tertiary)' }}>
                  via {attempt.provider}
                </span>
                <span className="ml-auto font-mono" style={{ color: 'var(--color-text-secondary)' }}>
                  {attempt.tokens.toLocaleString()} tokens
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Connected version: loads consent state from the attempt-ledger backend
// (feat/attempt-ledger, not yet merged), falls back to locally persisted
// state so the UI works standalone.
// ---------------------------------------------------------------------------

interface Props {
  attempts: Attempt[];
}

export function BruteForceConsent({ attempts }: Props) {
  const [consents, setConsents] = useState<TaskTypeConsent[]>([]);
  const [loading, setLoading] = useState(true);
  const [localOnly, setLocalOnly] = useState(false);

  const load = async () => {
    try {
      const data = await fetchTaskConsents();
      setConsents(data);
    } catch {
      setLocalOnly(true);
      const stored = loadLocalConsents();
      setConsents(
        Object.entries(DEFAULT_TASKS).map(([id, task]) => {
          const storedState = stored[id as TaskTypeId];
          return {
            id: id as TaskTypeId,
            label: task.label,
            candidates: task.candidates,
            worstCaseTokens: task.worstCaseTokens,
            consented: storedState?.consented ?? false,
            confirmedAt: storedState?.confirmedAt ?? null,
          };
        }),
      );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const handleConfirm = (taskType: TaskTypeId) => async () => {
    try {
      await recordConsent(taskType, true);
    } catch {
      saveLocalConsent(taskType, true, Date.now());
    }
    setConsents((prev) =>
      prev.map((c) =>
        c.id === taskType ? { ...c, consented: true, confirmedAt: Date.now() } : c,
      ),
    );
  };

  if (loading) {
    return (
      <div className="flex items-center gap-2 text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
        <Loader2 size={14} className="animate-spin" /> Loading consent settings…
      </div>
    );
  }

  return (
    <ConsentPanel consents={consents} attempts={attempts} onConfirm={handleConfirm} />
  );
}
