export type UiLocale = 'en' | 'es';

export function localeForLanguage(language?: string): UiLocale {
  return language?.toLowerCase().startsWith('es') ? 'es' : 'en';
}

export function currentUiLocale(): UiLocale {
  try {
    const saved = JSON.parse(localStorage.getItem('ultron.settings') || '{}');
    return localeForLanguage(saved.lang);
  } catch {
    return 'en';
  }
}

const messages = {
  en: {
    'settings.title': 'Settings',
    'settings.language': 'Language you speak',
    'settings.look': 'Look',
    'settings.core': 'Core',
    'settings.brain': 'Brain',
    'settings.recognition': 'Speech recognition',
    'settings.voiceEngine': 'Voice engine',
    'settings.voice': 'Voice',
    'settings.speed': 'Speaking speed',
    'settings.replies': 'Replies',
    'settings.callMe': 'Ultron calls you',
    'settings.creator': 'Created by (stays on this PC)',
    'settings.pause': 'Pause before Ultron answers',
    'settings.bargeIn': 'Interrupt Ultron by talking over it (best with headphones)',
    'settings.sensitivity': 'Mic sensitivity',
    'settings.handsFree': 'Hands-free (start listening automatically without pressing Space)',
    'settings.wakeWord': 'Say “Ultron” to start (follow-ups within 30 s don’t need it)',
    'settings.reset': 'Reset to defaults',
    'system.title': 'System',
    'now.title': 'Now',
    'now.empty': 'Nothing yet. Ask me to do something.',
  },
  es: {
    'settings.title': 'Configuración',
    'settings.language': 'Idioma que hablas',
    'settings.look': 'Apariencia',
    'settings.core': 'Núcleo',
    'settings.brain': 'Modelo',
    'settings.recognition': 'Reconocimiento de voz',
    'settings.voiceEngine': 'Motor de voz',
    'settings.voice': 'Voz',
    'settings.speed': 'Velocidad de habla',
    'settings.replies': 'Respuestas',
    'settings.callMe': 'Ultron te llama',
    'settings.creator': 'Creado por (solo en este PC)',
    'settings.pause': 'Pausa antes de que Ultron responda',
    'settings.bargeIn': 'Interrumpir a Ultron hablando sobre él (mejor con auriculares)',
    'settings.sensitivity': 'Sensibilidad del micrófono',
    'settings.handsFree': 'Manos libres (empezar a escuchar automáticamente sin pulsar Espacio)',
    'settings.wakeWord': 'Di “Ultron” para empezar (las continuaciones dentro de 30 s no lo necesitan)',
    'settings.reset': 'Restablecer valores',
    'system.title': 'Sistema',
    'now.title': 'Ahora',
    'now.empty': 'Todavía no hay actividad. Pídeme que haga algo.',
  },
} as const;

export type MessageKey = keyof typeof messages.en;

export function t(key: MessageKey, locale?: UiLocale): string {
  const active = locale ?? currentUiLocale();
  return messages[active][key] ?? messages.en[key];
}
