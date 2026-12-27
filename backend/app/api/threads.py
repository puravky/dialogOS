import logging
from collections.abc import AsyncIterable
from dataclasses import replace
from typing import Annotated, assert_never
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.sse import EventSourceResponse, ServerSentEvent

from app.api.documents import storage_client
from app.auth import CurrentUser
from app.budget import question_fits
from app.dependencies import ChatServiceDependency
from app.llm import ModelLimited
from app.repositories import ChatSessionRepository
from app.schemas import (
    ChatMessageResponse,
    ChatSessionResponse,
    MessageCreate,
    RenameSession,
    StreamDoneEvent,
    StreamErrorEvent,
    StreamStatusEvent,
    StreamTokenEvent,
)
from app.services import (
    Finalizing,
    PreparedMessage,
    StreamCompleted,
    TokenChunk,
)
from app.tracing import failed

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/threads", tags=["threads"])


@router.get("")
async def list_threads(
    user: CurrentUser,
    service: ChatServiceDependency,
) -> list[ChatSessionResponse]:
    sessions = await service.list_threads(user.id)
    return [
        ChatSessionResponse.model_validate(session, from_attributes=True)
        for session in sessions
    ]


@router.get("/{thread_id}/messages")
async def get_messages(
    thread_id: UUID,
    user: CurrentUser,
    service: ChatServiceDependency,
) -> list[ChatMessageResponse]:
    messages = await service.get_messages(thread_id, user.id)
    return [ChatMessageResponse.model_validate(message) for message in messages]


async def prepare_message(
    request: Request,
    thread_id: UUID,
    body: MessageCreate,
    user: CurrentUser,
    service: ChatServiceDependency,
) -> PreparedMessage:
    budget = request.app.state.settings.input_tokens
    if not await run_in_threadpool(question_fits, body.content, budget):
        raise HTTPException(413, "Shorten this question or attach the text as a PDF.")
    prepared = await service.prepare_message(thread_id, user.id, body.content)
    return replace(prepared, web_search=body.web_search)


PreparedMessageDependency = Annotated[PreparedMessage, Depends(prepare_message)]


@router.post("/{thread_id}/messages", response_class=EventSourceResponse)
async def stream_message(
    prepared: PreparedMessageDependency,
    service: ChatServiceDependency,
) -> AsyncIterable[ServerSentEvent]:
    yield ServerSentEvent(
        event="status",
        data=StreamStatusEvent(
            phase="searching" if prepared.web_search else "generating"
        ),
    )

    try:
        async for event in service.stream_response(prepared):
            if isinstance(event, TokenChunk):
                yield ServerSentEvent(
                    event="token",
                    data=StreamTokenEvent(
                        content=event.content, citations=event.citations
                    ).model_dump(mode="json", exclude_none=True),
                )
            elif isinstance(event, Finalizing):
                yield ServerSentEvent(
                    event="status",
                    data=StreamStatusEvent(phase="finalizing"),
                )
            elif isinstance(event, StreamCompleted):
                yield ServerSentEvent(
                    event="done",
                    data=StreamDoneEvent(
                        thread=ChatSessionResponse.model_validate(
                            event.session,
                            from_attributes=True,
                        ),
                        message=ChatMessageResponse(
                            role="assistant",
                            content=event.content,
                            citations=event.citations,
                        ),
                    ),
                )
            else:
                assert_never(event)
    except ModelLimited as exc:
        failed("model_rate_limited")
        yield ServerSentEvent(
            event="error",
            data=StreamErrorEvent(
                code="model_rate_limited",
                message="Model request limit reached",
                retry_after=exc.seconds,
            ),
        )
    except Exception as exc:
        failed("generation_failed")
        # Provider exceptions can include request data.
        logger.error("Chat stream failed (%s)", type(exc).__name__)
        yield ServerSentEvent(event="error", data=StreamErrorEvent())


@router.patch("/{thread_id}")
async def rename_session(
    thread_id: UUID, body: RenameSession, request: Request, user: CurrentUser
) -> ChatSessionResponse:
    repo = ChatSessionRepository(request.app.state.pool)
    session = await repo.update_title(thread_id, user.id, body.title.strip())
    if session is None:
        raise HTTPException(404, "Session not found.")
    return ChatSessionResponse.model_validate(session, from_attributes=True)


@router.delete("/{thread_id}")
async def delete_session(
    thread_id: UUID, request: Request, user: CurrentUser
) -> dict[str, bool]:
    repo = ChatSessionRepository(request.app.state.pool)
    paths = await repo.delete_owned(thread_id, user.id)
    if paths is None:
        raise HTTPException(404, "Session not found.")
    # Storage policy allows cleanup only after the document rows are gone.
    if paths:
        if not request.app.state.settings.supabase_publishable_key:
            return {"files_removed": False}
        try:
            async with storage_client(request) as client:
                for i in range(0, len(paths), 100):
                    batch = paths[i : i + 100]
                    result = await client.request(
                        "DELETE", "research-pdfs", json={"prefixes": batch}
                    )
                    result.raise_for_status()
                    removed = result.json()
                    if not isinstance(removed, list) or {
                        item.get("name") for item in removed if isinstance(item, dict)
                    } != set(batch):
                        return {"files_removed": False}
        except (httpx.HTTPError, ValueError, TypeError):
            return {"files_removed": False}
    return {"files_removed": True}
