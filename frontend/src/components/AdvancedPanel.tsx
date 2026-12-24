import { useCallback, useEffect, useState, type ReactElement } from 'react';
import { authHeaders } from '../lib/api';
import { hub } from '../lib/phone';

export type AdvancedModels = {
  cloud_model: string;
  cloud_model_env: string;
  cloud_provider: string;
  api_base: string;
  local_model: string;
  local_url: string;
  installed_local: string[];
  vision_model: string;
  ollama_host_env: string | null;
};

export type AdvancedTool = {
  name: string;
  description: string;
  group: string;
  on: boolean;
};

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
  models: AdvancedModels;
  tools: AdvancedTool[];
  files: AdvancedFile[];
  config_dir: string;
  settings: AdvancedSettings;
};

export type AdvancedFileContent = {
  name: string;
  path: string;
  exists: boolean;
  text: string;
  truncated: boolean;
  redacted: boolean;
  size: number;
};

/** Human-readable file size. */
export const formatBytes = (n: number): string => {
  if (!n || n < 0) return '0 B';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
};

/** Tools grouped by their group name, group order kept stable. */
export const groupTools = (
  tools: AdvancedTool[],
): { group: string; tools: AdvancedTool[] }[] => {
  const groups: string[] = [];
  const byGroup = new Map<string, AdvancedTool[]>();
  for (const t of tools) {
    if (!byGroup.has(t.group)) {
      byGroup.set(t.group, []);
      groups.push(t.group);
    }
    byGroup.get(t.group)!.push(t);
  }
  return groups.map((group) => ({ group, tools: byGroup.get(group)! }));
};

/** The files section filters to known runtime files worth showing. */
export const existingFiles = (files: AdvancedFile[]): AdvancedFile[] =>
  files.filter((f) => f.exists);
const LEGEND = 'Advanced: models, tools & files';

type FilesPanelProps = {
  files: AdvancedFile[];
  configDir: string;
  selected: string | null;
  content: AdvancedFileContent | null;
  loading: boolean;
  error: string | null;
  onSelect: (name: string) => void;
  onCloseFile: () => void;
};

