import { afterEach, describe, expect, it } from 'vitest';
import { DICTIONARIES, setUiLang, tr, uiLang, uiLocale } from './tr';
import { ignoredNote, isIgnoredNote } from './voiceCheck';
import page from '../pages/UltronPage.tsx?raw';
import tour from '../components/UltronTour.tsx?raw';
import vision from '../components/VisionMode.tsx?raw';
import handsFree from './handsFree.ts?raw';
import voice from './voiceCheck.ts?raw';

const SOURCES = [page, tour, vision, handsFree, voice];
const unquote = (s: string) => s.replace(/\\(.)/g, '$1');

/** Every text written as tr('…') or tr("…"). */
const direct = SOURCES.flatMap((src) =>
  [...src.matchAll(/\btr\(\s*(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")/g)].map((m) => unquote(m[1] ?? m[2])),
);

/** The strings of a constant whose entries reach tr() through a variable. */
function table(src: string, start: string, end: string, pick: RegExp): string[] {
  const from = src.indexOf(start);
  expect(from, start).toBeGreaterThan(-1);
  return [...src.slice(from, src.indexOf(end, from)).matchAll(pick)].map((m) => unquote(m[1] ?? m[2]));
}
const tables = [
  ...table(page, 'const ACCENTS', '} as const', /label: '([^']*)'/g),
  ...table(page, 'const KOKORO_VOICES', '] as const', /, '([^']*)'\]/g),
  ...table(tour, 'const SKILLS', '\n];', /'((?:[^'\\]|\\.)*)'/g),
  ...table(tour, 'const steps = ', '];', /'([^']*)'/g),
  ...table(vision, 'const GESTURES', '\n};', /(?:label|done): '([^']*)'/g),
  ...table(voice, 'const TOO_SHORT', '/** What', /= (?:'((?:[^'\\]|\\.)*)'|"([^"]*)");/g),
];

/** Words the server sends: health checks, tool groups, Pilot's and the self test's states, severities. */
const FROM_SERVER = [
  'CPU headroom', 'Memory free', 'GPU headroom', 'GPU mem free', 'Disk free', 'Battery', 'Brain link', 'Brain speed', 'Self test',
  'assistant', 'pc', 'desktop', 'browser', 'bugbounty', 'self dev', 'sentinel mode',
  'ready', 'looking', 'waiting for your yes', 'done', 'stopped', 'error', 'passed', 'failed',
  'critical', 'high', 'medium', 'low', 'info',
];
const used = new Set([...direct, ...tables, ...FROM_SERVER]);

afterEach(() => setUiLang('en'));

describe('tr', () => {
  it('shows English when the language has no dictionary, or the text no translation', () => {
    expect(tr('Settings')).toBe('Settings');
    setUiLang('de-DE');
    expect([uiLang(), tr('Settings'), uiLocale()]).toEqual(['en', 'Settings', []]);
    setUiLang('es-CO');
    expect(tr('A text nobody translated')).toBe('A text nobody translated');
  });

  it('follows the language whatever its region', () => {
    for (const tag of ['es-CO', 'es-MX', 'es', 'ES-es']) {
      setUiLang(tag);
      expect([uiLang(), tr('Settings')]).toEqual(['es', 'Configuración']);
    }
  });

  it('fills in values once, as they are', () => {
    setUiLang('es-CO');
    expect(tr('Ignored “{said}” ({why}).', { said: '{why}', why: 'x' })).toBe('Ignoré “{why}” (x).');
  });

  it('keeps the refused-voice notes visible after the language changes', () => {
    setUiLang('es-CO');
    const notes = [true, false].map((short) => ignoredNote('sí', { owner: false, short }));
    setUiLang('en');
    expect(notes.map(isIgnoredNote)).toEqual([true, true]);
    expect(isIgnoredNote('Ignoré “sí” (era mi propia voz).')).toBe(false);
  });
});

describe.each(Object.entries(DICTIONARIES))('the %s dictionary', (_code, dictionary) => {
  it('has every text the window uses', () => {
    expect(direct.length).toBeGreaterThan(150); // the scan above still finds them
    expect([...used].filter((text) => !dictionary[text])).toEqual([]);
  });

  it('has no text the window no longer uses', () => {
    expect(Object.keys(dictionary).filter((text) => !used.has(text))).toEqual([]);
  });

  it('keeps every {value}, and as many bold words and keys', () => {
    const marks = (s: string) => [...(s.match(/\{\w+\}/g) ?? []).sort(), s.split('**').length, s.split('`').length];
    for (const [text, translated] of Object.entries(dictionary)) expect(marks(translated), text).toEqual(marks(text));
  });
});
