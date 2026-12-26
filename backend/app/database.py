from collections.abc import Awaitable, Callable
from functools import wraps

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import DictRow
from psycopg_pool import AsyncConnectionPool

from app.tracing import span


class DatabasePool(AsyncConnectionPool[AsyncConnection[DictRow]]):
    async def getconn(self, timeout: float | None = None) -> AsyncConnection[DictRow]:
        # Includes the pool's connection health check, even with a warm pool.
        with span("db.acquire"):
            return await super().getconn(timeout)


def timed[**P, T](
    name: str,
) -> Callable[[Callable[P, Awaitable[T]]], Callable[P, Awaitable[T]]]:
    def decorate(fn: Callable[P, Awaitable[T]]) -> Callable[P, Awaitable[T]]:
        @wraps(fn)
        async def measure(*args: P.args, **kwargs: P.kwargs) -> T:
            with span(name):
                return await fn(*args, **kwargs)

        return measure

    return decorate


class TimedSaver(AsyncPostgresSaver):
    aget_tuple = timed("db.checkpoint.read")(AsyncPostgresSaver.aget_tuple)
    aput = timed("db.checkpoint.save")(AsyncPostgresSaver.aput)
    aput_writes = timed("db.checkpoint.writes")(AsyncPostgresSaver.aput_writes)


async def configure_connection(connection: AsyncConnection[DictRow]) -> None:
    # LangGraph uses unqualified table names for setup and runtime queries.
    await connection.execute("set search_path to dialogos_private")
    cursor = await connection.execute("select current_schema() as name")
    row = await cursor.fetchone()
    if not row or row["name"] != "dialogos_private":
        raise RuntimeError("Apply the private checkpoint schema migration first")
