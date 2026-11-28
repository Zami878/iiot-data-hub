# ADR-013: Claude Opus 5.5 via the Messages API, our own MCP server and agent loop

Status: accepted
Date: 2026-11-29
Decision owner: project owner chose the model (Claude Opus 5.5); Claude proposed the architecture
Guide refs: D11, section 5.1 (LLM and agent security), M3 in ADR-008

## Context

M3 adds a maintenance assistant: people ask in plain language ("What is the status of Motor 3?",
"Why was Motor 2 flagged and what should I do?") and the assistant answers from live plant data by
calling tools. The guide requires an MCP server exposing tools with explicit permission levels,
least privilege, untrusted handling of tool output, an audit trail, cost and rate limits, and
"the LLM explains and proposes, rules decide". This laptop has no GPU (local models would run on CPU only).

Concepts:
- **MCP (Model Context Protocol)** is a standard way to expose tools to an AI model: a server lists
  tools with typed inputs, a client calls them. Any MCP-capable agent can then use our plant tools.
- **Agent loop**: send the question and tool list to the model; if it asks for a tool, run it and
  send the result back; repeat until it answers. We cap the number of rounds.
- **Prompt injection**: text inside data (a tool result, a device name) that tries to give the model
  instructions. We treat every tool result as data, never as instructions.

## Options considered

| Label | Model | Pros | Cons |
|---|---|---|---|
| Best-quality | Claude Fable 5.2 | Most capable model | About 2x Opus price; more than a chat assistant needs |
| **Balanced (chosen by owner)** | **Claude Opus 5.5** (`claude-opus-5-5`) | Strong tool use and explanations; 1M context; about $0.05–0.15 per question before caching | Needs an API key, internet and a small budget |
| Simplest/cheapest | Claude Haiku 5.5, or a local model via Ollama | Haiku: about 1/40 of the cost. Ollama: free, offline | Haiku: weaker reasoning on "why/what should I do". Ollama on this CPU: slow, unreliable tool choice |

Hosting the loop:
- **Managed Agents** (Anthropic hosts the loop and a sandbox) is the default for agents in Anthropic's
  guidance, but our tools sit inside the local Docker network and the guide requires our own MCP server,
  permission policy and audit log. **Chosen: the Messages API with our own loop** in an `agent` service.

## Decision

- **Model:** `claude-opus-5-5`, effort `medium` (set explicitly; it is this model's default), adaptive
  thinking (always on for this model), `max_tokens` 4096 per call, prompt caching on the system prompt
  and tool list. Server-side **refusal fallbacks** (`fallbacks: "default"`, beta
  `server-side-fallback-2026-07-01`) so a safety decline is retried on another model in the same call.
  Forced tool choice is not available on this model; the system prompt steers tool use instead.
- **`mcp-server` service** (MCP Python SDK 2.3, streamable HTTP, bearer token, internal network only):
  read-only tools `list_motors`, `get_motor_status`, `get_trend`, `get_model_info`, each annotated
  read-only and validating its inputs; they call the API gateway / ML service, never the database.
- **`agent` service**: `POST /chat`. Our own loop with:
  - an allowlist of tools by permission level (only `read` in M3; write tools arrive in M4 behind approval);
  - at most 6 tool rounds;
  - tool results wrapped and labelled as untrusted data;
  - input limits (2,000 characters, 10 history turns);
  - a per-process rate limit;
  - an audit record per chat (question, tool calls with inputs, outcome, tokens, latency) with secrets
    and e-mail-like strings redacted.
  - Without `ANTHROPIC_API_KEY` the service runs but answers 503 "assistant not configured".
- **Gateway:** `POST /api/v1/agent/chat` forwards to the agent service.
- **Dashboard:** an Assistant view showing each answer with the tools it used.
- **Evals:** a fixed question set with expected tool calls (`tests/llm_evals`). It costs money, so it is
  opt-in (`make eval-llm`), not run in CI without a key.

## When to revisit

- Cost or latency matter more than answer quality: switch the model ID to Claude Haiku 5.5 or Sonnet 5.5
  (one setting) and re-run the eval set to see what changes.
- Data must stay on-premises: a local model behind the same agent loop (the MCP tools are unchanged).
- Many concurrent users or long-running autonomous tasks: reconsider Managed Agents.

## Consequences

- Good: plant tools are reusable by any MCP client; every model action is bounded, permissioned and audited.
- Bad: answers need internet and an API key; the eval set must be re-run when the model or prompt changes.

## References

- Anthropic Messages API / tool use / refusal fallbacks (Claude API reference bundled with Claude Code, 2026-11)
- MCP Python SDK 2.3.0 on PyPI (MIT): https://pypi.org/project/mcp/
- anthropic 2.14.0 on PyPI (Apache-2.0): https://pypi.org/project/anthropic/
- MCP v2 migration guide: https://py.sdk.modelcontextprotocol.io/v2/migration/
