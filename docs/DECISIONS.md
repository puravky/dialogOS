# Decisions

This file records decisions that would not be obvious from the code. Newest
entries go first. Files under `context/` are historical planning notes and are
not authoritative when they conflict with this file.

## GitHub Actions

Use pull requests to test changes before merging. Pin actions by commit
and verify the Gitleaks archive checksum. Keep repository contents read-only
and grant package writes only to the image job. Publish the tested backend
image on successful main pushes using a full commit SHA tag. Live hosting,
database changes and model calls stay outside the workflow. This keeps
review builds independent of credentials and external provider quotas.

## Backend container

Compose runs one FastAPI worker on port 8000. This preserves the process-local
limits and loads one embedding model. Next.js stays on the host for local
development. Supabase, Groq, Tavily and LangSmith remain hosted.

Use Python 3.12 slim with the existing uv lockfile. Mount uv for the build
step only and install runtime dependencies before copying source so edits
reuse the dependency layer. The API runs as an unprivileged user. Compose
supplies credentials at runtime. Bundle the tokenizer and BGE files during
the build so the first request avoids downloading them. This increases
image size and build time. Load the model in memory only for PDF work.
Mounting the old Compose volume would hide the bundled files. The image contains no
database migrations or automatic initialization steps. For deployment,
build for the target CPU and supply secrets through the hosting platform.

## Embedding resources

On the free Render instance, use one inference thread and a batch size of
one. Eight synthetic passages in a local 512 MiB container used less peak
memory this way. The model, vector dimensions and chunk boundaries stay
the same, so the existing pgvector index needs no backfill.

## Workspace startup

The session list is the first API read after sign-in. Allow up to 70 seconds
for a sleeping Render instance to respond, with a pause between transient
failures. Keep the eight-second history timeout once the server is awake.
Retrying a message or upload could duplicate work, so only the initial
session list gets automatic retries.

## Provider rate limits

Use a separate in-memory cooldown for each model on our single worker.
With the default Groq endpoint, try GPT-OSS-20B after a GPT-OSS-120B
rate limit. Both use the same provider and have separate model quotas.
Keep the smaller model out of custom endpoint configurations. A smaller
model can change answer quality, so the 120B evaluation baseline applies
only to the primary model.

Use the first question as the title when it fits in 64 characters after
whitespace normalization. This saves one model request on short first turns.
Longer questions still use a separate title call.

Honor integer Retry-After seconds on an upstream 429 and otherwise wait 60
seconds before trying that model again. A restart clears the timers.
Provider limits after SSE starts use the model_rate_limited error event.
App admission limits still return HTTP 429 before streaming begins.

Use Nemotron 3.5 Super VL with reasoning disabled for the free OpenRouter
route. It passed the live streaming, PDF, web and combined citation checks.
Gemma was rate limited during the test. Lightning sometimes returned only
a citation, so reject answers that contain no letters or digits outside
the citation markers.

Switch automatically to the configured OpenRouter model only after both
Groq models are limited and before any visible text. Switching mid-answer could mix responses.
Keep the retry inside the affected graph node to avoid replaying a turn.
Disable SDK retries and share the Groq cooldown with title generation so
titles never consume backup quota. The local retrieval model is unchanged.

## Context and concurrency limits

Keep full history for reloads and trim only the prompt. Estimate GPT-OSS
text tokens with tiktoken and reserve space for message framing. Reject a
question over half the input budget before writing it. Keep the question
and sources ahead of history. If evidence alone is too long, shorten the
excerpts together so both PDF and web sources remain represented. Add
complete recent turns until the next pair would exceed the budget.
This can omit an older fact or the end of a long passage. The citation
panel still shows the original retrieved excerpt.

Count authenticated writes over a rolling minute. A single event
loop manages a bounded queue and releases active slots in a request-scoped
dependency after streaming or cancellation. Concurrent writes in one session
get 409 to prevent overlapping checkpoint updates. Different users have
independent active slots and share an overall request budget. Reads remain
available. Limits reset on restart. Use shared coordination before scaling
to several processes. Provider quotas count tokens and calls separately.

## Database timing

Nested LangSmith spans measure elapsed time, including network round trips,
connection checks and any waiting. Checkpoint operations can run concurrently.
Inspect the timeline instead of adding child durations. Reuse a connection
for insert and ownership lookup, and use UPDATE RETURNING to avoid a second
read after conversation activity. Keep the health check for stale connections.

## LangSmith tracing

Use manual LangSmith runs with automatic HTTP-request tracing disabled.
Each chat request has one root spanning the SSE response. Its children
measure PDF retrieval, web planning plus MCP, answer generation and optional
title generation. Search failures can still yield successful PDF answers,
so record the search outcome separately from HTTP status. Uploads and
review actions have standalone traces. Human wait time stays outside model
latency. Trace fields are fixed labels, counts, flags and error classes.

