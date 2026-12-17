import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { fetchEdge, type MotorSummary } from "../lib/api";
import { PROTOCOL_LABEL, formatAge, motorName } from "../lib/format";

/** Turns an ever-growing counter into a per-second rate between two polls.
 * Uses React's "adjust state while rendering" pattern: a new sample replaces the old one. */
function useRate(value: number | undefined, at: number): number | null {
  const [sample, setSample] = useState<{ value: number; at: number; rate: number | null } | null>(null);
  if (value !== undefined && at && sample?.at !== at) {
    const rate = sample && at > sample.at && value >= sample.value
      ? (value - sample.value) / ((at - sample.at) / 1000)
      : (sample?.rate ?? null);
    setSample({ value, at, rate });
  }
  return sample?.rate ?? null;
}

function Counter({ label, value, note, warn = false }: { label: string; value: string | number; note?: string; warn?: boolean }) {
  return (
    <div className="stat-box" data-warn={warn || undefined}>
      <span>{label}</span>
      <strong className="num">{value}</strong>
      {note && <small className="faint">{note}</small>}
    </div>
  );
}

const fmt = (n: number | undefined) => (n === undefined ? "—" : n.toLocaleString());

/** The edge layer: how each motor connects, and what the ingest pipeline is doing. */
export function Edge({ motors }: { motors: MotorSummary[] }) {
  const edge = useQuery({ queryKey: ["edge"], queryFn: ({ signal }) => fetchEdge(signal), refetchInterval: 3000 });
  const dl = edge.data?.device_layer ?? null;
  const fs = edge.data?.feature_service ?? null;
  const readingsPerS = useRate(dl?.written, edge.dataUpdatedAt);
  const vectorsPerS = useRate(fs?.feature_vectors, edge.dataUpdatedAt);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Edge</h1>
          <p>How each motor reaches the platform, and what the edge Device Layer is doing right now.</p>
        </div>
      </div>

      <ol className="pipeline" aria-label="Data path">
        <li><strong>Motors</strong><span>MQTT · Modbus TCP · OPC UA</span></li>
        <li><strong>Device Layer</strong><span>normalise, buffer, store</span></li>
        <li><strong>MQTT broker</strong><span>per-service logins and ACLs</span></li>
        <li><strong>Feature service</strong><span>10 s windows</span></li>
        <li><strong>ML service</strong><span>fault, severity, RUL</span></li>
        <li><strong>API and dashboard</strong><span>login, roles</span></li>
      </ol>

      <section className="card" aria-labelledby="devices-heading">
        <div className="card-head">
          <h2 id="devices-heading">Devices</h2>
          <span className="muted" style={{ fontSize: 12 }}>MQTT motors push; Modbus and OPC UA motors are polled by the Device Layer</span>
        </div>
        <div className="table-wrap">
          <table className="motor-table" style={{ minWidth: 640 }}>
            <thead>
              <tr><th scope="col">Motor</th><th scope="col">Protocol</th><th scope="col">Connection</th><th scope="col" className="right">Newest value</th><th scope="col">Clock</th></tr>
            </thead>
            <tbody>
              {motors.map((m) => {
                const protocol = m.values[0]?.source_protocol;
                const age = m.values.length ? Math.min(...m.values.map((v) => v.age_s)) : null;
                const polled = dl?.devices_online[m.device_id];
                const fresh = age !== null && age < 10;
                const ok = polled ?? fresh;
                const skewed = dl?.clock_skewed_devices.includes(m.device_id) ?? false;
                return (
                  <tr key={m.device_id}>
                    <td><strong>{motorName(m.device_id)}</strong></td>
                    <td>{protocol ? PROTOCOL_LABEL[protocol] : "—"}</td>
                    <td>
                      <span className="status" data-status={ok ? "healthy" : "critical"}>
                        <span className="status-dot" aria-hidden="true" />
                        {polled === undefined ? (fresh ? "Publishing" : "Silent") : polled ? "Connected" : "Reconnecting"}
                      </span>
                    </td>
                    <td className="right num">{age === null ? "—" : formatAge(age)}</td>
                    <td>{skewed ? <span className="status" data-status="watch"><span className="status-dot" aria-hidden="true" />Corrected</span> : <span className="muted">In sync</span>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      <div className="rx-grid">
        <section className="card card-body edge-card" aria-labelledby="dl-heading">
          <div className="chart-head">
            <h2 id="dl-heading" style={{ fontSize: 15, fontWeight: 600 }}>Device Layer</h2>
            <span className="status" data-status={dl ? (dl.last_write_ok ? "healthy" : "critical") : "offline"}>
              <span className="status-dot" aria-hidden="true" />
              {dl ? (dl.last_write_ok ? "Writing to InfluxDB" : "Database write failing, buffering") : "Not reachable"}
            </span>
          </div>
          <div className="counter-grid">
            <Counter label="Readings per second" value={readingsPerS === null ? "…" : readingsPerS.toFixed(1)} />
            <Counter label="Readings stored" value={fmt(dl?.written)} />
            <Counter label="Waiting in buffer" value={fmt(dl?.pending)} warn={(dl?.pending ?? 0) > 100} />
            <Counter label="Rejected messages" value={fmt(dl?.rejected)} note="failed schema checks" warn={(dl?.rejected ?? 0) > 0} />
            <Counter label="Clock corrections" value={fmt(dl?.clock_corrected)} note="timestamps from the future" />
            <Counter label="Modbus poll errors" value={fmt(dl?.modbus_poll_errors)} warn={(dl?.modbus_poll_errors ?? 0) > 0} />
          </div>
        </section>

        <section className="card card-body edge-card" aria-labelledby="fs-heading">
          <div className="chart-head">
            <h2 id="fs-heading" style={{ fontSize: 15, fontWeight: 600 }}>Feature service</h2>
            <span className="status" data-status={fs ? "healthy" : "offline"}>
              <span className="status-dot" aria-hidden="true" />{fs ? `${fs.devices.length} motors windowed` : "Not reachable"}
            </span>
          </div>
          <div className="counter-grid">
            <Counter label="Feature windows per second" value={vectorsPerS === null ? "…" : vectorsPerS.toFixed(2)} />
            <Counter label="Feature windows" value={fmt(fs?.feature_vectors)} />
            <Counter label="Batches received" value={fmt(fs?.batches)} />
            <Counter label="Late batches dropped" value={fmt(fs?.dropped_late)} />
            <Counter label="Clock resets" value={fmt(fs?.clock_resets)} note="device clock jumped back" />
            <Counter label="Rejected" value={fmt(fs?.rejected)} warn={(fs?.rejected ?? 0) > 0} />
          </div>
        </section>
      </div>
      {edge.isError && <div className="banner" role="alert">Edge statistics are not reachable right now. Retrying…</div>}
    </>
  );
}