export function AdvancedFilesSection({
  files,
  configDir,
  selected,
  content,
  loading,
  error,
  onSelect,
  onCloseFile,
}: FilesPanelProps): ReactElement {
  const present = existingFiles(files);
  return (
    <div className="jv-adv-files">
      <p className="jv-hint">
        Files under <code>{configDir}</code>. Contents are redacted (API keys and tokens are
        hidden before they are sent to this page).
      </p>
      {present.length === 0 && <p className="jv-hint">No runtime files found yet.</p>}
      <ul className="jv-adv-file-list">
        {present.map((f) => (
          <li key={f.name} className={selected === f.name ? 'on' : ''}>
            <button
              type="button"
              className="jv-adv-file-btn"
              onClick={() => onSelect(f.name)}
              aria-expanded={selected === f.name}
            >
              <b>{f.title}</b>
              <span className="jv-hint">
                {formatBytes(f.size)}
                {f.modified_iso ? ` · ${f.modified_iso}` : ''}
              </span>
            </button>
            <p className="jv-hint">{f.description}</p>
            <p className="jv-adv-path">
              <code>{f.path}</code>
            </p>
          </li>
        ))}
      </ul>
      {selected && (
        <div className="jv-adv-viewer" role="region" aria-label={`Contents of ${selected}`}>
          <div className="jv-adv-viewer-head">
            <b>{selected}</b>
            <button type="button" className="jv-reset" onClick={onCloseFile}>
              Close
            </button>
          </div>
          {loading && <p className="jv-hint">Loading…</p>}
          {error && (
            <p className="jv-hint doctor-error" role="alert">
              {error}
            </p>
          )}
          {content && !loading && (
            <>
              {content.redacted && (
                <p className="jv-hint" role="status">
                  Secrets in this file are hidden (shown as ••••••••).
                </p>
              )}
              {content.truncated && (
                <p className="jv-hint" role="status">
                  This file is large; showing the most recent part.
                </p>
              )}
              {content.exists ? (
                <pre className="jv-adv-pre">{content.text}</pre>
              ) : (
                <p className="jv-hint">This file does not exist yet.</p>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}

export function AdvancedPanel(): ReactElement {
  const [data, setData] = useState<AdvancedPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [content, setContent] = useState<AdvancedFileContent | null>(null);
  const [fileLoading, setFileLoading] = useState(false);
  const [fileError, setFileError] = useState<string | null>(null);

  const load = useCallback(async (): Promise<void> => {
    setLoading(true);
    setError(null);
    try {
      const r = await fetch(`${hub()}/v1/ultron/advanced`, { headers: authHeaders() });
      if (!r.ok) throw new Error(`advanced ${r.status}`);
      const payload = (await r.json()) as AdvancedPayload;
      setData(payload);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const openFile = async (name: string): Promise<void> => {
    setSelected(name);
    setContent(null);
    setFileError(null);
    setFileLoading(true);
    try {
      const r = await fetch(
        `${hub()}/v1/ultron/advanced/files/${encodeURIComponent(name)}`,
        { headers: authHeaders() },
      );
      if (!r.ok) throw new Error(`file ${r.status}`);
      setContent((await r.json()) as AdvancedFileContent);
    } catch (exc) {
      setFileError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setFileLoading(false);
    }
  };

  const toggleTool = async (name: string, on: boolean): Promise<void> => {
    setData((d) =>
      d
        ? { ...d, tools: d.tools.map((t) => (t.name === name ? { ...t, on } : t)) }
        : d,
    );
    try {
      const r = await fetch(`${hub()}/v1/ultron/tools`, {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ name, on }),
      });
      if (!r.ok) await load();
    } catch {
      await load();
    }
  };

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

  const groups = groupTools(data.tools);
  const onCount = data.tools.filter((t) => t.on).length;

  return (
    <fieldset className="jv-adv">
      <legend>{LEGEND}</legend>

      <div className="jv-adv-block">
        <h3>Models</h3>
        <dl>
          <dt>Cloud provider</dt>
          <dd>{data.models.cloud_provider || 'OmniRoute (default)'}</dd>
          <dt>API base</dt>
          <dd>
            <code>{data.models.api_base || '(provider default)'}</code>
          </dd>
          <dt>Cloud model</dt>
          <dd>
            {data.models.cloud_model}
            {data.models.cloud_model_env ? ` (from ULTRON_BRAIN_MODEL)` : ''}
          </dd>
          <dt>Local model</dt>
          <dd>
            {data.models.local_model} at <code>{data.models.local_url}</code>
          </dd>
          <dt>Installed local models</dt>
          <dd>
            {data.models.installed_local.length
              ? data.models.installed_local.join(', ')
              : 'none found (is Ollama running?)'}
          </dd>
          <dt>Screen-reading model</dt>
          <dd>{data.models.vision_model || '(not set)'}</dd>
          <dt>OLLAMA_HOST env</dt>
          <dd>
            <code>{data.models.ollama_host_env ?? '(not set)'}</code>
          </dd>
        </dl>
      </div>

      <div className="jv-adv-block">
        <h3>
          Tools ({onCount}/{data.tools.length} on)
        </h3>
        <p className="jv-hint">
          Switch a tool off to stop Ultron offering it. Changes apply to the next reply.
        </p>
        {groups.map(({ group, tools }) => (
          <section key={group} className="jv-adv-tool-group">
            <h4>{group}</h4>
            <ul>
              {tools.map((t) => (
                <li key={t.name} className={t.on ? '' : 'off'}>
                  <label className="jv-check">
                    <input
                      type="checkbox"
                      checked={t.on}
                      onChange={(e) => void toggleTool(t.name, e.target.checked)}
                      aria-label={`Enable ${t.name}`}
                    />
                    <b>{t.name}</b>
                  </label>
                  <span className="jv-hint">{t.description}</span>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>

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
        <AdvancedFilesSection
          files={data.files}
          configDir={data.config_dir}
          selected={selected}
          content={content}
          loading={fileLoading}
          error={fileError}
          onSelect={(name) => void openFile(name)}
          onCloseFile={() => {
            setSelected(null);
            setContent(null);
          }}
        />
      </div>

      <button type="button" className="jv-reset" onClick={() => void load()} disabled={loading}>
        {loading ? 'Refreshing…' : 'Refresh'}
      </button>
    </fieldset>
  );
}

export default AdvancedPanel;
