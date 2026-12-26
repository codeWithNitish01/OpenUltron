import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it, vi } from 'vitest';

vi.mock('@tauri-apps/api/core', () => ({ Channel: class {}, invoke: async () => undefined }));

import type { Wake } from '../lib/wake';
import { WakeCard } from './PhoneWake';

const off: Wake = { model: 'none', size: 5_253_530, done: 0, on: false, hears: 'off', notice: true, screenOff: true, opens: false, maker: 'google' };
const show = (wake: Partial<Wake>, ask: 'get' | 'delete' | null = null, note = '') =>
  renderToStaticMarkup(<WakeCard wake={{ ...off, ...wake }} ask={ask} note={note} onAsk={vi.fn()} onFlip={vi.fn()} onAct={vi.fn()} />);

it('is off at first, and downloads nothing before you agree to the size', () => {
  expect(show({})).not.toMatch(/checked|Download/);
  expect(show({}, 'get')).toContain('Download 5.3 MB and switch on');
});

it('says what it is doing while it is on', () => {
  expect(show({ model: 'ready', on: true, hears: 'listening' })).toContain('Listening for its name.');
  expect(show({ model: 'ready', on: true })).toContain('Display over other apps');
  expect(show({ model: 'ready', on: true, opens: true })).not.toContain('Display over other apps');
  expect(show({ model: 'ready', on: true, maker: 'xiaomi' })).toContain('Autostart');
  expect(show({ model: 'ready', on: true, notice: false })).toContain('notifications are blocked');
});

it('offers to delete the model once it is off, never while it is on', () => {
  expect(show({ model: 'ready' }, 'delete')).toContain('Delete it');
  expect(show({ model: 'ready', on: true }, 'delete')).not.toContain('Delete');
});

it('shows why something failed, and what older phones miss', () => {
  expect(show({}, null, 'The download didn’t finish.')).toContain('role="alert"');
  expect(show({ model: 'old' })).toMatch(/Android 10 or newer/);
  expect(show({ model: 'old' })).not.toContain('checkbox');
});
