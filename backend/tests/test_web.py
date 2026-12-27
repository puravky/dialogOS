from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from mcp.types import CallToolResult

from app.graph import build_chat_graph
from app.llm import ModelLimited
from app.schemas import WebCitation
from app.services import citations_for
from app.web import InvalidSearchPlan, SearchRateLimited, parse_results, web_search

WEB = {
    "number": 1,
    "title": "Study",
    "url": "https://example.org/",
    "excerpt": "Public",
}
PDF = {
    "number": 1,
    "filename": "a.pdf",
    "document_id": str(uuid4()),
    "page_number": 3,
    "chunk_index": 2,
    "excerpt": "Private",
}


def test_search_results_are_bounded_and_deduplicated():
    urls = [
        "javascript:bad",
        "https://example.org",
        "https://example.org/#duplicate",
        "https://example.org/b",
        "https://example.org/c",
        "https://example.org/d",
    ]
    rows = [{"url": url, "content": "x" * 1300} for url in urls]
    results = parse_results(
        CallToolResult(content=[], structuredContent={"results": rows})
    )
    assert [r["url"] for r in results] == [WEB["url"], urls[3], urls[4]]
    assert len(results[0]["excerpt"]) == 1200
    with pytest.raises(SearchRateLimited):
        parse_results(
            CallToolResult(
                content=[], structuredContent={"code": "ip_rate_limit_exceeded"}
            )
        )


async def test_planner_cannot_set_tool_options():
    model = MagicMock()
    call = {
        "name": "tavily_search",
        "args": {"query": "public", "max_results": 100},
        "id": "one",
    }
    planner = model.bind_tools.return_value
    planner.ainvoke = AsyncMock(return_value=AIMessage(content="", tool_calls=[call]))
    with patch("app.web.search_tavily", return_value=[WEB]) as search:
        assert await web_search(model, "question") == [WEB]
        search.assert_awaited_once_with("public", None)
        planner.ainvoke.return_value = AIMessage(content="", tool_calls=[call, call])
        with pytest.raises(InvalidSearchPlan):
            await web_search(model, "question")
        assert search.await_count == 1


@pytest.mark.parametrize("pdf", [True, False])
@pytest.mark.parametrize("failed", [True, False])
async def test_web_routes_and_persisted_citations(pdf: bool, failed: bool):
    model = FakeListChatModel(
        responses=["Answer [1][2]" if pdf and not failed else "Answer [1]"]
    )
    graph = build_chat_graph(model, InMemorySaver(), MagicMock())
    config: RunnableConfig = {
        "configurable": {
            "thread_id": str(uuid4()),
            "user_id": str(uuid4()),
            "web_search": True,
        }
    }
    with (
        patch("app.graph.retrieve", return_value=[PDF] if pdf else None),
        patch(
            "app.graph.web_search",
            return_value=[WEB],
            side_effect=TimeoutError if failed else None,
        ) as search,
    ):
        await graph.ainvoke(
            {
                "messages": [
                    HumanMessage(content="private history"),
                    HumanMessage(content="public question"),
                ]
            },
            config,
        )
        search.assert_awaited_once_with(model, "public question")
    answer = (await graph.aget_state(config)).values["messages"][-1]
    assert ("unavailable" in answer.content) == failed
    refs = citations_for(answer)
    assert len(refs) == int(pdf) + int(not failed)
    if not failed:
        last = refs[-1]
        assert isinstance(last, WebCitation) and str(last.url) == WEB["url"]
        assert refs[-1].number == 1 + int(pdf)


def test_news_requires_recent_dates_and_reorders_sources():
    from datetime import UTC, datetime, timedelta

    from app.web import news_window

    today = datetime.now(UTC).date()
    assert news_window("What news is trending on X?") == 1
    assert news_window("Headlines this week") == 7
    assert news_window("Compare news in 2019 and 2020") is None
    assert news_window("Explain attention") is None
    dates = [
        "invalid",
        None,
        "2018-10-12",
        (today - timedelta(days=1)).isoformat(),
        today.isoformat(),
        (today + timedelta(days=1)).isoformat(),
    ]
    rows = [
        {"url": f"https://example.org/{i}", "content": "text", "published_date": value}
        for i, value in enumerate(dates)
    ]
    result = CallToolResult(content=[], structuredContent={"results": rows})
    found = parse_results(result, 1)
    assert [(s["number"], s["published"]) for s in found] == [
        (1, dates[4]),
        (2, dates[3]),
    ]
    assert len(parse_results(result)) == 3


async def test_search_survives_model_limits_and_never_sends_pdf_or_history():
    model = FakeListChatModel(responses=["unused"])
    graph = build_chat_graph(model, InMemorySaver(), MagicMock())
    config: RunnableConfig = {
        "configurable": {
            "thread_id": str(uuid4()),
            "user_id": str(uuid4()),
            "web_search": True,
        }
    }
    with (
        patch("app.graph.retrieve", return_value=[PDF]),
        patch("app.graph.web_search", side_effect=ModelLimited(60)),
        patch("app.graph.search_tavily", return_value=[WEB]) as search,
        patch("app.graph.draft_from_sources", side_effect=ModelLimited(60)),
    ):
        result = await graph.ainvoke(
            {"messages": [HumanMessage("private history"), HumanMessage("news today")]},
            config,
        )
    search.assert_awaited_once_with("news today", 1)
    answer = result["messages"][-1]
    assert "limit" in answer.content and "[2]" in answer.content
    assert [
        str(ref.url) for ref in citations_for(answer) if isinstance(ref, WebCitation)
    ] == [WEB["url"]]
