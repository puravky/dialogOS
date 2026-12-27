from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Never
from uuid import UUID

from fastapi import HTTPException, status
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    HumanMessage,
    SystemMessage,
)
from langchain_core.runnables import RunnableConfig
from langgraph.graph.state import CompiledStateGraph
from pydantic import TypeAdapter

from app.graph import extract_text
from app.llm import Quota
from app.repositories import ChatSession, ChatSessionRepository
from app.schemas import Citation
from app.tracing import record, span

TITLE_PROMPT = """Create a short title for this conversation. Return only the title, \
with no quotation marks or ending punctuation. Use at most eight words."""


@dataclass(frozen=True, slots=True)
class PreparedMessage:
    session: ChatSession
    created: bool
    content: str
    web_search: bool = False


@dataclass(frozen=True, slots=True)
class TokenChunk:
    content: str
    citations: list[Citation] | None = None


@dataclass(frozen=True, slots=True)
class Finalizing:
    pass


@dataclass(frozen=True, slots=True)
class StreamCompleted:
    session: ChatSession
    content: str
    citations: list[Citation] = field(default_factory=list)


_citations = TypeAdapter(list[Citation])


def citations_for(message: AIMessage) -> list[Citation]:
    return _citations.validate_python(message.additional_kwargs.get("citations", []))


type ChatStreamEvent = TokenChunk | Finalizing | StreamCompleted


class ChatService:
    def __init__(
        self,
        repository: ChatSessionRepository,
        graph: CompiledStateGraph,
        title_model: BaseChatModel,
        quota: Quota | None = None,
    ) -> None:
        self._repository = repository
        self._graph = graph
        self._title_model = title_model
        self._quota = quota or Quota()

    async def list_threads(self, user_id: UUID) -> list[ChatSession]:
        return await self._repository.list_for_user(user_id)

    async def get_messages(
        self,
        thread_id: UUID,
        user_id: UUID,
    ) -> list[dict[str, object]]:
        await self.require_owned(thread_id, user_id)
        snapshot = await self._graph.aget_state(self._config(thread_id))

        messages: list[dict[str, object]] = []
        for message in snapshot.values.get("messages", []):
            if isinstance(message, HumanMessage):
                messages.append(
                    {"role": "user", "content": extract_text(message.content)}
                )
            elif isinstance(message, AIMessage):
                messages.append(
                    {
                        "role": "assistant",
                        "content": extract_text(message.content),
                        "citations": citations_for(message),
                    }
                )
        return messages

    async def prepare_message(
        self,
        thread_id: UUID,
        user_id: UUID,
        content: str,
    ) -> PreparedMessage:
        session, created = await self._repository.ensure_owned(thread_id, user_id)
        if session is None:
            self._not_found()
        return PreparedMessage(session=session, created=created, content=content)

    async def stream_response(
        self,
        prepared: PreparedMessage,
    ) -> AsyncIterator[ChatStreamEvent]:
        response_parts: list[str] = []
        config = self._config(prepared.session.thread_id)
        config["configurable"]["user_id"] = str(prepared.session.user_id)
        config["configurable"]["web_search"] = prepared.web_search
        citations = []
        async for part in self._graph.astream(
            {"messages": [HumanMessage(content=prepared.content)]},
            config,
            stream_mode=["messages", "updates"],
            version="v2",
        ):
            if part["type"] == "updates" and "grounded" in part["data"]:
                answer = part["data"]["grounded"]["messages"][0]
                citations = citations_for(answer)
                response_parts.append(extract_text(answer.content))
                text = response_parts[-1]
                for offset in range(0, len(text), 64):
                    yield TokenChunk(
                        text[offset : offset + 64], citations if offset == 0 else None
                    )
                continue
            if part["type"] != "messages":
                continue
            message, metadata = part["data"]
            if metadata.get("langgraph_node") != "respond" or not isinstance(
                message, AIMessageChunk
            ):
                continue

            content = extract_text(message.content)
            if not content:
                continue
            response_parts.append(content)
            yield TokenChunk(content=content)

        yield Finalizing()
        thread_id = prepared.session.thread_id
        user_id = prepared.session.user_id
        session = prepared.session

        # A PDF upload can create the session before its first message.
        if prepared.created or session.created_at == session.updated_at:
            with span("title.generate") as metrics:
                short = " ".join(prepared.content.split())
                title = short if len(short) <= 64 else await self._generate_title(short)
                metrics["fallback"] = title == "New Chat"
            if title == "New Chat":
                title = session.title
            updated = await self._repository.update_title(thread_id, user_id, title)
        else:
            updated = await self._repository.touch(thread_id, user_id)

        record(citations=len(citations), completed=True)
        yield StreamCompleted(
            session=updated or session,
            content="".join(response_parts),
            citations=citations,
        )

    async def require_owned(self, thread_id: UUID, user_id: UUID) -> ChatSession:
        session = await self._repository.get_owned(thread_id, user_id)
        if session is None:
            self._not_found()
        return session

    async def _generate_title(self, first_message: str) -> str:
        try:
            response = await self._quota.call(
                lambda: self._title_model.ainvoke(
                    [
                        SystemMessage(content=TITLE_PROMPT),
                        HumanMessage(content=first_message),
                    ]
                )
            )
            title = " ".join(extract_text(response.content).strip(" \"'").split())
            return title[:100] or "New Chat"
        except Exception:
            # A title failure should never discard a successful chat response.
            return "New Chat"

    @staticmethod
    def _config(thread_id: UUID) -> RunnableConfig:
        return {"configurable": {"thread_id": str(thread_id)}}

    @staticmethod
    def _not_found() -> Never:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Chat thread not found",
        )
