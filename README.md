# dialogOS

A research assistant for comparing PDFs with web sources and turning the
findings into a reviewed Markdown brief. Readers can open each citation,
check the passage behind a claim, and edit the brief before export.

[Live demo](https://dialogos-pi.vercel.app) · [Architecture](docs/ARCHITECTURE.md) · [Local setup](docs/SETUP.md) · [Evaluation](docs/RAG_EVALUATION.md)

## Try a research session

1. Sign in and attach a public, text-based PDF, such as a paper on retrieval-augmented generation.
2. Enable **Web search** and ask *How does this paper evaluate retrieval? Compare its approach with one published RAG benchmark. Cite both sources.*
3. Select an inline reference or expand its source to compare the answer with the PDF passage or web snippet.
4. Select **Draft brief from latest cited answer**, edit the findings, then approve and download the Markdown brief.

Use public material for the demo. The model provider receives relevant excerpts
and recent context. When both primary models hit their limits, a configured
external provider may receive the same context automatically. Web search sends a query derived from the current question
to Tavily. The hosted API can take about a minute to wake up.

## System architecture

```mermaid
flowchart TD
    UI["Browser"] -->|Pages and session history| Next["Next.js on Vercel"]
    Next -->|Authenticated reads| API["FastAPI + LangGraph on Render"]
    UI <-->|Questions and SSE responses| API
    Next --> Auth["Supabase Auth"]
    API --> DB["Postgres + pgvector"]
    API --> Files["Private PDF storage"]
    API --> LLM["Groq with automatic fallback"]
    API --> Search["Tavily via MCP"]
```

The Next.js frontend loads saved sessions. The browser sends questions directly
to FastAPI, which runs LangGraph in the same process. This keeps the streaming
path short and leaves one backend service to deploy.

| Design choice | Why it matters |
| --- | --- |
| Postgres with pgvector | Retrieval filters by owner and session in the same query that ranks passages. |
| Two response paths | Chat streams immediately. Research answers wait for citation checks before displaying the answer. |
| Explicit web search | One tool call per requested search bounds the work and keeps PDF text out of the query planner. |
| Checkpointed review | A pending brief survives a refresh. Only approval unlocks export. |

[Follow a question through the graph](docs/ARCHITECTURE.md) or browse the [design decisions](docs/DECISIONS.md).

## How well does it work?

On a [nine-question synthetic evaluation](docs/RAG_EVALUATION.md), the recorded
GPT-OSS-120B run after prompt and citation changes achieved the following results.

| Passage recall at 4 | Expected facts | Exact cited pages | Unsupported questions declined |
| --- | --- | --- | --- |
| 100% | 7/7 | 6/7 | 2/2 |

One answer reported both volunteer counts correctly, then suggested a reason
for the discrepancy that neither source established. Citation checks can
catch an unknown reference. A reader still needs to check whether the passage
supports the claim. This small regression set uses local ranking and skips PDF
ingestion and the deployed database.

## Verification

The [CI workflow](.github/workflows/ci.yml) runs backend tests, builds the
frontend, exercises it in Chromium with mock services, and checks the packaged
API with networking disabled. Browser tests cover interrupted streams, session
switching, citations and brief approval. The [setup guide](docs/SETUP.md)
covers live service checks.

A local PostgreSQL 17 experiment compared two ways to decide whether to run
PDF retrieval. The previous query listed every attachment. The current query
checks for one row belonging to the signed-in user and thread, then releases
the connection before embedding the question.

| Files in thread | List metadata | Check existence |
| --- | ---: | ---: |
| 1 | 0.013 ms | 0.004 ms |
| 10 | 0.014 ms | 0.004 ms |
| 100 | 0.028 ms | 0.004 ms |

These are median database execution times over 500 warm runs per query on
synthetic session and document tables with the thread index. The main benefit
is avoiding metadata transfer and validation as attachments accumulate.
Network, embedding and generation time are outside this measurement.

## Run locally

Follow the [setup guide](docs/SETUP.md) to configure Supabase, Groq and the
checkpoint tables. Then start the two services in separate terminals.

```bash
cd backend
uv run uvicorn app.main:app --reload
```

```bash
cd frontend
npm ci
npm run dev
```

Open [localhost:3000](http://localhost:3000). The [Docker option](docs/SETUP.md#run-the-backend-in-docker)
packages the API and embedding model. [GitHub Actions](.github/workflows/ci.yml)
runs automated checks and publishes the backend image on successful pushes to main.

**Current limits** · Scanned PDFs require OCR before upload. The API uses
one worker because request limits and write locks live in memory. Model and
search availability depend on provider quotas.
