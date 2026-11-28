import { useQueries, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  fetchParts, fetchPrescription, fetchProposals, fetchTickets,
  type MotorSummary, type Prescription, type Urgency,
} from "../lib/api";
import { FAULT_LABEL, formatRul, motorName, motorStatus } from "../lib/format";
import { ProposalCard } from "./ProposalCard";

const URGENCY_STATUS: Record<Urgency, string> = {
  urgent: "critical", high: "critical", medium: "watch", low: "watch", none: "healthy",
};
const URGENCY_LABEL: Record<Urgency, string> = {
  urgent: "Urgent", high: "High", medium: "Medium", low: "Low", none: "No action",
};

function PrescriptionCard({ p }: { p: Prescription }) {
  return (
    <article className="card card-body rx" aria-label={`Prescription for ${motorName(p.motor_id)}`}>
      <div className="chart-head">
        <h3 style={{ fontSize: 15, fontWeight: 600 }}>
          {motorName(p.motor_id)} <span className="muted" style={{ fontWeight: 400 }}>· {FAULT_LABEL[p.fault as keyof typeof FAULT_LABEL] ?? p.fault}</span>
        </h3>
        <span className="status" data-status={URGENCY_STATUS[p.urgency]}>
          <span className="status-dot" aria-hidden="true" />{URGENCY_LABEL[p.urgency]}
        </span>
      </div>
      <div className="stat-pair">
        <div className="stat-box"><span>Act within</span><strong className="num">{formatRul(p.act_within_hours)}</strong></div>
        <div className="stat-box"><span>Downtime</span><strong className="num">{p.downtime_hours} h</strong></div>
      </div>
      <ol className="rx-actions">{p.actions.map((a) => <li key={a}>{a}</li>)}</ol>
      {p.parts.length > 0 && (
        <table className="data-table">
          <caption className="sr-only">Parts needed</caption>
          <thead><tr><th scope="col">Part</th><th scope="col">Need</th><th scope="col">Stock</th></tr></thead>
          <tbody>
            {p.parts.map((part) => (
              <tr key={part.sku}>
                <td>{part.name} <span className="faint">{part.sku}</span></td>
                <td className="num">{part.qty}</td>
                <td className="num">
                  <span className="status" data-status={part.available ? "healthy" : "critical"}>
                    <span className="status-dot" aria-hidden="true" />
                    {part.available ? `${part.in_stock} in stock` : `order · ${part.lead_time_days} days`}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="faint" style={{ fontSize: 12 }}>{p.basis} Rules {p.rule_version}{p.skill ? ` · ${p.skill} skills` : ""}.</p>
    </article>
  );
}

export function Maintenance({ motors }: { motors: MotorSummary[] }) {
  const queryClient = useQueryClient();
  const flagged = motors.filter((m) => ["critical", "watch"].includes(motorStatus(m)));
  const prescriptions = useQueries({
    queries: flagged.map((m) => ({
      queryKey: ["prescription", m.device_id],
      queryFn: ({ signal }: { signal: AbortSignal }) => fetchPrescription(m.device_id, signal),
      refetchInterval: 15_000,
    })),
  });
  const tickets = useQuery({ queryKey: ["tickets"], queryFn: ({ signal }) => fetchTickets(signal), refetchInterval: 10_000 });
  const parts = useQuery({ queryKey: ["parts"], queryFn: ({ signal }) => fetchParts(signal), refetchInterval: 30_000 });
  const proposals = useQuery({ queryKey: ["proposals"], queryFn: ({ signal }) => fetchProposals(signal), refetchInterval: 5_000 });
  const pending = (proposals.data ?? []).filter((p) => p.status === "pending");
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["proposals"] });
    void queryClient.invalidateQueries({ queryKey: ["tickets"] });
    void queryClient.invalidateQueries({ queryKey: ["parts"] });
  };

  return (
    <>
      {pending.length > 0 && (
        <section className="card card-body" aria-labelledby="approvals-heading">
          <h2 id="approvals-heading" style={{ fontSize: 15, fontWeight: 600, marginBottom: 12 }}>Waiting for your approval</h2>
          <div className="proposal-list">
            {pending.map((p) => <ProposalCard key={p.id} proposal={p} onDecided={refresh} />)}
          </div>
        </section>
      )}

      <section aria-labelledby="rx-heading" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        <h2 id="rx-heading" style={{ fontSize: 15, fontWeight: 600 }}>Recommended maintenance</h2>
        {flagged.length === 0 ? (
          <div className="card empty-state">No motor needs maintenance right now.</div>
        ) : (
          <div className="rx-grid">
            {prescriptions.map((q, i) =>
              q.data ? <PrescriptionCard key={q.data.motor_id} p={q.data} /> : (
                <div key={flagged[i]?.device_id ?? i} className="card empty-state">Loading {motorName(flagged[i]?.device_id ?? "")}…</div>
              ),
            )}
          </div>
        )}
      </section>

      <section className="card" aria-labelledby="tickets-heading">
        <div className="card-head"><h2 id="tickets-heading">Tickets</h2><span className="muted" style={{ fontSize: 12 }}>From the CMMS · newest first</span></div>
        {tickets.data && tickets.data.length > 0 ? (
          <div className="table-wrap">
            <table className="motor-table" style={{ minWidth: 720 }}>
              <thead><tr><th scope="col">Ticket</th><th scope="col">Motor</th><th scope="col">Title</th><th scope="col">Priority</th><th scope="col">Status</th><th scope="col">Scheduled</th></tr></thead>
              <tbody>
                {tickets.data.map((t) => (
                  <tr key={t.id}>
                    <td className="num"><strong>{t.id}</strong></td>
                    <td>{motorName(t.motor_id)}</td>
                    <td>{t.title}</td>
                    <td>{t.priority}</td>
                    <td>{t.status.replace("_", " ")}</td>
                    <td className="num">{t.scheduled_start ? new Date(t.scheduled_start).toLocaleString() : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty-state">No tickets yet. Ask the assistant to draft one; you approve it here.</div>
        )}
      </section>

      <section className="card" aria-labelledby="parts-heading">
        <div className="card-head"><h2 id="parts-heading">Spare parts</h2></div>
        <div className="table-wrap">
          <table className="motor-table" style={{ minWidth: 560 }}>
            <thead><tr><th scope="col">Part</th><th scope="col">SKU</th><th scope="col" className="right">Stock</th><th scope="col" className="right">Lead time</th></tr></thead>
            <tbody>
              {(parts.data ?? []).map((p) => (
                <tr key={p.sku}>
                  <td>{p.name}</td>
                  <td className="num faint">{p.sku}</td>
                  <td className="right num">
                    {p.stock === 0 ? <span className="status" data-status="critical"><span className="status-dot" aria-hidden="true" />Out of stock</span> : p.stock}
                  </td>
                  <td className="right num">{p.lead_time_days} days</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
