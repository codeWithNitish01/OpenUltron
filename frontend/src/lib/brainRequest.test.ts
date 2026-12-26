import { describe, expect, it } from 'vitest';
import { buildBrainStreamBody } from './brainRequest';

const messages = [
  { role: 'system', content: 'You are Ultron.' },
  { role: 'user', content: 'Turn the lights off' },
];

describe('brain stream request', () => {
  it('asks the brain for a local-only answer when Local only is selected', () => {
    expect(buildBrainStreamBody({ messages, spoken: true, localOnly: true })).toEqual({
      conversation_id: 'voice',
      spoken: true,
      messages,
      events: true,
      local_only: true,
    });
  });

  it('keeps the cloud model when Local only is not selected', () => {
    const body = buildBrainStreamBody({ messages, spoken: false, localOnly: false });
    expect(body.local_only).toBe(false);
    expect(body).toEqual({
      conversation_id: 'voice',
      spoken: false,
      messages,
      events: true,
      local_only: false,
    });
  });

  it('passes the camera frame through only when there is one', () => {
    expect(buildBrainStreamBody({ messages, spoken: false, localOnly: true, image: 'data:image/jpeg;base64,abc' }).image).toBe(
      'data:image/jpeg;base64,abc',
    );
    expect('image' in buildBrainStreamBody({ messages, spoken: false, localOnly: true, image: null })).toBe(false);
    expect('image' in buildBrainStreamBody({ messages, spoken: false, localOnly: true })).toBe(false);
  });

  it('serialises without an image key when there is no camera frame', () => {
    const json = JSON.stringify(buildBrainStreamBody({ messages, spoken: true, localOnly: true, image: null }));
    expect(JSON.parse(json)).toEqual({ conversation_id: 'voice', spoken: true, messages, events: true, local_only: true });
  });
});
