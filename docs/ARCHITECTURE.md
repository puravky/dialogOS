# How dialogOS handles a research question

[System overview](../README.md#system-architecture) · [Design decisions](DECISIONS.md) · [Setup](SETUP.md)

## From upload to citation

[PDF ingestion](../backend/app/api/documents.py) starts when the reader
attaches a file. The API accepts unencrypted PDFs up to 5 MiB, 100 pages
and 500,000 extracted characters. It keeps the original in a private
Supabase Storage bucket.

[Chunking](../backend/app/documents.py) stays within each page so a citation
always points to one page in the viewer. Each chunk contains up to 250 words.
A 40-word overlap gives sentences near a boundary a second chance to appear
intact, at the cost of storing some text twice.

[FastEmbed](../backend/app/embeddings.py) runs BGE-small-en-v1.5 on the API
CPU and produces 384-dimensional vectors. [Retrieval](../backend/app/retrieval.py)
uses cosine distance in pgvector to select up to four passages belonging to
the current user and session. The small result set leaves room for the
question and recent history in the prompt.

## How the graph chooses a path

```mermaid
flowchart TD
    Retrieve["Retrieve session passages"] --> Route{"Which sources?"}
    Route -->|None requested| Chat["Stream chat"]
    Route -->|PDFs only| Ground["Check evidence and citations"]
    Route -->|Web or combined| Tool["Search Tavily via MCP"]
    Tool --> Ground
    Ground -->|Valid references| Cited["Answer with citations"]
    Ground -->|Missing or invalid| Decline["Explain the evidence gap"]
```

The [chat graph](../backend/app/graph.py) distinguishes a session without
PDFs from a search that finds no passages. The latter stays on the research
path. With no usable evidence, the graph skips generation and returns a
notice. If web search fails but PDF passages are available, it warns the
reader and continues with those passages.

The [search planner](../backend/app/web.py) sees only the current question.
The API validates one tool call and keeps up to three web results.
For current headlines it requests six news candidates with publication
dates, drops stale and undated items, then prioritizes newer sources.
This searches published coverage. It cannot establish live social rankings.
Web search stays on for follow-ups until disabled or the session is reopened. With the default Groq configuration,
a rate limit on GPT-OSS-120B triggers a retry on GPT-OSS-20B before any
answer text has streamed. If both models are limited, a configured OpenRouter
model takes over automatically before any visible text.

## What crosses the API boundary

Next.js loads session history on the server. For a new question the
[browser](../frontend/src/app/workspace/stream.ts) uses an authenticated
`POST` with `fetch` so it can send the question and bearer token, then consume
server-sent events from FastAPI on the same connection.

| Event | What the UI receives |
| --- | --- |
| `status` | Searching, generating or finalizing |
| `token` | Incremental text, with references on the first checked research chunk |
| `done` | Thread metadata and the completed message with any citations |
| `error` | Failure code and retry information when available |

FastAPI keeps tool messages and internal prompts out of the stream. A
grounded draft is buffered while the validator checks that citation numbers
refer to retrieved records. The server supplies the filenames, pages and
URLs from those records. This adds latency and prevents invented source
IDs from reaching the reader. [Evaluation](RAG_EVALUATION.md) covers the
limits of that check.

The browser reads events continuously and paces bursts independently.
It drains queued text before applying the final message. Stop clears both
the fetch and the display queue. Reduced motion skips the pacing.

## Session controls

The API checks the owner on PATCH and DELETE. A delete transaction locks
the session, removes both LangGraph checkpoint keys through the saver
and cascades the document and passage rows. Storage policy permits object
removal only after commit. If cleanup fails, the API reports this separately.
A crash after commit can leave orphaned files. There is no background retry.

## How a brief survives a refresh

```mermaid
stateDiagram-v2
    [*] --> Pending: Draft from latest cited answer
    Pending --> Rejected: Reject
    Rejected --> Pending: Draft again
    Pending --> Approved: Approve with edits
    Approved --> [*]: Export available
```

The [review graph](../backend/app/briefs.py) copies the latest cited answer
and its references into a separate checkpoint, then pauses with a LangGraph
interrupt. The browser can close while the decision is pending. Unsaved
edits stay in the browser. Approval checks the draft ID and citation set
before resuming the graph. Each session allows one final approved brief.

## Who owns the data?

| Data | Owner and access |
| --- | --- |
| User identity | Supabase Auth issues the access token. FastAPI verifies it on protected requests. |
| Sessions, documents and vectors | Application tables use row-level security. Privileged database connections can bypass it, so the backend also checks ownership explicitly. |
| Conversations and reviews | LangGraph manages checkpoint tables in the private schema. The API checks session ownership before loading state. |
| Original PDFs | Private Supabase Storage objects use user-specific paths. |

## Operating limits

Run one API worker. Scaling to multiple workers would require coordinating
rate limits and session writes across processes. [Optional LangSmith traces](SETUP.md#langsmith-tracing-optional)
record routes, timings and outcomes without conversation text. A successful
HTTP response can still contain a search warning, so inspect the search
outcome when diagnosing missing web citations.
