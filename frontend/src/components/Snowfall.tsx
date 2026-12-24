import { useEffect, useRef } from 'react';
import { isNewYearsDay } from '../lib/holiday';

/** Falling snow in three depths, a drift along the bottom with pines at its corners, and
 * fireworks on New Year's Day. It takes no clicks, rests in a hidden tab, and stays
 * still for reduced motion. */
type Flake = { x: number; y: number; r: number; fall: number; phase: number };
type Spark = { x: number; y: number; vx: number; vy: number; life: number; colour: string };

const COLOURS = ['#ff5a6e', '#ffc857', '#5fe39a', '#9fd8ff'];

function flake(w: number, h: number, i: number): Flake {
  const depth = (i % 3) + 1; // 1 far and small, 3 near and quick
  return {
    x: Math.random() * w,
    y: Math.random() * h,
    r: depth * 0.7 + Math.random() * 0.8,
    fall: depth * 14 + Math.random() * 10, // px a second
    phase: Math.random() * Math.PI * 2,
  };
}

const CSS = `
.jv-snow { position: fixed; inset: 0; width: 100%; height: 100%; pointer-events: none; z-index: 4; }
.jv-drift { position: fixed; inset: auto 0 0 0; height: 240px; pointer-events: none; }
.jv-drift .ground { position: absolute; inset: auto 0 0 0; width: 100%; height: 34px; }
.jv-drift .pines { position: absolute; bottom: 6px; width: 280px; height: 224px; overflow: visible; }
.jv-drift .right { right: 0; transform: scaleX(-1); }
.jv-drift circle { animation: jv-twinkle 2.4s ease-in-out infinite; }
.jv-drift circle:nth-of-type(3n) { animation-delay: .8s; }
.jv-drift circle:nth-of-type(3n+1) { animation-delay: 1.6s; }
@keyframes jv-twinkle { 50% { opacity: .25; } }
@media (max-width: 1250px) { .jv-drift .pines { width: 170px; height: 136px; } }
@media (max-width: 900px) { .jv-drift .pines { display: none; } }
@media (prefers-reduced-motion: reduce) { .jv-drift circle { animation: none; } }
`;

/** A spruce: overlapping tiers of drooping, toothed boughs, snow on each, a wire of
 * lights across it. `x` is the trunk, the foot is at y = 200. */
function Spruce({ x, h, w, dark, star }: { x: number; h: number; w: number; dark?: boolean; star?: boolean }) {
  const top = 200 - h;
  const tiers = 6;
  const tier = (i: number) => {
    const y = top + (h * 0.8 * (i + 1)) / tiers + h * 0.06;
    const half = (w / 2) * (0.24 + (0.76 * (i + 1)) / tiers);
    const apex = y - h * 0.24;
    // the lower edge, right to left: tips that hang, notches between them
    const teeth = 3 + Math.floor(i / 2);
    let edge = '';
    for (let k = 0; k < teeth * 2; k++) {
      const at = half - (half * 2 * (k + 1)) / (teeth * 2);
      edge += ` L${x + at} ${y - (k % 2 ? 0 : 7) - (1 - Math.abs(at) / half) * 4}`;
    }
    const bough = `M${x} ${apex} Q${x + half * 0.35} ${y - h * 0.08} ${x + half} ${y}${edge} Q${x - half * 0.35} ${y - h * 0.08} ${x} ${apex} Z`;
    const snow = `M${x - half * 0.78} ${y - 4} Q${x - half * 0.3} ${y - h * 0.1} ${x} ${apex} Q${x + half * 0.3} ${y - h * 0.1} ${x + half * 0.78} ${y - 4} Q${x + half * 0.4} ${y - h * 0.09} ${x + half * 0.18} ${y - h * 0.11} T${x - half * 0.16} ${y - h * 0.1} T${x - half * 0.78} ${y - 4} Z`;
    return { y, half, bough, snow };
  };
  const all = Array.from({ length: tiers }, (_, i) => tier(i));
  return (
    <g opacity={dark ? 0.75 : 1}>
      <rect x={x - w * 0.05} y={200 - h * 0.14} width={w * 0.1} height={h * 0.14} fill="#3a2418" />
      {all
        .map((t, i) => (
          <g key={i}>
            <path d={t.bough} fill={dark ? 'url(#jv-needle-far)' : 'url(#jv-needle)'} />
            <path d={t.snow} fill="#e8f4ff" fillOpacity={dark ? 0.35 : 0.7} />
          </g>
        ))
        .reverse()}
      {!dark &&
        all.slice(1).map((t, i) => (
          <g key={i}>
            <path
              d={`M${x - t.half * 0.7} ${t.y - 12} Q${x} ${t.y + 2} ${x + t.half * 0.7} ${t.y - 18}`}
              fill="none"
              stroke="#f2c35b"
              strokeOpacity=".35"
            />
            {[-0.5, 0, 0.48].map((at, k) => (
              <circle
                key={at}
                cx={x + at * t.half}
                cy={t.y - 9 - Math.abs(at) * 8}
                r="2.6"
                fill={COLOURS[(i + k) % 4]}
                style={{ filter: `drop-shadow(0 0 4px ${COLOURS[(i + k) % 4]})` }}
              />
            ))}
          </g>
        ))}
      {star && (
        <path
          d={`M${x} ${top - 12} l3.2 7.4 8 .7 -6.1 5.3 1.9 7.9 -7-4.2 -7 4.2 1.9-7.9 -6.1-5.3 8-.7 Z`}
          fill="#ffd66b"
          style={{ filter: 'drop-shadow(0 0 8px #ffc857)' }}
        />
      )}
    </g>
  );
}

