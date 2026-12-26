from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from app.services import ChatService


async def test_checkpoint_is_not_read_until_ownership_is_verified() -> None:
    repository = AsyncMock()
    repository.get_owned.return_value = None
    graph = AsyncMock()
    service = ChatService(
        repository=repository,
        graph=graph,
        title_model=FakeListChatModel(responses=["Unused"]),
    )

    with pytest.raises(HTTPException) as error:
        await service.get_messages(uuid4(), uuid4())

    assert error.value.status_code == 404
    graph.aget_state.assert_not_awaited()


async def test_foreign_thread_cannot_start_generation() -> None:
    repository = AsyncMock()
    repository.ensure_owned.return_value = (None, False)
    graph = AsyncMock()
    service = ChatService(repository, graph, FakeListChatModel(responses=["Unused"]))
    thread_id, other_user = uuid4(), uuid4()

    with pytest.raises(HTTPException) as error:
        await service.prepare_message(thread_id, other_user, "Hello")

    assert error.value.status_code == 404
    repository.ensure_owned.assert_awaited_once_with(thread_id, other_user)
    graph.astream.assert_not_called()
