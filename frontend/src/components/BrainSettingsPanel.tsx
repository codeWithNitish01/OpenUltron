import { useCallback, useEffect, useState } from 'react';
import type React from 'react';
import { authHeaders } from '../lib/api';
import { hub } from '../lib/phone';

/** One cloud provider the server knows about (GET /v1/ultron/settings). */
export type BrainProvider = {
  name: string;
  label: string;
  default_model: string;
  default_base: string;
  key_env: string;
  key_set: boolean;
};

/** The runtime brain settings returned by GET /v1/ultron/settings. */
export type BrainSettings = {
  provider: string;
  api_base: string;
  cloud_url: string;
  cloud_model: string;
  cloud_auth_set: boolean;
  local_url: string;
  local_model: string;
  vision_model: string;
  mode: string;
  allow_cloud_fallback: boolean;
  ollama_host_env: string;
  local_models: string[];
  local_models_url: string;
  providers: BrainProvider[];
  modes: string[];
};

/** The POST /v1/ultron/settings body (all fields optional, api_key write-only). */
export type BrainSettingsPatch = Partial<{
  provider: string;
  api_base: string;
  cloud_model: string;
  local_model: string;
  vision_model: string;
  ollama_host: string;
  mode: string;
  allow_cloud_fallback: boolean;
  api_key: string;
}>;

/** Result of POST /v1/ultron/test. */
export type BrainTestResult = {
  ok: boolean;
  target: 'local' | 'cloud';
  model?: string;
  answer?: string;
  error?: string;
  ms?: number;
};

/** The editable form state; mirrors BrainSettings plus the write-only key. */
export type BrainSettingsForm = {
  provider: string;
  api_base: string;
  cloud_model: string;
  local_model: string;
  vision_model: string;
  ollama_host_env: string;
  mode: string;
  allow_cloud_fallback: boolean;
  api_key: string;
};

/** Compact word for the HUD System panel row. */
export type BrainModeWord = 'Cloud' | 'Local only' | 'Hybrid';

/** Copy the drawer shows for each mode select option. */
export const modeLabel = (mode: string): string => {
  if (mode === 'cloud-first') return 'Cloud first (local fallback)';
  if (mode === 'local-only') return 'Local only (private, offline)';
  return mode;
};

/** One human line for the active brain, e.g. "Cloud · custom (auto)". */
export const activeBrainLabel = (s: BrainSettings): string => {
  const provider = s.provider || 'OmniRoute';
  const cloud = s.cloud_model || 'auto';
  const local = s.local_model || '?';
  if (s.mode === 'local-only' && s.allow_cloud_fallback) {
    return `Hybrid · ${provider} (${cloud}) → ${local}`;
  }
  if (s.mode === 'local-only') return `Local only · ${local}`;
  return `Cloud · ${provider} (${cloud})`;
};

/** "Cloud" / "Local only" / "Hybrid" for the System panel's Brain mode row. */
export const brainModeWord = (s: BrainSettings): BrainModeWord => {
  if (s.mode === 'local-only') return s.allow_cloud_fallback ? 'Hybrid' : 'Local only';
  return 'Cloud';
};

/** "key set" / "no key" next to a provider's label (the key itself never loads). */
export const providerKeyNote = (p: BrainProvider): string => (p.key_set ? 'key set' : 'no key');

/** The privacy note shown when cloud fallback is allowed in Local only mode. */
export const privacyWarningFor = (on: boolean): string | null =>
  on
    ? 'Local only keeps everything on this PC. Turning this on will send prompts to the cloud provider when the local model fails.'
    : null;

/** Graceful note when the brain settings API is missing or unreachable. */
export const brainUnavailableMessage = (status: number | null): string =>
  status === 404
    ? 'Model & provider settings are not available on this server build. Update Ultron to switch providers here.'
    : 'Could not reach the model & provider settings API. Ultron keeps using its current brain.';

/** Seed the editable form from the server's settings payload. */
export const formFromSettings = (s: BrainSettings): BrainSettingsForm => ({
  provider: s.provider,
  api_base: s.api_base,
  cloud_model: s.cloud_model,
  local_model: s.local_model,
  vision_model: s.vision_model,
  ollama_host_env: s.ollama_host_env,
  mode: s.mode,
  allow_cloud_fallback: s.allow_cloud_fallback,
  api_key: '',
});

