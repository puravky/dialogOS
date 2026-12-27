import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from starlette.types import Message

from app.auth import AuthenticatedUser, get_current_user
from app.dependencies import get_chat_service
from app.main import create_app
from app.repositories import ChatSession
from app.services import Finalizing, PreparedMessage, StreamCompleted, TokenChunk


class FakeChatService:
    def __init__(self, session: ChatSession) -> None:
        self.session = session

    async def list_threads(self, user_id: UUID) -> list[ChatSession]:
        assert user_id == self.session.user_id
        return [self.session]

    async def prepare_message(
        self,
        thread_id: UUID,
        user_id: UUID,
        content: str,
    ) -> PreparedMessage:
        assert thread_id == self.session.thread_id
        assert user_id == self.session.user_id
        assert content == "Hello"
        return PreparedMessage(session=self.session, created=True, content=content)

    async def stream_response(
        self,
        prepared: PreparedMessage,
    ) -> AsyncIterator[TokenChunk | Finalizing | StreamCompleted]:
        yield TokenChunk(content="Hi ")
        yield TokenChunk(content="there")
        yield Finalizing()
        yield StreamCompleted(session=prepared.session, content="Hi there")


class UnusedTokenVerifier:
    def verify(self, token: str) -> AuthenticatedUser:
        raise AssertionError(f"Unexpected token: {token}")


@pytest.fixture
def user() -> AuthenticatedUser:
    return AuthenticatedUser(id=uuid4(), email="user@example.com")


@pytest.fixture
def test_app(user: AuthenticatedUser) -> FastAPI:
    now = datetime.now(UTC)
    session = ChatSession(
        thread_id=uuid4(),
        user_id=user.id,
        title="Greeting",
        created_at=now,
        updated_at=now,
    )
    application = create_app()
    application.dependency_overrides[get_current_user] = lambda: user
    application.dependency_overrides[get_chat_service] = lambda: FakeChatService(
        session
    )
    return application


