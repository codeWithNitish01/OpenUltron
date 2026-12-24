import { greeting } from '../lib/holiday';

/** A string of lights across the top of the HUD. One bright pulse runs along it, the
 * way a signal runs through the orb. It takes no clicks. */
const COLOURS = ['#ff3b3b', '#ffc857', '#3ddc84', '#cfe8ff']; // red, brass, pine, frost
const SWAGS = 6;
const PER_SWAG = 5;

// The wire sags between its hooks; each bulb hangs from the point of the curve above it.
const BULBS = Array.from({ length: SWAGS * PER_SWAG }, (_, i) => {
  const t = ((i % PER_SWAG) + 0.5) / PER_SWAG;
  return {
    left: ((Math.floor(i / PER_SWAG) + t) / SWAGS) * 100,
    top: 1 + 32 * t * (1 - t), // 9 px at most: clear of the title and clock
    colour: COLOURS[i % COLOURS.length],
  };
});

const WIRE = Array.from({ length: SWAGS }, (_, s) => `Q ${s * 100 + 50} 17 ${(s + 1) * 100} 1`).join(' ');

// Clear of the title and the clock, on either side of the greeting.
const STOCKINGS = [
  { left: 32, body: '#c8202f', trim: '#f7f1ea' },
  { left: 68, body: '#1f7a4a', trim: '#f7f1ea' },
];

function Stocking({ left, body, trim }: (typeof STOCKINGS)[number]) {
  return (
    <svg className="sock" viewBox="0 0 30 44" style={{ left: `${left}%` }}>
      <path d="M11 0 V6" stroke="#3b4a44" fill="none" />
      <path d="M5 9 H18 V27 Q18 31 22 32 L25 33 Q30 36 27 40 Q23 45 14 41 Q5 37 5 30 Z" fill={body} />
      <path d="M14 41 Q5 37 5 30 Q11 30 14 41 Z" fill={trim} opacity=".85" />
      <rect x="3" y="6" width="17" height="7" rx="3" fill={trim} />
    </svg>
  );
}

const CSS = `
.jv-garland { position: fixed; inset: 0 0 auto 0; height: 56px; pointer-events: none; z-index: 5; }
.jv-garland svg { position: absolute; inset: 0 0 auto 0; width: 100%; height: 44px; }
.jv-garland i { position: absolute; width: 7px; height: 10px; margin-left: -3.5px;
  border-radius: 50% 50% 50% 50% / 40% 40% 60% 60%; background: var(--bulb); opacity: .55;
  box-shadow: 0 0 6px var(--bulb); animation: jv-signal 3.6s ease-out infinite; }
.jv-garland svg.sock { inset: auto; top: 3px; width: 30px; height: 44px; margin-left: -11px; }
@media (max-width: 1100px) { .jv-garland .sock { display: none; } }
.jv-garland p { position: absolute; top: 24px; left: 50%; transform: translateX(-50%);
  margin: 0; color: #cfe8ff; white-space: nowrap; text-transform: uppercase; letter-spacing: .3em;
  font: 600 12px/1.6 "Cascadia Mono", Consolas, ui-monospace, monospace; }
@keyframes jv-signal { 0% { opacity: 1; box-shadow: 0 0 16px 3px var(--bulb); }
  25%, 100% { opacity: .55; box-shadow: 0 0 6px var(--bulb); } }
@media (max-width: 640px) { .jv-garland p, .jv-garland i:nth-of-type(even) { display: none; } }
@media (prefers-reduced-motion: reduce) { .jv-garland i { animation: none; opacity: .85; } }
`;

export function Garland() {
  return (
    <div className="jv-garland" aria-hidden="true">
      <style>{CSS}</style>
      <svg viewBox={`0 0 ${SWAGS * 100} 44`} preserveAspectRatio="none">
        <path d={`M 0 1 ${WIRE}`} fill="none" stroke="#3b4a44" vectorEffect="non-scaling-stroke" />
      </svg>
      {BULBS.map((b, i) => (
        <i
          key={i}
          style={
            {
              left: `${b.left}%`,
              top: b.top,
              '--bulb': b.colour,
              animationDelay: `${(i / BULBS.length) * 3.6}s`,
            } as React.CSSProperties
          }
        />
      ))}
      {STOCKINGS.map((s) => (
        <Stocking key={s.left} {...s} />
      ))}
      <p>{greeting()}</p>
    </div>
  );
}
