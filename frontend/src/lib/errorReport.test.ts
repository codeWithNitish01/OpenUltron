import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  buildIssueBody,
  clearConsoleEntries,
  formatConsoleEntries,
  getConsoleEntries,
  installConsoleCapture,
  redactSecrets,
} from './errorReport';

afterEach(() => {
  clearConsoleEntries();
  vi.restoreAllMocks();
});

describe('errorReport', () => {
  it('captures console.error after install', async () => {
    const origError = console.error;
    vi.spyOn(console, 'error').mockImplementation(() => {});
    installConsoleCapture();
    console.error('boom', new Error('bad thing'));
    await Promise.resolve();
    const entries = getConsoleEntries();
    expect(entries.some((e) => e.level === 'error' && e.text.includes('boom'))).toBe(true);
    console.error = origError;
  });

  it('redacts bearer tokens and api keys', () => {
    const out = redactSecrets('Authorization: Bearer sk-abcdefghijklmnop api_key=supersecretvalue123');
    expect(out).not.toContain('sk-abcdefghijklmnop');
    expect(out).not.toContain('supersecretvalue123');
    expect(out).toContain('<redacted>');
  });

  it('builds a report with model/backend/error and console only when included', () => {
    const entries = [{ level: 'error' as const, text: 'console err', at: '2026-01-01T00:00:00Z' }];
    const base = {
      message: 'Model failed',
      cause: 'not-found',
      steps: ['ultron doctor'],
      model: 'local',
      backend: 'ultron brain',
      provider: 'custom',
      error: 'Model not found',
    };
    const withoutConsole = buildIssueBody(base);
    expect(withoutConsole).toContain('Model failed');
    expect(withoutConsole).toContain('ultron doctor');
    expect(withoutConsole).toContain('Model not found');
    expect(withoutConsole).not.toContain('console err');

    const withConsole = buildIssueBody(base, { consoleEntries: entries, includeConsole: true });
    expect(withConsole).toContain('console err');
    expect(formatConsoleEntries(entries)).toContain('ERROR: console err');
  });

  it('exposes __ultronConsole helpers', () => {
    installConsoleCapture();
    const target = typeof window !== 'undefined' ? window : globalThis;
    const api = Object.getOwnPropertyDescriptor(target, '__ultronConsole')?.value;
    expect(api).toBeTruthy();
    expect(typeof api.get).toBe('function');
    expect(typeof api.clear).toBe('function');
    expect(typeof api.issue).toBe('function');
  });
});
