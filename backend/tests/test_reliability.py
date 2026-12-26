import json
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import HTTPException
from langchain_core.messages import AIMessage, HumanMessage

from app.budget import prompt_messages, question_fits, tokens
from app.config import Settings
from app.limits import RequestLimits


def test_budget_keeps_recent_complete_turn_and_original_history():
    history = [
        HumanMessage(content="old " * 3000),
        AIMessage(content="old answer"),
        HumanMessage(content="unfinished"),
        HumanMessage(content="recent"),
        AIMessage(content="recent answer"),
        HumanMessage(content="question"),
    ]
    result = prompt_messages("system", history, 2048)
    assert [m.content for m in result] == [
        "system",
        "recent",
        "recent answer",
        "question",
    ]
    assert len(history) == 6
    assert not question_fits("word " * 1500, 2048)
    assert question_fits("<|endoftext|>", 2048)


def test_combined_evidence_and_unicode_fit():
    sources = [
        {"number": 1, "excerpt": "高度" * 2000},
        {"number": 2, "url": "https://example.org", "excerpt": "🚀" * 2000},
    ]
    question = HumanMessage(content="Compare them")
    result = prompt_messages("system", [question], 2048, sources)
    assert sum(tokens(m.text) for m in result) < 2048
    payload = json.loads(result[-1].text)
    assert payload["question"] == question.content
    assert payload["source_types"] == {"1": "PDF", "2": "web"}
    assert all(payload["excerpts"].values())
    assert len(sources[1]["excerpt"]) == 2000


def test_limits_are_isolated_and_expire():
    limits = RequestLimits(
        Settings(requests_per_minute=2, global_requests_per_minute=3)
    )
    user, other, third, thread = uuid4(), uuid4(), uuid4(), uuid4()
    with patch("app.limits.monotonic", return_value=10) as clock:
        limits.enter(user, thread)
        with pytest.raises(HTTPException) as err:
            limits.enter(user, thread)
        assert err.value.status_code == 409
        limits.enter(user, None)
        with pytest.raises(HTTPException) as err:
            limits.enter(user, uuid4())
        assert err.value.status_code == 429
        limits.leave(user, thread)
        limits.leave(user, None)
        clock.return_value = 15
        with pytest.raises(HTTPException) as err:
            limits.enter(user, thread)
        assert err.value.headers == {"Retry-After": "55"}
        limits.enter(other, thread)
        with pytest.raises(HTTPException) as err:
            limits.enter(third, uuid4())
        assert err.value.status_code == 429
        limits.leave(other, thread)
        clock.return_value = 70
        limits.enter(user, thread)
        limits.leave(user, thread)
        assert not limits.active and not limits.writers
