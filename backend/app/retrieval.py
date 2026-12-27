import json
import re
from uuid import UUID

from fastapi.concurrency import run_in_threadpool
from langchain_core.messages import AIMessage

from app.documents import Pool
from app.embeddings import embed_chunks
from app.schemas import PdfCitation
from app.tracing import span

TOP_K = 4
MISSING = "I couldn't find enough evidence in this session’s PDFs to answer that."


async def retrieve(
    pool: Pool, user: UUID, thread: UUID, question: str
) -> list[dict] | None:
    # No PDFs means ordinary chat. An empty result must stay document-grounded.
    with span("db.documents.exists"):
        async with pool.connection() as conn:
            cursor = await conn.execute(
                """select 1 from public.documents d
                   join public.chat_sessions s using (thread_id)
                   where s.user_id = %s and s.thread_id = %s
                   limit 1""",
                (user, thread),
            )
            if await cursor.fetchone() is None:
                return None
    (vector,) = await run_in_threadpool(embed_chunks, [question])
    with span("db.vector.search"):
        return await _nearest(pool, user, thread, vector)


async def _nearest(
    pool: Pool, user: UUID, thread: UUID, vector: list[float]
) -> list[dict]:
    async with pool.connection() as conn:
        cursor = await conn.execute(
            """select d.id as document_id, d.filename, c.page_number, c.chunk_index,
                      left(c.content, 2400) as excerpt
               from public.document_chunks c
               join public.documents d on d.id = c.document_id
               join public.chat_sessions s on s.thread_id = d.thread_id
               where s.user_id = %s and s.thread_id = %s and c.embedding is not null
               order by c.embedding operator(extensions.<=>) %s::extensions.vector,
                        d.id, c.chunk_index
               limit %s""",
            (user, thread, json.dumps(vector), TOP_K),
        )
        rows = await cursor.fetchall()
    return [
        PdfCitation(number=i, **row).model_dump(mode="json")
        for i, row in enumerate(rows, 1)
    ]


def cited_answer(text: str, sources: list[dict]) -> AIMessage:
    # Groq sometimes returns 【1】 even when prompted for [1].
    text = text.translate(str.maketrans("【】", "[]"))
    # Metadata comes from the retrieved records, never from model output.
    refs = set(re.findall(r"\[([1-9][0-9]*)\]", text))
    known = {str(s["number"]) for s in sources}
    remainder = re.sub(r"\[[1-9][0-9]*\]", "", text)
    if (
        not refs
        or not any(char.isalnum() for char in remainder)
        or not refs <= known
        or "[" in remainder
        or "]" in remainder
        or re.search(r"https?://", text, re.I)
    ):
        if any("url" in s for s in sources):
            return AIMessage(
                content="I couldn't verify an answer from the available sources."
            )
        return AIMessage(content=MISSING)
    cited = [s for s in sources if str(s["number"]) in refs]
    return AIMessage(content=text, additional_kwargs={"citations": cited})
