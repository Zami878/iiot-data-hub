import type { MotorSummary } from "../lib/api";
import { motorName, motorStatus } from "../lib/format";

export function Kpis({ motors }: { motors: MotorSummary[] }) {
  const statuses = motors.map(motorStatus);
  const reporting = statuses.filter((s) => s !== "offline").length;
  const critical = statuses.filter((s) => s === "critical").length;
  const watch = statuses.filter((s) => s === "watch").length;
  const scores = motors.flatMap((m) => (m.prediction ? [{ id: m.device_id, health: m.prediction.health_score }] : []));
  const lowest = scores.sort((a, b) => a.health - b.health)[0];
  const ages = motors.flatMap((m) => m.values.map((v) => v.age_s));
  const oldest = ages.length ? Math.max(...ages) : null;

  return (
    <section className="kpis" aria-label="Key figures">
      <div className="card kpi">
        <span className="kpi-label">Motors reporting</span>
        <span className="kpi-value"><strong>{reporting}</strong><span className="muted">of {motors.length}</span></span>
        <span className="kpi-note">{motors.length - reporting === 0 ? "all sending data" : `${motors.length - reporting} without fresh data`}</span>
      </div>
      <div className="card kpi">
        <span className="kpi-label">Need attention</span>
        <span className="kpi-value"><strong>{critical + watch}</strong><span className="muted">motors</span></span>
        <span className="kpi-note">
          {critical > 0 && <><span className="kpi-mark" style={{ background: "var(--crit)" }} aria-hidden="true" />{critical} act now</>}
          {critical > 0 && watch > 0 && " · "}
          {watch > 0 && <><span className="kpi-mark" style={{ background: "var(--warn)" }} aria-hidden="true" />{watch} watch</>}
          {critical + watch === 0 && "nothing flagged"}
        </span>
      </div>
      <div className="card kpi">
        <span className="kpi-label">Lowest health</span>
        <span className="kpi-value"><strong>{lowest ? Math.round(lowest.health) : "—"}</strong><span className="muted">/ 100</span></span>
        <span className="kpi-note">{lowest ? motorName(lowest.id) : "waiting for the first prediction"}</span>
      </div>
      <div className="card kpi">
        <span className="kpi-label">Data age</span>
        <span className="kpi-value"><strong>{oldest === null ? "—" : oldest.toFixed(1)}</strong><span className="muted">s oldest value</span></span>
        <span className="kpi-note">from sensor to this screen</span>
      </div>
    </section>
  );
}
