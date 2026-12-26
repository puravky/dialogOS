# Architecture

dialogOS uses two deployable application services backed by Supabase and
external AI providers.

```text
Browser
  |
  | Supabase session + HTTPS
  v
Next.js frontend
  |
  | Bearer JWT + JSON/SSE
  v
FastAPI backend
  |-- LangGraph runtime
  |-- Groq model API
  |-- MCP tools
  |-- LangSmith tracing
  |
  v
Supabase
  |-- Auth users
  |-- Application metadata
  |-- Document chunks and vectors
  |-- LangGraph checkpoints
  `-- Private object storage
```

## Trust boundary

FastAPI treats every request as untrusted. It verifies the Supabase access
token and confirms ownership before reading application metadata, graph state,
documents, or vectors. RLS is an additional database control only for queries
that execute with the authenticated user's database identity; privileged
backend credentials bypass RLS and therefore require explicit authorization.

## State ownership

- Supabase owns authentication identities and sessions.
- The application owns thread, document, chunk, and artifact metadata.
- LangGraph owns checkpoint tables and their migrations.
- Supabase Storage owns source file objects; application metadata refers to
  their private paths.

## Streaming boundary

LangGraph runtime events are internal. FastAPI converts them into a small,
versioned SSE contract. The browser never receives tool messages, provider
chunks, prompts, or raw graph state.

```text
event: status  data: { version, phase }
event: token   data: { version, content }
event: done    data: { version, thread, message }
event: error   data: { version, code, message, retryable }
```

The request is an authenticated `POST`, so the frontend consumes the stream
with `fetch` rather than the browser's GET-only `EventSource` abstraction.
