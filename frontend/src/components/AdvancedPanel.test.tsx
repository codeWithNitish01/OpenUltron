import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import {
  AdvancedFilesSection,
  existingFiles,
  formatBytes,
  type AdvancedFile,
} from './AdvancedPanel';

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

describe('AdvancedPanel helpers', () => {
  it('formats byte sizes', () => {
    expect(formatBytes(0)).toBe('0 B');
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(2048)).toBe('2.0 KB');
    expect(formatBytes(3 * 1024 * 1024)).toBe('3.0 MB');
  });

  it('keeps only files that exist on disk', () => {
    expect(existingFiles(files).map((f) => f.name)).toEqual(['cloud-keys.env']);
  });
});

describe('AdvancedFilesSection render', () => {
  it('lists existing files with paths and hides missing ones', () => {
    const html = renderToStaticMarkup(
      <AdvancedFilesSection files={files} configDir="C:/Users/me/.openjarvis" />,
    );
    expect(html).toContain('cloud-keys.env');
    expect(html).toContain('C:/Users/me/.openjarvis/cloud-keys.env');
    expect(html).toContain('2.0 KB');
    expect(html).not.toContain('desktop.json');
    expect(html).toContain('contents are never shown');
  });

  it('offers no way to open a file', () => {
    const html = renderToStaticMarkup(
      <AdvancedFilesSection files={files} configDir="C:/Users/me/.openjarvis" />,
    );
    expect(html).not.toContain('<button');
    expect(html).not.toContain('aria-expanded');
    expect(html).not.toContain('jv-adv-viewer');
  });
});
