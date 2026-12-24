import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import {
  AdvancedFilesSection,
  existingFiles,
  formatBytes,
  groupTools,
  type AdvancedFile,
  type AdvancedFileContent,
  type AdvancedTool,
} from './AdvancedPanel';

const tools: AdvancedTool[] = [
  { name: 'browser_open', description: 'Open a URL', group: 'browser_control', on: true },
  { name: 'browser_read', description: 'Read the page', group: 'browser_control', on: false },
  { name: 'web_search', description: 'Search the web', group: 'assistant_tools', on: true },
];

const files: AdvancedFile[] = [
  {
    name: 'cloud-keys.env',
    path: 'C:/Users/me/.openjarvis/cloud-keys.env',
    title: 'cloud-keys.env',
    description: 'Saved AI provider and keys.',
    kind: 'file',
    exists: true,
    size: 2048,
    modified: 1700000000,
    modified_iso: '2026-12-23 22:06:41',
    is_dir: false,
  },
  {
    name: 'desktop.json',
    path: 'C:/Users/me/.openjarvis/desktop.json',
    title: 'desktop.json',
    description: 'Desktop settings.',
    kind: 'file',
    exists: false,
    size: 0,
    modified: null,
    is_dir: false,
  },
];

const content: AdvancedFileContent = {
  name: 'cloud-keys.env',
  path: 'C:/Users/me/.openjarvis/cloud-keys.env',
  exists: true,
  text: 'ULTRON_PROVIDER=custom\nOPENAI_API_KEY=•••••••• (hidden)\n',
  truncated: false,
  redacted: true,
  size: 2048,
};

describe('AdvancedPanel helpers', () => {
  it('formats byte sizes', () => {
    expect(formatBytes(0)).toBe('0 B');
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(2048)).toBe('2.0 KB');
    expect(formatBytes(3 * 1024 * 1024)).toBe('3.0 MB');
  });

  it('groups tools by their group name in stable order', () => {
    const grouped = groupTools(tools);
    expect(grouped.map((g) => g.group)).toEqual(['browser_control', 'assistant_tools']);
    expect(grouped[0].tools.map((t) => t.name)).toEqual(['browser_open', 'browser_read']);
    expect(grouped[1].tools.map((t) => t.name)).toEqual(['web_search']);
  });

  it('keeps only files that exist on disk', () => {
    expect(existingFiles(files).map((f) => f.name)).toEqual(['cloud-keys.env']);
  });
});

describe('AdvancedFilesSection render', () => {
  it('lists existing files with paths and hides missing ones', () => {
    const html = renderToStaticMarkup(
      <AdvancedFilesSection
        files={files}
        configDir="C:/Users/me/.openjarvis"
        selected={null}
        content={null}
        loading={false}
        error={null}
        onSelect={vi.fn()}
        onCloseFile={vi.fn()}
      />,
    );
    expect(html).toContain('cloud-keys.env');
    expect(html).toContain('C:/Users/me/.openjarvis/cloud-keys.env');
    expect(html).toContain('2.0 KB');
    expect(html).not.toContain('desktop.json');
    expect(html).toContain('Contents are redacted');
  });

  it('shows redacted file content with notice when selected', () => {
    const html = renderToStaticMarkup(
      <AdvancedFilesSection
        files={files}
        configDir="C:/Users/me/.openjarvis"
        selected="cloud-keys.env"
        content={content}
        loading={false}
        error={null}
        onSelect={vi.fn()}
        onCloseFile={vi.fn()}
      />,
    );
    expect(html).toContain('ULTRON_PROVIDER=custom');
    expect(html).toContain('Secrets in this file are hidden');
    expect(html).toContain('Close');
  });
});