async def test_list_threads_returns_only_current_users_threads(
    test_app: FastAPI,
    user: AuthenticatedUser,
) -> None:
    transport = ASGITransport(app=test_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/threads")

    assert response.status_code == 200
    assert response.json()[0]["title"] == "Greeting"


async def test_first_message_uses_client_generated_thread_id(
    test_app: FastAPI,
) -> None:
    service = test_app.dependency_overrides[get_chat_service]()
    transport = ASGITransport(app=test_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            f"/api/threads/{service.session.thread_id}/messages",
            json={"content": "Hello"},
        )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "event: status" in response.text
    assert "event: token" in response.text
    assert '"content":"Hi there"' in response.text
    assert "event: done" in response.text


async def test_missing_bearer_token_is_rejected() -> None:
    application = create_app()
    application.state.token_verifier = UnusedTokenVerifier()
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/threads")

    assert response.status_code == 401
    assert response.json() == {"detail": "Missing bearer token"}


async def test_disconnect_cancels_pending_generation(test_app: FastAPI) -> None:
    started = asyncio.Event()
    closed = asyncio.Event()

    class SlowService(FakeChatService):
        async def stream_response(
            self, prepared: PreparedMessage
        ) -> AsyncIterator[TokenChunk]:
            try:
                yield TokenChunk(content="partial")
                started.set()
                await asyncio.Event().wait()
            finally:
                closed.set()

    session = test_app.dependency_overrides[get_chat_service]().session
    test_app.dependency_overrides[get_chat_service] = lambda: SlowService(session)
    sent = False

    async def receive() -> Message:
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": b'{"content":"Hello"}'}
        await started.wait()
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        assert b"event: done" not in message.get("body", b"")

    async with asyncio.timeout(3):
        await test_app(
            {
                "type": "http",
                "method": "POST",
                "path": f"/api/threads/{session.thread_id}/messages",
                "headers": [(b"content-type", b"application/json")],
                "query_string": b"",
            },
            receive,
            send,
        )
        await closed.wait()
    assert not test_app.state.limits.writers
    assert not test_app.state.limits.active


async def test_busy_and_limited_requests_do_not_start_stream(test_app: FastAPI):
    session = test_app.dependency_overrides[get_chat_service]().session
    limits = test_app.state.limits
    limits.settings = limits.settings.model_copy(update={"requests_per_minute": 1})
    limits.enter(session.user_id, session.thread_id)
    url = f"/api/threads/{session.thread_id}/messages"
    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        assert (await client.post(url, json={"content": "Hello"})).status_code == 409
        limits.leave(session.user_id, session.thread_id)
        response = await client.post(url, json={"content": "Hello"})
        assert response.status_code == 429
        assert 1 <= int(response.headers["retry-after"]) <= 60


async def test_provider_limit_uses_sse_after_stream_starts(test_app: FastAPI):
    from app.llm import ModelLimited

    class LimitedService(FakeChatService):
        async def stream_response(self, prepared: PreparedMessage):
            yield TokenChunk(content="partial")
            raise ModelLimited(864)

    session = test_app.dependency_overrides[get_chat_service]().session
    test_app.dependency_overrides[get_chat_service] = lambda: LimitedService(session)
    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        r = await client.post(
            f"/api/threads/{session.thread_id}/messages", json={"content": "Hello"}
        )
    assert r.status_code == 200
    assert "event: error" in r.text and "event: done" not in r.text
    assert '"code":"model_rate_limited"' in r.text and '"retry_after":864' in r.text


async def test_blank_message_rejected_before_streaming(test_app: FastAPI) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        response = await client.post(
            f"/api/threads/{uuid4()}/messages", json={"content": " \n\t "}
        )
    assert response.status_code == 422


async def test_session_controls_validate_ownership_and_busy_state(
    test_app: FastAPI, user: AuthenticatedUser
):
    from unittest.mock import AsyncMock, patch

    thread = uuid4()
    test_app.state.pool = object()
    path = f"/api/threads/{thread}"
    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        repo = AsyncMock()
        repo.update_title.return_value = None
        repo.delete_owned.return_value = None
        with patch("app.api.threads.ChatSessionRepository", return_value=repo):
            assert (await client.patch(path, json={"title": "  "})).status_code == 422
            assert (
                await client.patch(path, json={"title": " Title "})
            ).status_code == 404
            repo.update_title.assert_awaited_once_with(thread, user.id, "Title")
            test_app.state.limits.enter(user.id, thread)
            assert (await client.delete(path)).status_code == 409
            repo.delete_owned.assert_not_awaited()
            test_app.state.limits.leave(user.id, thread)
            assert (await client.delete(path)).status_code == 404
            repo.delete_owned.assert_awaited_once_with(thread, user.id)
            repo.delete_owned.return_value = []
            assert (await client.delete(path)).json() == {"files_removed": True}


@pytest.mark.parametrize("cleanup_ok", [True, False])
async def test_delete_reports_storage_cleanup(test_app: FastAPI, cleanup_ok: bool):
    from unittest.mock import AsyncMock, patch

    from httpx import MockTransport, Response

    path = "user/thread/paper.pdf"

    def remove(request):
        assert request.method == "DELETE"
        assert request.url.path.endswith("/research-pdfs")
        assert path.encode() in request.content
        return Response(200, json=[{"name": path}] if cleanup_ok else [])

    test_app.state.pool = object()
    test_app.state.settings = test_app.state.settings.model_copy(
        update={"supabase_publishable_key": "test"}
    )
    repo = AsyncMock()
    repo.delete_owned.return_value = [path]
    with (
        patch("app.api.threads.ChatSessionRepository", return_value=repo),
        patch(
            "app.api.threads.storage_client",
            return_value=AsyncClient(
                transport=MockTransport(remove), base_url="https://storage.test/"
            ),
        ),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=test_app), base_url="http://test"
        ) as client:
            result = await client.delete(f"/api/threads/{uuid4()}")
            assert result.json() == {"files_removed": cleanup_ok}