/** The POST body: trims strings, only sends fields that changed, omits a blank key. */
export const buildSettingsPatch = (
  form: BrainSettingsForm,
  current: BrainSettings,
): BrainSettingsPatch => {
  const patch: BrainSettingsPatch = {};
  const changed = (
    key: Exclude<keyof BrainSettingsPatch, 'api_key'>,
    value: string | boolean,
    was: string | boolean,
  ): void => {
    if (value !== was) {
      (patch as Record<string, string | boolean>)[key] = value;
    }
  };
  changed('provider', form.provider.trim(), current.provider);
  changed('api_base', form.api_base.trim(), current.api_base);
  changed('cloud_model', form.cloud_model.trim(), current.cloud_model);
  changed('local_model', form.local_model.trim(), current.local_model);
  changed('vision_model', form.vision_model.trim(), current.vision_model);
  changed('ollama_host', form.ollama_host_env.trim(), current.ollama_host_env);
  changed('mode', form.mode.trim(), current.mode);
  changed('allow_cloud_fallback', form.allow_cloud_fallback, current.allow_cloud_fallback);
  const key = form.api_key.trim();
  if (key) patch.api_key = key;
  return patch;
};

const LEGEND = 'Model & provider (advanced)';

type FieldsProps = {
  settings: BrainSettings;
  form: BrainSettingsForm;
  busy: '' | 'save' | 'test-local' | 'test-cloud';
  saveError: string | null;
  testResult: BrainTestResult | null;
  onField: (field: keyof BrainSettingsForm, value: string) => void;
  onFallback: (on: boolean) => void;
  onSave: () => void;
  onTest: (target: 'local' | 'cloud') => void;
};

/** The whole control surface, pure: no fetching, no effects, easy to snapshot. */
export function BrainSettingsFields({
  settings,
  form,
  busy,
  saveError,
  testResult,
  onField,
  onFallback,
  onSave,
  onTest,
}: FieldsProps): React.ReactElement {
  const provider = settings.providers.find((p) => p.name === form.provider);
  const localModelIsKnown = settings.local_models.includes(form.local_model);
  const warning = privacyWarningFor(form.allow_cloud_fallback);
  const testMessage = testResult
    ? testResult.ok
      ? `OK (${testResult.ms ?? 0} ms)` + (testResult.answer ? ` · ${testResult.answer}` : '')
      : `Error: ${testResult.error ?? 'unknown'}`
    : null;

  return (
    <fieldset className="jv-brain-panel">
      <legend>{LEGEND}</legend>

      <label>
        Provider
        <select
          value={form.provider === '' ? 'omniroute' : form.provider}
          onChange={(e) => onField('provider', e.target.value)}
          aria-label="Model provider"
        >
          <option value="omniroute">OmniRoute (local router)</option>
          {settings.providers.map((p) => (
            <option key={p.name} value={p.name}>
              {p.label} ({providerKeyNote(p)})
            </option>
          ))}
        </select>
      </label>

      <label>
        API base
        <input
          value={form.api_base}
          onChange={(e) => onField('api_base', e.target.value)}
          placeholder={provider?.default_base || 'https://api.example.com/v1'}
          aria-label="API base URL"
          spellCheck={false}
        />
      </label>

      <label>
        Cloud model
        <input
          list="jv-cloud-models"
          value={form.cloud_model}
          onChange={(e) => onField('cloud_model', e.target.value)}
          placeholder={provider?.default_model || 'auto'}
          aria-label="Cloud model"
          spellCheck={false}
        />
        <datalist id="jv-cloud-models">
          {settings.providers.map((p) => (
            <option key={p.name} value={p.default_model || p.name} />
          ))}
        </datalist>
      </label>

      <label>
        Local model
        <select
          value={localModelIsKnown ? form.local_model : ''}
          onChange={(e) => onField('local_model', e.target.value)}
          aria-label="Local model"
        >
          {settings.local_models.map((m) => (
            <option key={m} value={m}>
              {m}
            </option>
          ))}
          <option value="">Custom (type it below)</option>
        </select>
        {!localModelIsKnown && (
          <input
            value={form.local_model}
            onChange={(e) => onField('local_model', e.target.value)}
            placeholder="e.g. qwen3:4b"
            aria-label="Custom local model"
            spellCheck={false}
          />
        )}
        <span className="jv-hint">Local server: {settings.local_models_url}</span>
      </label>

      <label>
        Mode
        <select value={form.mode} onChange={(e) => onField('mode', e.target.value)} aria-label="Brain mode">
          {settings.modes.map((m) => (
            <option key={m} value={m}>
              {modeLabel(m)}
            </option>
          ))}
        </select>
      </label>

      <label className="jv-check">
        <input
          type="checkbox"
          checked={form.allow_cloud_fallback}
          onChange={(e) => onFallback(e.target.checked)}
          aria-label="Allow cloud fallback when Local only fails"
        />
        Allow cloud fallback when Local only fails
      </label>
      {warning && (
        <p className="jv-hint jv-brain-warn" role="status">
          {warning}
        </p>
      )}

      <label>
        API key
        <input
          type="password"
          value={form.api_key}
          onChange={(e) => onField('api_key', e.target.value)}
          placeholder="Leave blank to keep the saved key"
          aria-label="Provider API key (write-only)"
          autoComplete="off"
        />
      </label>

      <div className="jv-brain-actions">
        <button className="jv-reset" onClick={onSave} disabled={busy !== ''}>
          {busy === 'save' ? 'Saving…' : 'Save & apply'}
        </button>
        <button
          className="jv-reset"
          onClick={() => onTest('local')}
          disabled={busy !== ''}
        >
          {busy === 'test-local' ? 'Testing…' : 'Test local'}
        </button>
        <button
          className="jv-reset"
          onClick={() => onTest('cloud')}
          disabled={busy !== ''}
        >
          {busy === 'test-cloud' ? 'Testing…' : 'Test cloud'}
        </button>
      </div>

      {saveError && (
        <p className="jv-hint jv-brain-error" role="alert">
          {saveError}
        </p>
      )}
      {testResult && (
        <p className={testResult.ok ? 'jv-hint' : 'jv-hint jv-brain-error'} role="status">
          {testMessage}
        </p>
      )}

      <p className="jv-hint">
        Active: {activeBrainLabel(settings)} · local at {settings.local_url}
      </p>
    </fieldset>
  );
}

