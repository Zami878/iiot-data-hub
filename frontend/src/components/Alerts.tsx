import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { fetchAlerts, type Severity } from "../lib/api";
import { FAULT_LABEL, formatDuration, motorName } from "../lib/format";

const RANGES = [
  { hours: 24, label: "24h" },
  { hours: 168, label: "7d" },
];

const SEVERITY_STATUS: Record<Severity, string> = { high: "critical", medium: "watch", low: "watch", none: "healthy" };
const SEVERITY_LABEL: Record<Severity, string> = { high: "High", medium: "Medium", low: "Low", none: "None" };

/** Fault episodes from the prediction history: what happened, how bad, and for how long. */
export function Alerts({ now }: { now: number }) {
  const [hours, setHours] = useState(24);
  const alerts = useQuery({
    queryKey: ["alerts", hours],
    queryFn: ({ signal }) => fetchAlerts(hours, signal),
    refetchInterval: 10_000,
  });
  const episodes = alerts.data ?? [];
  const active = episodes.filter((e) => e.ongoing);
  const motors = new Set(episodes.map((e) => e.device_id));

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Alerts</h1>
          <p>Faults the model detected, grouped into episodes. Short low-severity blips are left out.</p>
        </div>
        <div className="segmented" role="group" aria-label="Time range for alerts">
          {RANGES.map((r) => (
            <button key={r.hours} type="button" aria-pressed={hours === r.hours} onClick={() => setHours(r.hours)}>
              {r.label}
            </button>
          ))}
        </div>
      </div>

      <section className="kpis" aria-label="Alert summary">
        <div className="card kpi">
          <span className="kpi-label">Active now</span>
          <span className="kpi-value"><strong className="num">{active.length}</strong><span className="muted">episodes</span></span>
          <span className="kpi-note">{active.length ? active.map((e) => motorName(e.device_id)).join(", ") : "nothing active"}</span>
        </div>
        <div className="card kpi">
          <span className="kpi-label">In the last {hours === 24 ? "24 hours" : "7 days"}</span>
          <span className="kpi-value"><strong className="num">{episodes.length}</strong><span className="muted">episodes</span></span>
          <span className="kpi-note">{motors.size} {motors.size === 1 ? "motor" : "motors"} affected</span>
        </div>
        <div className="card kpi">
          <span className="kpi-label">Most severe</span>
          <span className="kpi-value">
            <strong className="num">{episodes.some((e) => e.peak_severity === "high") ? "High" : episodes.length ? "Medium or low" : "—"}</strong>
          </span>
          <span className="kpi-note">peak severity in range</span>
        </div>
      </section>

      <section className="card" aria-labelledby="alerts-heading">
        <div className="card-head">
          <h2 id="alerts-heading">Episodes</h2>
          <span className="muted" style={{ fontSize: 12 }}>From the prediction history · newest first</span>
        </div>
        {alerts.isError ? (
          <div className="empty-state" role="alert">The alert history is not available right now. Retrying…</div>
        ) : alerts.isPending ? (
          <div className="empty-state">Loading alerts…</div>
        ) : episodes.length === 0 ? (
          <div className="empty-state">No faults detected in this period. Inject one with <code>make fault</code> to see an episode.</div>
        ) : (
          <div className="table-wrap">
            <table className="motor-table" style={{ minWidth: 760 }}>
              <thead>
                <tr>
                  <th scope="col">State</th><th scope="col">Motor</th><th scope="col">Fault</th><th scope="col">Peak severity</th>
                  <th scope="col" className="right">Lowest health</th><th scope="col">Started</th><th scope="col" className="right">Duration</th>
                </tr>
              </thead>
              <tbody>
                {episodes.map((e) => {
                  const end = e.ongoing ? now : Date.parse(e.last_seen);
                  return (
                    <tr key={`${e.device_id}-${e.started}`}>
                      <td>
                        <span className="status" data-status={e.ongoing ? "critical" : "offline"}>
                          <span className="status-dot" aria-hidden="true" />{e.ongoing ? "Active" : "Cleared"}
                        </span>
                      </td>
                      <td><strong>{motorName(e.device_id)}</strong></td>
                      <td>{FAULT_LABEL[e.fault_class] ?? e.fault_class}</td>
                      <td>
                        <span className="status" data-status={SEVERITY_STATUS[e.peak_severity]}>
                          <span className="status-dot" aria-hidden="true" />{SEVERITY_LABEL[e.peak_severity]}
                        </span>
                      </td>
                      <td className="right num">{Math.round(e.min_health)}</td>
                      <td className="num">{new Date(e.started).toLocaleString()}</td>
                      <td className="right num">{formatDuration((end - Date.parse(e.started)) / 1000)}{e.ongoing ? " so far" : ""}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
