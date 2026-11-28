import type { MotorSummary } from "../lib/api";
import { FAULT_LABEL, NEXT_STEP, formatAge, formatRul, motorStatus } from "../lib/format";
import { HealthRing } from "./HealthRing";
import { StatusBadge } from "./StatusBadge";

export function PredictionPanel({ motor }: { motor: MotorSummary }) {
  const p = motor.prediction;
  const status = motorStatus(motor);
  const maxImpact = Math.max(...(p?.top_factors.map((f) => f.impact) ?? [1]), 1e-9);

  return (
    <section className="card card-body detail-side" aria-labelledby="prediction-heading">
      <div className="chart-head">
        <h2 id="prediction-heading" style={{ fontSize: 15, fontWeight: 600 }}>Prediction</h2>
        {p && <span className="faint num" style={{ fontSize: 12 }}>model {p.model_version} · {formatAge(p.age_s)}</span>}
      </div>

      {!p ? (
        <p className="muted">The first prediction appears about 30 seconds after a motor starts reporting.</p>
      ) : (
        <>
          <div className="pred-head">
            <HealthRing score={p.health_score} status={status} />
            <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
              <span className="fault-name">{FAULT_LABEL[p.fault_class]}</span>
              <span className="muted num">
                {Math.round(p.fault_probability * 100)}% confidence{p.fault_class !== "none" ? ` · severity ${p.severity}` : ""}
              </span>
              <span><StatusBadge status={status} /></span>
            </div>
          </div>

          <div className="stat-pair">
            <div className="stat-box">
              <span>Time to failure</span>
              <strong className="num">{formatRul(p.rul_hours)}</strong>
            </div>
            <div className="stat-box">
              <span>Anomaly score</span>
              <strong className="num">{p.anomaly_score.toFixed(2)}</strong>
            </div>
          </div>

          {p.top_factors.length > 0 && (
            <div className="factors">
              <span style={{ fontWeight: 500 }}>Why the model thinks so</span>
              {p.top_factors.map((f) => (
                <div className="factor" key={f.feature}>
                  <span className="factor-label" title={f.label}>{f.label} <span className="num">{Number(f.value.toPrecision(3))}</span></span>
                  <span className="factor-bar" aria-hidden="true">
                    <span style={{ width: `${Math.round((f.impact / maxImpact) * 100)}%` }} />
                  </span>
                  <span className="factor-value num">+{f.impact.toFixed(2)}</span>
                </div>
              ))}
            </div>
          )}

          <div className="next-step">
            <span className="muted" style={{ fontSize: 12 }}>Suggested next step</span>
            <span style={{ fontWeight: 500 }}>{NEXT_STEP[p.fault_class]}</span>
          </div>
        </>
      )}
    </section>
  );
}
