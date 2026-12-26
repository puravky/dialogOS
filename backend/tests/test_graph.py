from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from app.graph import build_chat_graph, extract_text
from app.retrieval import MISSING, cited_answer


@pytest.mark.parametrize(
    "text", ["unsupported", "[1]", "[1][2].", "claim [9]", "claim [1][2]", "claim [0]"]
)
def test_missing_or_unknown_citations_are_rejected(text: str) -> None:
    answer = cited_answer(text, [{"number": 1}])
    assert answer.content == MISSING
    assert "citations" not in answer.additional_kwargs


async def test_pdf_turn_uses_only_current_evidence() -> None:
    pool = MagicMock()
    user, thread = uuid4(), uuid4()
    config = {"configurable": {"thread_id": str(thread), "user_id": str(user)}}
    graph = build_chat_graph(
        FakeListChatModel(responses=["Result [2]."]), InMemorySaver(), pool
    )
    evidence = [{"number": 1, "excerpt": "unused"}, {"number": 2, "excerpt": "result"}]
    with patch("app.graph.retrieve", side_effect=[evidence, []]) as search:
        await graph.ainvoke({"messages": [HumanMessage(content="question")]}, config)
        search.assert_awaited_once_with(pool, user, thread, "question")
        await graph.ainvoke({"messages": [HumanMessage(content="follow-up")]}, config)
    snapshot = await graph.aget_state(config)
    assert "sources" not in snapshot.values
    _, first, _, second = snapshot.values["messages"]
    assert first.additional_kwargs["citations"] == [evidence[1]]
    assert second.content == MISSING


@patch("app.graph.retrieve", return_value=None)
async def test_graph_resumes_from_its_checkpoint(search: AsyncMock) -> None:
    graph = build_chat_graph(
        FakeListChatModel(responses=["first response", "second response"]),
        InMemorySaver(),
        MagicMock(),
    )
    config = {"configurable": {"thread_id": str(uuid4()), "user_id": str(uuid4())}}

    await graph.ainvoke({"messages": [HumanMessage(content="first")]}, config)
    await graph.ainvoke({"messages": [HumanMessage(content="second")]}, config)
    snapshot = await graph.aget_state(config)

    contents = [
        extract_text(message.content) for message in snapshot.values["messages"]
    ]
    assert contents == [
        "first",
        "first response",
        "second",
        "second response",
    ]


def test_alternate_citation_brackets_still_require_known_ids() -> None:
    sources = [{"number": 1}]
    assert cited_answer("17 forms【1】", sources).content == "17 forms[1]"
    assert cited_answer("17 forms [1]【9】", sources).content == MISSING


def test_extract_text_supports_provider_content_blocks() -> None:
    assert extract_text([{"type": "text", "text": "hello"}, " world"]) == (
        "hello world"
    )
