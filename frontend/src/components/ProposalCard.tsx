import { useState } from "react";

import { useQuery } from "@tanstack/react-query";

import { ApiError, canApprove, decideProposal, fetchMe, type Proposal, type ProposalSummary } from "../lib/api";
import { motorName } from "../lib/format";

const TOOL_TITLE: Record<string, string> = {
  create_ticket: "Create maintenance ticket",
  schedule_maintenance: "Schedule maintenance",
};

/** What the action would do, in plain words, from its exact arguments (shown before approval). */
function summary(p: ProposalSummary): string[] {
  const a = p.arguments;
  const lines: string[] = [];
  if (typeof a.motor_id === "string") lines.push(`Motor: ${motorName(a.motor_id)}`);
  if (typeof a.title === "string") lines.push(`Title: ${a.title}`);
  if (typeof a.priority === "string") lines.push(`Priority: ${a.priority}`);
  if (Array.isArray(a.parts) && a.parts.length) {
    lines.push(`Parts: ${a.parts.map((x) => `${(x as { qty?: number }).qty ?? 1}× ${(x as { sku?: string }).sku ?? "?"}`).join(", ")}`);
  }
  if (typeof a.ticket_id === "string") lines.push(`Ticket: ${a.ticket_id}`);
  if (typeof a.start === "string") lines.push(`Start: ${new Date(a.start).toLocaleString()}`);
  return lines;
}

/** A write the assistant proposed. Nothing happens until a person presses Approve (ADR-014). */
export function ProposalCard({ proposal, onDecided }: { proposal: ProposalSummary; onDecided?: (p: Proposal) => void }) {
  const me = useQuery({ queryKey: ["me"], queryFn: ({ signal }) => fetchMe(signal), staleTime: 60_000 });
  const allowed = canApprove(me.data?.role);
  const [state, setState] = useState<Proposal | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function decide(decision: "approve" | "reject") {
    setBusy(true);
    setError(null);
    try {
      const result = await decideProposal(proposal.id, decision);
      setState(result);
      onDecided?.(result);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the assistant.");
    } finally {
      setBusy(false);
    }
  }

  const status = state?.status ?? ("status" in proposal ? (proposal as Proposal).status : "pending");
  const description = typeof proposal.arguments.description === "string" ? proposal.arguments.description : "";

  return (
    <div className="proposal" data-status={status}>
      <div className="proposal-head">
        <strong>{TOOL_TITLE[proposal.tool] ?? proposal.tool}</strong>
        <span className="status" data-status={status === "approved" ? "healthy" : status === "pending" ? "watch" : "offline"}>
          <span className="status-dot" aria-hidden="true" />
          {status === "pending" ? "Needs your approval" : status}
        </span>
      </div>
      <ul className="proposal-lines">
        {summary(proposal).map((line) => <li key={line}>{line}</li>)}
      </ul>
      {description && <p className="proposal-desc">{description}</p>}
      {status === "pending" && !allowed && (
        <p className="faint" style={{ fontSize: 12 }}>Waiting for a maintenance engineer to approve.</p>
      )}
      {status === "pending" && allowed && (
        <div className="proposal-actions">
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void decide("approve")}>Approve</button>
          <button type="button" className="btn" disabled={busy} onClick={() => void decide("reject")}>Reject</button>
          <span className="faint" style={{ fontSize: 12 }}>Runs exactly as shown. Expires after 30 minutes.</span>
        </div>
      )}
      {state?.result && <p className="proposal-result num">{state.status === "failed" ? "Failed: " : "Result: "}{state.result}</p>}
      {error && <p className="proposal-result" role="alert">{error}</p>}
    </div>
  );
}
