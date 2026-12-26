# HUD localization

One small JSON file per language in `./locales`, mirroring the backend language
packs in `src/ultron/languages/`: the files are auto-discovered, so **adding a
language is dropping a `<code>.json` file — no code change.**

- `en.json` is the source of truth and the fallback. Every key added to the UI
  must land in `en.json` first.
- A translation key is a stable dotted path (`appearance.theme`,
  `connection.serverStatus`), grouped by screen or feature.
- The language code is the filename (`zh-CN.json` → `zh-CN`). The name shown in
  the Settings language selector comes from `Intl.DisplayNames`, so it renders
  each language in its own script.

## Adding a language

1. Copy `en.json` to `<code>.json` (e.g. `fr.json`, `es.json`).
2. Translate every string. Keep the `{{placeholders}}` and HTML-free text.
3. Done — the next build picks it up automatically. Test it by selecting the
   language in Settings → Appearance → Interface language.

Unlike the backend packs, UI text is not safety-critical, so no `checked_by`
gate is required; a native speaker review is still welcome before shipping.

## Using translations in a component

```tsx
import { useTranslation } from 'react-i18next';

function MyPanel() {
  const { t } = useTranslation();
  return (
    <SettingRow label={t('appearance.theme')} description={t('appearance.themeDesc')}>
      …
    </SettingRow>
  );
}
```

- Plain text: `t('key')`.
- With a value: `t('data.conversationsStored', { count: n })`.
- Module-level constants (outside a component) can't use the hook: pass `t`
  down, or move the label into the render (see `themeLabel` in `SettingsPage.tsx`).
- For a string that wraps inline JSX (`<a>`, `<code>`), use the `<Trans>`
  component from `react-i18next`.
