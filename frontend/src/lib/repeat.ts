/** Normalised key for spotting the same sentence said again. */
export function loopKey(sentence: string): string {
  return sentence.toLowerCase().replace(/[^a-z0-9\u0900-\u097f]+/g, ' ').trim();
}

/**
 * A reply without a sentence it already said (#606): a small model can loop
 * "I'm Nemotron, I'm developed by the NVIDIA team." for the whole reply, and
 * every copy was spoken and saved to history. Short repeats ("Done.") stay.
 */
export function withoutLoop(text: string): string {
  const seen = new Set<string>();
  const kept = (text.match(/[^.!?…।]+(?:[.!?…।]+|$)/g) ?? []).filter((sentence) => {
    const key = loopKey(sentence);
    if (key.length < 20 || !seen.has(key)) {
      seen.add(key);
      return true;
    }
    return false;
  });
  return kept.join(' ').replace(/\s+/g, ' ').trim();
}
