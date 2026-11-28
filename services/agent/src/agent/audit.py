"""Audit trail: one record per chat (guide section 5.1). Secrets and e-mails are redacted.

Records go to the structured log and, if configured, to a JSON-lines file (append-only).
"""

import json
import logging
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent.loop import ChatResult
from agent.policy import redact

log = logging.getLogger("agent.audit")


def record(
    request_id: str, question: str, result: ChatResult | None, outcome: str, latency_ms: int
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
        "request_id": request_id,
        "outcome": outcome,
        "question": redact(question)[:500],
        "latency_ms": latency_ms,
    }
    if result is not None:
        entry |= {
            "model": result.model,
            "stop_reason": result.stop_reason,
            "rounds": result.rounds,
            "tool_calls": [
                {**asdict(c), "input": json.loads(redact(json.dumps(c.input, default=str)))}
                for c in result.tool_calls
            ],
            "input_tokens": result.input_tokens,
            "output_tokens": result.output_tokens,
            "cache_read_tokens": result.cache_read_tokens,
            "answer_chars": len(result.answer),
        }
    return entry


def decision(proposal: dict[str, Any], event: str, request_id: str | None) -> dict[str, Any]:
    """A proposal was made, approved, rejected or failed. No user identity until login (M6)."""
    return {
        "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
        "event": f"proposal.{event}",
        "request_id": request_id,
        "proposal_id": proposal["id"],
        "tool": proposal["tool"],
        "arguments": json.loads(redact(json.dumps(proposal["arguments"], default=str))),
        "result": redact(proposal["result"])[:500] if proposal.get("result") else None,
        "decided_by": "assistant" if event == "proposed" else "dashboard user (no login yet)",
    }


def write(entry: dict[str, Any], path: Path | None) -> None:
    log.info("agent chat", extra={"audit": entry})
    if path is not None:
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, default=str) + "\n")
