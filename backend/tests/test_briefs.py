from unittest.mock import AsyncMock
from uuid import uuid4

from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from langgraph.checkpoint.memory import InMemorySaver

from app.auth import AuthenticatedUser, get_current_user
from app.briefs import build_review_graph, config
from app.dependencies import get_chat_service
from app.main import create_app


async def test_review_lifecycle():
    app = create_app()
    saver = InMemorySaver()
    app.state.review = build_review_graph(saver)
    service = AsyncMock()
    user = AuthenticatedUser(uuid4(), None)
    app.dependency_overrides[get_chat_service] = lambda: service
    app.dependency_overrides[get_current_user] = lambda: user
    thread = uuid4()
    url = f"/api/threads/{thread}/brief"
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        service.get_messages.return_value = []
        assert (await client.post(url)).status_code == 422
        service.get_messages.return_value = [
            {
                "role": "assistant",
                "content": "Result [1]",
                "citations": [
                    {
                        "number": 1,
                        "url": "https://example.org",
                        "title": "Report",
                        "excerpt": "Result",
                    }
                ],
            }
        ]
        first = (await client.post(url)).json()
        service.get_messages.assert_awaited_with(thread, user.id)
        assert (await app.state.review.aget_state(config(thread))).interrupts
        app.state.review = build_review_graph(saver)
        assert (await client.get(url)).json() == first
        assert (await client.get(url + "/export")).status_code == 409
        assert (await client.post(url)).status_code == 409
        reject = {"id": first["id"], "action": "reject"}
        assert (await client.post(url + "/decision", json=reject)).json()[
            "status"
        ] == "rejected"
        assert (await client.get(url + "/export")).status_code == 409
        second = (await client.post(url)).json()
        assert (await client.post(url + "/decision", json=reject)).status_code == 409
        approval = {"id": second["id"], "action": "approve", "text": "Unverified [9]"}
        assert (await client.post(url + "/decision", json=approval)).status_code == 422
        approval["text"] = "Reviewed [1]"
        assert (await client.post(url + "/decision", json=approval)).json()[
            "status"
        ] == "approved"
        assert (await client.post(url + "/decision", json=approval)).status_code == 409
        result = await client.get(url + "/export")
        assert "Reviewed [1]" in result.text and "https://example.org" in result.text
        service.require_owned.side_effect = HTTPException(404)
        assert (await client.get(url)).status_code == 404
        assert (await client.get(url + "/export")).status_code == 404
        assert (await client.post(url + "/decision", json=reject)).status_code == 404
