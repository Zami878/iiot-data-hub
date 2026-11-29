import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { Quality } from "./Quality";

afterEach(() => vi.unstubAllGlobals());

const record = (id: string, defect: "ok" | "spot") => ({
  id, ts: new Date().toISOString(), source: "camera", verdict: defect === "ok" ? "pass" : "fail", defect,
  confidence: 0.98, bbox: defect === "ok" ? null : [10, 20, 30, 40],
  probabilities: { ok: defect === "ok" ? 0.98 : 0.01, scratch: 0.005, spot: defect === "ok" ? 0.01 : 0.98, crack: 0.005 },
  truth: defect,
});

describe("Quality", () => {
  it("shows the latest part with its defect box, stats and selectable thumbnails", async () => {
    vi.stubGlobal("fetch", async (url: string) => {
      const body = url.includes("/stats")
        ? { inspected: 50, failed: 5, defects: { spot: 3, scratch: 2 }, agreement_with_simulator: 1, window: "last 50 parts", model_version: "vision-v1" }
        : [record("part-000002", "spot"), record("part-000001", "ok")];
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { container } = render(<QueryClientProvider client={client}><Quality /></QueryClientProvider>);
    expect(await screen.findByRole("img", { name: "Part part-000002: Spot" })).toBeInTheDocument();
    expect(container.querySelector(".inspect-box")).not.toBeNull();
    expect(screen.getByText("10.0 %")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "part-000001: pass" }));
    expect(screen.getByRole("img", { name: "Part part-000001: No defect" })).toBeInTheDocument();
    expect(container.querySelector(".inspect-box")).toBeNull();
  });
});
