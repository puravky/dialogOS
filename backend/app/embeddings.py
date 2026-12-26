from __future__ import annotations

from functools import cache
from threading import Lock
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from fastembed import TextEmbedding
    from tokenizers import Tokenizer

MODEL = "BAAI/bge-small-en-v1.5"
DIMENSIONS = 384
_lock = Lock()


@cache
def _model() -> TextEmbedding:
    from fastembed import TextEmbedding

    # The hosted API has a fraction of a CPU. Extra inference threads contend for it.
    return TextEmbedding(MODEL, threads=1)


def _parts(text: str, tokenizer: Tokenizer) -> list[str]:
    if not tokenizer.encode(text).overflowing:
        return [text]
    # Keep the stored chunk and its page reference intact.
    middle = len(text) // 2
    split = text.rfind(" ", 0, middle)
    if split < middle // 2:
        split = middle
    return _parts(text[:split], tokenizer) + _parts(text[split:], tokenizer)


def embed_chunks(texts: list[str]) -> list[list[float]]:
    # Bound CPU and memory when several users save PDFs simultaneously.
    with _lock:
        model = _model()
        tokenizer: Tokenizer | None = getattr(model.model, "tokenizer", None)
        if tokenizer is None or not tokenizer.truncation:
            raise RuntimeError("Expected a tokenizer with a configured input limit")
        groups = [_parts(text, tokenizer) for text in texts]
        parts = [part for group in groups for part in group]
        # Process one passage at a time to limit peak memory on the 512 MiB host.
        vectors = iter(model.embed(parts, batch_size=1))
        result = []
        for group in groups:
            vector = np.mean([next(vectors) for _ in group], axis=0)
            norm = np.linalg.norm(vector)
            if vector.shape != (DIMENSIONS,) or not np.isfinite(norm) or norm == 0:
                raise ValueError("Invalid document embedding")
            result.append((vector / norm).tolist())
        return result
