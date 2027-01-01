/**
 * The Ultron window in the user's language.
 *
 * `tr('English text')` looks the text up in the dictionary of the language picked in
 * Settings. The English text is the key, so a missing translation simply shows English.
 * One file per language in lib/translations; tr.test.ts fails when a text the window
 * uses is missing from one, or a dictionary has a text nothing uses any more.
 *
 * Only what the window shows goes through here. What is sent to the model or the server,
 * and what the user types or says, is never translated.
 */
import { es } from './translations/es';
import { fr } from './translations/fr';

export type Dictionary = Readonly<Record<string, string>>;

/** By language code ("es"), whatever the region. */
export const DICTIONARIES: Readonly<Record<string, Dictionary>> = { es, fr };

let code = 'en';

/** Follow the language setting ("es-CO"). Call it before rendering. */
export function setUiLang(tag: string): void {
  code = tag.toLowerCase().split('-')[0];
}

/** The language the window is shown in: "en" when there is no dictionary for the setting. */
export const uiLang = (): string => (DICTIONARIES[code] ? code : 'en');

/** For dates and times: the browser's own format unless the window is translated. */
export const uiLocale = (): string[] => (uiLang() === 'en' ? [] : [code]);

/** The text in the window's language, with {name} replaced by vars.name. */
export function tr(text: string, vars: Record<string, string | number> = {}): string {
  return (DICTIONARIES[code]?.[text] ?? text).replace(/\{(\w+)\}/g, (m, k: string) => String(vars[k] ?? m));
}
