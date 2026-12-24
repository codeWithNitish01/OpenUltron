import { useState, type ReactElement } from 'react';
import { authHeaders } from '../lib/api';
import { hub } from '../lib/phone';

export type DoctorCheck = {
  name: string;
  status: string;
  message: string;
  details?: string | null;
  fix?: string | null;
};

export type DoctorSummary = { ok: number; warn: number; fail: number };

export const statusIcon = (status: string): string => {
  switch (status) {
    case 'ok':
      return '✓';
    case 'warn':
      return '!';
    case 'fail':
      return '✗';
    default:
      return '?';
  }
};

export const statusLabel = (status: string): string => {
  switch (status) {
    case 'ok':
      return 'ok';
    case 'warn':
      return 'warn';
    case 'fail':
      return 'fail';
    default:
      return 'unknown';
  }
};

export const summariseChecks = (
  checks: DoctorCheck[]
): DoctorSummary => {
  const summary: DoctorSummary = { ok: 0, warn: 0, fail: 0 };
  for (const c of checks) {
    if (c.status === 'ok') summary.ok += 1;
    else if (c.status === 'warn') summary.warn += 1;
    else if (c.status === 'fail') summary.fail += 1;
  }
  return summary;
};

export const DoctorPanel = (): ReactElement => {
  const [checks, setChecks] = useState<DoctorCheck[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [answer, setAnswer] = useState<string | null>(null);
  const [answerError, setAnswerError] = useState<string | null>(null);
  const [testing, setTesting] = useState(false);
  const [installed, setInstalled] = useState<string[]>([]);
  const [switchModel, setSwitchModel] = useState<string>('');
  const [switching, setSwitching] = useState(false);

  const runDoctor = async (): Promise<void> => {
    setLoading(true);
    setError(null);
    try {
      const r = await fetch(`${hub()}/v1/ultron/doctor`, {
        headers: authHeaders(),
      });
      if (!r.ok) throw new Error(`doctor ${r.status}`);
      const data = (await r.json()) as {
        ok?: boolean;
        error?: string;
        checks?: DoctorCheck[];
        local_models?: string[];
      };
      if (!data.ok) throw new Error(data.error ?? 'doctor failed');
      setChecks(data.checks ?? []);
      // Offer the switcher from the start, not only after a failed probe.
      setInstalled(data.local_models ?? []);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setLoading(false);
    }
  };

  const testLocal = async (): Promise<void> => {
    setTesting(true);
    setAnswer(null);
    setAnswerError(null);
    try {
      const r = await fetch(`${hub()}/v1/ultron/doctor/try`, {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ model: switchModel || undefined }),
      });
      const data = (await r.json()) as {
        ok?: boolean;
        model?: string;
        answer?: string;
        error?: string;
        ms?: number;
        installed?: string[];
      };
      setInstalled(data.installed ?? []);
      if (!data.ok) {
        setAnswerError(data.error ?? 'local model test failed');
      } else {
        setAnswer(data.answer ?? '');
      }
    } catch (exc) {
      setAnswerError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setTesting(false);
    }
  };

  const switchLocal = async (): Promise<void> => {
    if (!switchModel) return;
    setSwitching(true);
    try {
      const r = await fetch(`${hub()}/v1/ultron/doctor/switch-local`, {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ model: switchModel }),
      });
      if (!r.ok) {
        const d = (await r.json()) as { detail?: string };
        setAnswerError(d.detail ?? `switch ${r.status}`);
        return;
      }
      setAnswer(null);
      setAnswerError(null);
      await testLocal();
    } catch (exc) {
      setAnswerError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setSwitching(false);
    }
  };

  const statusClass = (status: string): string => {
    switch (status) {
      case 'ok':
        return 'doctor-ok';
      case 'warn':
        return 'doctor-warn';
      case 'fail':
        return 'doctor-fail';
      default:
        return 'doctor-unknown';
    }
  };

  const exportReport = (): void => {
    const lines: string[] = [];
    lines.push('OpenUltron — Doctor report');
    lines.push('='.repeat(40));
    lines.push('');
    const summary = summariseChecks(checks);
    lines.push(`Checks: ${summary.ok} ok, ${summary.warn} warn, ${summary.fail} fail`);
    lines.push('');
    for (const c of checks) {
      lines.push(`[${statusLabel(c.status)}] ${c.name}: ${c.message}`);
      if (c.details) lines.push(`    details: ${c.details}`);
      if (c.fix) lines.push(`    fix: ${c.fix}`);
    }
    lines.push('');
    lines.push('Local model test');
    lines.push('-'.repeat(40));
    if (answer) lines.push(`Answer: ${answer}`);
    if (answerError) lines.push(`Error: ${answerError}`);
    const blob = new Blob([lines.join('\r\n')], { type: 'text/plain' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `doctor-report-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-')}.txt`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  return (
    <div className="doctor-panel">
      <button
        type="button"
        className="jv-reset"
        onClick={runDoctor}
        disabled={loading}
        aria-label={loading ? 'Running doctor checks…' : 'Run doctor'}
      >
        {loading ? 'Running doctor…' : 'Run doctor'}
      </button>
      <button
        type="button"
        className="jv-reset"
        onClick={exportReport}
        disabled={checks.length === 0}
        aria-label="Export doctor report"
      >
        Export
      </button>
      {error && (
        <p className="doctor-error" role="alert" aria-live="polite">
          {error}
        </p>
      )}
      {checks.length > 0 && (
        <>
          <h3>Diagnostics</h3>
          <ul role="list" className="doctor-checks">
            {checks.map((c, i) => {
              const icon = statusIcon(c.status);
              return (
                <li
                  key={i}
                  className={`doctor-check ${statusClass(c.status)}`}
                >
                  <span
                    className="doctor-check-icon"
                    aria-label={statusLabel(c.status)}
                  >
                    {icon}
                  </span>
                  <span className="doctor-check-name">{c.name}</span>
                  <span className="doctor-check-message">{c.message}</span>
                  {c.details && (
                    <details>
                      <summary>Details</summary>
                      <p>{c.details}</p>
                    </details>
                  )}
                  {c.fix && (
                    <details>
                      <summary>Fix</summary>
                      <code>{c.fix}</code>
                    </details>
                  )}
                </li>
              );
            })}
          </ul>
        </>
      )}

      <h3>Local model</h3>
      {/* A native title, as every other button here uses (ApprovalBell, VisionMode): there
          is no shared Tooltip component — the one in AgentsPage is local to that page. */}
      <button
        type="button"
        className="jv-reset"
        onClick={testLocal}
        disabled={testing}
        title="Test local model pings the current local Ollama model with a fixed one-word probe. It does not change which model the HUD uses. Test Local (in Settings) queries the model the HUD is actually running on."
        aria-label={testing ? 'Testing local model…' : 'Test local model'}
      >
        {testing ? 'Testing local model…' : 'Test local model'}
      </button>
      {answer && (
        <p className="doctor-answer" role="status" aria-live="polite">
          Answer: {answer}
        </p>
      )}
      {answerError && (
        <p className="doctor-error" role="alert" aria-live="polite">
          {answerError}
        </p>
      )}
      {installed.length > 0 && (
        <>
          <label htmlFor="doctor-switch-model">
            Switch local model
          </label>
          <select
            id="doctor-switch-model"
            value={switchModel}
            onChange={(e) => setSwitchModel(e.target.value)}
            aria-label="Installed local model"
          >
            <option value="">Pick a model</option>
            {installed.map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="jv-reset"
            onClick={switchLocal}
            disabled={switching || !switchModel}
            aria-label={switching ? 'Switching local model…' : 'Switch local model'}
          >
            {switching ? 'Switching…' : 'Switch local model'}
          </button>
        </>
      )}
    </div>
  );
};
