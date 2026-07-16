"""
Chat session metadata store.

PostgresSaver (LangGraph) owns conversation state per thread_id but has no
concept of listing threads or storing titles. This module owns conversation
metadata (title, timestamps) in a separate table keyed by the same thread_id.
"""

from psycopg import Connection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool


def setup_sessions_table(pool: ConnectionPool[Connection[DictRow]]) -> None:
    """Create the chat_sessions table and index if they don't exist. Call once at startup."""
    with pool.connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_sessions (
                thread_id        TEXT PRIMARY KEY,
                owner_session_id TEXT NOT NULL,
                title            TEXT NOT NULL DEFAULT 'New Chat',
                created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
            )
        """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_chat_sessions_owner_updated_at "
            "ON chat_sessions (owner_session_id, updated_at DESC)"
        )


def create_session(
    pool: ConnectionPool[Connection[DictRow]],
    owner_session_id: str,
    thread_id: str,
    title: str = "New Chat",
) -> None:
    """Insert a new session row (upsert). Called lazily on first message."""
    with pool.connection() as conn:
        conn.execute(
            """
            INSERT INTO chat_sessions (thread_id, owner_session_id, title)
            VALUES (%s, %s, %s)
            ON CONFLICT (thread_id) DO UPDATE
            SET owner_session_id = EXCLUDED.owner_session_id,
                title = EXCLUDED.title,
                updated_at = now()
            """,
            (thread_id, owner_session_id, title),
        )


def update_title(
    pool: ConnectionPool[Connection[DictRow]],
    owner_session_id: str,
    thread_id: str,
    title: str,
) -> None:
    with pool.connection() as conn:
        conn.execute(
            """
            UPDATE chat_sessions
            SET title = %s, updated_at = now()
            WHERE thread_id = %s AND owner_session_id = %s
            """,
            (title, thread_id, owner_session_id),
        )


def touch_session(
    pool: ConnectionPool[Connection[DictRow]], owner_session_id: str, thread_id: str
) -> None:
    """Bump updated_at so the sidebar ordering reflects most-recently-active chats."""
    with pool.connection() as conn:
        conn.execute(
            """
            UPDATE chat_sessions
            SET updated_at = now()
            WHERE thread_id = %s AND owner_session_id = %s
            """,
            (thread_id, owner_session_id),
        )


def list_sessions(
    pool: ConnectionPool[Connection[DictRow]], owner_session_id: str
) -> list[dict]:
    """Return all sessions ordered by most recently active first."""
    with pool.connection() as conn:
        conn.row_factory = dict_row
        return conn.execute(
            """
            SELECT thread_id, title, created_at, updated_at
            FROM chat_sessions
            WHERE owner_session_id = %s
            ORDER BY updated_at DESC
            """,
            (owner_session_id,),
        ).fetchall()


def session_exists(
    pool: ConnectionPool[Connection[DictRow]], owner_session_id: str, thread_id: str
) -> bool:
    with pool.connection() as conn:
        return conn.execute(
            """
            SELECT 1 FROM chat_sessions
            WHERE thread_id = %s AND owner_session_id = %s
            """,
            (thread_id, owner_session_id),
        ).fetchone() is not None
