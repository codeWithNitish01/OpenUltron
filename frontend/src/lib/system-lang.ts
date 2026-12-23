/** The languages the HUD offers, and the one to start with on a new install. */
export const HUD_LANGS = ['en-IN', 'en-GB', 'en-US', 'hi-IN', 'pt-BR'] as const;
export type HudLang = (typeof HUD_LANGS)[number];

/** The system's language if Ultron has it, otherwise English (UK). */
export function systemLang(wanted: string = navigator.language): HudLang {
  const tag = (wanted || '').toLowerCase();
  const exact = HUD_LANGS.find((l) => l.toLowerCase() === tag);
  if (exact) return exact;
  const base = tag.split('-')[0];
  // an English we don't list (Australia, Ireland...) gets the UK one, not the first in the list
  if (base === 'en') return 'en-GB';
  return HUD_LANGS.find((l) => l.startsWith(`${base}-`)) ?? 'en-GB';
}
