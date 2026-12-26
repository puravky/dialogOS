create extension if not exists vector with schema extensions;

-- Existing documents remain readable during the backfill.
alter table public.document_chunks add column embedding extensions.vector(384);
comment on column public.document_chunks.embedding is
  'BAAI/bge-small-en-v1.5. Re-embed all chunks before switching models.';
