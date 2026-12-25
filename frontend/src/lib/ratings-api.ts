import type {
  Attempt,
  MessageRating,
  ModelAggregate,
  PromptHistoryEntry,
  TaskTypeConsent,
  TaskTypeId,
} from '../types';
import { apiFetch } from './api';

// ---------------------------------------------------------------------------
// Typed client for the ratings/usage/consent API (feat/attempt-ledger, not yet
// merged). Every call goes through apiFetch so auth headers/owner lock apply,
// and callers treat failures as non-fatal: the UI works without the backend,
// and tests mock this module.
// ---------------------------------------------------------------------------

export interface SubmitRatingInput {
  message_id: string;
  kind: MessageRating['kind'];
  accuracy: MessageRating['accuracy'];
  tags: MessageRating['tags'];
  rated_at: number;
}

export async function submitRating(input: SubmitRatingInput): Promise<void> {
  const res = await apiFetch('/v1/ratings', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  });
  if (!res.ok) throw new Error(`Failed to submit rating: ${res.status}`);
}

export async function fetchAttempts(): Promise<Attempt[]> {
  const res = await apiFetch(`/v1/attempts`);
  if (!res.ok) throw new Error(`Failed to fetch attempts: ${res.status}`);
  const data = await res.json();
  return data.attempts || [];
}

export async function fetchModelAggregates(): Promise<ModelAggregate[]> {
  const res = await apiFetch(`/v1/usage/aggregates`);
  if (!res.ok) throw new Error(`Failed to fetch usage aggregates: ${res.status}`);
  const data = await res.json();
  return data.aggregates || [];
}

export async function fetchPromptHistory(): Promise<PromptHistoryEntry[]> {
  const res = await apiFetch(`/v1/usage/prompt-history`);
  if (!res.ok) throw new Error(`Failed to fetch prompt history: ${res.status}`);
  const data = await res.json();
  return data.prompts || [];
}

export async function fetchTaskConsents(): Promise<TaskTypeConsent[]> {
  const res = await apiFetch(`/v1/consent`);
  if (!res.ok) throw new Error(`Failed to fetch consent state: ${res.status}`);
  const data = await res.json();
  return data.task_types || [];
}

export async function recordConsent(
  taskType: TaskTypeId,
  consented: boolean,
): Promise<void> {
  const res = await apiFetch(`/v1/consent/${taskType}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ consented }),
  });
  if (!res.ok) throw new Error(`Failed to record consent: ${res.status}`);
}
