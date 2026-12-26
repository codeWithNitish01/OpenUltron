import { useState } from 'react';
import { Star, ThumbsDown, ThumbsUp } from 'lucide-react';
import { Button } from '../ui/button';
import type { MessageRating, RatingTag } from '../../types';

interface Props {
  rating: MessageRating | null;
  onChange: (rating: MessageRating) => void;
}

const TAGS: RatingTag[] = ['wrong', 'slow', 'too many attempts'];

const tagLabel = (tag: RatingTag): string => {
  if (tag === 'wrong') return 'Wrong';
  if (tag === 'slow') return 'Slow';
  return 'Too many attempts';
};

// "Pressed" look for the active thumb / tag / accuracy value.
const activeStyle: React.CSSProperties = {
  background: 'var(--color-accent)',
  color: 'var(--color-on-accent)',
  border: 'none',
};

const mutedStyle: React.CSSProperties = {
  color: 'var(--color-text-tertiary)',
};

export function MessageRating({ rating, onChange }: Props) {
  const [draft, setDraft] = useState<MessageRating>(
    rating ?? { kind: 'up', accuracy: null, tags: [], ratedAt: null },
  );

  const commit = (next: Partial<MessageRating>) => {
    const updated: MessageRating = {
      ...draft,
      ...next,
      ratedAt: Date.now(),
    };
    setDraft(updated);
    onChange(updated);
  };

  const setKind = (kind: MessageRating['kind']) => commit({ kind });
  const setAccuracy = (accuracy: number | null) => commit({ accuracy });
  const toggleTag = (tag: RatingTag) => {
    const next = draft.tags.includes(tag)
      ? draft.tags.filter((t) => t !== tag)
      : [...draft.tags, tag];
    commit({ tags: next });
  };

  const starColor = (n: number): string =>
    draft.accuracy === n ? 'var(--color-accent)' : 'var(--color-text-tertiary)';

  return (
    <div
      className="flex items-end gap-2 shrink-0"
      style={{
        borderTop: '1px solid var(--color-border-subtle)',
        paddingTop: '0.5rem',
      }}
    >
      {/* Thumbs */ }
      <div className="flex items-center gap-1">
        <Button
          variant="ghost"
          size="icon-xs"
          onClick={() => setKind('up')}
          style={draft.kind === 'up' ? activeStyle : mutedStyle}
          aria-label="Rate helpful"
        >
          <ThumbsUp size={14} />
        </Button>
        <Button
          variant="ghost"
          size="icon-xs"
          onClick={() => setKind('down')}
          style={draft.kind === 'down' ? activeStyle : mutedStyle}
          aria-label="Rate not helpful"
        >
          <ThumbsDown size={14} />
        </Button>
      </div>

      {/* Optional 1-5 accuracy, shown after a downvote */ }
      {draft.kind === 'down' && (
        <div className="flex items-center gap-1">
          <span className="text-[10px] shrink-0" style={mutedStyle}>
            Accuracy
          </span>
          {[1, 2, 3, 4, 5].map((n) => (
            <Button
              key={n}
              variant="ghost"
              size="icon-xs"
              onClick={() => setAccuracy(n)}
              style={draft.accuracy === n ? activeStyle : { color: starColor(n) }}
              aria-label={`Accuracy ${n} of 5`}
            >
              <Star size={12} style={{ color: starColor(n) }} />
            </Button>
          ))}
        </div>
      )}

      {/* Quick tags */ }
      <div className="flex flex-wrap gap-1">
        {TAGS.map((tag) => {
          const active = draft.tags.includes(tag);
          return (
            <Button
              key={tag}
              variant="ghost"
              size="xs"
              onClick={() => toggleTag(tag)}
              style={active ? activeStyle : mutedStyle}
            >
              {tagLabel(tag)}
            </Button>
          );
        })}
      </div>
    </div>
  );
}
