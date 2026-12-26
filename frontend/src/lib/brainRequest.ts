export type BrainStreamMessage = { role: string; content: string };

export type BrainStreamBody = {
  conversation_id: 'voice';
  spoken: boolean;
  messages: BrainStreamMessage[];
  events: true;
  local_only: boolean;
  image?: string;
};

/**
 * Body for POST /v1/ultron/reply/stream.
 * `local_only` keeps the request on this PC's own model (with the brain's tools,
 * memory and reminders) instead of the cloud.
 */
export function buildBrainStreamBody(opts: {
  messages: BrainStreamMessage[];
  spoken: boolean;
  image?: string | null;
  localOnly: boolean;
}): BrainStreamBody {
  const body: BrainStreamBody = {
    conversation_id: 'voice',
    spoken: opts.spoken, // heard, not typed: answering a pending action needs a voice match
    messages: opts.messages,
    events: true,
    local_only: opts.localOnly,
  };
  if (opts.image) body.image = opts.image;
  return body;
}
