import asyncio
import re
from typing import Literal, TypedDict
from uuid import UUID, uuid4
from weakref import WeakValueDictionary

from fastapi import APIRouter, HTTPException, Request, Response
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from app.auth import CurrentUser
from app.dependencies import ChatServiceDependency
from app.schemas import Citation, WebCitation
from app.tracing import record

router = APIRouter(prefix="/api/threads/{thread_id}/brief", tags=["briefs"])
locks: WeakValueDictionary[UUID, asyncio.Lock] = WeakValueDictionary()


class Brief(BaseModel):
    id: UUID
    status: Literal["pending", "approved", "rejected"]
    text: str
    citations: list[Citation]


class Decision(BaseModel):
    id: UUID
    action: Literal["approve", "reject"]
    text: str = Field(default="", max_length=50000)


class ReviewState(TypedDict):
    brief: dict


def build_review_graph(checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    def review(state: ReviewState) -> ReviewState:
        # This node runs again on resume. Keep it free of external writes.
        decision = Decision.model_validate(interrupt(state["brief"]["id"]))
        brief = state["brief"].copy()
        if decision.action == "approve":
            brief.update(status="approved", text=decision.text.strip())
        else:
            brief.update(status="rejected")
        return {"brief": brief}

    graph = StateGraph(ReviewState)  # ty: ignore[invalid-argument-type]
    graph.add_node("review", review)
    graph.add_edge(START, "review")
    graph.add_edge("review", END)
    return graph.compile(checkpointer=checkpointer)


def config(thread_id: UUID) -> RunnableConfig:
    return {"configurable": {"thread_id": f"brief:{thread_id}"}}


async def current(request: Request, thread_id: UUID) -> Brief | None:
    snapshot = await request.app.state.review.aget_state(config(thread_id))
    value = snapshot.values.get("brief")
    return Brief.model_validate(value) if value else None


@router.get("")
async def read_brief(
    thread_id: UUID, request: Request, user: CurrentUser, service: ChatServiceDependency
) -> Brief | None:
    await service.require_owned(thread_id, user.id)
    return await current(request, thread_id)


@router.post("")
async def draft_brief(
    thread_id: UUID, request: Request, user: CurrentUser, service: ChatServiceDependency
) -> Brief:
    async with locks.setdefault(thread_id, asyncio.Lock()):
        messages = await service.get_messages(thread_id, user.id)
        previous = await current(request, thread_id)
        if previous and previous.status != "rejected":
            raise HTTPException(409, "This session already has a brief.")
        answer = next((m for m in reversed(messages) if m.get("citations")), None)
        if not answer:
            raise HTTPException(422, "Ask a question with sources first.")
        text = (
            f"## Findings\n\n{answer['content']}\n\n## Limitations\n\n"
            "This brief covers only the cited passages. Other evidence may exist."
        )
        brief = Brief.model_validate(
            {
                "id": uuid4(),
                "status": "pending",
                "text": text,
                "citations": answer["citations"],
            }
        )
        await request.app.state.review.ainvoke(
            {"brief": brief.model_dump(mode="json")}, config(thread_id)
        )
        record(status="pending", citations=len(brief.citations))
        return brief


@router.post("/decision")
async def decide(
    thread_id: UUID,
    body: Decision,
    request: Request,
    user: CurrentUser,
    service: ChatServiceDependency,
) -> Brief:
    await service.require_owned(thread_id, user.id)
    async with locks.setdefault(thread_id, asyncio.Lock()):
        brief = await current(request, thread_id)
        if not brief or brief.id != body.id or brief.status != "pending":
            raise HTTPException(409, "Review changed. Reload this session.")
        if body.action == "approve":
            refs = set(re.findall(r"\[(\d+)\]", body.text))
            if refs != {str(c.number) for c in brief.citations}:
                raise HTTPException(422, "Keep the original numbered citations.")
        result = await request.app.state.review.ainvoke(
            Command(resume=body.model_dump(mode="json")), config(thread_id)
        )
        reviewed = Brief.model_validate(result["brief"])
        record(status=reviewed.status)
        return reviewed


@router.get("/export")
async def export_brief(
    thread_id: UUID, request: Request, user: CurrentUser, service: ChatServiceDependency
) -> Response:
    brief = await read_brief(thread_id, request, user, service)
    if not brief or brief.status != "approved":
        raise HTTPException(409, "Approve the brief before exporting.")
    lines = ["# Research brief", "", brief.text, "", "## References", ""]
    for c in brief.citations:
        label = (
            f"{c.title} <{c.url}>"
            if isinstance(c, WebCitation)
            else f"{c.filename}, page {c.page_number}, passage {c.chunk_index + 1}"
        )
        lines.append(f"- [{c.number}] {label}")
    return Response(
        "\n".join(lines) + "\n",
        media_type="text/markdown",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": 'attachment; filename="brief.md"',
        },
    )
