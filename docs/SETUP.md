# Running dialogOS

Use Node.js 26, npm, Python 3.12 and uv. You also need a Supabase project
and a Groq API key. Run commands from the repository root unless indicated.
Use a fresh development project so local auth settings stay separate from production.

## Configure the project

Copy the examples once on a fresh checkout.

```bash
cp frontend/.env.example frontend/.env.local
cp backend/.env.example backend/.env
```

Set `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`
in the frontend file. Keep database credentials and provider keys in the backend.

Use the same Supabase project for both services with asymmetric JWT signing.
Enable email/password and set the local Site URL to `http://localhost:3000`.
For email confirmation, use this link in the Confirm signup template

```html
<a href="{{ .SiteURL }}/auth/confirm?token_hash={{ .TokenHash }}">Confirm email</a>
```

## Backend setup

In `backend/.env`, provide a Supabase Postgres
connection string, Supabase project URL, and Groq API key. Use a direct or
session pooler connection on port 5432 for prepared statements. Then apply the
migrations in `supabase/migrations` in filename order on a fresh project.
Keep `dialogos_private` outside the Data API's exposed schemas. Existing public
checkpoints require a separate data migration before switching schemas.

Set `DIALOGOS_SUPABASE_PUBLISHABLE_KEY` to the same publishable key as
the frontend. Create the private `research-pdfs` bucket with the settings in
[the Supabase config](../supabase/config.jsonc).

