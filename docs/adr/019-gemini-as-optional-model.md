# ADR-019: Gemini as an optional second model for the assistant

Status: accepted
Date: 2026-12-17
Decision owner: project owner (has a Gemini key; wants a demo that costs nothing to run)
Guide refs: D11, section 5.6 ("agent resource budget"); extends ADR-013

## Context

The assistant (ADR-013) calls Claude through the Anthropic API, which is prepaid: someone has to
buy credit before the first question. For a demo, a reviewer's own run or a hosted site, that is
a barrier. Google's Gemini API has a free tier (rate-limited, no billing needed). The rest of the
assistant (MCP tools, allowlist, untrusted tool output, approval flow, audit log, rate limit,
daily cap) does not depend on which model answers.

## Options considered

| | What | Pros | Cons |
|---|---|---|---|
| **Best quality** | An LLM gateway library (for example LiteLLM) in front of every provider | Many providers, one API | New dependency with a large surface; another abstraction to learn and trust |
| **Balanced (chosen)** | A small adapter (`agent/gemini.py`) that translates Claude's message format to Gemini's REST API and back | No new dependency (uses `httpx`); the loop and all guardrails are unchanged; easy to read and test | Two formats to keep in step; Gemini-specific features unused |
| **Simplest** | Keep Claude only; the demo shows "not configured" without credit | No work | The agentic part can't be demonstrated without paying |

## Decision

Add `GeminiClient`. Provider choice is by key: `ANTHROPIC_API_KEY` if set (Claude stays the
default), otherwise `GEMINI_API_KEY`. The model is `AGENT_GEMINI_MODEL`
(default `gemini-flash-latest`, Google's alias for its current Flash model).

How the formats map: system prompt → `systemInstruction`; tools (JSON Schema) →
`functionDeclarations` with `parametersJsonSchema`; `functionCall` parts → `tool_use` blocks;
`tool_result` blocks → `functionResponse` parts. Gemini's own reply parts are sent back
unchanged, because newer models attach a "thought signature" to function calls and reject a
history without it. The key goes in the `x-goog-api-key` header, never in the URL.
429/500/503 are retried twice with backoff.

## Why this, and not the alternatives

A gateway library would be the right call with several providers in production; for one optional
provider it adds more than it saves. Keeping Claude only would leave a third of the brief
(agentic intelligence) unshowable without a credit card.

## When to revisit

- A third provider, or a need for streaming or provider-specific features: consider a gateway.
- Free-tier terms change (limits, or use of prompts for training): our data is simulated, but
  re-check before any real plant data reaches a free tier.

## Consequences

- Good: the full demo runs at no cost; tests cover the translation with a fake Gemini server.
- Bad: answer quality and tool-use reliability differ between models; the LLM evals
  (`make eval-llm`) were written for Claude and should be run against both.
- Follow-up: run the evals with Gemini once a key is available.

## References

- Gemini API, function calling: https://ai.google.dev/gemini-api/docs/function-calling
- Gemini API, rate limits and free tier: https://ai.google.dev/gemini-api/docs/rate-limits
- Gemini API, thought signatures: https://ai.google.dev/gemini-api/docs/thought-signatures
