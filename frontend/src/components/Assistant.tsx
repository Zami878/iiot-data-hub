import { useEffect, useRef, useState, type FormEvent } from "react";

import { ApiError, askAssistant, type ChatTurn, type ProposalSummary, type ToolCall } from "../lib/api";
import { ProposalCard } from "./ProposalCard";

const SUGGESTIONS = [
  "What is the current status of Motor 3?",
  "Show me the vibration trend for Motor 2 over the last hour.",
  "Which motor needs attention, and why? What should I do?",
];

const TOOL_LABEL: Record<string, string> = {
  list_motors: "Listed motors",
  get_motor_status: "Read status",
  get_trend: "Read trend",
  get_model_info: "Read model info",
  get_prescription: "Read prescription",
  check_parts: "Checked parts",
  list_tickets: "Read tickets",
  create_ticket: "Proposed a ticket",
  schedule_maintenance: "Proposed a schedule",
};

interface Message extends ChatTurn {
  tools?: ToolCall[];
  proposals?: ProposalSummary[];
  error?: boolean;
}

function describe(call: ToolCall): string {
  const label = TOOL_LABEL[call.name] ?? call.name;
  const motor = typeof call.input.motor_id === "string" ? ` · ${call.input.motor_id}` : "";
  const metric = typeof call.input.metric === "string" ? ` · ${call.input.metric}` : "";
  return `${label}${motor}${metric}`;
}

export function Assistant() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: "end" });
  }, [messages, busy]);

  async function send(text: string) {
    const question = text.trim();
    if (!question || busy) return;
    const history: ChatTurn[] = messages
      .filter((m) => !m.error)
      .slice(-10)
      .map(({ role, text: t }) => ({ role, text: t }));
    setMessages((m) => [...m, { role: "user", text: question }]);
    setDraft("");
    setBusy(true);
    try {
      const reply = await askAssistant(question, history);
      setMessages((m) => [
        ...m,
        { role: "assistant", text: reply.answer, tools: reply.tool_calls, proposals: reply.proposals ?? [] },
      ]);
    } catch (err) {
      const detail = err instanceof ApiError ? err.message : "The assistant could not be reached.";
      const hint = err instanceof ApiError && err.status === 503 && detail.includes("not configured")
        ? " Add ANTHROPIC_API_KEY (or GEMINI_API_KEY) to .env, then run make up."
        : "";
      setMessages((m) => [...m, { role: "assistant", text: detail + hint, error: true }]);
    } finally {
      setBusy(false);
    }
  }

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    void send(draft);
  };

  return (
    <section className="card assistant" aria-labelledby="assistant-heading">
      <div className="card-head">
        <h2 id="assistant-heading">Maintenance assistant</h2>
        <span className="muted" style={{ fontSize: 12 }}>Reads live data · changes need your approval</span>
      </div>

      <div className="chat-log" role="log" aria-live="polite" aria-busy={busy}>
        {messages.length === 0 && (
          <div className="chat-empty">
            <p className="muted">Ask about the motors on Line A. Answers come from live data.</p>
            <div className="suggestions">
              {SUGGESTIONS.map((s) => (
                <button key={s} type="button" className="btn" onClick={() => void send(s)}>{s}</button>
              ))}
            </div>
          </div>
        )}
        {messages.map((m, i) => (
          <div key={i} className="chat-msg" data-role={m.role} data-error={m.error ? "true" : undefined}>
            <span className="sr-only">{m.role === "user" ? "You said:" : "Assistant:"}</span>
            <div className="chat-bubble">{m.text}</div>
            {m.tools && m.tools.length > 0 && (
              <ul className="tool-chips" aria-label="Data the assistant looked up">
                {m.tools.map((t, j) => (
                  <li key={j} className="tool-chip" data-ok={t.ok}>{describe(t)}</li>
                ))}
              </ul>
            )}
            {m.proposals?.map((p) => <ProposalCard key={p.id} proposal={p} />)}
          </div>
        ))}
        {busy && <div className="chat-msg" data-role="assistant"><div className="chat-bubble muted">Looking at the plant data…</div></div>}
        <div ref={endRef} />
      </div>

      <form className="chat-form" onSubmit={onSubmit}>
        <label htmlFor="chat-input" className="sr-only">Your question</label>
        <textarea
          id="chat-input"
          value={draft}
          maxLength={2000}
          rows={2}
          placeholder="e.g. Why is Motor 2 flagged?"
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void send(draft);
            }
          }}
        />
        <button type="submit" className="btn btn-primary" disabled={busy || !draft.trim()}>Ask</button>
      </form>
    </section>
  );
}
