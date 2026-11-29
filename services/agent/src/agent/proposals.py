"""Proposals: write actions the model asked for, waiting for a person's decision (ADR-014).

The agent never runs a write tool on the model's say-so. It stores the exact call here; a person
approves or rejects it in the dashboard; only `approve` runs it, unchanged. Proposals expire after
30 minutes so stale advice can't be approved later by accident. In-memory: a restart drops pending
proposals (the audit log keeps the record).
"""

import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Literal

ProposalStatus = Literal["pending", "approved", "rejected", "expired", "failed"]
TTL_S = 30 * 60


@dataclass
class Proposal:
    id: str
    tool: str
    arguments: dict[str, Any]
    question: str
    created_at: float = field(default_factory=time.time)
    status: ProposalStatus = "pending"
    result: str | None = None

    def view(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "tool": self.tool,
            "arguments": self.arguments,
            "question": self.question,
            "status": self.status,
            "result": self.result,
            "created_at": self.created_at,
            "expires_in_s": max(0, int(self.created_at + TTL_S - time.time()))
            if self.status == "pending"
            else 0,
        }


class ProposalError(ValueError):
    pass


class ProposalStore:
    def __init__(self, max_items: int = 200) -> None:
        self._items: dict[str, Proposal] = {}
        self._max = max_items

    def create(self, tool: str, arguments: dict[str, Any], question: str) -> Proposal:
        proposal = Proposal(f"P-{secrets.token_hex(4)}", tool, dict(arguments), question[:300])
        self._items[proposal.id] = proposal
        while len(self._items) > self._max:  # forget the oldest
            self._items.pop(next(iter(self._items)))
        return proposal

    def _expire(self) -> None:
        now = time.time()
        for p in self._items.values():
            if p.status == "pending" and now - p.created_at > TTL_S:
                p.status = "expired"

    def list(self) -> list[Proposal]:
        self._expire()
        return sorted(self._items.values(), key=lambda p: (p.status != "pending", -p.created_at))

    def take_pending(self, proposal_id: str) -> Proposal:
        """Return a pending proposal for a decision, or raise if it can't be decided."""
        self._expire()
        proposal = self._items.get(proposal_id)
        if proposal is None:
            raise ProposalError(f"no proposal {proposal_id}")
        if proposal.status != "pending":
            raise ProposalError(f"{proposal_id} is {proposal.status}, not pending")
        return proposal
