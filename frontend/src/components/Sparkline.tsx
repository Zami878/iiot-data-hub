import type { Status } from "../lib/format";

const STROKE: Record<Status, string> = {
  healthy: "var(--series-2)",
  watch: "var(--warn)",
  critical: "var(--crit)",
  offline: "var(--offline)",
  pending: "var(--series-2)",
};

/** A tiny trend line for a table cell. Decorative: the value is always printed next to it. */
export function Sparkline({ values, status, width = 120, height = 28, max }: {
  values: number[];
  status: Status;
  width?: number;
  height?: number;
  max?: number;
}) {
  if (values.length < 2) return <svg width={width} height={height} aria-hidden="true" />;
  const hi = max ?? Math.max(...values) * 1.15;
  const points = values
    .map((v, i) => `${((i / (values.length - 1)) * width).toFixed(1)},${(height - 2 - (v / hi) * (height - 4)).toFixed(1)}`)
    .join(" ");
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true">
      <polyline points={points} fill="none" stroke={STROKE[status]} strokeWidth={1.6} strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}
