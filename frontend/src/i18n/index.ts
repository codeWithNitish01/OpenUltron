import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';

/**
 * Ultron HUD localization.
 *
 * Mirrors the backend language packs (src/ultron/languages/): one JSON file per
 * language in ./locales, auto-discovered — adding a language is dropping a
 * `<code>.json` file, no code change. English (en.json) is the source of truth
 * and the fallback.
 *
 * The language code is the filename; the display name comes from
 * Intl.DisplayNames so the language switcher shows each language in its own
 * script (e.g. "English", "中文", "Français").
 */

const modules = import.meta.glob('./locales/*.json', { eager: true }) as Record<
  string,
  { default: Record<string, unknown> }
>;

const resources: Record<string, { translation: Record<string, unknown> }> = {};
const LANGS: string[] = [];

for (const [path, mod] of Object.entries(modules)) {
  const code = path.match(/locales\/(.+)\.json$/)?.[1];
  if (!code) continue;
  resources[code] = { translation: mod.default };
  LANGS.push(code);
}

export const SUPPORTED_LANGS = LANGS;

export function langName(code: string): string {
  try {
    return new Intl.DisplayNames([code], { type: 'language' }).of(code) ?? code;
  } catch {
    return code;
  }
}

const STORAGE_KEY = 'ultron.uiLang';

export function initialLang(): string {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved && SUPPORTED_LANGS.includes(saved)) return saved;
  } catch {
    /* private mode: fall through to browser detection */
  }
  try {
    const nav = (navigator.language || 'en').toLowerCase();
    const exact = SUPPORTED_LANGS.find((c) => c.toLowerCase() === nav);
    if (exact) return exact;
    const base = SUPPORTED_LANGS.find((c) => c.toLowerCase() === nav.split('-')[0]);
    if (base) return base;
  } catch {
    /* ignore */
  }
  return 'en';
}

export function setUiLang(lang: string) {
  if (!SUPPORTED_LANGS.includes(lang)) return;
  void i18n.changeLanguage(lang);
  try {
    localStorage.setItem(STORAGE_KEY, lang);
  } catch {
    /* not saved in private mode */
  }
}

void i18n.use(initReactI18next).init({
  resources,
  lng: initialLang(),
  fallbackLng: 'en',
  interpolation: { escapeValue: false }, // React already escapes rendered text
});

export default i18n;
