from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, HttpUrl


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    environment: str


class ReadinessResponse(BaseModel):
    ready: bool


class ChatSessionResponse(BaseModel):
    thread_id: UUID
    title: str
    created_at: datetime
    updated_at: datetime


class RenameSession(BaseModel):
    title: str = Field(min_length=1, max_length=100, pattern=r"\S")


class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=20_000, pattern=r"\S")
    web_search: bool = False


class PdfCitation(BaseModel):
    number: int
    document_id: UUID
    filename: str
    page_number: int
    chunk_index: int
    excerpt: str


class WebCitation(BaseModel):
    number: int
    title: str
    url: HttpUrl
    published: date | None = None
    excerpt: str


type Citation = PdfCitation | WebCitation


class ChatMessageResponse(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    citations: list[Citation] = Field(default_factory=list)


class StreamStatusEvent(BaseModel):
    version: Literal["1"] = "1"
    phase: Literal["searching", "generating", "finalizing"]


class StreamTokenEvent(BaseModel):
    citations: list[Citation] | None = None
    version: Literal["1"] = "1"
    content: str


class StreamDoneEvent(BaseModel):
    version: Literal["1"] = "1"
    thread: ChatSessionResponse
    message: ChatMessageResponse


class StreamErrorEvent(BaseModel):
    version: Literal["1"] = "1"
    retry_after: int | None = None
    code: Literal["generation_failed", "model_rate_limited"] = "generation_failed"
    message: str = "The response could not be completed"
    retryable: bool = True
