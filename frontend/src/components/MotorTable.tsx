import type { MotorSummary } from "../lib/api";
import { PROTOCOL_LABEL, formatRul, formatValue, motorName, motorStatus, valueOf } from "../lib/format";
import { Sparkline } from "./Sparkline";
import { StatusBadge } from "./StatusBadge";

interface Props {
  motors: MotorSummary[];
  selected: string | null;
  onSelect: (deviceId: string) => void;
  vibrationTrend: Record<string, number[]>;
}

export function MotorTable({ motors, selected, onSelect, vibrationTrend }: Props) {
  return (
    <section className="card" aria-labelledby="motors-heading">
      <div className="card-head">
        <h2 id="motors-heading">Motors</h2>
        <span className="muted" style={{ fontSize: 12 }}>Worst first · select a motor for details</span>
      </div>
      <div className="table-wrap">
        <table className="motor-table">
          <thead>
            <tr>
              <th scope="col">Motor</th>
              <th scope="col">Status</th>
              <th scope="col">Health</th>
              <th scope="col">Vibration</th>
              <th scope="col" className="right">Temp</th>
              <th scope="col" className="right">Current</th>
              <th scope="col" className="right">Time to failure</th>
            </tr>
          </thead>
          <tbody>
            {motors.map((m) => {
              const status = motorStatus(m);
              const vib = valueOf(m.values, "vibration");
              const temp = valueOf(m.values, "temperature");
              const cur = valueOf(m.values, "current");
              const protocol = m.values[0]?.source_protocol;
              const health = m.prediction?.health_score;
              const isSelected = m.device_id === selected;
              return (
                <tr key={m.device_id} aria-selected={isSelected}>
                  <td>
                    <button type="button" className="row-button" aria-pressed={isSelected} onClick={() => onSelect(m.device_id)}>
                      <span className="row-marker" aria-hidden="true" />
                      <span className="row-title">
                        <strong>{motorName(m.device_id)}</strong>
                        <span>{protocol ? PROTOCOL_LABEL[protocol] : "—"}</span>
                      </span>
                    </button>
                  </td>
                  <td><StatusBadge status={status} /></td>
                  <td>
                    <div className="health">
                      <span className="num" style={{ fontWeight: 600, width: 26 }}>{health === undefined ? "—" : Math.round(health)}</span>
                      <span className="meter" data-status={status} aria-hidden="true">
                        <span style={{ width: `${health ?? 0}%` }} />
                      </span>
                    </div>
                  </td>
                  <td>
                    <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                      <Sparkline values={vibrationTrend[m.device_id] ?? []} status={status} max={9} />
                      <span className="num">{vib ? formatValue("vibration", vib.value) : "—"} <span className="unit">mm/s</span></span>
                    </div>
                  </td>
                  <td className="right num">{temp ? formatValue("temperature", temp.value) : "—"} <span className="unit">°C</span></td>
                  <td className="right num">{cur ? formatValue("current", cur.value) : "—"} <span className="unit">A</span></td>
                  <td className="right num" style={{ fontWeight: 600 }}>{formatRul(m.prediction?.rul_hours)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
