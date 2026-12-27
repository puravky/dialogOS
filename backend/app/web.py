import asyncio
import json
import re
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime

import httpx
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CallToolResult, TextContent
from pydantic import HttpUrl, ValidationError

from app.config import get_settings
from app.schemas import WebCitation


def news_window(question: str) -> int | None:
    years = re.findall(r"\b(?:19|20)\d{2}\b", question)
    if any(int(year) < datetime.now(UTC).year for year in years) or re.search(
        r"\b(history|historical|last year)\b", question, re.I
    ):
        return None
    if not re.search(
        r"\b(news|headlines?|trending|breaking|current events|latest updates?)\b",
        question,
        re.I,
    ):
        return None
    if re.search(r"\bmonth\b", question, re.I):
        return 30
    if re.search(r"\b(week|recent)\b", question, re.I):
        return 7
    return 1


def publication_date(value: object) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        try:
            return parsedate_to_datetime(value).date()
        except (TypeError, ValueError, OverflowError):
            return None


class SearchRateLimited(Exception):
    pass


SEARCH_TOOL = {
    "name": "tavily_search",
    "description": "Search public web sources for the current question.",
    "parameters": {
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
        "additionalProperties": False,
    },
}


async def web_search(model: BaseChatModel, question: str) -> list[dict]:
    # The planner never sees conversation history, retrieved files or tool results.
    days = news_window(question)
    planner = model.bind_tools([SEARCH_TOOL], tool_choice="tavily_search")
    async with asyncio.timeout(25):
        plan = await planner.ainvoke(
            [
                SystemMessage(
                    content="Call tavily_search once with a short public "
                    "search query based only on this question. "
                    f"Today is {datetime.now(UTC).date()}. Preserve requested dates."
                ),
                HumanMessage(content=question),
            ],
            config={"tags": ["nostream"]},
        )
        if not isinstance(plan, AIMessage) or len(plan.tool_calls) != 1:
            raise ValueError("Expected a single search call")
        call = plan.tool_calls[0]
        query = call["args"].get("query")
        if call["name"] != "tavily_search" or not isinstance(query, str):
            raise ValueError("Invalid search call")
        if not 1 <= len(query.strip()) <= 400:
            raise ValueError("Invalid search query length")
        return await search_tavily(query.strip(), days)


async def search_tavily(query: str, days: int | None = None) -> list[dict]:
    options: dict = {"query": query, "search_depth": "basic", "max_results": 3}
    if days:
        options.update(
            topic="news",
            time_range={1: "day", 7: "week", 30: "month"}[days],
            filter_by_published_date=True,
            include_published_date=True,
            max_results=6,
        )
    key = get_settings().tavily_api_key
    headers = (
        {"Authorization": f"Bearer {key}"}
        if key
        else {"X-Tavily-Access-Mode": "keyless"}
    )
    async with (
        httpx.AsyncClient(headers=headers, timeout=12) as client,
        streamable_http_client("https://mcp.tavily.com/mcp/", http_client=client) as (
            reader,
            writer,
            _,
        ),
        ClientSession(reader, writer) as session,
    ):
        await session.initialize()
        result = await session.call_tool(
            "tavily_search",
            options,
        )
    return parse_results(result, days)


def parse_results(result: CallToolResult, days: int | None = None) -> list[dict]:
    if result.isError:
        raise ValueError("Search failed")
    data = result.structuredContent
    if data is None:
        text = next(b.text for b in result.content if isinstance(b, TextContent))
        data = json.loads(text)
    if isinstance(data, dict) and data.get("code") == "ip_rate_limit_exceeded":
        raise SearchRateLimited
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise ValueError("Unexpected search response")
    sources = []
    seen = set()
    today = datetime.now(UTC).date()
    for row in data["results"]:
        if not isinstance(row, dict) or not isinstance(row.get("content"), str):
            continue
        try:
            url = HttpUrl(row.get("url", ""))
        except ValidationError:
            continue
        published = publication_date(row.get("published_date"))
        if days and (
            not published or not today - timedelta(days=days) <= published <= today
        ):
            continue
        excerpt = row["content"].strip()[:1200]
        identity = str(url).split("#")[0]
        if not excerpt or url.username or url.password or identity in seen:
            continue
        seen.add(identity)
        source = WebCitation(
            number=len(sources) + 1,
            url=url,
            published=published,
            excerpt=excerpt,
            title=str(row.get("title") or url.host)[:180],
        )
        sources.append(source.model_dump(mode="json", exclude_none=True))
    if days:
        sources.sort(key=lambda s: s["published"], reverse=True)
    return [dict(s, number=i) for i, s in enumerate(sources[:3], 1)]
