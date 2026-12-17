"""Agent service: POST /chat runs one bounded, audited conversation turn (ADR-013)."""

import logging
import re
import time
import uuid
from typing import Annotated, Literal

import anthropic
from fastapi import FastAPI, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, StringConstraints

from agent import audit
from agent.claude import ClaudeClient
from agent.config import Settings
from agent.gemini import GeminiClient, ModelUnavailableError
from agent.loop import ChatResult, LoopConfig, ModelClient, ProposedAction, ToolExecutor, run_chat
from agent.mcp_tools import McpTools
from agent.policy import (
    MAX_HISTORY_TURNS,
    MAX_MESSAGE_CHARS,
    DailyBudget,
    RateLimiter,
    allowed_tools,
)
from agent.proposals import ProposalError, ProposalStore
from mcp_server.tools import PERMISSIONS

log = logging.getLogger("agent")

Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_MESSAGE_CHARS)
]


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    text: Annotated[str, StringConstraints(max_length=8000)]


class ChatRequest(BaseModel):
    message: Text
    history: list[Turn] = Field(default_factory=list, max_length=MAX_HISTORY_TURNS)


class ToolCallView(BaseModel):
    name: str
    input: dict[str, object]
    ok: bool
    ms: int


class ProposalView(BaseModel):
    id: str
    tool: str
    arguments: dict[str, object]


class ChatResponse(BaseModel):
    request_id: str
    answer: str
    tool_calls: list[ToolCallView]
    proposals: list[ProposalView]
    model: str
    stop_reason: str


def create_app(
    settings: Settings, llm: ModelClient | None = None, tools: ToolExecutor | None = None
) -> FastAPI:
    if llm is None and settings.anthropic_api_key is not None:
        llm = ClaudeClient(settings.anthropic_api_key.get_secret_value())
    elif llm is None and settings.gemini_api_key is not None:
        llm = GeminiClient(settings.gemini_api_key.get_secret_value(), settings.gemini_model)
    log.info("assistant model", extra={"provider": type(llm).__name__ if llm else "none"})
    executor: ToolExecutor = tools or McpTools(
        settings.mcp_url, settings.mcp_token.get_secret_value()
    )
    allowed = allowed_tools(PERMISSIONS, settings.allowed_permissions)
    proposable = allowed_tools(PERMISSIONS, settings.proposal_permissions) - allowed
    store = ProposalStore()
    limiter = RateLimiter(settings.max_chats_per_minute)
    budget = DailyBudget(settings.max_chats_per_day, settings.budget_path)
    loop_config = LoopConfig(
        settings.model, settings.effort, settings.max_tokens, settings.max_tool_rounds
    )

    app = FastAPI(title="Maintenance assistant")
    app.state.llm = llm  # which model client answers (visible to tests and debugging)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    async def readyz(response: Response) -> dict[str, bool]:
        reachable = await executor.reachable() if isinstance(executor, McpTools) else True
        if not reachable:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"tools_reachable": reachable, "llm_configured": llm is not None}

    @app.post("/chat")
    async def chat(request: ChatRequest) -> ChatResponse:
        request_id = uuid.uuid4().hex[:12]
        started = time.perf_counter()

        def finish(outcome: str, result: ChatResult | None = None) -> None:
            entry = audit.record(
                request_id,
                request.message,
                result,
                outcome,
                int((time.perf_counter() - started) * 1000),
            )
            audit.write(entry, settings.audit_path)

        if llm is None:
            finish("not_configured")
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "The assistant is not configured (no ANTHROPIC_API_KEY or GEMINI_API_KEY).",
            )
        if not limiter.allow():
            finish("rate_limited")
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS, "Too many questions; please wait a minute."
            )
        if not budget.allow():
            finish("daily_cap")
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "The assistant has answered its maximum number of questions for today. "
                "It will be available again after midnight UTC.",
            )
        try:

            def propose(tool: str, arguments: dict[str, object]) -> ProposedAction:
                p = store.create(tool, arguments, request.message)
                audit.write(audit.decision(p.view(), "proposed", request_id), settings.audit_path)
                return ProposedAction(p.id, p.tool, p.arguments)

            result = await run_chat(
                llm,
                executor,
                allowed,
                loop_config,
                [t.model_dump() for t in request.history],
                request.message,
                proposable,
                propose,
            )
        except anthropic.APIStatusError as exc:
            log.warning(
                "model call failed", extra={"status": exc.status_code, "request_id": request_id}
            )
            budget.release()
            finish(f"model_error_{exc.status_code}")
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY, "The language model is unavailable right now."
            ) from exc
        except ModelUnavailableError as exc:
            log.warning(
                "model call failed",
                extra={"status": exc.status_code, "error": str(exc), "request_id": request_id},
            )
            budget.release()
            finish(f"model_error_{exc.status_code or 'unreachable'}")
            if exc.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
                raise HTTPException(
                    status.HTTP_429_TOO_MANY_REQUESTS,
                    "The language model is busy (rate limit). Please wait a minute and ask again.",
                ) from exc
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY, "The language model is unavailable right now."
            ) from exc
        except anthropic.APIConnectionError as exc:
            log.warning(
                "model unreachable",
                extra={"error": repr(exc), "cause": repr(exc.__cause__), "request_id": request_id},
            )
            budget.release()
            finish("model_unreachable")
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY, "The language model could not be reached."
            ) from exc
        finish("answered", result)
        return ChatResponse(
            request_id=request_id,
            answer=result.answer,
            tool_calls=[
                ToolCallView(name=c.name, input=c.input, ok=c.ok, ms=c.ms)
                for c in result.tool_calls
            ],
            proposals=[
                ProposalView(id=p.id, tool=p.tool, arguments=p.arguments) for p in result.proposals
            ],
            model=result.model,
            stop_reason=result.stop_reason,
        )

    @app.get("/proposals")
    async def list_proposals() -> list[dict[str, object]]:
        return [p.view() for p in store.list()]

    def approver(request: Request) -> str:
        """Who decided: the gateway forwards the signed-in user (ADR-016); the agent is internal."""
        name = request.headers.get("x-authenticated-user", "")
        return (
            name if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", name) else "unknown (no signed-in user)"
        )

    @app.post("/proposals/{proposal_id}/approve")
    async def approve(proposal_id: str, request: Request) -> dict[str, object]:
        """Run the proposed write exactly as recorded. The decision and outcome are audited."""
        try:
            proposal = store.take_pending(proposal_id)
        except ProposalError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
        proposal.status = "approved"  # claimed before the call: a double click can't run it twice
        text, is_error = await executor.call(proposal.tool, proposal.arguments)
        proposal.result = text[:2000]
        if is_error:
            proposal.status = "failed"
        audit.write(
            audit.decision(proposal.view(), proposal.status, None, approver(request)),
            settings.audit_path,
        )
        return proposal.view()

    @app.post("/proposals/{proposal_id}/reject")
    async def reject(proposal_id: str, request: Request) -> dict[str, object]:
        try:
            proposal = store.take_pending(proposal_id)
        except ProposalError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
        proposal.status = "rejected"
        audit.write(
            audit.decision(proposal.view(), "rejected", None, approver(request)),
            settings.audit_path,
        )
        return proposal.view()

    return app
