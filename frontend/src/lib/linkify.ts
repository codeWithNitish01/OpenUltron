/**
 * Split plain text into text and clickable http(s) URLs, so the HUD transcript
 * renders links as real <a> elements (never raw HTML / dangerouslySetInnerHTML).
 */

export type TextSegment =
  | { type: 'text'; value: string }
  | { type: 'url'; value: string; href: string };

// http(s) URLs. Trailing punctuation is kept outside the link.
const URL_RE = /https?:\/\/[^\s<>"']+/g;
const TRAILING = /[.,;:!?)\]]+$/;

export function splitLinks(text: string): TextSegment[] {
  if (!text) return [{ type: 'text', value: '' }];
  const out: TextSegment[] = [];
  let last = 0;
  for (const match of text.matchAll(URL_RE)) {
    const raw = match[0];
    const start = match.index ?? 0;
    if (start > last) out.push({ type: 'text', value: text.slice(last, start) });
    const trailing = TRAILING.exec(raw);
    const url = trailing ? raw.slice(0, raw.length - trailing[0].length) : raw;
    const punct = trailing ? trailing[0] : '';
    if (url) {
      const safe = /^https?:\/\//i.test(url);
      if (safe) out.push({ type: 'url', value: url, href: url });
      else out.push({ type: 'text', value: url });
    }
    if (punct) out.push({ type: 'text', value: punct });
    last = start + raw.length;
  }
  if (last < text.length) out.push({ type: 'text', value: text.slice(last) });
  return out.length ? out : [{ type: 'text', value: text }];
}
