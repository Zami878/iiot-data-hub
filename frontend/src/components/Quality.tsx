import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ChangeEvent } from "react";

import {
  ApiError, fetchInspections, fetchVisionStats, imageUrl, inspectUpload,
  type DefectClass, type InspectionRecord,
} from "../lib/api";

const DEFECT_LABEL: Record<DefectClass, string> = { ok: "No defect", scratch: "Scratch", spot: "Spot", crack: "Crack" };
const IMAGE_SIZE = 128; // the model's image size; boxes are in these pixels
const SHOWN = 288;

function Inspected({ record }: { record: InspectionRecord }) {
  const scale = SHOWN / IMAGE_SIZE;
  const [x0, y0, x1, y1] = record.bbox ?? [0, 0, 0, 0];
  return (
    <div className="inspect-main">
      <figure className="inspect-figure" style={{ width: SHOWN, height: SHOWN }}>
        <img src={imageUrl(record.id)} width={SHOWN} height={SHOWN} alt={`Part ${record.id}: ${DEFECT_LABEL[record.defect]}`} />
        {record.bbox && (
          <span
            className="inspect-box"
            aria-hidden="true"
            style={{ left: x0 * scale - 3, top: y0 * scale - 3, width: (x1 - x0 + 1) * scale + 6, height: (y1 - y0 + 1) * scale + 6 }}
          />
        )}
      </figure>
      <div className="inspect-facts">
        <span className="status" data-status={record.verdict === "pass" ? "healthy" : "critical"}>
          <span className="status-dot" aria-hidden="true" />{record.verdict === "pass" ? "Pass" : "Fail"}
        </span>
        <strong className="fault-name">{DEFECT_LABEL[record.defect]}</strong>
        <span className="muted num">{Math.round(record.confidence * 100)}% confidence · {record.id}</span>
        <table className="data-table num" style={{ maxWidth: 260 }}>
          <caption className="sr-only">Model probabilities</caption>
          <tbody>
            {(Object.keys(DEFECT_LABEL) as DefectClass[]).map((c) => (
              <tr key={c}><td>{DEFECT_LABEL[c]}</td><td>{Math.round((record.probabilities[c] ?? 0) * 100)}%</td></tr>
            ))}
          </tbody>
        </table>
        {record.truth && record.truth !== record.defect && (
          <span className="faint" style={{ fontSize: 12 }}>Simulator says: {DEFECT_LABEL[record.truth]} (model disagreed)</span>
        )}
      </div>
    </div>
  );
}

export function Quality() {
  const queryClient = useQueryClient();
  const inspections = useQuery({ queryKey: ["inspections"], queryFn: ({ signal }) => fetchInspections(signal), refetchInterval: 3000 });
  const stats = useQuery({ queryKey: ["vision-stats"], queryFn: ({ signal }) => fetchVisionStats(signal), refetchInterval: 3000 });
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const records = inspections.data ?? [];
  const selected = records.find((r) => r.id === selectedId) ?? records[0];
  const s = stats.data;
  const failRate = s && s.inspected ? (s.failed / s.inspected) * 100 : null;
  const maxDefect = Math.max(1, ...Object.values(s?.defects ?? {}).map((n) => n ?? 0));

  async function onUpload(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setUploadError(null);
    try {
      const record = await inspectUpload(file);
      await queryClient.invalidateQueries({ queryKey: ["inspections"] });
      setSelectedId(record.id);
    } catch (err) {
      setUploadError(err instanceof ApiError ? err.message : "Upload failed.");
    }
  }

  return (
    <>
      <section className="kpis" aria-label="Quality figures">
        <div className="card kpi"><span className="kpi-label">Parts inspected</span><span className="kpi-value"><strong>{s?.inspected ?? "—"}</strong><span className="muted">{s?.window ?? ""}</span></span><span className="kpi-note">Line A camera · simulated parts</span></div>
        <div className="card kpi"><span className="kpi-label">Failed</span><span className="kpi-value"><strong>{s?.failed ?? "—"}</strong><span className="muted">{failRate === null ? "" : `${failRate.toFixed(1)} %`}</span></span><span className="kpi-note">scratch, spot or crack</span></div>
        <div className="card kpi"><span className="kpi-label">Model agrees with simulator</span><span className="kpi-value"><strong>{s?.agreement_with_simulator == null ? "—" : `${(s.agreement_with_simulator * 100).toFixed(1)}`}</strong><span className="muted">%</span></span><span className="kpi-note">live check against true labels · {s?.model_version ?? ""}</span></div>
      </section>

      <div className="detail-grid">
        <section className="card card-body detail-charts" aria-labelledby="inspection-heading">
          <div className="chart-head">
            <h2 id="inspection-heading" style={{ fontSize: 15, fontWeight: 600 }}>{selected?.id === records[0]?.id ? "Latest part" : "Selected part"}</h2>
            <label className="btn btn-quiet" style={{ cursor: "pointer" }}>
              Inspect your own PNG…
              <input type="file" accept="image/png" className="sr-only" onChange={(e) => void onUpload(e)} />
            </label>
          </div>
          {uploadError && <p className="banner" role="alert">{uploadError}</p>}
          {selected ? <Inspected record={selected} /> : <p className="muted">Waiting for the first part…</p>}
          <div>
            <h3 className="muted" style={{ fontSize: 12, fontWeight: 500, marginBottom: 8 }}>Recent parts (newest first) · select to inspect</h3>
            <ul className="thumbs">
              {records.map((r) => (
                <li key={r.id}>
                  <button type="button" className="thumb" data-verdict={r.verdict} aria-pressed={r.id === selected?.id}
                    aria-label={`${r.id}: ${r.verdict === "pass" ? "pass" : DEFECT_LABEL[r.defect]}`} onClick={() => setSelectedId(r.id)}>
                    <img src={imageUrl(r.id)} width={56} height={56} alt="" loading="lazy" />
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section className="card card-body detail-side" aria-labelledby="mix-heading">
          <h2 id="mix-heading" style={{ fontSize: 15, fontWeight: 600 }}>Defect mix</h2>
          <p className="muted" style={{ fontSize: 12 }}>Failed parts by defect type, {s?.window ?? "recent parts"}</p>
          <div className="factors">
            {(["scratch", "spot", "crack"] as DefectClass[]).map((c) => {
              const n = s?.defects[c] ?? 0;
              return (
                <div className="factor" key={c}>
                  <span className="factor-label">{DEFECT_LABEL[c]}</span>
                  <span className="factor-bar" aria-hidden="true"><span style={{ width: `${(n / maxDefect) * 100}%` }} /></span>
                  <span className="factor-value num">{n}</span>
                </div>
              );
            })}
          </div>
          <p className="faint" style={{ fontSize: 12, marginTop: "auto" }}>
            Images are synthetic (ADR-015): the model is trained and checked on generated parts, not real camera photos.
          </p>
        </section>
      </div>
    </>
  );
}
