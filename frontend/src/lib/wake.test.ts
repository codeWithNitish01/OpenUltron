import { expect, it, vi } from 'vitest';

const native = vi.hoisted(() => ({ calls: [] as [string, Record<string, unknown>][], fail: false }));
vi.mock('@tauri-apps/api/core', () => ({
  Channel: class {
    onmessage = (_: unknown) => {};
  },
  invoke: async (c: string, a: Record<string, unknown>) => {
    native.calls.push([c, a]);
    if (native.fail) throw { message: 'no plugin' };
  },
}));

import { makerHint, megabytes, onCalled, wakeBusy, wakeState } from './wake';

it('answers each call, and nothing else that comes through', () => {
  const answer = vi.fn();
  onCalled(answer, () => {});
  const [name, args] = native.calls[0];
  expect(name).toBe('plugin:ultronwake|watch');
  const channel = args.onCalled as { onmessage: (m: object) => void };
  channel.onmessage({});
  expect(answer).not.toHaveBeenCalled();
  channel.onmessage({ called: true });
  channel.onmessage({ called: true });
  expect(answer).toHaveBeenCalledTimes(2);
});

it('tells a call from leaving Ultron', () => {
  const [answer, left] = [vi.fn(), vi.fn()];
  onCalled(answer, left);
  const channel = native.calls[native.calls.length - 1][1].onCalled as { onmessage: (m: object) => void };
  channel.onmessage({ left: true });
  expect(left).toHaveBeenCalledTimes(1);
  expect(answer).not.toHaveBeenCalled();
  channel.onmessage({ called: true });
  expect(left).toHaveBeenCalledTimes(1);
  expect(answer).toHaveBeenCalledTimes(1);
});

it('stays quiet where the plugin is missing', async () => {
  native.fail = true;
  expect(await wakeState()).toBeNull();
  await expect(wakeBusy(true)).resolves.toBeUndefined();
  native.fail = false;
});

it('says what the phone’s maker needs, and the size in plain numbers', () => {
  expect(makerHint('xiaomi')).toContain('Autostart');
  expect(makerHint('honor')).toContain('Battery');
  expect(makerHint('google')).toBe('');
  expect(megabytes(5_253_530)).toBe('5.3 MB');
});
