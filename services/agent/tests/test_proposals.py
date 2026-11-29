"""The approval flow (ADR-014): the model can only propose writes; a person decides."""

import json
import time
from pathlib import Path
from types import SimpleNamespace as Obj
from typing import Any

import pytest
from fastapi.testclient import TestClient

from agent.app import create_app
from agent.config import Settings
from agent.loop import LoopConfig, ProposedAction, ToolSpec, run_chat
from agent.proposals import TTL_S, ProposalStore

TICKET_ARGS = {
    "motor_id": "motor-2",
    "title": "Replace drive-end bearing",
    "description": "...",
    "priority": "urgent",
}


def reply(*blocks: Obj, stop: str = "end_turn") -> Obj:
    usage = Obj(input_tokens=1, output_tokens=1, cache_read_input_tokens=0)
    return Obj(content=list(blocks), stop_reason=stop, usage=usage, model="claude-opus-5-5")


class ScriptedLLM:
    def __init__(self, *responses: Obj) -> None:
        self.responses = list(responses)

    async def create(self, **kwargs: Any) -> Obj:
        return self.responses.pop(0)


class RecordingTools:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def list_tools(self) -> list[ToolSpec]:
        return [
            ToolSpec("get_prescription", "", {"type": "object"}),
            ToolSpec("create_ticket", "", {"type": "object"}),
        ]

    async def call(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        self.calls.append((name, arguments))
        return json.dumps({"created": "T-0001"}), False


def ticket_request() -> list[Obj]:
    return [
        reply(
            Obj(type="tool_use", name="create_ticket", input=TICKET_ARGS, id="tu_1"),
            stop="tool_use",
        ),
        reply(Obj(type="text", text="I proposed a ticket; please approve it.")),
    ]


async def test_a_write_tool_call_becomes_a_proposal_and_is_not_run() -> None:
    tools = RecordingTools()
    recorded: list[tuple[str, dict[str, Any]]] = []

    def propose(tool: str, arguments: dict[str, Any]) -> ProposedAction:
        recorded.append((tool, arguments))
        return ProposedAction("P-0000abcd", tool, arguments)

    config = LoopConfig("claude-opus-5-5", "medium", 1024, 3)
    result = await run_chat(
        ScriptedLLM(*ticket_request()),
        tools,
        {"get_prescription"},
        config,
        [],
        "Open a ticket",
        {"create_ticket"},
        propose,
    )
    assert tools.calls == []  # nothing written
    assert recorded == [("create_ticket", TICKET_ARGS)]
    assert [p.id for p in result.proposals] == ["P-0000abcd"]


def make_client(tmp_path: Path, tools: RecordingTools, *responses: Obj) -> TestClient:
    settings = Settings(
        mcp_token="t", audit_path=tmp_path / "audit.jsonl", ANTHROPIC_API_KEY="sk-test"
    )
    return TestClient(create_app(settings, llm=ScriptedLLM(*responses), tools=tools))


def test_approve_runs_the_exact_call_once_and_is_audited(tmp_path: Path) -> None:
    tools = RecordingTools()
    with make_client(tmp_path, tools, *ticket_request()) as c:
        chat = c.post("/chat", json={"message": "Open a ticket for motor 2"}).json()
        (proposal,) = chat["proposals"]
        assert proposal["tool"] == "create_ticket"
        assert c.get("/proposals").json()[0]["status"] == "pending"
        assert tools.calls == []

        approved = c.post(
            f"/proposals/{proposal['id']}/approve", headers={"X-Authenticated-User": "max"}
        ).json()
        assert approved["status"] == "approved"
        assert tools.calls == [("create_ticket", TICKET_ARGS)]
        assert c.post(f"/proposals/{proposal['id']}/approve").status_code == 409  # double click
        assert len(tools.calls) == 1

    events = [
        json.loads(line).get("event")
        for line in (tmp_path / "audit.jsonl").read_text().splitlines()
    ]
    assert "proposal.proposed" in events and "proposal.approved" in events


def test_reject_never_runs_the_tool(tmp_path: Path) -> None:
    tools = RecordingTools()
    with make_client(tmp_path, tools, *ticket_request()) as c:
        proposal_id = c.post("/chat", json={"message": "Open a ticket"}).json()["proposals"][0][
            "id"
        ]
        assert c.post(f"/proposals/{proposal_id}/reject").json()["status"] == "rejected"
        assert c.post(f"/proposals/{proposal_id}/approve").status_code == 409
        assert c.post("/proposals/P-ffffffff/approve").status_code == 409
    assert tools.calls == []


def test_proposals_expire(monkeypatch: pytest.MonkeyPatch) -> None:
    store = ProposalStore()
    p = store.create("create_ticket", TICKET_ARGS, "q")
    monkeypatch.setattr(time, "time", lambda: p.created_at + TTL_S + 1)
    assert store.list()[0].status == "expired"
