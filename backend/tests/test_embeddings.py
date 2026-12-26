from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from app.embeddings import DIMENSIONS, embed_chunks


def test_long_passage_keeps_tail_and_chunk_order() -> None:
    model = MagicMock()
    tokenizer = model.model.tokenizer
    tokenizer.encode.side_effect = lambda text: MagicMock(overflowing=len(text) > 6)
    first, second, third = np.eye(3, DIMENSIONS)
    model.embed.return_value = [first, second, third]
    with patch("app.embeddings._model", return_value=model):
        long, short = embed_chunks(["first last", "next"])
    assert model.embed.call_args.args[0] == ["first", " last", "next"]
    np.testing.assert_allclose(long, (first + second) / np.sqrt(2))
    np.testing.assert_allclose(short, third)


@pytest.mark.parametrize("bad", [np.zeros(DIMENSIONS), np.ones(10)])
def test_reject_invalid_vector(bad: np.ndarray) -> None:
    model = MagicMock()
    model.model.tokenizer.encode.return_value.overflowing = []
    model.embed.return_value = [bad]
    with patch("app.embeddings._model", return_value=model), pytest.raises(ValueError):
        embed_chunks(["test"])
