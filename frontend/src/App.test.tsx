import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { App } from "./App";
import type { Overview } from "./lib/api";

const now = new Date().toISOString();
const values = (vib: number, protocol: "mqtt" | "modbus") =>
  (["temperature", "vibration", "current", "speed", "load"] as const).map((metric) => ({
    metric, value: metric === "vibration" ? vib : 50, unit: "x", quality: "good" as const, source_protocol: protocol, ts: now, age_s: 1.2,
  }));

const overview: Overview = {
  motors: [
    { device_id: "motor-1", values: values(1.5, "mqtt"), prediction: {
      device_id: "motor-1", ts: now, age_s: 4, model_version: "v1", anomaly_score: 0.05, fault_class: "none", fault_probability: 0.97,
      severity: "none", severity_level: 0, rul_hours: null, health_score: 96, explanation: "No fault", top_factors: [] } },
    { device_id: "motor-2", values: values(7.9, "modbus"), prediction: {
      device_id: "motor-2", ts: now, age_s: 4, model_version: "v1", anomaly_score: 0.8, fault_class: "bearing_wear", fault_probability: 0.99,
      severity: "high", severity_level: 0.8, rul_hours: 0.5, health_score: 33, explanation: "Bearing wear",
      top_factors: [{ feature: "vibration_max", label: "Vibration maximum", value: 8.09, impact: 4.06 }] } },
  ],
};

function renderApp(fetchImpl: typeof fetch) {
  vi.stubGlobal("fetch", fetchImpl);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><App /></QueryClientProvider>);
}

const okFetch: typeof fetch = async (input) => {
  const url = String(input);
  if (url.includes("/auth/me")) {
    return new Response(JSON.stringify({ username: "max", role: "maintenance" }), { status: 200, headers: { "Content-Type": "application/json" } });
  }
  const body = url.includes("/overview") ? overview : { device_id: "motor-2", metric: "vibration", minutes: 15, bin_s: 5, points: [] };
  return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
};

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe("App", () => {
  it("puts the motor that needs attention first and selects it", async () => {
    renderApp(okFetch);
    const table = await screen.findByRole("table", { name: "" });
    const rows = within(table).getAllByRole("row");
    expect(rows[1]).toHaveTextContent("Motor 2");
    expect(rows[1]).toHaveTextContent("Act now");
    expect(rows[1]).toHaveTextContent("30 min");
    expect(screen.getByText("Bearing wear")).toBeInTheDocument();
    expect(screen.getByText(/Vibration maximum/)).toBeInTheDocument();
  });

  it("switches the detail panel when another motor is selected", async () => {
    renderApp(okFetch);
    await userEvent.click(await screen.findByRole("button", { name: /Motor 1/ }));
    expect(screen.getByText("No fault detected")).toBeInTheDocument();
  });

  it("toggles dark mode and remembers it", async () => {
    renderApp(okFetch);
    await userEvent.click(await screen.findByRole("button", { name: /Switch to dark mode/ }));
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(localStorage.getItem("iiot-theme")).toBe("dark");
  });

  it("explains what to do when the API is down", async () => {
    renderApp(async () => new Response("down", { status: 503 }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/not reachable/);
  });

  it("asks to sign in when there is no session, then shows the dashboard", async () => {
    let signedIn = false;
    const posts: string[] = [];
    renderApp(async (input, init) => {
      const url = String(input);
      if (url.includes("/auth/login")) {
        posts.push(String(init?.body));
        signedIn = true;
        return new Response(JSON.stringify({ username: "olga", role: "operator" }), { status: 200, headers: { "Content-Type": "application/json" } });
      }
      if (!signedIn) return new Response(JSON.stringify({ detail: "Please sign in." }), { status: 401 });
      if (url.includes("/auth/me")) {
        return new Response(JSON.stringify({ username: "olga", role: "operator" }), { status: 200, headers: { "Content-Type": "application/json" } });
      }
      return okFetch(input, init);
    });
    await userEvent.type(await screen.findByLabelText("Username"), "olga");
    await userEvent.type(screen.getByLabelText("Password"), "secret");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("olga")).toBeInTheDocument();
    expect(posts).toEqual([JSON.stringify({ username: "olga", password: "secret" })]);
  });
});
