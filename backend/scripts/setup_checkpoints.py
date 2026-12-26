import asyncio

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row

from app.config import get_settings
from app.database import configure_connection


async def main() -> None:
    settings = get_settings()
    if settings.database_url is None:
        raise RuntimeError("DIALOGOS_DATABASE_URL is required")

    connection_string = settings.database_url.get_secret_value()
    async with await AsyncConnection[DictRow].connect(
        connection_string, autocommit=True, row_factory=dict_row
    ) as connection:
        await configure_connection(connection)
        await AsyncPostgresSaver(connection).setup()


if __name__ == "__main__":
    asyncio.run(main())