Exclude prompts, answers, excerpts, search queries, filenames, source URLs,
thread and user IDs, credentials and exception messages. This trades away
prompt replay and automatic token accounting. Traces are opt-in and sent
after completion. A process crash can lose an unfinished trace. Run the
RAG evaluation separately to measure correctness.

## Human review of research briefs

Snapshot the latest cited answer and its sources in a separate LangGraph
checkpoint under `brief:<thread UUID>`. This lets chat continue during review
and avoids an extra model call that could change claims or references.
The review node pauses with `interrupt`. Approval or rejection resumes it
with `Command`. A new draft after rejection gets a fresh ID so an old tab
cannot approve it. Only approved snapshots can be exported.

Keep one approved brief per session. The editor saves changes on approval.
The server checks citation numbers while the reviewer checks factual support.
The per-session lock covers one API process. Multiple workers will need
shared concurrency control. Session deletion clears both checkpoint IDs.

## One web search per question

Keep the opt-in toggle active for follow-ups in the open session. LangGraph
routes by the toggle and the presence of attached PDFs. Ordinary chat and
PDF-only turns incur no planner call. With search enabled, Groq generates
a single structured tool call from the current question alone. The server
validates the tool name and query, fixes the other parameters and invokes
Tavily over MCP using the Python SDK. The planner and tool share 25 seconds.
If planning is rate limited, unsupported or malformed, send up to 400
characters of the current question directly to search. Never include
attachments or prior messages. If all answer models are rate limited,
return inline links so the reader can still inspect the results.

Limit web evidence to three deduplicated HTTP(S) results of 1,200 characters
each alongside up to four PDF passages. The final model receives numbered
excerpts without tools. The server resolves references to retrieved records
and persists only cited sources in answer metadata. Search errors produce
a visible warning. Keyless access shares an IP quota. Search snippets may
be stale or incomplete and citation checks do not prove claim support.

## RAG evaluation

Start with labeled synthetic evidence, deterministic scoring and optional
live generation. Local ranking uses the same normalized vectors and top-k
setting as the application. It avoids storing fixtures in hosted sessions.
Inspect drafts behind abstentions to separate model refusals from rejected
citations. Only the synthetic evaluation command prints these drafts.
Keep real PDF ingestion and claim-level support as separate checks.

## Session-scoped PDF answers

LangGraph checks for saved PDFs on each turn. Sessions without PDFs stream
ordinary chat. In PDF sessions the latest question is embedded locally.
Both the user and thread constrain exact cosine search because the backend
database connection can bypass RLS. Start with four passages of up to
2,400 characters each to bound context. Evaluate recall before setting
a similarity threshold. Nearest neighbors can still be irrelevant.

Send numbered passages and up to four recent messages to Groq. Buffer PDF
answers until the server checks that citation numbers exist. Missing or
invalid references trigger an insufficient-evidence response. This checks
reference identity only. Readers can inspect the text to verify support.
Each saved answer includes its cited excerpts and database metadata so
reloading preserves the original references. Source numbers are per answer.

## PDF embeddings

Use BAAI/bge-small-en-v1.5 locally through FastEmbed for English PDFs.
It costs CPU time during save and avoids sending passages to an embedding
provider. Keep one 384-dimensional vector per chunk in Postgres. If the
tokenizer would truncate a passage at 512 tokens, split it for inference
and normalize the average vector. This keeps citations stable but can
dilute a detail from one part of a dense passage.

Start with exact cosine search within an owned session when retrieval lands.
Measure latency before adding an approximate index. Changing models requires
re-embedding all chunks, even if dimensions match.

## Private documents and chunking

Attaching a PDF saves and indexes it immediately. The first upload can
create a session because storage policies check ownership. The filename
remains the title if the first question fails to generate one.
FastAPI validates the file, then embeds each distinct passage once while
uploading the original privately. Each occurrence retains its page number.
The file is stored
under a generated user/thread/document path using the caller's JWT. The
document and chunks commit together. If indexing or the database write fails, the API
attempts to remove the uploaded object. Reopening loads attachment names.

Start with 250 whitespace-separated words per chunk and repeat 40 words
between adjacent chunks on the same page. A 600-word page covers 1–250,
211–460 and 421–600. This gives context around boundaries while limiting
duplicate retrieval. Blank pages produce no chunks. Page numbers start at
one and chunk indices start at zero within a document. This baseline assumes
space-separated text. Check the embedding tokenizer's input limit before
indexing and tune for passage recall and redundant results.

## PDF extraction

