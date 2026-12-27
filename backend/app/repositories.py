from datetime import datetime
from uuid import UUID

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import DictRow
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel

from app.database import timed


class ChatSession(BaseModel):
    thread_id: UUID
    user_id: UUID
    title: str
    created_at: datetime
    updated_at: datetime


class ChatSessionRepository:
    def __init__(
        self,
        pool: AsyncConnectionPool[AsyncConnection[DictRow]],
    ) -> None:
        self._pool = pool

    async def list_for_user(self, user_id: UUID) -> list[ChatSession]:
        async with self._pool.connection() as connection:
            cursor = await connection.execute(
                """
                select thread_id, user_id, title, created_at, updated_at
                from public.chat_sessions
                where user_id = %s
                order by updated_at desc
                """,
                (user_id,),
            )
            rows = await cursor.fetchall()
        return [ChatSession.model_validate(row) for row in rows]

    @timed("db.session.read")
    async def get_owned(
        self,
        thread_id: UUID,
        user_id: UUID,
    ) -> ChatSession | None:
        async with self._pool.connection() as connection:
            cursor = await connection.execute(
                """
                select thread_id, user_id, title, created_at, updated_at
                from public.chat_sessions
                where thread_id = %s and user_id = %s
                """,
                (thread_id, user_id),
            )
            row = await cursor.fetchone()
        return ChatSession.model_validate(row) if row else None

    @timed("db.session.ensure")
    async def ensure_owned(
        self,
        thread_id: UUID,
        user_id: UUID,
    ) -> tuple[ChatSession | None, bool]:
        async with self._pool.connection() as connection:
            cursor = await connection.execute(
                """
                insert into public.chat_sessions (thread_id, user_id)
                values (%s, %s)
                on conflict (thread_id) do nothing
                returning thread_id, user_id, title, created_at, updated_at
                """,
                (thread_id, user_id),
            )
            if row := await cursor.fetchone():
                return ChatSession.model_validate(row), True
            cursor = await connection.execute(
                """select thread_id, user_id, title, created_at, updated_at
                   from public.chat_sessions where thread_id = %s and user_id = %s""",
                (thread_id, user_id),
            )
            row = await cursor.fetchone()
            return (ChatSession.model_validate(row) if row else None), False

    @timed("db.session.title")
    async def update_title(
        self,
        thread_id: UUID,
        user_id: UUID,
        title: str,
    ) -> ChatSession | None:
        async with self._pool.connection() as connection:
            cursor = await connection.execute(
                """
                update public.chat_sessions
                set title = %s, updated_at = now()
                where thread_id = %s and user_id = %s
                returning thread_id, user_id, title, created_at, updated_at
                """,
                (title, thread_id, user_id),
            )
            row = await cursor.fetchone()
        return ChatSession.model_validate(row) if row else None

    @timed("db.session.touch")
    async def touch(self, thread_id: UUID, user_id: UUID) -> ChatSession | None:
        async with self._pool.connection() as connection:
            cursor = await connection.execute(
                """
                update public.chat_sessions
                set updated_at = now()
                where thread_id = %s and user_id = %s
                returning thread_id, user_id, title, created_at, updated_at
                """,
                (thread_id, user_id),
            )
            row = await cursor.fetchone()
        return ChatSession.model_validate(row) if row else None

    async def delete_owned(self, thread_id: UUID, user_id: UUID) -> list[str] | None:
        async with self._pool.connection() as conn, conn.transaction():
            cursor = await conn.execute(
                """select 1 from public.chat_sessions
                   where thread_id = %s and user_id = %s for update""",
                (thread_id, user_id),
            )
            if not await cursor.fetchone():
                return None
            files = await conn.execute(
                "select object_path from public.documents where thread_id = %s",
                (thread_id,),
            )
            paths = [row["object_path"] for row in await files.fetchall()]
            # Bind the saver to this transaction so a reused UUID cannot revive history.
            saver = AsyncPostgresSaver(conn)
            await saver.adelete_thread(str(thread_id))
            await saver.adelete_thread(f"brief:{thread_id}")
            await conn.execute(
                "delete from public.chat_sessions where thread_id=%s and user_id=%s",
                (thread_id, user_id),
            )
            return paths
