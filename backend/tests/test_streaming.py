from collections.abc import AsyncIterator
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessageChunk, ToolMessage

from app.repositories import ChatSession
from app.services import ChatService, PreparedMessage, StreamCompleted, TokenChunk


class FakeStreamingGraph:
    async def astream(
        self,
        input_data: object,
        config: object,
        *,
        stream_mode: list[str],
        version: str,
    ) -> AsyncIterator[dict[str, object]]:
        assert input_data is not None
        assert config is not None
        assert stream_mode == ["messages", "updates"]
        assert version == "v2"
        yield {
            "type": "messages",
            "ns": (),
            "data": (
                AIMessageChunk(content="unchecked [99]"),
                {"langgraph_node": "grounded"},
            ),
        }
        yield {
            "type": "messages",
            "ns": (),
            "data": (ToolMessage(content="private tool output", tool_call_id="1"), {}),
        }
        yield {
            "type": "messages",
            "ns": (),
            "data": (AIMessageChunk(content="", tool_call_chunks=[]), {}),
        }
        yield {
            "type": "messages",
            "ns": (),
            "data": (AIMessageChunk(content="visible"), {"langgraph_node": "respond"}),
        }


async def test_stream_filters_tool_messages_and_empty_chunks() -> None:
    now = datetime.now(UTC)
    session = ChatSession(
        thread_id=uuid4(),
        user_id=uuid4(),
        title="New Chat",
        created_at=now,
        updated_at=now,
    )
    repository = AsyncMock()
    repository.get_owned.return_value = session
    service = ChatService(
        repository=repository,
        graph=FakeStreamingGraph(),
        title_model=FakeListChatModel(responses=["First question"]),
    )
    prepared = PreparedMessage(session=session, created=False, content="Question")

    events = [event async for event in service.stream_response(prepared)]

    tokens = [event.content for event in events if isinstance(event, TokenChunk)]
    completed = next(event for event in events if isinstance(event, StreamCompleted))
    assert tokens == ["visible"]
    assert completed.content == "visible"
    repository.update_title.assert_awaited_once_with(
        session.thread_id, session.user_id, "First question"
    )
