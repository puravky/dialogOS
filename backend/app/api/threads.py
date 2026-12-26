import logging
from collections.abc import AsyncIterable
from dataclasses import replace
from typing import Annotated, assert_never
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.sse import EventSourceResponse, ServerSentEvent

from app.auth import CurrentUser
from app.budget import question_fits
from app.dependencies import ChatServiceDependency
from app.llm import ModelLimited
from app.schemas import (
    ChatMessageResponse,
    ChatSessionResponse,
    MessageCreate,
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
    return replace(
        prepared, web_search=body.web_search, allow_openrouter=body.allow_openrouter
    )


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
                    data=StreamTokenEvent(content=event.content),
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
    except Exception:
        failed("generation_failed")
        logger.exception(
            "Chat stream failed",
            extra={"thread_id": str(prepared.session.thread_id)},
        )
        yield ServerSentEvent(event="error", data=StreamErrorEvent())
