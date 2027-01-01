import { expect, it } from 'vitest';
import { withoutLoop } from './repeat';

it('says a looped identity sentence once (#606)', () => {
  const line = "I'm Ultron I'm created by my creator.";
  expect(withoutLoop(`${line} ${line} ${line}`)).toBe(line);
  expect(withoutLoop(`Hello sir. ${line} The weather is sunny. ${line}`)).toBe(
    `Hello sir. ${line} The weather is sunny.`,
  );
});

it('keeps short repeats and different sentences', () => {
  expect(withoutLoop('Done. Done.')).toBe('Done. Done.');
  expect(withoutLoop('The weather is sunny today. It will rain tomorrow.')).toBe(
    'The weather is sunny today. It will rain tomorrow.',
  );
});