/** A candy cane standing in the snow: a white hook with red stripes. */
function CandyCane({ x, h, lean }: { x: number; h: number; lean: number }) {
  const hook = `M${x} 200 V${200 - h + 12} a12 12 0 0 1 24 0 v6`;
  return (
    <g transform={`rotate(${lean} ${x} 200)`} fill="none" strokeLinecap="round" strokeWidth="8">
      <path d={hook} stroke="#fdf6f6" />
      <path d={hook} stroke="#e8283c" strokeDasharray="7 9" strokeLinecap="butt" />
    </g>
  );
}

function Pines({ className }: { className: string }) {
  return (
    <svg className={`pines ${className}`} viewBox="0 0 250 200">
      <Spruce x={108} h={126} w={74} dark />
      <Spruce x={196} h={88} w={56} dark />
      <Spruce x={60} h={178} w={112} star />
      <Spruce x={150} h={112} w={76} />
      <Spruce x={212} h={62} w={46} />
      <CandyCane x={30} h={70} lean={-14} />
      <CandyCane x={228} h={50} lean={16} />
    </svg>
  );
}

export function Snowfall() {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    const g = canvas?.getContext('2d');
    if (!canvas || !g || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    let w = 0;
    let h = 0;
    let flakes: Flake[] = [];
    let sparks: Spark[] = [];
    let last = performance.now();
    let burst = 0;
    let frame = 0;
    const size = () => {
      const dpr = window.devicePixelRatio || 1;
      w = window.innerWidth;
      h = window.innerHeight;
      canvas.width = w * dpr;
      canvas.height = h * dpr;
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      flakes = Array.from({ length: Math.min(150, Math.round(w / 10)) }, (_, i) => flake(w, h, i));
    };
    const draw = (now: number) => {
      const dt = Math.min(0.05, (now - last) / 1000); // a hidden tab doesn't jump
      last = now;
      g.clearRect(0, 0, w, h);
      g.fillStyle = '#eaf4ff';
      for (const f of flakes) {
        f.y += f.fall * dt;
        f.x += Math.sin(now / 1400 + f.phase) * f.r * 6 * dt;
        if (f.y > h + 4) Object.assign(f, { y: -4, x: Math.random() * w });
        g.globalAlpha = 0.25 + f.r / 6;
        g.beginPath();
        g.arc(f.x, f.y, f.r, 0, Math.PI * 2);
        g.fill();
      }
      if (isNewYearsDay() && (burst -= dt) <= 0) {
        burst = 1.2 + Math.random() * 2;
        const x = w * (0.15 + Math.random() * 0.7);
        const y = h * (0.12 + Math.random() * 0.3);
        const colour = COLOURS[Math.floor(Math.random() * COLOURS.length)];
        for (let i = 0; i < 60; i++) {
          const a = (i / 60) * Math.PI * 2;
          const v = 60 + Math.random() * 90;
          sparks.push({ x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v, life: 1, colour });
        }
      }
      sparks = sparks.filter((s) => (s.life -= dt * 0.7) > 0);
      for (const s of sparks) {
        s.x += s.vx * dt;
        s.y += s.vy * dt;
        s.vy += 40 * dt;
        g.globalAlpha = s.life;
        g.fillStyle = s.colour;
        g.fillRect(s.x, s.y, 2.2, 2.2);
      }
      g.globalAlpha = 1;
      frame = requestAnimationFrame(draw); // the browser stops these in a hidden tab
    };
    size();
    window.addEventListener('resize', size);
    frame = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener('resize', size);
    };
  }, []);

  return (
    <div aria-hidden="true">
      <style>{CSS}</style>
      <div className="jv-drift">
        <svg width="0" height="0">
          <defs>
            <linearGradient id="jv-needle" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor="#2f7a55" />
              <stop offset="1" stopColor="#0d2e20" />
            </linearGradient>
            <linearGradient id="jv-needle-far" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor="#1c4a3c" />
              <stop offset="1" stopColor="#081c18" />
            </linearGradient>
          </defs>
        </svg>
        <svg className="ground" viewBox="0 0 1000 34" preserveAspectRatio="none">
          <path d="M0 34 V16 Q90 2 210 18 T470 22 T730 16 T1000 12 V34 Z" fill="#cfe8ff" fillOpacity=".16" />
        </svg>
        <Pines className="left" />
        <Pines className="right" />
      </div>
      <canvas className="jv-snow" ref={ref} />
    </div>
  );
}
