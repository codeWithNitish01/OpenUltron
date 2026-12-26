/** "Hey Ultron" while Ultron is closed: WakeService.kt listens on the phone, this is the HUD's side of it. */
import { Channel, invoke } from '@tauri-apps/api/core';

export type Wake = {
  model: 'old' | 'none' | 'loading' | 'ready'; // old: Android 9 or earlier
  size: number; // of the voice model, in bytes
  done: number; // 0 to 1, while it downloads
  on: boolean;
  hears: 'listening' | 'waiting' | 'muted' | 'broken' | 'off';
  notice: boolean; // its notification can be seen: it never listens without
  screenOff: boolean; // also while the screen is off
  opens: boolean; // Android lets Ultron open by itself
  maker: string;
};

export const wakeState = (): Promise<Wake | null> => invoke<Wake>('plugin:ultronwake|state').catch(() => null);
/** Downloads the voice model; resolves once every file is checked. */
export const wakeGet = (): Promise<void> => invoke('plugin:ultronwake|get');
/** Asks for the microphone and notifications the first time. */
export const wakeTurn = (on: boolean, screenOff = true): Promise<void> => invoke('plugin:ultronwake|turn', { on, screenOff });
export const wakeDelete = (): Promise<void> => invoke('plugin:ultronwake|delete');
export const wakeFront = (): Promise<void> => invoke('plugin:ultronwake|front');
/** Ultron listens or talks itself: the service lets go of the microphone. */
export const wakeBusy = (busy: boolean): Promise<void> => invoke<void>('plugin:ultronwake|busy', { busy }).catch(() => undefined);

/** Calls back each time someone says "Hey Ultron", also when that is what opened the app, and when you leave Ultron. */
export function onCalled(answer: () => void, left: () => void): void {
  const channel = new Channel<{ called?: boolean; left?: boolean }>();
  channel.onmessage = (m) => (m.called ? answer() : m.left && left());
  void invoke('plugin:ultronwake|watch', { onCalled: channel }).catch(() => undefined);
}

export const megabytes = (bytes: number): string => `${(bytes / 1e6).toFixed(1)} MB`;

/** Some makers stop apps in the background unless you say otherwise. */
export function makerHint(maker: string): string {
  if (/xiaomi|redmi|poco/.test(maker))
    return 'On this phone, also open Ultron’s App info: switch Autostart on, set the battery saver to “No restrictions”, and under Other permissions allow “Display pop-up windows while running in the background”.';
  if (/oppo|realme|oneplus|vivo|huawei|honor/.test(maker))
    return 'On this phone, also allow Ultron to start by itself and run in the background, in Ultron’s App info under Battery. Otherwise the phone may stop it.';
  return '';
}
