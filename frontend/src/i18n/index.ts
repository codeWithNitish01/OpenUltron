import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import en from './locales/en.json';
import zhCN from './locales/zh-CN.json';

/**
 * Ultron HUD localization.
 *
 * Mirrors the backend language packs (src/ultron/languages/*.json): one JSON
 * file per language, keyed by a stable path. The English file is the source of
 * truth; every other locale is a translation of it.
 */

export const SUPPORTED_LANGS = ['en', 'zh-CN'] as const;
export type UiLang = (typeof SUPPORTED_LANGS)[number];

export const LANG_NAMES: Record<UiLang, string> = {
  en: 'English',
  'zh-CN': '中文（简体）',
};

const STORAGE_KEY = 'ultron.uiLang';

export function initialLang(): UiLang {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved && (SUPPORTED_LANGS as readonly string[]).includes(saved)) {
      return saved as UiLang;
    }
  } catch {
    /* private mode: fall through to browser detection */
  }
  try {
    const nav = (navigator.language || 'en').toLowerCase();
    if (nav.startsWith('zh')) return 'zh-CN';
  } catch {
    /* ignore */
  }
  return 'en';
}

export function setUiLang(lang: UiLang) {
  void i18n.changeLanguage(lang);
  try {
    localStorage.setItem(STORAGE_KEY, lang);
  } catch {
    /* not saved in private mode */
  }
}

void i18n.use(initReactI18next).init({
  resources: {
    en: { translation: en },
    'zh-CN': { translation: zhCN },
  },
  lng: initialLang(),
  fallbackLng: 'en',
  interpolation: { escapeValue: false }, // React already escapes rendered text
});

export default i18n;
