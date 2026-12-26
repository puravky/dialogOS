import json

import psycopg

from app.config import get_settings
from app.embeddings import embed_chunks


def main() -> None:
    url = get_settings().database_url
    if url is None:
        raise RuntimeError("DIALOGOS_DATABASE_URL is required")

    with psycopg.connect(url.get_secret_value(), autocommit=True) as conn:
        while rows := conn.execute(
            """select document_id, chunk_index, content from public.document_chunks
               where embedding is null order by document_id, chunk_index limit 32"""
        ).fetchall():
            vectors = embed_chunks([row[2] for row in rows])
            with conn.transaction(), conn.cursor() as cur:
                cur.executemany(
                    """update public.document_chunks
                       set embedding = %s::extensions.vector
                       where document_id = %s and chunk_index = %s
                         and embedding is null""",
                    [
                        (json.dumps(vector), row[0], row[1])
                        for row, vector in zip(rows, vectors, strict=True)
                    ],
                )
                print(f"Updated {cur.rowcount} chunks")


if __name__ == "__main__":
    main()
