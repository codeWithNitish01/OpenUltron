import { splitLinks } from '../lib/linkify';

/**
 * Renders transcript text with http(s) URLs as real anchors (clickable links).
 * Used for every HUD transcript line, including brain error messages such as
 * "… Try again later. Open Ultron: http://127.0.0.1:8010/v1/ultron/ui".
 */
export function TranscriptText({ text }: { text: string }) {
  const segments = splitLinks(text);
  return (
    <>
      {segments.map((seg, i) =>
        seg.type === 'url' ? (
          <a
            key={i}
            href={seg.href}
            target="_blank"
            rel="noopener noreferrer"
            className="jv-link"
          >
            {seg.value}
          </a>
        ) : (
          <span key={i}>{seg.value}</span>
        ),
      )}
    </>
  );
}
