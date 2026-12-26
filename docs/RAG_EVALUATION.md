# RAG evaluation

Run `uv run python scripts/evaluate_rag.py` from `backend/`. Add `--live`
to call Groq for all nine questions. Each question starts with empty history.
The script prints the ranked passages and, in live mode, the answer and
citations. For a fallback, inspect the draft to see whether the model
explicitly returned `NO_EVIDENCE` or citation validation rejected the reply.

## What the scores mean

| Metric | Calculation | What to investigate on a miss |
| --- | --- | --- |
| Recall@4 | Average fraction of required passages in the first four results per answerable question | Query phrasing, embeddings and ranking |
| Expected facts | Fraction of answerable questions containing every labeled word or number | Omitted facts, alternate wording or false refusals |
| Exact citation set | Fraction of answerable questions citing exactly the labeled pages | Missing evidence or distracting extra sources |
| Abstention | Fraction of unsupported questions returning the app's insufficient-evidence reply | Unsupported answers or validation failures |

If a comparison needs two sources and only one is retrieved, its recall is
50%. Unsupported questions have no required pages and only count toward
abstention. A model that refuses everything will score zero on expected facts.

## First live baseline

Nine synthetic passages represent three documents. Five single-source
questions, two comparisons and two missing facts exercise the same BGE
model, prompt and citation validator as chat. Local cosine ranking skips
PDF parsing, chunking, access controls, pgvector and the streaming API.

| Run with GPT-OSS-120B | Recall@4 | Expected facts | Exact citation set | Abstention |
| --- | --- | --- | --- | --- |
| Initial | 100% | 4/7 | 3/7 | 2/2 |
| Diagnostic rerun | 100% | 5/7 | 4/7 | 2/2 |
| After bracket normalization and prompt changes | 100% | 7/7 | 6/7 | 2/2 |

Live outputs vary. This is a small regression set used during development.
The observed change cannot establish an improvement on unseen questions.

## Manual support check

Read each factual claim against its cited text. In the last run the model
correctly reported 137 and 159 volunteers but suggested that excluding 17
forms might explain the discrepancy. No passage established that connection.
Mark this answer as unsupported even though both expected numbers appeared.
Exact page matches also cannot detect swapped citations within an answer.

To expand the set, add a labeled passage to `PAGES` and a question to
`CASES` in `backend/scripts/evaluate_rag.py`. Record the minimum supporting
page IDs and distinctive whole words or numbers. Leave both empty when
the answer is absent. Keep a separate set of real PDFs for future testing.
