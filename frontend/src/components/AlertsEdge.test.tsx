import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";

import type { MotorSummary } from "../lib/api";
import { Alerts } from "./Alerts";
import { Edge } from "./Edge";

afterEach(() => vi.unstubAllGlobals());

const json = (body: unknown) => new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });

function withQueries(ui: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

const NOW = Date.parse("2026-12-17T12:00:00Z");

describe("Alerts", () => {
  it("lists active and cleared episodes with severity and duration", async () => {
    vi.stubGlobal("fetch", async () => json([
      { device_id: "motor-2", fault_class: "bearing_wear", peak_severity: "high", min_health: 12.4,
        started: "2026-12-17T11:50:00Z", last_seen: "2026-12-17T11:59:55Z", ongoing: true, predictions: 60 },
      { device_id: "motor-1", fault_class: "overheating", peak_severity: "medium", min_health: 61,
        started: "2026-12-17T09:00:00Z", last_seen: "2026-12-17T09:30:00Z", ongoing: false, predictions: 180 },
    ]));
    withQueries(<Alerts now={NOW} />);
    const [, active, cleared] = (await screen.findAllByRole("row")) as HTMLElement[];
    expect(within(active as HTMLElement).getByText("Active")).toBeInTheDocument();
    expect(within(active as HTMLElement).getByText("Bearing wear")).toBeInTheDocument();
    expect(within(active as HTMLElement).getByText("10 min so far")).toBeInTheDocument();
    expect(within(cleared as HTMLElement).getByText("Cleared")).toBeInTheDocument();
    expect(within(cleared as HTMLElement).getByText("30 min")).toBeInTheDocument();
    expect(screen.getByText("2 motors affected")).toBeInTheDocument();
  });

  it("says so when nothing happened", async () => {
    vi.stubGlobal("fetch", async () => json([]));
    withQueries(<Alerts now={NOW} />);
    expect(await screen.findByText(/No faults detected in this period/)).toBeInTheDocument();
  });
});

const motor = (id: string, protocol: "mqtt" | "modbus", age: number): MotorSummary => ({
  device_id: id,
  prediction: null,
  values: [{ metric: "load", value: 50, unit: "percent", quality: "good", source_protocol: protocol, ts: "", age_s: age }],
});

describe("Edge", () => {
  it("shows how each motor connects and the ingest counters", async () => {
    vi.stubGlobal("fetch", async () => json({
      device_layer: { written: 1234, pending: 0, dropped: 0, rejected: 2, republished_batches: 10, clock_corrected: 5,
        clock_skewed_devices: ["motor-2"], republish_dropped: 0, modbus_poll_errors: 0, last_write_ok: true,
        devices_online: { "motor-2": false } },
      feature_service: null,
    }));
    withQueries(<Edge motors={[motor("motor-1", "mqtt", 0.5), motor("motor-2", "modbus", 30)]} />);
    expect(await screen.findByText("Writing to InfluxDB")).toBeInTheDocument();
    expect(screen.getByText("Publishing")).toBeInTheDocument(); // MQTT pushes
    expect(screen.getByText("Reconnecting")).toBeInTheDocument(); // Modbus poll failing
    expect(screen.getByText("Corrected")).toBeInTheDocument();
    expect(screen.getByText("1,234")).toBeInTheDocument();
    expect(screen.getByText("Not reachable")).toBeInTheDocument(); // feature service down
  });
});
