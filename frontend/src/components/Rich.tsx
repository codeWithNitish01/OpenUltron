import { Fragment } from 'react';

/** A translated text with **bold** words and `keys`, so a sentence stays whole for its translator. */
export function Rich({ text }: { text: string }) {
  return text
    .split(/(\*\*[^*]+\*\*|`[^`]+`)/)
    .map((part, i) =>
      part.startsWith('**') ? <b key={i}>{part.slice(2, -2)}</b>
      : part.startsWith('`') ? <kbd key={i}>{part.slice(1, -1)}</kbd>
      : <Fragment key={i}>{part}</Fragment>,
    );
}
