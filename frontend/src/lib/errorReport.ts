/**
 * Error details + one-click issue reporting for Ultron's UI errors.
 *
 * Captures the last browser console errors/warnings on the page, builds a
 * markdown report (error, model, backend, diagnostics, console), and offers
 * copy / GitHub issue. Browser console errors are NEVER auto-sent: the user
 * explicitly ticks "include console errors" before they are added to the report.
 *
 * Manual extraction (when the page can't help):
 *   1. Open DevTools (F12) -> Console tab; errors are in red.
 *   2. Or run in the Console: window.__ultronConsole.get()
 *   3. Or paste `window.__ultronConsole.issue()` to get the full markdown report.
 */

export type ConsoleEntry = {
  level: 'error' | 'warn';
  text: string;
  at: string;
  stack?: string;
};

export type ErrorReportInput = {
  message: string;
  cause?: string;
  steps?: string[];
  model?: string;
  backend?: string;
  provider?: string;
  diagnostics?: Record<string, unknown>;
  error?: string;
};

const MAX_ENTRIES = 100;
const entries: ConsoleEntry[] = [];
let installed = false;

function push(level: 'error' | 'warn', args: unknown[], stack?: string) {
  let text = '';
  try {
    text = args
      .map((a) => (a instanceof Error ? `${a.name}: ${a.message}` : typeof a === 'string' ? a : JSON.stringify(a)))
      .join(' ');
  } catch {
    text = String(args[0]);
  }
  entries.push({ level, text: text.slice(0, 2000), at: new Date().toISOString(), stack: stack?.slice(0, 4000) });
  if (entries.length > MAX_ENTRIES) entries.splice(0, entries.length - MAX_ENTRIES);
}

/** Install global console/error capture once (idempotent). */
export function installConsoleCapture(): void {
  if (installed) return;
  installed = true;
  const origError = console.error.bind(console);
  const origWarn = console.warn.bind(console);
  console.error = (...args: unknown[]) => {
    const err = args.find((a) => a instanceof Error) as Error | undefined;
    push('error', args, err?.stack);
    origError(...args);
  };
  console.warn = (...args: unknown[]) => {
    const err = args.find((a) => a instanceof Error) as Error | undefined;
    push('warn', args, err?.stack);
    origWarn(...args);
  };
  if (typeof window !== 'undefined') {
    window.addEventListener('error', (e) => {
      push('error', [e.message || `${e.error}`], e.error?.stack);
    });
    window.addEventListener('unhandledrejection', (e) => {
      const err = e.reason instanceof Error ? e.reason : null;
      const reason = err ? `${err.name}: ${err.message}` : String(e.reason);
      push('error', [`Unhandled rejection: ${reason}`], err?.stack);
    });
  }
  const target = typeof window !== 'undefined' ? window : globalThis;
  Object.assign(target, {
    __ultronConsole: {
      get: () => [...entries],
      clear: () => {
        entries.length = 0;
      },
      issue: () => buildIssueBody({ message: 'Manual report from window.__ultronConsole.issue()' }),
    },
  });
}

export function getConsoleEntries(): ConsoleEntry[] {
  return [...entries];
}

export function clearConsoleEntries(): void {
  entries.length = 0;
}

export function formatConsoleEntries(list: ConsoleEntry[]): string {
  if (!list.length) return '(none captured)';
  return list
    .map((e) => `[${e.at}] ${e.level.toUpperCase()}: ${e.text}${e.stack ? `\n${e.stack}` : ''}`)
    .join('\n');
}

export function redactSecrets(text: string): string {
  return text
    .replace(/(Bearer\s+)[A-Za-z0-9._\-]{10,}/gi, '$1<redacted>')
    .replace(/\b(sk|ghp|gho|ghs|xoxb|xoxp|AKIA)[A-Za-z0-9_\-]{12,}\b/g, '<redacted>')
    .replace(/((?:api[_-]?key|token|password|secret)\s*[=:]\s*)[^\s"']{8,}/gi, '$1<redacted>');
}

export function buildIssueBody(
  input: ErrorReportInput,
  opts: { consoleEntries?: ConsoleEntry[]; includeConsole?: boolean } = {},
): string {
  const lines: string[] = [];
  lines.push('### What happened');
  lines.push('');
  lines.push(input.message || '(no message)');
  if (input.cause) lines.push('', `**Cause:** ${input.cause}`);
  if (input.steps?.length) {
    lines.push('', '**What to try:**');
    for (const s of input.steps) lines.push(`- ${s}`);
  }
  lines.push('', '### Environment');
  lines.push('');
  lines.push(`- Model: ${input.model || '(unknown)'}`);
  lines.push(`- Backend/provider: ${input.backend || '(unknown)'}${input.provider ? ` / ${input.provider}` : ''}`);
  lines.push(`- User agent: ${typeof navigator !== 'undefined' ? navigator.userAgent : '(unknown)'}`);
  if (input.error) {
    lines.push('', '### Error');
    lines.push('```');
    lines.push(redactSecrets(input.error.slice(0, 4000)));
    lines.push('```');
  }
  if (input.diagnostics) {
    lines.push('', '### Diagnostics');
    lines.push('```json');
    lines.push(JSON.stringify(input.diagnostics, null, 2).slice(0, 6000));
    lines.push('```');
  }
  if (opts.includeConsole) {
    lines.push('', '### Browser console (last errors/warnings)');
    lines.push('```');
    lines.push(redactSecrets(formatConsoleEntries(opts.consoleEntries || getConsoleEntries()).slice(0, 12000)));
    lines.push('```');
  }
  lines.push('', '---', '_Reported from the Ultron HUD error panel._');
  return lines.join('\n');
}

export const ISSUE_NEW_URL = 'https://github.com/codeWithNitish01/OpenUltron/issues/new';