/** Loads /v1/ultron/settings, edits it, saves and tests it. Degrades to a note. */
export function BrainSettingsPanel({
  onSaved,
}: {
  onSaved?: (settings: BrainSettings) => void;
}): React.ReactElement {
  const [settings, setSettings] = useState<BrainSettings | null>(null);
  const [form, setForm] = useState<BrainSettingsForm | null>(null);
  const [unavailable, setUnavailable] = useState<string | null>(null);
  const [busy, setBusy] = useState<'' | 'save' | 'test-local' | 'test-cloud'>('');
  const [saveError, setSaveError] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<BrainTestResult | null>(null);

  const load = useCallback(async (): Promise<void> => {
    try {
      const res = await fetch(`${hub()}/v1/ultron/settings`, { headers: authHeaders() });
      if (!res.ok) {
        setUnavailable(brainUnavailableMessage(res.status === 404 ? 404 : null));
        return;
      }
      const data = (await res.json()) as BrainSettings;
      setSettings(data);
      setForm(formFromSettings(data));
      setUnavailable(null);
    } catch {
      setUnavailable(brainUnavailableMessage(null));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const onField = (field: keyof BrainSettingsForm, value: string): void => {
    setSaveError(null);
    setForm((f) => (f ? { ...f, [field]: value } : f));
  };

  const onFallback = (on: boolean): void => {
    setSaveError(null);
    setForm((f) => (f ? { ...f, allow_cloud_fallback: on } : f));
  };

  const save = async (): Promise<void> => {
    if (!settings || !form) return;
    setBusy('save');
    setSaveError(null);
    try {
      const res = await fetch(`${hub()}/v1/ultron/settings`, {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify(buildSettingsPatch(form, settings)),
      });
      if (!res.ok) {
        let detail = '';
        try {
          const body = await res.json();
          detail = String(body.detail ?? body.error ?? '');
        } catch {}
        throw new Error(detail || `Save failed (${res.status})`);
      }
      const updated = (await res.json()) as BrainSettings;
      setSettings(updated);
      setForm(formFromSettings(updated)); // also clears the typed key
      onSaved?.(updated);
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : 'Save failed.');
    } finally {
      setBusy('');
    }
  };

  const test = async (target: 'local' | 'cloud'): Promise<void> => {
    if (!form) return;
    setBusy(target === 'local' ? 'test-local' : 'test-cloud');
    setTestResult(null);
    const model = target === 'local' ? form.local_model : form.cloud_model;
    try {
      const res = await fetch(`${hub()}/v1/ultron/test`, {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify(model ? { target, model } : { target }),
      });
      const data = res.ok
        ? ((await res.json()) as BrainTestResult)
        : { ok: false, target, error: `HTTP ${res.status}` };
      setTestResult({ ...data, target });
    } catch (err) {
      setTestResult({
        ok: false,
        target,
        error: err instanceof Error ? err.message : 'Test failed.',
      });
    } finally {
      setBusy('');
    }
  };

  if (unavailable) {
    return (
      <fieldset className="jv-brain-panel">
        <legend>{LEGEND}</legend>
        <p className="jv-hint" role="status">
          {unavailable}
        </p>
      </fieldset>
    );
  }
  if (!settings || !form) {
    return (
      <fieldset className="jv-brain-panel">
        <legend>{LEGEND}</legend>
        <p className="jv-hint">Loading model & provider settings…</p>
      </fieldset>
    );
  }
  return (
    <BrainSettingsFields
      settings={settings}
      form={form}
      busy={busy}
      saveError={saveError}
      testResult={testResult}
      onField={onField}
      onFallback={onFallback}
      onSave={() => void save()}
      onTest={(t) => void test(t)}
    />
  );
}

export default BrainSettingsPanel;
