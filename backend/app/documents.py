import asyncio
import json
import logging
import re
from uuid import UUID, uuid4

import httpx
from fastapi import HTTPException
from fastapi.concurrency import run_in_threadpool
from psycopg import AsyncConnection
from psycopg.rows import DictRow
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel

from app.database import timed
from app.embeddings import embed_chunks
from app.repositories import ChatSessionRepository

WORDS = 250
OVERLAP = 40


class PageText(BaseModel):
    number: int
    text: str


class Document(BaseModel):
    id: UUID
    filename: str
    page_count: int
    chunk_count: int
    object_path: str


def chunk_pages(pages: list[PageText]) -> list[PageText]:
    chunks = []
    for page in pages:
        words = list(re.finditer(r"\S+", page.text))
        for start in range(0, len(words), WORDS - OVERLAP):
            end = min(start + WORDS, len(words))
            text = page.text[words[start].start() : words[end - 1].end()]
            chunks.append(PageText(number=page.number, text=text))
            if end == len(words):
                break
    return chunks


type Pool = AsyncConnectionPool[AsyncConnection[DictRow]]


@timed("db.documents.list")
async def list_documents(pool: Pool, user: UUID, thread: UUID) -> list[Document]:
    async with pool.connection() as conn:
        rows = await conn.execute(
            """select d.id, d.filename, d.page_count, d.chunk_count, d.object_path
               from public.documents d join public.chat_sessions s using (thread_id)
               where s.user_id = %s and s.thread_id = %s
               order by d.created_at desc""",
            (user, thread),
        )
        return [Document.model_validate(row) for row in await rows.fetchall()]


async def save_document(
    pool: Pool,
    storage: httpx.AsyncClient,
    user: UUID,
    thread: UUID,
    filename: str,
    pdf: bytes,
    pages: list[PageText],
) -> Document:
    session, created = await ChatSessionRepository(pool).ensure_owned(thread, user)
    if session is None:
        raise HTTPException(404, "Session not found.")
    try:
        return await _store_pdf(
            pool, storage, user, thread, filename, pdf, pages, created
        )
    except Exception:
        if created:
            # Storage policies require a session before the first upload.
            async with pool.connection() as conn:
                await conn.execute(
                    """delete from public.chat_sessions s
                       where s.thread_id = %s and s.user_id = %s
                       and s.created_at = s.updated_at
                       and not exists (select 1 from public.documents d
                                       where d.thread_id = s.thread_id)""",
                    (thread, user),
                )
        raise


async def _store_pdf(
    pool: Pool,
    storage: httpx.AsyncClient,
    user: UUID,
    thread: UUID,
    filename: str,
    pdf: bytes,
    pages: list[PageText],
    created: bool,
) -> Document:
    chunks = chunk_pages(pages)
    if not chunks:
        raise HTTPException(422, "No readable text found.")
    doc_id = uuid4()
    path = f"{user}/{thread}/{doc_id}.pdf"
    doc = Document(
        id=doc_id,
        filename=filename,
        page_count=len(pages),
        chunk_count=len(chunks),
        object_path=path,
    )
    # Wait for both outcomes so a successful upload can always be cleaned up.
    texts = list(dict.fromkeys(chunk.text for chunk in chunks))
    response, vectors = await asyncio.gather(
        storage.post(
            "research-pdfs/" + path,
            content=pdf,
            headers={"Content-Type": "application/pdf"},
        ),
        run_in_threadpool(embed_chunks, texts),
        return_exceptions=True,
    )
    try:
        if isinstance(response, BaseException):
            raise response
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Private upload failed. Try again.") from exc

    try:
        if isinstance(vectors, BaseException):
            raise HTTPException(503, "Could not index the PDF. Try again.") from vectors
        by_text = dict(zip(texts, map(json.dumps, vectors), strict=True))
        async with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            await cur.execute(
                """insert into public.documents
                   (id, thread_id, filename, page_count, chunk_count, object_path)
                   select %s, thread_id, %s, %s, %s, %s from public.chat_sessions
                   where thread_id = %s and user_id = %s""",
                (doc.id, filename, doc.page_count, doc.chunk_count, path, thread, user),
            )
            if cur.rowcount != 1:
                raise HTTPException(404, "Session not found.")
            if created:
                await cur.execute(
                    """update public.chat_sessions set title = %s
                       where thread_id = %s and user_id = %s
                         and created_at = updated_at""",
                    (filename[:100], thread, user),
                )
            await cur.executemany(
                """insert into public.document_chunks
                   (document_id, chunk_index, page_number, content, embedding)
                   values (%s, %s, %s, %s, %s::extensions.vector)""",
                [
                    (doc.id, i, chunk.number, chunk.text, by_text[chunk.text])
                    for i, chunk in enumerate(chunks)
                ],
            )
    except Exception:
        # Storage and Postgres cannot share a transaction.
        try:
            cleanup = await storage.request(
                "DELETE", "research-pdfs", json={"prefixes": [path]}
            )
            cleanup.raise_for_status()
        except httpx.HTTPError:
            logging.getLogger(__name__).warning("PDF cleanup failed for %s", doc.id)
        raise
    return doc
