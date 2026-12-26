# dialogOS

A research assistant for comparing PDFs with web sources and turning the
findings into a reviewed Markdown brief. Readers can open each citation,
check the passage behind a claim, and edit the brief before export.

[Live demo](https://dialogos-pi.vercel.app) · [Architecture](docs/ARCHITECTURE.md) · [Local setup](docs/SETUP.md) · [Evaluation](docs/RAG_EVALUATION.md)

## Try a research session

1. Sign in and attach a public, text-based PDF, such as a paper on retrieval-augmented generation.
2. Enable **Web search** and ask *How does this paper evaluate retrieval? Compare its approach with one published RAG benchmark. Cite both sources.*
3. Expand a numbered citation to compare the answer with the PDF passage or web snippet.
4. Select **Draft brief from latest cited answer**, edit the findings, then approve and download the Markdown brief.

Use public material for the demo. The model provider receives relevant excerpts
and recent context. Web search sends a query derived from the current question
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
    API --> LLM["Groq or opt-in OpenRouter"]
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
