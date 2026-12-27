from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import httpx
import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessageChunk, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from openai import RateLimitError

from app.graph import build_chat_graph
from app.llm import ModelLimited, Models
from app.services import ChatService


def limited(seconds=45):
    response = httpx.Response(
        429,
        request=httpx.Request("POST", "https://example.org"),
        headers={"Retry-After": str(seconds)},
    )
    return RateLimitError("private provider data", response=response, body=None)


async def test_quota_recovery_and_permission_are_independent():
    primary, backup = MagicMock(), MagicMock()
    models = Models(primary, backup)
    call = AsyncMock(side_effect=[limited(), "backup", "primary"])
    with patch("app.llm.monotonic_ns", return_value=5_000_000_000) as now:
        assert await models.call(call, True) == "backup"
        call.assert_awaited_with(backup)
        with pytest.raises(ModelLimited) as error:
            await models.call(call, False)
        assert error.value.seconds == 45
        title = AsyncMock()
        service = ChatService(MagicMock(), MagicMock(), title, models.primary_quota)
        assert await service._generate_title("hello") == "New Chat"
        title.ainvoke.assert_not_awaited()
        now.return_value = 51_000_000_000
        assert await models.call(call, False) == "primary"
        call.assert_awaited_with(primary)
        assert call.await_count == 3


async def test_both_limited_and_other_errors():
    models = Models(MagicMock(), MagicMock())
    call = AsyncMock(side_effect=[ValueError, limited(), limited(12)])
    with pytest.raises(ValueError):
        await models.call(call, True)
    for _ in range(2):
        with pytest.raises(ModelLimited) as error:
            await models.call(call, True)
        assert error.value.seconds == 12
    assert call.await_count == 3


@pytest.mark.parametrize("partial", [True, False])
async def test_stream_does_not_mix_providers(partial):
    async def interrupted(messages):
        if partial:
            yield AIMessageChunk(content="partial")
        raise limited()

    primary = MagicMock()
    primary.astream = interrupted
    backup = FakeListChatModel(responses=["backup"])
    graph = build_chat_graph(primary, InMemorySaver(), MagicMock(), backup=backup)
    config = {
        "configurable": {
            "user_id": str(uuid4()),
            "thread_id": str(uuid4()),
            "allow_openrouter": True,
        }
    }
    with patch("app.graph.retrieve", return_value=None):
        if partial:
            with pytest.raises(ModelLimited):
                await graph.ainvoke({"messages": [HumanMessage("question")]}, config)
        else:
            chunks = [
                chunk.content
                async for chunk, meta in graph.astream(
                    {"messages": [HumanMessage("question")]},
                    config,
                    stream_mode="messages",
                )
                if isinstance(chunk, AIMessageChunk)
            ]
            assert "".join(chunks) == "backup"
            assert (await graph.aget_state(config)).values["messages"][
                -1
            ].content == "backup"


async def test_search_and_grounded_answer_use_backup_without_replaying_search():
    primary = FakeListChatModel(responses=["primary"])
    backup = FakeListChatModel(responses=["Found [1]"])
    graph = build_chat_graph(primary, InMemorySaver(), MagicMock(), backup=backup)
    config = {
        "configurable": {
            "user_id": str(uuid4()),
            "thread_id": str(uuid4()),
            "allow_openrouter": True,
            "web_search": True,
        }
    }
    source = {
        "number": 1,
        "title": "Page",
        "url": "https://example.org",
        "excerpt": "Found",
    }
    with (
        patch("app.graph.retrieve", return_value=None),
        patch("app.graph.web_search", side_effect=[limited(), [source]]) as search,
    ):
        result = await graph.ainvoke({"messages": [HumanMessage("question")]}, config)
    assert search.await_count == 2
    search.assert_awaited_with(backup, "question")
    assert result["messages"][-1].additional_kwargs["citations"] == [source]


async def test_real_client_handles_429_then_streams_only_backup():
    from langchain_openai import ChatOpenAI

    hosts = []

    def respond(request):
        hosts.append(request.url.host)
        if request.url.host == "primary.test":
            return httpx.Response(
                429,
                headers={"Retry-After": "864"},
                json={"error": {"message": "private", "type": "rate_limit"}},
            )
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=(
                'data: {"id":"a","object":"chat.completion.chunk",'
                '"created":1,"model":"backup","choices":[{"index":0,"delta":{"role":"assistant",'
                '"content":"hello"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:

        def model(host):
            return ChatOpenAI(
                api_key="test",
                base_url="https://" + host,
                model="test",
                http_async_client=client,
                max_retries=0,
            )

        graph = build_chat_graph(
            model("primary.test"),
            InMemorySaver(),
            MagicMock(),
            backup=model("backup.test"),
        )
        config = {
            "configurable": {
                "user_id": str(uuid4()),
                "thread_id": str(uuid4()),
                "allow_openrouter": True,
            }
        }
        with patch("app.graph.retrieve", return_value=None):
            chunks = [
                chunk.content
                async for chunk, _ in graph.astream(
                    {"messages": [HumanMessage("hello")]},
                    config,
                    stream_mode="messages",
                )
                if isinstance(chunk, AIMessageChunk)
            ]
        assert "".join(chunks) == "hello"
        assert hosts == ["primary.test", "backup.test"]


async def test_same_provider_before_external_backup():
    primary, secondary, external = MagicMock(), MagicMock(), MagicMock()
    models = Models(primary, external, secondary=secondary)
    call = AsyncMock(side_effect=[limited(864), "answer", limited(30), "external"])
    assert await models.call(call, False) == "answer"
    call.assert_awaited_with(secondary)
    with pytest.raises(ModelLimited) as error:
        await models.call(call, False)
    assert 0 < error.value.seconds <= 30
    assert call.await_count == 3
    assert await models.call(call, True) == "external"
    call.assert_awaited_with(external)


async def test_retry_after_is_not_rounded_up_by_a_fractional_clock():
    models = Models(MagicMock(), None)
    call = AsyncMock(side_effect=limited(30))
    with patch("app.llm.monotonic_ns", return_value=2_002_000_000):
        for _ in range(2):
            with pytest.raises(ModelLimited) as error:
                await models.call(call, False)
            assert error.value.seconds == 30
    call.assert_awaited_once()
