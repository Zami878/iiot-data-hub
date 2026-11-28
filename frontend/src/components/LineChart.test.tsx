import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { LineChart, autoDomain, segments } from "./LineChart";

const points = [0, 5, 10, 15].map((s, i) => ({ t: new Date(Date.UTC(2026, 10, 29, 10, 0, s)).toISOString(), v: 1 + i }));

describe("segments", () => {
  it("breaks the line where data is missing instead of bridging the gap", () => {
    const gap = [...points, { t: "2026-11-29T10:05:00.000Z", v: 9 }];
    expect(segments(gap).map((s) => s.length)).toEqual([4, 1]);
    expect(segments(points)).toHaveLength(1);
    expect(segments([])).toEqual([]);
  });
});

describe("autoDomain", () => {
  it("adds headroom and never collapses to a flat range", () => {
    const [lo, hi] = autoDomain([50, 50]);
    expect(lo).toBeLessThan(50);
    expect(hi).toBeGreaterThan(50);
  });
});

describe("LineChart", () => {
  it("describes the data for screen readers and shows the latest value", () => {
    render(<LineChart title="Vibration RMS" unit="mm/s" points={points} format={(v) => v.toFixed(2)} />);
    expect(screen.getByRole("img", { name: /Vibration RMS: 4 points, latest 4.00 mm\/s/ })).toBeInTheDocument();
    expect(screen.getByText("4.00 mm/s")).toBeInTheDocument();
  });

  it("moves a crosshair with the keyboard and shows a tooltip", () => {
    render(<LineChart title="Load" unit="%" points={points} format={(v) => v.toFixed(1)} />);
    const chart = screen.getByRole("img", { name: /Load/ });
    fireEvent.keyDown(chart, { key: "ArrowLeft" });
    expect(screen.getByRole("status")).toHaveTextContent("3.0 %");
    fireEvent.keyDown(chart, { key: "Escape" });
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("offers every value as a table, so nothing is hover-only", async () => {
    render(<LineChart title="Current" unit="A" points={points} format={(v) => v.toFixed(1)} />);
    await userEvent.click(screen.getByRole("button", { name: "Table" }));
    const rows = screen.getAllByRole("row");
    expect(rows).toHaveLength(points.length + 1); // header + one row per point
    expect(rows[1]).toHaveTextContent("4.0"); // newest first
  });

  it("says so when there is no data", () => {
    render(<LineChart title="Current" unit="A" points={[]} format={String} />);
    expect(screen.getByText(/No data in this time range/)).toBeInTheDocument();
  });
});
