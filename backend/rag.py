"""
RAG (Retrieval-Augmented Generation) module for dialogOS.

Provides a per-session FAISS vector store built from a user-uploaded PDF,
exposed as a LangChain tool the LLM can call on demand.

Lifecycle:
  1. User uploads a PDF → build_rag_tool(session_id, pdf_bytes)
  2. Tool is registered in rag_registry keyed by session_id
  3. chat_node includes the tool via llm.bind_tools() for that session
"""

import tempfile
import os

from langchain_community.document_loaders import PyPDFLoader
from langchain_community.vectorstores import FAISS
from langchain_community.embeddings import HuggingFaceEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_core.tools import StructuredTool


# ---------------------------------------------------------------------------
# Embedding model — loaded once and shared across all sessions
# ---------------------------------------------------------------------------

_embeddings: HuggingFaceEmbeddings | None = None


def get_embeddings() -> HuggingFaceEmbeddings:
    """Lazy-load the embedding model once per process lifetime."""
    global _embeddings
    if _embeddings is None:
        _embeddings = HuggingFaceEmbeddings(
            model_name="sentence-transformers/all-MiniLM-L6-v2",
            model_kwargs={"device": "cpu"},
            encode_kwargs={"normalize_embeddings": True},
        )
    return _embeddings


# ---------------------------------------------------------------------------
# Per-session RAG tool registry
# ---------------------------------------------------------------------------

class RAGRegistry:
    """In-memory registry mapping session_id -> retrieve tool."""

    def __init__(self) -> None:
        self._tools: dict[str, object] = {}

    def register(self, session_id: str, tool: object) -> None:
        self._tools[session_id] = tool

    def get(self, session_id: str) -> object | None:
        return self._tools.get(session_id)

    def has(self, session_id: str) -> bool:
        return session_id in self._tools

    def remove(self, session_id: str) -> None:
        self._tools.pop(session_id, None)


rag_registry = RAGRegistry()


# ---------------------------------------------------------------------------
# PDF → FAISS pipeline
# ---------------------------------------------------------------------------

def build_rag_tool(session_id: str, pdf_bytes: bytes) -> object:
    """Build a FAISS retriever tool from raw PDF bytes and register it."""
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(pdf_bytes)
        tmp_path = tmp.name

    try:
        raw_docs = PyPDFLoader(tmp_path).load()
    finally:
        os.unlink(tmp_path)

    if not raw_docs:
        raise ValueError("The uploaded PDF appears to be empty or could not be parsed.")

    docs = RecursiveCharacterTextSplitter(
        chunk_size=1000,
        chunk_overlap=200,
        separators=["\n\n", "\n", ". ", " ", ""],
    ).split_documents(raw_docs)

    if not docs:
        raise ValueError("No text could be extracted from the PDF after splitting.")

    retriever = FAISS.from_documents(docs, get_embeddings()).as_retriever(
        search_type="mmr",
        search_kwargs={"k": 5, "fetch_k": 20},
    )

    def _retrieve(query: str) -> str:
        """Retrieve relevant passages from the uploaded PDF document."""
        results = retriever.invoke(query)
        if not results:
            return "No relevant information found in the uploaded PDF for this query."
        parts = [
            f"[Chunk {i} | Page {doc.metadata.get('page', '?')}]\n{doc.page_content.strip()}"
            for i, doc in enumerate(results, start=1)
        ]
        return "\n\n---\n\n".join(parts)

    tool = StructuredTool.from_function(
        func=_retrieve,
        name="retrieve_from_pdf",
        description=(
            "Search and retrieve relevant passages from the PDF document that the user has uploaded. "
            "Use this tool whenever the user asks questions about their document, its contents, "
            "specific topics within it, or requests a summary of any section. "
            "Input should be a precise natural-language query."
        ),
    )

    rag_registry.register(session_id, tool)
    return tool
