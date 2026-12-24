import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { DoctorPanel, statusIcon, statusLabel, summariseChecks, type DoctorCheck } from './DoctorPanel';

const checks: DoctorCheck[] = [
  { name: 'Python version', status: 'ok', message: '3.13.0' },
  { name: 'Config file', status: 'warn', message: 'Not found', details: 'Run setup', fix: 'ultron setup' },
  { name: 'Microphone', status: 'fail', message: 'No input device' },
];

describe('DoctorPanel helpers', () => {
  it('summarises checks by status', () => {
    expect(summariseChecks(checks)).toEqual({ ok: 1, warn: 1, fail: 1 });
    expect(summariseChecks([])).toEqual({ ok: 0, warn: 0, fail: 0 });
  });

  it('maps status to icon and label', () => {
    expect(statusIcon('ok')).toBe('✓');
    expect(statusIcon('warn')).toBe('!');
    expect(statusIcon('fail')).toBe('✗');
    expect(statusIcon('weird')).toBe('?');
    expect(statusLabel('ok')).toBe('ok');
    expect(statusLabel('warn')).toBe('warn');
    expect(statusLabel('fail')).toBe('fail');
    expect(statusLabel('weird')).toBe('unknown');
  });
});

describe('DoctorPanel render', () => {
  it('renders the Run doctor and Test local model buttons', () => {
    const html = renderToStaticMarkup(<DoctorPanel />);
    expect(html).toContain('Run doctor');
    expect(html).toContain('Test local model');
    expect(html).toContain('doctor-panel');
  });
});
