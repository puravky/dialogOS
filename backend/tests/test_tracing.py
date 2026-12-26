from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langgraph.checkpoint.memory import InMemorySaver

from app.auth import AuthenticatedUser, get_current_user
from app.config import Settings
from app.graph import build_chat_graph
from app.main import create_app
from app.repositories import ChatSession
from app.services import ChatService
from app.tracing import make_client


def test_standard_langsmith_settings(tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        "LANGSMITH_TRACING=true\n"
        "LANGSMITH_API_KEY=test-only\n"
        "LANGSMITH_ENDPOINT=https://api.smith.langchain.com\n"
        "LANGSMITH_AGENT_ID=dialogos\n"
        "LANGSMITH_AGENT_ENVIRONMENT=local\n"
    )
    settings = Settings(_env_file=env)
    assert settings.langsmith_agent_id == "dialogos"
    assert settings.langsmith_agent_environment == "local"
    with patch("app.tracing.Client") as client:
        assert make_client(settings) is client.return_value
        assert client.call_args.kwargs["api_url"] == "https://api.smith.langchain.com"
        assert client.call_args.kwargs["api_key"] == "test-only"


def test_disabled_or_incomplete_settings_never_start_a_client():
    with patch("app.tracing.Client") as client:
        for enabled in (False, True):
            settings = Settings(langsmith_tracing=enabled, langsmith_api_key=None)
            assert make_client(settings) is None
        client.assert_not_called()


@pytest.mark.parametrize("outage", [False, True])
async def test_private_chat_trace(outage: bool):
    app = create_app(
        Settings(
            _env_file=None,
            environment="production",
            langsmith_agent_id="dialogos",
            langsmith_agent_environment="local",
        )
    )
    client = MagicMock()
    if outage:
        client.create_run.side_effect = RuntimeError("offline")
    app.state.trace_client = client
    user = AuthenticatedUser(uuid4(), "private@example.org")
    app.dependency_overrides[get_current_user] = lambda: user
    now = datetime.now(UTC)
    session = ChatSession(
        thread_id=uuid4(),
        user_id=user.id,
        title="private title",
        created_at=now,
        updated_at=now,
    )
    repo = AsyncMock()
    repo.ensure_owned.return_value = (session, True)
    repo.update_title.return_value = session
    model = FakeListChatModel(responses=["private answer [1]", "private title"])
    graph = build_chat_graph(model, InMemorySaver(), MagicMock())
    app.state.chat_service = ChatService(repo, graph, model)
    pdf = dict(
        number=1,
        excerpt="private passage",
        filename="private.pdf",
        document_id=str(uuid4()),
        page_number=1,
        chunk_index=0,
    )
    with (
        patch("app.graph.retrieve", return_value=[pdf]),
        patch("app.graph.web_search", side_effect=TimeoutError("private query")),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as api:
            response = await api.post(
                f"/api/threads/{session.thread_id}/messages",
                json={"content": "private question", "web_search": True},
                headers={"Authorization": "Bearer private-token"},
            )
    assert "event: done" in response.text and "private answer" in response.text
    calls = client.create_run.call_args_list
    assert calls
    for sensitive in [
        "private",
        str(user.id),
        str(session.thread_id),
        pdf["document_id"],
    ]:
        assert sensitive not in str(calls)
    if not outage:
        runs = {call.kwargs["name"]: call.kwargs for call in calls}
        assert runs["chat"]["address"]["environment"] == "LOCAL"
        assert runs["chat"]["address"]["id"] == "dialogos"
        assert runs["chat"]["outputs"]["route"] == "combined"
        assert runs["chat"]["outputs"]["search"] == "failed"
        assert runs["chat"]["outputs"]["citations"] == 1
        assert runs["web.search"]["error"] == "TimeoutError"
        assert runs["pdf.retrieve"]["outputs"]["passages"] == 1
        assert runs["answer.grounded"]["parent_run_id"] == runs["chat"]["id"]
        assert all(run["end_time"] for run in runs.values())
