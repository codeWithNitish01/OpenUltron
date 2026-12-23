import { describe, expect, it } from 'vitest';
import { systemLang } from './system-lang';

describe('systemLang', () => {
  it.each([
    ['pt-BR', 'pt-BR'],
    ['pt-PT', 'pt-BR'],
    ['hi', 'hi-IN'],
    ['en-US', 'en-US'],
    ['en-IN', 'en-IN'],
    ['en-AU', 'en-GB'],
    ['en', 'en-GB'],
    ['fr-FR', 'en-GB'],
    ['', 'en-GB'],
  ])('%s starts as %s', (system, lang) => {
    expect(systemLang(system)).toBe(lang);
  });
});
