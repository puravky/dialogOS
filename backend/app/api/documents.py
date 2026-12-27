from io import BytesIO
from urllib.parse import unquote
from uuid import UUID

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.auth import CurrentUser
from app.documents import Document, PageText, list_documents, save_document
from app.tracing import record

router = APIRouter(prefix="/api/documents", tags=["documents"])
MAX_BYTES = 5 * 1024 * 1024
MAX_PAGES = 100
MAX_CHARACTERS = 500_000


def extract_pages(source: BytesIO) -> list[PageText]:
    try:
        reader = PdfReader(source)
        if reader.is_encrypted:
            raise HTTPException(422, "Choose a PDF without password protection.")
        if len(reader.pages) > MAX_PAGES:
            raise HTTPException(413, "Choose a PDF with at most 100 pages.")

        pages = []
        total = 0
        for number, page in enumerate(reader.pages, start=1):
            text = page.extract_text().replace("\x00", "").strip()
            total += len(text)
            if total > MAX_CHARACTERS:
                raise HTTPException(413, "Too much text. Try a shorter PDF.")
            # Keep blank pages so citations match the original PDF viewer.
            pages.append(PageText(number=number, text=text))
    except (PyPdfError, ValueError, IndexError, KeyError, RecursionError) as exc:
        raise HTTPException(422, "Couldn’t read this PDF. Try another file.") from exc

    if not total:
        raise HTTPException(422, "No text found. Scanned PDFs need OCR first.")
    return pages


PDF_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "application/pdf": {"schema": {"type": "string", "format": "binary"}}
        },
    }
}


async def read_pdf(
    request: Request, response: Response
) -> tuple[bytes, list[PageText]]:
    if (
        request.headers.get("content-type", "").split(";")[0].lower()
        != "application/pdf"
    ):
        raise HTTPException(415, "Choose a PDF file.")

    with BytesIO() as source:
        async for chunk in request.stream():
            if source.tell() + len(chunk) > MAX_BYTES:
                raise HTTPException(413, "Choose a PDF up to 5 MiB.")
            source.write(chunk)
        source.seek(0)
        if source.read(5) != b"%PDF-":
            raise HTTPException(415, "This file is not a PDF.")
        source.seek(0)
        response.headers["Cache-Control"] = "no-store"
        return source.getvalue(), await run_in_threadpool(extract_pages, source)


@router.post("/extract", openapi_extra=PDF_BODY)
async def extract_pdf(
    request: Request, response: Response, user: CurrentUser
) -> list[PageText]:
    _, pages = await read_pdf(request, response)
    return pages


@router.get("/{thread_id}")
async def documents(
    thread_id: UUID, request: Request, response: Response, user: CurrentUser
) -> list[Document]:
    response.headers["Cache-Control"] = "no-store"
    return await list_documents(request.app.state.pool, user.id, thread_id)


def storage_client(request: Request) -> httpx.AsyncClient:
    settings = request.app.state.settings
    return httpx.AsyncClient(
        base_url=str(settings.supabase_url).rstrip("/") + "/storage/v1/object/",
        headers={
            "apikey": settings.supabase_publishable_key,
            "Authorization": request.headers["authorization"],
        },
        timeout=30,
    )


@router.post("/{thread_id}", status_code=201, openapi_extra=PDF_BODY)
async def store_pdf(
    thread_id: UUID,
    request: Request,
    response: Response,
    user: CurrentUser,
) -> Document:
    settings = request.app.state.settings
    if not settings.supabase_publishable_key:
        raise HTTPException(503, "Storage is not configured.")
    filename = unquote(request.headers.get("x-filename", "")).strip()
    if not 1 <= len(filename) <= 255 or not filename.isprintable():
        raise HTTPException(422, "Invalid file name.")
    pdf, pages = await read_pdf(request, response)
    async with storage_client(request) as storage:
        doc = await save_document(
            request.app.state.pool,
            storage,
            user.id,
            thread_id,
            filename,
            pdf,
            pages,
        )
        record(pages=doc.page_count, chunks=doc.chunk_count)
        return doc