Send a single PDF as the request body. FastAPI authenticates the caller,
counts bytes as they arrive and runs pypdf in a worker thread. Page numbers
start at one and include blank pages so citations match the PDF viewer.
The composer only shows processing status and filenames. Readers can
expand a citation under an answer to inspect the relevant excerpt.

The local MVP accepts 5 MiB, 100 pages and 500,000 extracted characters.
Compressed content can consume more resources during parsing. Before opening
uploads to the public, isolate parsing with time and memory limits.

## Checkpoint privacy

Use the same private search path during setup and runtime. FastAPI qualifies
metadata queries with the public schema. Browser roles can read their own
session metadata under RLS, while only the backend changes session ownership
records. Keep the private schema out of the Supabase Data API.

## Stopping generation

Abort the browser request and let FastAPI cancel generation on disconnect.
Keep partial text visible locally. A reload uses the server checkpoint because
the graph may already have saved a turn when the user presses Stop. Avoid
automatic retries because replaying a POST can duplicate a message.

## Research scope

Start with page-level PDF evidence. Add a single bounded Tavily search via
MCP once document retrieval works. Both paths must retain source identifiers
so readers can inspect claims before approving a brief. A valid identifier
only proves that the source exists. Evaluate claim support separately.

Use email and password for the first private workspace. Next.js refreshes
cookies in Proxy and checks the user on the server before loading sessions.
FastAPI independently verifies the bearer token and thread ownership.

## 2026-11-01: Streaming contract

**Decision:** Consume LangGraph's typed v2 `messages` stream internally and
translate it into versioned `status`, `token`, `done`, and sanitized `error`
SSE events. Use authenticated `POST` requests from a streaming `fetch` client.

**Why:** LangGraph runtime events are an implementation detail and will expand
as tools and subgraphs are added. A small public contract prevents those
changes from leaking into the frontend. Native `EventSource` cannot send the
bearer header or request body this endpoint requires, while `fetch` can consume
the same SSE wire format without automatic duplicate retries.

## 2026-11-01: Authentication and ownership enforcement

**Decision:** Verify asymmetric Supabase access tokens against the project's
JWKS in FastAPI, then check `thread_id` and `user_id` together before accessing
LangGraph state.

**Why:** A valid token proves identity, not resource ownership. Returning the
same 404 for missing and foreign threads avoids revealing whether another
user's thread exists. RLS remains defense in depth for direct Supabase access;
the privileged backend still performs authorization explicitly.

## 2026-11-01: Checkpoint schema lifecycle

**Decision:** Initialize LangGraph checkpoint tables with the installed
`AsyncPostgresSaver.setup()` command and never reproduce those tables in an app
migration.

**Why:** LangGraph owns that internal schema and its version upgrades. Running
setup as an explicit deployment step prevents every application replica from
attempting migrations during startup.

## 2026-11-01: Product identity

**Decision:** Build dialogOS as a multi-user agentic research workspace rather
than a general-purpose chatbot.

**Why:** Private-document research, live web research, and reviewed research
briefs give RAG, MCP tools, agent routing, streaming, and human-in-the-loop
execution concrete product roles.

## 2026-11-01: Application boundaries

**Decision:** Use two deployable application services: a Next.js frontend and a
FastAPI backend containing the LangGraph runtime. Supabase remains managed
infrastructure.

**Why:** The UI and agent runtime have different responsibilities and deployment
needs. A separate agent microservice would add distributed-system complexity
without helping this project.

## 2026-11-01: Persistence boundaries

**Decision:** Keep Supabase Auth users, application-owned metadata, and
LangGraph-owned checkpoint tables separate.

**Why:** Each dataset has a different owner and lifecycle. In particular, the
application must not couple itself to LangGraph's internal checkpoint schema.

## 2026-11-01: Retrieval storage

**Decision:** Use private Supabase Storage for source files and pgvector for
durable document chunks and embeddings.

**Why:** Process-local FAISS state complicates restarts and horizontal scaling.
pgvector reuses the existing database and supports ownership-aware retrieval.

## 2026-11-01: MCP integration

**Decision:** Introduce MCP through Tavily's maintained MCP server after the
basic tool loop works.

**Why:** This demonstrates the distinction between model tool calling and a
standardized tool transport without inventing an artificial integration.

## 2026-11-01: Runtime and package managers

**Decision:** Use Node.js 26 with npm for the frontend and Python 3.12 with `uv`
for the backend.

**Why:** Node.js 26 is an active LTS runtime. Python 3.12 has broad support
across the Python AI ecosystem and is a conservative deployment target.

## Open decisions

- Production FastAPI host
- Initial per-user and global rate limits
- Checkpoint retention and deletion recovery behavior
- Whether email/password alone is sufficient for the public demo
