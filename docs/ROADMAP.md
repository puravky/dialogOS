# dialogOS research assistant

Help a reader compare sources and turn findings into a short, reviewable brief.
One thread holds one research question, its sources and its conversation.

**Demo goal.** Compare two papers on retrieval, check a recent web source,
open the evidence behind a claim and export a reviewed brief.

Checked items describe local implementation. Live checks are tracked separately.

## 0. Foundation

- [x] Scaffold Next.js, FastAPI and the in-process LangGraph runtime
- [x] Record architecture, decisions and development checks

## 1. Private sessions

- [x] Define chat_sessions with RLS and verify Supabase JWTs in FastAPI
- [x] Check ownership before graph access, create threads lazily and title them
- [x] Wire Postgres checkpoints and resume history from graph state
- [x] Apply migrations, initialize private checkpoints and configure email auth
- [ ] Verify two-user isolation, including direct database API access and thread
      ID reuse after deletion. Confirm history survives a restart.

## 2. Research workspace

- [x] Stream status, token, done and sanitized error events from FastAPI
- [x] Sign up, sign in, refresh sessions and sign out with Supabase SSR
- [x] List private threads and reopen a conversation
- [x] Send a question, stream the answer, stop generation and surface interruptions
- [x] Run the complete flow with live Supabase and Groq

## 3. Ask questions about PDFs

- [x] Save and index a PDF automatically when attached, including before the first question
- [x] Show filenames and processing state while keeping extracted text out of the composer
- [x] Split text into page-aware chunks with overlap
- [x] Provision the hosted bucket and migration, verify save, reopen and isolation
- [x] Generate local BGE embeddings and prepare pgvector storage
- [x] Apply the migration, backfill existing chunks and verify hosted writes
- [x] Retrieve only sources owned by the user and attached to this thread
- [x] Cite page and passage IDs, reject unknown references and show excerpts
- [x] Check unsupported questions and conflicting passages with Groq
- [x] Measure retrieval, fact coverage, citations and abstention on synthetic passages
- [ ] Measure top-four recall after ingestion of real PDFs through pgvector

**Demo** Open a cited passage in either of two PDFs and show where evidence is missing.

## 4. Add web evidence

- [x] Route between direct answers, documents, web and combined research
- [x] Use one bounded Tavily search via MCP with timeouts and visible status
- [x] Keep private passages out of search queries and treat sources as untrusted
- [x] Budget context, deduplicate results and resolve web citations to retrieved URLs
- [x] Test routing, source identity and behavior when search fails
- [ ] Evaluate claim support and freshness on real web and PDF comparisons

**Demo** Compare a paper with a newer source and explain any disagreement.

## 5. Review and export a brief

- [x] Draft findings, evidence and a limitations note from the latest cited answer
- [x] Pause with a LangGraph interrupt, then resume after approval with edits or rejection
- [x] Save approved briefs and export Markdown with references

**Demo** Reopen a pending review after a restart and export the approved version.

## 6. Reliability and delivery

- [x] Budget model input and output while preserving full chat checkpoints
- [x] Trace database acquisition, session operations, vector lookup and checkpoints
- [x] Limit per-user and global POST requests and overlapping writes in one API process
- [ ] Add deletion cleanup for PDFs, chat and brief checkpoints
- [x] Configure GitHub Actions for secret scanning, tests and backend image delivery
- [ ] Run model-based regression evaluations in CI and track latency, token cost and errors
- [x] Add opt-in LangSmith timing and outcome traces with local privacy tests
- [x] Verify hosted LangSmith traces for chat, PDF retrieval, web search and brief reviews
- [ ] Add monitoring and production CORS
- [x] Containerize FastAPI and verify startup and cached inference with Compose
- [ ] Deploy both services and document the demo

## Deferred

General-purpose agents, open-ended tool loops, additional integrations, long-term
personal memory, collaboration and separate agent infrastructure.
