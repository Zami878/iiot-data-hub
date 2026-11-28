import { useCallback, useId, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";

import type { HistoryPoint } from "../lib/api";
import { formatClock } from "../lib/format";

export interface Band {
  from: number;
  to: number;
  label: string;
  fill: string; // a CSS colour, normally a token such as "var(--zone-good)"
}

interface Props {
  title: string;
  unit: string;
  points: HistoryPoint[];
  format: (v: number) => string;
  domain?: [number, number];
  ticks?: number[];
  bands?: Band[];
  height?: number;
  loading?: boolean;
}

const FALLBACK_WIDTH = 600;

/** Rounded min..max with some headroom, so a flat line doesn't sit on the frame. */
export function autoDomain(values: number[]): [number, number] {
  if (values.length === 0) return [0, 1];
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const pad = Math.max((hi - lo) * 0.15, Math.abs(hi) * 0.02, 0.5);
  return [Math.floor(lo - pad), Math.ceil(hi + pad)];
}

/**
 * Split into segments wherever the time gap is much larger than the usual step, so an outage
 * shows as a gap instead of a straight line that pretends data existed.
 */
export function segments(points: HistoryPoint[]): HistoryPoint[][] {
  if (points.length < 2) return points.length ? [points] : [];
  const times = points.map((p) => Date.parse(p.t));
  const steps = times.slice(1).map((t, i) => t - (times[i] ?? t)).sort((a, b) => a - b);
  const typical = steps[Math.floor(steps.length / 2)] ?? 1;
  const out: HistoryPoint[][] = [[points[0] as HistoryPoint]];
  for (let i = 1; i < points.length; i++) {
    if ((times[i] ?? 0) - (times[i - 1] ?? 0) > typical * 3) out.push([]);
    out[out.length - 1]?.push(points[i] as HistoryPoint);
  }
  return out;
}

export function LineChart({ title, unit, points, format, domain, ticks, bands = [], height = 180, loading }: Props) {
  const [width, setWidth] = useState(FALLBACK_WIDTH);
  const observer = useRef<ResizeObserver | null>(null);
  const [hover, setHover] = useState<number | null>(null);
  const [showTable, setShowTable] = useState(false);
  const tableId = useId();

  // Measure the plot whenever it appears (it doesn't exist while there is no data), and
  // whenever it resizes, so the SVG is drawn at its real width and never scaled.
  const plotRef = useCallback((el: HTMLDivElement | null) => {
    observer.current?.disconnect();
    observer.current = null;
    if (!el || typeof ResizeObserver === "undefined") return;
    observer.current = new ResizeObserver(([entry]) => {
      if (entry) setWidth(Math.max(120, Math.round(entry.contentRect.width)));
    });
    observer.current.observe(el);
  }, []);

  const [lo, hi] = domain ?? autoDomain(points.map((p) => p.v));
  const yTicks = ticks ?? [lo, (lo + hi) / 2, hi];
  const first = points[0];
  const last = points[points.length - 1];
  const t0 = first ? Date.parse(first.t) : 0;
  const t1 = last ? Date.parse(last.t) : 1;
  const x = (t: string) => (t1 === t0 ? width : ((Date.parse(t) - t0) / (t1 - t0)) * width);
  const y = (v: number) => height - ((Math.min(Math.max(v, lo), hi) - lo) / (hi - lo)) * height;

  const paths = useMemo(
    () =>
      segments(points).map((seg) =>
        seg.map((p, i) => `${i ? "L" : "M"}${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`).join(""),
      ),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- x/y derive from these inputs
    [points, width, height, lo, hi],
  );

  const active = hover !== null ? points[hover] : undefined;

  function nearest(clientX: number, rect: DOMRect): number {
    const ratio = (clientX - rect.left) / rect.width;
    const target = t0 + ratio * (t1 - t0);
    let best = 0;
    let bestDistance = Infinity;
    points.forEach((p, i) => {
      const distance = Math.abs(Date.parse(p.t) - target);
      if (distance < bestDistance) [best, bestDistance] = [i, distance];
    });
    return best;
  }

  const onPointerMove = (e: PointerEvent<SVGSVGElement>) => {
    if (points.length) setHover(nearest(e.clientX, e.currentTarget.getBoundingClientRect()));
  };
  const onKeyDown = (e: KeyboardEvent<SVGSVGElement>) => {
    if (!points.length) return;
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      const step = e.key === "ArrowLeft" ? -1 : 1;
      setHover((h) => Math.min(points.length - 1, Math.max(0, (h ?? points.length - 1) + step)));
    } else if (e.key === "Escape") {
      setHover(null);
    }
  };

  const tooltipLeft = active ? Math.min(Math.max(x(active.t) - 70, 0), width - 150) : 0;
  const summary = last
    ? `${title}: ${points.length} points, latest ${format(last.v)} ${unit}, range ${format(Math.min(...points.map((p) => p.v)))} to ${format(Math.max(...points.map((p) => p.v)))} ${unit}`
    : `${title}: no data`;

  return (
    <div className={`chart${loading ? " chart-loading" : ""}`}>
      <div className="chart-head">
        <span className="chart-title">{title}</span>
        <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
          {last && (
            <span className="chart-now num">
              now <strong>{format(last.v)} {unit}</strong>
            </span>
          )}
          <button
            type="button"
            className="btn btn-quiet"
            aria-expanded={showTable}
            aria-controls={tableId}
            onClick={() => setShowTable((s) => !s)}
          >
            {showTable ? "Chart" : "Table"}
          </button>
        </span>
      </div>

      {showTable ? (
        <div className="data-table-wrap" id={tableId}>
          <table className="data-table num">
            <caption className="sr-only">{title} values</caption>
            <thead>
              <tr>
                <th scope="col">Time</th>
                <th scope="col">{title} ({unit})</th>
              </tr>
            </thead>
            <tbody>
              {[...points].reverse().map((p) => (
                <tr key={p.t}>
                  <td>{formatClock(p.t)}</td>
                  <td>{format(p.v)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : points.length === 0 ? (
        <div className="chart-empty" style={{ height }}>No data in this time range yet</div>
      ) : (
        <>
          <div className="chart-frame">
            <div className="chart-yaxis num" style={{ position: "relative", height }} aria-hidden="true">
              {yTicks.map((t) => (
                <span key={t} style={{ position: "absolute", right: 0, top: y(t) - 7 }}>
                  {Number.isInteger(t) ? t : t.toFixed(1)}
                </span>
              ))}
            </div>
            <div className="chart-plot" ref={plotRef}>
              <svg
                width={width}
                height={height}
                style={{ width, height }}
                viewBox={`0 0 ${width} ${height}`}
                role="img"
                aria-label={summary}
                tabIndex={0}
                onPointerMove={onPointerMove}
                onPointerLeave={() => setHover(null)}
                onKeyDown={onKeyDown}
                onBlur={() => setHover(null)}
              >
                {bands.map((b) => (
                  <rect key={b.label} x={0} y={y(b.to)} width={width} height={Math.max(0, y(b.from) - y(b.to))} fill={b.fill} />
                ))}
                {yTicks.map((t) => (
                  <line key={t} x1={0} x2={width} y1={y(t)} y2={y(t)} stroke="var(--grid)" strokeWidth={1} />
                ))}
                {paths.map((d, i) => (
                  <path key={i} d={d} fill="none" stroke="var(--series)" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
                ))}
                {last && <circle cx={x(last.t)} cy={y(last.v)} r={4} fill="var(--series)" stroke="var(--surface)" strokeWidth={2} />}
                {active && (
                  <g>
                    <line x1={x(active.t)} x2={x(active.t)} y1={0} y2={height} stroke="var(--border-strong)" strokeWidth={1} />
                    <circle cx={x(active.t)} cy={y(active.v)} r={4.5} fill="var(--series)" stroke="var(--surface)" strokeWidth={2} />
                  </g>
                )}
              </svg>
              {active && (
                <div className="tooltip num" style={{ left: tooltipLeft }} role="status">
                  <span className="key" aria-hidden="true" />
                  <strong>{format(active.v)} {unit}</strong>
                  <span className="muted"> · {formatClock(active.t)}</span>
                </div>
              )}
              <div className="chart-xaxis num" aria-hidden="true">
                <span>{first ? formatClock(first.t) : ""}</span>
                <span>{last ? formatClock(last.t) : ""}</span>
              </div>
            </div>
          </div>
          {bands.length > 0 && (
            <div className="chart-legend">
              {bands.map((b) => (
                <span key={b.label}>
                  <span className="swatch" style={{ background: b.fill }} aria-hidden="true" />
                  {b.label}
                </span>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}
