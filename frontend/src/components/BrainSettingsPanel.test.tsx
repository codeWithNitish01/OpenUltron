import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import {
  BrainSettingsFields,
  activeBrainLabel,
  brainModeWord,
  brainUnavailableMessage,
  buildSettingsPatch,
  formFromSettings,
  modeLabel,
  privacyWarningFor,
  providerKeyNote,
  type BrainSettings,
  type BrainSettingsForm,
} from './BrainSettingsPanel';

const settings: BrainSettings = {
  provider: 'custom',
  api_base: 'http://127.0.0.1:31415/v1',
  cloud_url: 'http://127.0.0.1:31415/v1/chat/completions',
  cloud_model: 'auto',
  cloud_auth_set: false,
  local_url: 'http://localhost:11434',
  local_model: 'qwen3:4b',
  vision_model: 'gemma3:4b',
  mode: 'cloud-first',
  allow_cloud_fallback: false,
  ollama_host_env: '0.0.0.0',
  local_models: ['qwen3:4b', 'gemma3:4b'],
  local_models_url: 'http://localhost:11434',
  providers: [
    {
      name: 'custom',
      label: 'custom provider (http://127.0.0.1:31415/v1)',
      default_model: '',
      default_base: '',
      key_env: 'ULTRON_API_KEY',
      key_set: false,
    },
    {
      name: 'openai',
      label: 'openai',
      default_model: 'gpt-6-luna',
      default_base: 'https://api.openai.com/v1',
      key_env: 'OPENAI_API_KEY',
      key_set: true,
    },
  ],
  modes: ['cloud-first', 'local-only'],
};

const form: BrainSettingsForm = formFromSettings(settings);

describe('brain settings helpers', () => {
  it('labels the active brain', () => {
    expect(activeBrainLabel(settings)).toBe('Cloud · custom (auto)');
    expect(activeBrainLabel({ ...settings, mode: 'local-only' })).toBe('Local only · qwen3:4b');
    expect(activeBrainLabel({ ...settings, mode: 'local-only', allow_cloud_fallback: true })).toBe(
      'Hybrid · custom (auto) → qwen3:4b',
    );
  });

  it('maps mode to a compact word', () => {
    expect(brainModeWord(settings)).toBe('Cloud');
    expect(brainModeWord({ ...settings, mode: 'local-only' })).toBe('Local only');
    expect(brainModeWord({ ...settings, mode: 'local-only', allow_cloud_fallback: true })).toBe('Hybrid');
  });

  it('only shows the privacy warning when cloud fallback is on', () => {
    expect(privacyWarningFor(false)).toBeNull();
    expect(privacyWarningFor(true)).toContain('send prompts to the cloud provider');
  });

  it('labels modes and key presence without exposing keys', () => {
    expect(modeLabel('cloud-first')).toContain('Cloud first');
    expect(modeLabel('local-only')).toContain('Local only');
    expect(providerKeyNote(settings.providers[0])).toBe('no key');
    expect(providerKeyNote(settings.providers[1])).toBe('key set');
  });

  it('builds a patch with only changed fields and no blank key', () => {
    expect(buildSettingsPatch(form, settings)).toEqual({});
    const changed = buildSettingsPatch(
      {
        ...form,
        local_model: '  gemma3:4b ',
        mode: 'local-only',
        allow_cloud_fallback: true,
        api_key: '  ',
      },
      settings,
    );
    expect(changed).toEqual({
      local_model: 'gemma3:4b',
      mode: 'local-only',
      allow_cloud_fallback: true,
    });
    const withKey = buildSettingsPatch({ ...form, api_key: ' sk-123 ' }, settings);
    expect(withKey).toEqual({ api_key: 'sk-123' });
  });

  it('explains an unavailable API', () => {
    expect(brainUnavailableMessage(404)).toContain('not available');
    expect(brainUnavailableMessage(null)).toContain('Could not reach');
  });
});

describe('BrainSettingsFields render', () => {
  it('renders provider, models, mode, privacy policy, and test buttons', () => {
    const html = renderToStaticMarkup(
      <BrainSettingsFields
        settings={settings}
        form={form}
        busy=""
        saveError={null}
        testResult={null}
        onField={vi.fn()}
        onFallback={vi.fn()}
        onSave={vi.fn()}
        onTest={vi.fn()}
      />,
    );
    expect(html).toContain('Model &amp; provider (advanced)');
    expect(html).toContain('OmniRoute (local router)');
    expect(html).toContain('qwen3:4b');
    expect(html).toContain('gemma3:4b');
    expect(html).toContain('Cloud first (local fallback)');
    expect(html).toContain('Local only (private, offline)');
    expect(html).toContain('Allow cloud fallback when Local only fails');
    expect(html).toContain('Save &amp; apply');
    expect(html).toContain('Test local');
    expect(html).toContain('Test cloud');
    expect(html).not.toContain('send prompts to the cloud provider'); // unchecked by default
  });

  it('shows the privacy warning when cloud fallback is enabled', () => {
    const html = renderToStaticMarkup(
      <BrainSettingsFields
        settings={settings}
        form={{ ...form, allow_cloud_fallback: true }}
        busy=""
        saveError={null}
        testResult={null}
        onField={vi.fn()}
        onFallback={vi.fn()}
        onSave={vi.fn()}
        onTest={vi.fn()}
      />,
    );
    expect(html).toContain('send prompts to the cloud provider');
  });

  it('shows a test result', () => {
    const html = renderToStaticMarkup(
      <BrainSettingsFields
        settings={settings}
        form={form}
        busy=""
        saveError={null}
        testResult={{ ok: true, target: 'local', model: 'qwen3:4b', answer: 'OK', ms: 12 }}
        onField={vi.fn()}
        onFallback={vi.fn()}
        onSave={vi.fn()}
        onTest={vi.fn()}
      />,
    );
    expect(html).toContain('OK (12 ms)');
    expect(html).toContain('OK');
  });
});
