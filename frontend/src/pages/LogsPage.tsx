import { useRef, useEffect, useState } from 'react';
import { Copy, Trash2, Stethoscope } from 'lucide-react';
import { fetchDiagnostics } from '../lib/api';
import { useAppStore } from '../lib/store';

const LEVEL_COLORS: Record<string, string> = {
  info: 'var(--color-text)',
  warn: 'var(--color-warning)',
  error: 'var(--color-error)',
};

function formatTime(ts: number): string {
  const d = new Date(ts);
  return d.toLocaleTimeString('en-US', { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

export function LogsPage() {
  const logEntries = useAppStore((s) => s.logEntries);
  const clearLogs = useAppStore((s) => s.clearLogs);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [logEntries.length]);

  const [copying, setCopying] = useState(false);
  const [copyNote, setCopyNote] = useState<string | null>(null);
  // A blocked clipboard is not the server's fault, and saying so would send the user
  // after the wrong problem. Hold the text here so it can still be selected by hand.
  const [report, setReport] = useState<string | null>(null);

  // The server assembles and redacts the report, so the browser never sees a secret the
  // log itself did not already contain, and the button works the same in the desktop app
  // and a plain browser tab.
  const handleCopyDiagnostics = async () => {
    setCopying(true);
    setCopyNote(null);
    setReport(null);
    let text: string;
    try {
      text = await fetchDiagnostics();
    } catch {
      setCopyNote("Couldn't reach the Ultron server for diagnostics. Is it running?");
      setCopying(false);
      return;
    }
    try {
      await navigator.clipboard.writeText(text);
      setCopyNote('Diagnostics copied — paste the block into the report.');
    } catch {
      setReport(text);
      setCopyNote('The clipboard is blocked here. Select the block below and copy it.');
    } finally {
      setCopying(false);
    }
  };

  const handleCopy = async () => {
    const text = logEntries
      .map((e) => `${formatTime(e.timestamp)} [${e.level}] [${e.category}] ${e.message}`)
      .join('\n');
    await navigator.clipboard.writeText(text);
  };

  return (
    <div className="flex-1 flex flex-col overflow-hidden px-6 py-10">
      <div className="max-w-4xl mx-auto w-full flex flex-col flex-1 overflow-hidden">
        <header className="mb-6 shrink-0">
          <div className="flex items-center justify-between gap-3">
            <h1 className="text-lg font-semibold" style={{ color: 'var(--color-text)' }}>
              Logs
            </h1>
            <div className="flex items-center gap-2">
              <span className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
                {logEntries.length} entries
              </span>
              <button
                onClick={handleCopy}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors cursor-pointer"
                style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text-secondary)', border: '1px solid var(--color-border)' }}
              >
                <Copy size={12} /> Copy All
              </button>
              <button
                onClick={() => void handleCopyDiagnostics()}
                disabled={copying}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors cursor-pointer disabled:opacity-60"
                style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text-secondary)', border: '1px solid var(--color-border)' }}
                title="Version, platform, log locations and the end of each log — redacted"
              >
                <Stethoscope size={12} /> {copying ? 'Copying…' : 'Copy diagnostics'}
              </button>
              <button
                onClick={clearLogs}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors cursor-pointer"
                style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text-secondary)', border: '1px solid var(--color-border)' }}
              >
                <Trash2 size={12} /> Clear
              </button>
            </div>
          </div>
          <p className="text-sm mt-2 max-w-2xl" style={{ color: 'var(--color-text-secondary)' }}>
            Recent activity — chat events, model switches, tool calls, and system messages from this session.
          </p>
          {copyNote && (
            <p className="text-xs mt-1" style={{ color: 'var(--color-text-tertiary)' }}>
              {copyNote}
            </p>
          )}
          {report && (
            <pre
              className="text-xs mt-2 mb-0 p-3 rounded-lg overflow-auto max-h-72 select-all font-mono"
              style={{ background: 'var(--color-surface)', color: 'var(--color-text-secondary)', border: '1px solid var(--color-border)' }}
            >
              {report}
            </pre>
          )}
        </header>

        {/* Log entries */}
        <div
          className="flex-1 overflow-y-auto rounded-xl p-4 font-mono text-xs leading-relaxed"
          style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
        >
          {logEntries.length === 0 ? (
            <div className="text-center py-12" style={{ color: 'var(--color-text-tertiary)' }}>
              No log entries yet. Logs appear as you chat, switch models, and interact with the app.
            </div>
          ) : (
            logEntries.map((entry, i) => (
              <div key={i} className="py-0.5">
                <span style={{ color: 'var(--color-text-tertiary)' }}>{formatTime(entry.timestamp)}</span>
                {' '}
                <span style={{ color: LEVEL_COLORS[entry.level] || 'var(--color-text)' }}>
                  [{entry.category}]
                </span>
                {' '}
                <span style={{ color: LEVEL_COLORS[entry.level] || 'var(--color-text)' }}>
                  {entry.message}
                </span>
              </div>
            ))
          )}
          <div ref={bottomRef} />
        </div>
      </div>
    </div>
  );
}
