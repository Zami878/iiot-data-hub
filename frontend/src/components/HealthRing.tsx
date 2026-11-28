import type { Status } from "../lib/format";

const R = 36;
const C = 2 * Math.PI * R;

export function HealthRing({ score, status }: { score: number | null; status: Status }) {
  const filled = score === null ? 0 : (Math.max(0, Math.min(100, score)) / 100) * C;
  return (
    <div className="ring" role="img" aria-label={score === null ? "Health score not available yet" : `Health score ${Math.round(score)} of 100`}>
      <svg width="84" height="84" viewBox="0 0 84 84" aria-hidden="true">
        <circle cx="42" cy="42" r={R} fill="none" stroke="var(--track)" strokeWidth="8" />
        <circle
          className="ring-fill"
          data-status={status}
          cx="42"
          cy="42"
          r={R}
          fill="none"
          strokeWidth="8"
          strokeLinecap={filled > 1 ? "round" : "butt"} // a round cap on an empty ring would draw a dot
          strokeDasharray={`${filled.toFixed(1)} ${C.toFixed(1)}`}
          transform="rotate(-90 42 42)"
        />
      </svg>
      <div className="ring-label" aria-hidden="true">
        <strong>{score === null ? "—" : Math.round(score)}</strong>
        <span>health</span>
      </div>
    </div>
  );
}
