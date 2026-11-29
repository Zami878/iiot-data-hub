import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { MotorSummary } from "../lib/api";
import { Maintenance } from "./Maintenance";
import { ProposalCard } from "./ProposalCard";

afterEach(() => vi.unstubAllGlobals());

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const PROPOSAL = {
  id: "P-1a2b3c4d", tool: "create_ticket",
  arguments: { motor_id: "motor-2", title: "Replace drive-end bearing", priority: "urgent",
               description: "Re-grease, then replace.", parts: [{ sku: "BRG-6309-2RS", qty: 1 }] },
};

function withQueries(ui: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("ProposalCard", () => {
  it("shows exactly what will happen and runs only on Approve", async () => {
    const calls: string[] = [];
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      if (url.includes("/auth/me")) return json({ username: "max", role: "maintenance" });
      calls.push(`${init?.method} ${url} csrf=${(init?.headers as Record<string, string> | undefined)?.["X-IIoT-CSRF"]}`);
      return json({ ...PROPOSAL, status: "approved", result: '{"created": "T-0001"}', question: "", created_at: 0, expires_in_s: 0 });
    });
    withQueries(<ProposalCard proposal={PROPOSAL} />);
    expect(screen.getByText("Needs your approval")).toBeInTheDocument();
    expect(screen.getByText("Motor: Motor 2")).toBeInTheDocument();
    expect(screen.getByText("Parts: 1× BRG-6309-2RS")).toBeInTheDocument();
    expect(calls).toEqual([]);
    await userEvent.click(await screen.findByRole("button", { name: "Approve" }));
    expect(await screen.findByText(/T-0001/)).toBeInTheDocument();
    expect(calls).toEqual(["POST /api/v1/agent/proposals/P-1a2b3c4d/approve csrf=1"]);
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  });
});

describe("ProposalCard for an operator", () => {
  it("shows the proposal but no Approve button", async () => {
    vi.stubGlobal("fetch", async () => json({ username: "olga", role: "operator" }));
    withQueries(<ProposalCard proposal={PROPOSAL} />);
    expect(await screen.findByText(/Waiting for a maintenance engineer/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  });
});

describe("Maintenance", () => {
  it("shows the prescription for a flagged motor with stock status", async () => {
    const now = new Date().toISOString();
    const motor: MotorSummary = {
      device_id: "motor-2",
      values: [{ metric: "vibration", value: 7.9, unit: "mm/s", quality: "good", source_protocol: "modbus", ts: now, age_s: 1 }],
      prediction: { device_id: "motor-2", ts: now, age_s: 3, model_version: "v1", anomaly_score: 0.8, fault_class: "electrical",
        fault_probability: 0.9, severity: "high", severity_level: 0.8, rul_hours: 2, health_score: 30, explanation: "", top_factors: [] },
    };
    vi.stubGlobal("fetch", async (url: string) => {
      if (url.includes("/prescription")) {
        return json({ motor_id: "motor-2", rule_version: "2026-11-29.1", fault: "electrical", urgency: "urgent",
          act_within_hours: 2, actions: ["Lock out and tag out the motor before any work"], downtime_hours: 2, skill: "electrical",
          all_parts_available: false, basis: "electrical predicted.",
          parts: [{ sku: "CON-3P-25", name: "Contactor 3-pole 25 A", qty: 1, in_stock: 0, available: false, lead_time_days: 10 }] });
      }
      if (url.includes("/proposals")) return json([]);
      if (url.includes("/auth/me")) return json({ username: "max", role: "maintenance" });
      if (url.includes("/tickets")) return json([]);
      return json([{ sku: "CON-3P-25", name: "Contactor 3-pole 25 A", stock: 0, lead_time_days: 10 }]);
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><Maintenance motors={[motor]} /></QueryClientProvider>);
    expect(await screen.findByText("Lock out and tag out the motor before any work")).toBeInTheDocument();
    expect(screen.getByText("Urgent")).toBeInTheDocument();
    expect(screen.getByText("order · 10 days")).toBeInTheDocument();
    expect(await screen.findByText("Out of stock")).toBeInTheDocument();
    expect(screen.getByText(/No tickets yet/)).toBeInTheDocument();
  });
});