Initialize LangGraph's checkpoint tables once. Skip the final command if
you plan to run the API in [Docker](#run-the-backend-in-docker).

```bash
cd backend
uv sync
uv run python scripts/setup_checkpoints.py
uv run uvicorn app.main:app --reload
```

For an existing installation with unembedded chunks, apply the embeddings migration first. From
`backend/`, run `uv run python scripts/backfill_embeddings.py` to embed existing
chunks. It skips completed rows and can resume after interruption. The first
backfill with missing vectors or first PDF save downloads BGE-small-en-v1.5.
Subsequent inference runs on the backend CPU.

Run checkpoint setup once per deployment database. LangGraph owns those tables. The application owns only migrations
under `supabase/migrations`.

## Frontend setup

In a second terminal, run

```bash
cd frontend
npm ci
npm run dev
```

Open [localhost:3000](http://localhost:3000) and create an account.
Check that signing out prevents reopening `/workspace`. Test with two users
before storing real research material.

## Using the workspace

Open a new session, send a question with Enter and use Shift + Enter for
line breaks. Stop closes the active stream. Reopening a session loads saved
history, which can differ from an interrupted answer visible in the browser.

**Attach PDF** saves and indexes the document before the first question. Wait for the checkmark
beside its name before sending. Questions in that session use
up to four matching passages from its saved PDFs. The backend sends these
excerpts and recent conversation context to Groq or the authorized backup. Expand a numbered source
below the answer to check its page and passage. Start a new session for
general chat. Only save PDFs you can share with the configured provider.

## Web research

Select **Web search** before sending a question. The toggle resets after
one turn. With attached PDFs, the same answer can cite both types of
evidence. Expand a web citation to read the snippet and open the page.
Include public search terms in the question. The query planner sees only
the current question, so leave out private details and spell out the topic.

The backend uses [Tavily MCP](https://docs.tavily.com/documentation/mcp)
with rate-limited keyless access by default. Optionally set
`DIALOGOS_TAVILY_API_KEY` in `backend/.env` and restart FastAPI for account
limits. If search fails, the reply explicitly says so. Attached PDF evidence
remains available. No additional database migration is required.

## Review and export

After a cited answer, select **Draft brief from latest cited answer**.
Open the references, check each claim, and edit the Markdown while keeping
the numbered citations. A pending draft survives reloads. Unsaved edits
stay in the browser until approval. Reject a draft to start over or approve
it to unlock **Download Markdown**. Approval is final for this session.

## Optional OpenRouter fallback

The default Groq setup tries GPT-OSS-120B first and GPT-OSS-20B on a rate limit.
To enable the optional external backup locally, put
`DIALOGOS_OPENROUTER_API_KEY` in `backend/.env` and set
`NEXT_PUBLIC_OPENROUTER_FALLBACK=true` in `frontend/.env.local`.
Restart the API and Next.js. For hosting, set the key only on the backend
and the public flag before building the frontend.

Open **Answer settings** and select **Allow external backup** for one question.
If both Groq models are rate limited,
OpenRouter and its inference provider may receive the question, recent
history and selected excerpts. Use only public, non-sensitive material.
The backup uses `nvidia/nemotron-3.5-super-vl:free` for chat, search planning and
grounded answers. Free endpoints have separate availability and quota limits.
Titles remain on Groq. Check the [OpenRouter limits](https://openrouter.ai/docs/api/reference/limits)
and [model page](https://openrouter.ai/nvidia/nemotron-3.5-super-vl:free) before enabling it.

## MVP limits

Run a single FastAPI worker. The following defaults can be overridden in
`backend/.env` and take effect on restart.

| Setting | Default | Scope |
| --- | ---: | --- |
| DIALOGOS_INPUT_TOKENS | 6000 | Estimated answer prompt, including history and evidence |
| DIALOGOS_OUTPUT_TOKENS | 2048 | Maximum completion tokens including reasoning |
| DIALOGOS_REQUESTS_PER_MINUTE | 12 | Authenticated POSTs per user |
| DIALOGOS_GLOBAL_REQUESTS_PER_MINUTE | 60 | Authenticated POSTs across this process |
| DIALOGOS_ACTIVE_PER_USER | 2 | Concurrent POSTs across sessions for one user |

One write per session can run at a time. A busy session returns 409.
Rate and user concurrency limits return 429 with a Retry-After header.
Over-budget questions return 413 before generation. Accepted attempts count
even when later validation fails. Token counts use GPT-OSS encoding, with
a vocabulary download on first use outside Docker. First questions up to 64 characters become session titles directly.
For longer questions the title call retains its
512-token cap. Full history remains available after reload.

## Run the backend in Docker

Use Docker Compose from the repository root. Complete the backend configuration
and one-time Supabase setup above first. Keep the Next.js dev server on port
3000. Stop any native FastAPI process using port 8000 before starting Compose.

On a machine with Docker Desktop running, skip to the Compose commands.
For the isolated Colima profile configured on this Mac, run these in each new
terminal that needs Docker access. Start the VM only if it is stopped.

```bash
colima start dialogos --activate=false
export DOCKER_CONFIG="$HOME/.colima/dialogos/cli"
export DOCKER_HOST="unix://$HOME/.colima/dialogos/docker.sock"
```

To reproduce this profile on another Apple Silicon Mac with Homebrew, first
install `docker colima docker-compose docker-buildx` with Homebrew. Create
the profile using `colima start dialogos --activate=false --mount none --cpu 2 --memory 3 --disk 16`.
Create the profile's `cli` directory and put
`{"cliPluginsExtraDirs":["/opt/homebrew/lib/docker/cli-plugins"]}` in
`~/.colima/dialogos/cli/config.json` so Docker finds the Homebrew plugins.

```bash
docker compose up -d --build --wait
docker compose ps
curl -fsS http://localhost:8000/ready
docker compose logs -f api
```

Expect `{"ready":true}`. The health check verifies application startup,
including the database pool. It does not call external AI services. The Docker
build downloads the tokenizer and embedding model. The API loads them from
the image on first use. Supabase, Groq and web search still require network access.
Press Ctrl+C to leave logs. Repeat the up command after editing code or
`backend/.env`. The image has no source bind mount or development reloader.
To stop the API, run `docker compose down`. Run `colima stop dialogos`
to release VM resources on this Mac.

## LangSmith tracing (optional)

1. In [LangSmith](https://smith.langchain.com/), open the new agent menu,
   choose **Connect → Connect an existing agent**, name it dialogOS and copy
   its Agent ID. Use the local environment for development.
2. Under **Settings → API Keys → API Key**, select **Tracing Only**, select
   the same workspace and copy the key. Keep it in the backend only.
3. Set these entries in `backend/.env` for a US workspace.

```dotenv
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=replace-with-your-tracing-key
LANGSMITH_ENDPOINT=https://api.smith.langchain.com
LANGSMITH_AGENT_ID=dialogos
LANGSMITH_AGENT_ENVIRONMENT=local
```

4. Recreate the Docker API with `docker compose up -d --force-recreate --wait`
   or restart native FastAPI from `backend/` using `uv run uvicorn app.main:app --port 8000`.
   Send a question in a new session and open the agent's local traces.
   Look for a completed `chat` trace with route `chat`, `pdf.retrieve`,
   `answer.direct` and `title.generate`. Try Web search to see `web.search`
   and `answer.grounded`. Traces are submitted after the response completes.

### Reading a trace

In LangSmith, select **dialogos → Tracing → local → Traces**. Open a
`chat` row and select **Details**. Look in Outputs for `route` (chat, pdf,
web or combined), `completed`, `citations` and, for web requests, `search`.
Check the child runs for the following signals.

| Run | What to inspect |
| --- | --- |
| `pdf.retrieve` | Passage count and lookup time. Zero is normal in an empty session. |
| `web.search` | Number of results, duration and error class. Includes query planning and MCP. |
| `answer.grounded` | Whether the assistant abstained. Check the cited evidence in dialogOS for correctness. |
| `answer.direct` | Model latency for a chat without sources. |
| `title.generate` | First-turn overhead and whether the fallback title was used. |
| `db.acquire` | Pool wait plus connection health check, nested in the operation. |
| `db.session.*` | Session creation, ownership checks and updates. |
| `db.checkpoint.*` | LangGraph reads, saves and pending writes. |
| `db.documents.list`, `db.documents.exists` and `db.vector.search` | Document lookup and similarity search. |

Chat outputs include `estimated_input_tokens`, `history_turns` and
`history_trimmed` when an answer prompt was built.

An HTTP 200 can accompany a failed search when the app returns a fallback.
Inspect the child error and the root search outcome together. Total duration
includes work outside the measured steps, such as checkpoint reads and writes.
Uploads and human reviews have separate root traces. Look for `pdf.upload`
with page and chunk counts, `brief.draft` with pending status and `brief.review`
with approved or rejected status. Export is not traced.

Inputs are empty by design. Use Traces and Runs for debugging. The app omits
thread IDs, raw conversation content and automatic token or cost accounting.

Keep these settings in the backend file. Global LangChain tracing can
capture raw data outside this HTTP service. No LangSmith project variable
is needed. Set the tracing flag to false and restart to turn it off.
See the [setup guide](https://docs.langchain.com/langsmith/observability-quickstart)
and [key permissions](https://docs.langchain.com/langsmith/create-account-api-key).

## RAG evaluation

From the repository root, run the local retrieval check or add the live
answer check. The latter uses nine Groq requests per run before retries.

```bash
cd backend
uv run python scripts/evaluate_rag.py
uv run python scripts/evaluate_rag.py --live
```

The local check uses the cached BGE model after its first download. Both
modes use synthetic passages only. No Supabase connection is needed.
See [the evaluation guide](RAG_EVALUATION.md) for scoring and limitations.

## Continuous integration and delivery

[GitHub Actions](../.github/workflows/ci.yml) checks pull requests targeting
`main` and pushes to `main` or `feature/**`. Gitleaks scans the checkout history. Backend
checks use the locked Python environment. The frontend job runs lint,
type checks, a Next.js build and Playwright with mock services. The final
job builds the backend image and tests `/health` without network access.
No Supabase, model provider or LangSmith credentials are required.

After a successful push to `main`, the final job uses GitHub's temporary
token to publish `ghcr.io/puravky/dialogos-api:<full-commit-sha>`. Pull
requests and manual runs skip publication. Deployment and database migrations
remain separate. The browser test build contains mock URLs and is never shipped.

Before committing locally, review `git diff --cached` and run
`gitleaks git --staged --redact=100 .`. A hosted scan runs after the push,
so rotate any exposed credentials immediately.

Run `npx playwright test` from `frontend` with Chrome installed for a local
streaming smoke test using mock services. Rebuild before serving production
because the test build uses loopback URLs.
