from io import BytesIO
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.api.documents import MAX_BYTES
from app.auth import AuthenticatedUser, get_current_user
from app.documents import PageText, chunk_pages, save_document
from app.main import create_app
from app.retrieval import retrieve

URL = "/api/documents/extract"
PDF = {"Content-Type": "application/pdf"}


def sample(*texts: str, locked: bool = False) -> bytes:
    writer = PdfWriter()
    for text in texts:
        page = writer.add_blank_page(width=300, height=300)
        if text:
            font = DictionaryObject(
                {
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type1"),
                    NameObject("/BaseFont"): NameObject("/Helvetica"),
                }
            )
            page[NameObject("/Resources")] = DictionaryObject(
                {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
            )
            stream = DecodedStreamObject()
            stream.set_data(f"BT /F1 12 Tf 20 200 Td ({text}) Tj ET".encode())
            page[NameObject("/Contents")] = stream
    if locked:
        writer.encrypt("test")
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


@pytest.fixture
def client() -> TestClient:
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
        uuid4(), None
    )
    return TestClient(app)


def test_requires_login() -> None:
    app = create_app()
    app.state.token_verifier = object()
    assert TestClient(app).post(URL, headers=PDF, content=b"bad").status_code == 401


def test_extract_preserves_page_numbers(client: TestClient) -> None:
    response = client.post(URL, headers=PDF, content=sample("First", "", "Last"))
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == [
        {"number": 1, "text": "First"},
        {"number": 2, "text": ""},
        {"number": 3, "text": "Last"},
    ]


def test_rejects_invalid_documents(client: TestClient) -> None:
    for body, status in [
        (b"not a PDF", 415),
        (b"%PDF-broken", 422),
        (sample(""), 422),
        (sample("Private", locked=True), 422),
        (sample(*([""] * 101)), 413),
        (b"x" * (MAX_BYTES + 1), 413),
    ]:
        assert client.post(URL, headers=PDF, content=body).status_code == status


def test_chunk_overlap_and_page_boundaries() -> None:
    words = [str(i) for i in range(600)]
    pages = [
        PageText(number=1, text=" ".join(words)),
        PageText(number=2, text=""),
        PageText(number=3, text=" ".join(words[:250])),
    ]
    chunks = chunk_pages(pages)
    assert [chunk.number for chunk in chunks] == [1, 1, 1, 3]
    assert [chunk.text.split() for chunk in chunks] == [
        words[:250],
        words[210:460],
        words[420:],
        words[:250],
    ]


async def test_foreign_thread_cannot_upload() -> None:
    storage = AsyncMock()
    with (
        patch(
            "app.documents.ChatSessionRepository.ensure_owned",
            return_value=(None, False),
        ),
        pytest.raises(HTTPException) as exc,
    ):
        await save_document(MagicMock(), storage, uuid4(), uuid4(), "a.pdf", b"", [])
    assert exc.value.status_code == 404
    storage.post.assert_not_awaited()


@pytest.mark.parametrize("fail", [False, True])
async def test_save_and_cleanup(fail: bool) -> None:
    storage = AsyncMock()
    storage.post.return_value = MagicMock()
    storage.request.return_value = MagicMock()
    pool = MagicMock()
    conn = MagicMock()
    pool.connection.return_value.__aenter__.return_value = conn
    cur = conn.cursor.return_value.__aenter__.return_value
    cur.rowcount = 1
    cur.execute = AsyncMock()
    cur.executemany = AsyncMock(side_effect=RuntimeError if fail else None)
    user, thread = uuid4(), uuid4()
    pages = [
        PageText(number=1, text=""),
        PageText(number=2, text="Evidence"),
        PageText(number=3, text="Evidence"),
    ]
    with (
        patch(
            "app.documents.ChatSessionRepository.ensure_owned",
            return_value=(True, False),
        ),
        patch("app.documents.embed_chunks", return_value=[[1.0]]) as embed,
    ):
        operation = save_document(pool, storage, user, thread, "a.pdf", b"pdf", pages)
        if fail:
            with pytest.raises(RuntimeError):
                await operation
            path = storage.post.await_args.args[0].split("/", 1)[1]
            storage.request.assert_awaited_once_with(
                "DELETE", "research-pdfs", json={"prefixes": [path]}
            )
        else:
            doc = await operation
            assert doc.object_path == f"{user}/{thread}/{doc.id}.pdf"
            assert doc.chunk_count == 2
            embed.assert_called_once_with(["Evidence"])
            assert cur.executemany.await_args is not None
            assert cur.executemany.await_args.args[1] == [
                (doc.id, 0, 2, "Evidence", "[1.0]"),
                (doc.id, 1, 3, "Evidence", "[1.0]"),
            ]
            storage.request.assert_not_awaited()


@pytest.mark.parametrize("created", [True, False])
async def test_embedding_failure_cleans_up_upload(created: bool) -> None:
    storage = AsyncMock()
    storage.post.return_value = MagicMock()
    storage.request.return_value = MagicMock()
    pool = MagicMock()
    conn = pool.connection.return_value.__aenter__.return_value
    conn.execute = AsyncMock()
    with (
        patch(
            "app.documents.ChatSessionRepository.ensure_owned",
            return_value=(True, created),
        ),
        patch("app.documents.embed_chunks", side_effect=RuntimeError),
        pytest.raises(HTTPException) as exc,
    ):
        await save_document(
            pool,
            storage,
            uuid4(),
            uuid4(),
            "a.pdf",
            b"pdf",
            [PageText(number=1, text="Evidence")],
        )
    assert exc.value.status_code == 503
    assert conn.execute.await_count == int(created)
    storage.request.assert_awaited_once()


@pytest.mark.parametrize("attached", [False, True])
async def test_retrieval_distinguishes_missing_files_from_empty_results(attached):
    user, thread = uuid4(), uuid4()
    pool = MagicMock()
    conn = pool.connection.return_value.__aenter__.return_value
    conn.execute.return_value.fetchone.return_value = {"found": 1} if attached else None
    with (
        patch("app.retrieval.embed_chunks", return_value=[[1.0]]) as embed,
        patch("app.retrieval._nearest", return_value=[]) as nearest,
    ):
        result = await retrieve(pool, user, thread, "Question")
    assert conn.execute.await_args.args[1] == (user, thread)
    if attached:
        assert result == []
        nearest.assert_awaited_once_with(pool, user, thread, [1.0])
    else:
        assert result is None
        embed.assert_not_called()
        nearest.assert_not_awaited()
