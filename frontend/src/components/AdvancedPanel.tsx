import { useCallback, useEffect, useState, type ReactElement } from 'react';
import { authHeaders } from '../lib/api';
import { hub } from '../lib/phone';

export type AdvancedFile = {
  name: string;
  path: string;
  title: string;
  description: string;
  kind: string;
  exists: boolean;
  size: number;
  modified: number | null;
  modified_iso?: string;
  is_dir: boolean;
};

export type AdvancedSettings = {
  hud_storage: string;
  server_settings_file: string;
  server_config_file: string;
  desktop_settings_file: string;
};

export type AdvancedPayload = {
  files: AdvancedFile[];
  config_dir: string;
  settings: AdvancedSettings;
};

/** Human-readable file size. */
export const formatBytes = (n: number): string => {
  if (!n || n < 0) return '0 B';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
};

/** The files section filters to known runtime files worth showing. */
export const existingFiles = (files: AdvancedFile[]): AdvancedFile[] =>
  files.filter((f) => f.exists);
const LEGEND = 'Advanced: where Ultron keeps things';

type FilesPanelProps = {
  files: AdvancedFile[];
  configDir: string;
};

/**
 * Where Ultron keeps its state: the file, its size and when it last changed.
 *
 * Never the contents. A word list to hide secrets always misses one — the calendar
 * link in cloud-keys.env is itself a secret, inference.json holds keys inside URLs,
 * ultron.db holds the user's memories — so a name, a size and a date answer
 * "where does this live?" without any way to read a file back out.
 */
export function AdvancedFilesSection({
  files,
  configDir,
}: FilesPanelProps): ReactElement {
  const present = existingFiles(files);
  return (
    <div className="jv-adv-files">
      <p className="jv-hint">
        Files under <code>{configDir}</code>. Sizes and dates only; contents are never
        shown here.
      </p>
      {present.length === 0 && <p className="jv-hint">No runtime files found yet.</p>}
      <ul className="jv-adv-file-list">
        {present.map((f) => (
          <li key={f.name}>
            <b>{f.title}</b>
            <span className="jv-hint">
              {formatBytes(f.size)}
              {f.modified_iso ? ` · ${f.modified_iso}` : ''}
            </span>
            <p className="jv-hint">{f.description}</p>
            <p className="jv-adv-path">
              <code>{f.path}</code>
            </p>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function AdvancedPanel(): ReactElement {
  const [data, setData] = useState<AdvancedPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async (): Promise<void> => {
    setLoading(true);
    setError(null);
    try {
      const r = await fetch(`${hub()}/v1/ultron/advanced`, { headers: authHeaders() });
      if (!r.ok) throw new Error(`advanced ${r.status}`);
      setData((await r.json()) as AdvancedPayload);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (!data) {
    return (
      <fieldset className="jv-adv">
        <legend>{LEGEND}</legend>
        {loading && <p className="jv-hint">Loading advanced details…</p>}
        {error && (
          <p className="jv-hint doctor-error" role="alert">
            {error}
          </p>
        )}
      </fieldset>
    );
  }

  return (
    <fieldset className="jv-adv">
      <legend>{LEGEND}</legend>

      <div className="jv-adv-block">
        <h3>Settings locations</h3>
        <ul className="jv-adv-locations">
          <li>
            HUD look &amp; voice: <code>{data.settings.hud_storage}</code>
          </li>
          <li>
            Keys, provider, models: <code>{data.settings.server_settings_file}</code>
          </li>
          <li>
            Server config: <code>{data.settings.server_config_file}</code>
          </li>
          <li>
            Desktop app: <code>{data.settings.desktop_settings_file}</code>
          </li>
        </ul>
      </div>

      <div className="jv-adv-block">
        <h3>Related files</h3>
        <AdvancedFilesSection files={data.files} configDir={data.config_dir} />
      </div>

      <button type="button" className="jv-reset" onClick={() => void load()} disabled={loading}>
        {loading ? 'Refreshing…' : 'Refresh'}
      </button>
    </fieldset>
  );
}

export default AdvancedPanel;
