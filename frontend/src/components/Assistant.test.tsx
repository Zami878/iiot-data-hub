import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { Assistant } from "./Assistant";

afterEach(() => vi.unstubAllGlobals());

function stubFetch(status: number, body: unknown) {
  const calls: unknown[] = [];
  vi.stubGlobal("fetch", async (_url: string, init: RequestInit) => {
    calls.push(JSON.parse(String(init.body)));
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  });
  return calls;
}

describe("Assistant", () => {
  it("asks a suggested question and shows the answer with the tools used", async () => {
    const calls = stubFetch(200, {
      request_id: "r1", model: "claude-opus-5-5", stop_reason: "end_turn",
      answer: "Motor 3 is healthy (health 99).",
      tool_calls: [{ name: "get_motor_status", input: { motor_id: "motor-3" }, ok: true, ms: 40 }],
    });
    render(<Assistant />);
    await userEvent.click(screen.getByRole("button", { name: "What is the current status of Motor 3?" }));
    expect(await screen.findByText("Motor 3 is healthy (health 99).")).toBeInTheDocument();
    expect(screen.getByText("Read status · motor-3")).toBeInTheDocument();
    expect(calls).toEqual([{ message: "What is the current status of Motor 3?", history: [] }]);
  });

  it("sends earlier turns as history", async () => {
    const calls = stubFetch(200, { request_id: "r", model: "m", stop_reason: "end_turn", answer: "ok", tool_calls: [] });
    render(<Assistant />);
    const box = screen.getByLabelText("Your question");
    await userEvent.type(box, "first{Enter}");
    await screen.findByText("ok");
    await userEvent.type(box, "second{Enter}");
    await screen.findAllByText("ok");
    expect(calls[1]).toEqual({ message: "second", history: [{ role: "user", text: "first" }, { role: "assistant", text: "ok" }] });
  });

  it("explains how to configure the assistant when no key is set", async () => {
    stubFetch(503, { detail: "The assistant is not configured (no ANTHROPIC_API_KEY or GEMINI_API_KEY)." });
    render(<Assistant />);
    await userEvent.type(screen.getByLabelText("Your question"), "hello{Enter}");
    expect(await screen.findByText(/Add ANTHROPIC_API_KEY \(or GEMINI_API_KEY\) to \.env/)).toBeInTheDocument();
  });
});
