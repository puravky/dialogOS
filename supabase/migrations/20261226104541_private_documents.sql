create table public.documents (
  id uuid primary key,
  thread_id uuid not null references public.chat_sessions(thread_id) on delete cascade,
  filename text not null check (char_length(filename) between 1 and 255),
  object_path text unique not null,
  page_count integer not null check (page_count between 1 and 100),
  chunk_count integer not null check (chunk_count > 0),
  created_at timestamptz not null default now()
);
create index documents_thread_idx on public.documents(thread_id, created_at desc);

create table public.document_chunks (
  document_id uuid not null references public.documents(id) on delete cascade,
  chunk_index integer not null check (chunk_index >= 0),
  page_number integer not null check (page_number > 0),
  content text not null check (content <> ''),
  primary key (document_id, chunk_index)
);

alter table public.documents enable row level security;
alter table public.document_chunks enable row level security;
revoke all on public.documents, public.document_chunks from public, anon, authenticated;
grant select on public.documents, public.document_chunks to authenticated;

create policy "Read documents in owned threads" on public.documents
  for select to authenticated using (
    thread_id in (select thread_id from public.chat_sessions
                  where user_id = (select auth.uid()))
  );
create policy "Read chunks of visible documents" on public.document_chunks
  for select to authenticated using (
    document_id in (select id from public.documents)
  );

create policy "Upload PDFs in owned threads" on storage.objects
  for insert to authenticated with check (
    bucket_id = 'research-pdfs'
    and (storage.foldername(name))[1] = (select auth.uid()::text)
    and (storage.foldername(name))[2] in (
      select thread_id::text from public.chat_sessions where user_id = (select auth.uid())
    )
  );
create policy "Read own PDFs" on storage.objects
  for select to authenticated using (
    bucket_id = 'research-pdfs' and owner_id = (select auth.uid()::text)
  );
create policy "Clean up unsaved PDFs" on storage.objects
  for delete to authenticated using (
    bucket_id = 'research-pdfs' and owner_id = (select auth.uid()::text)
    and not exists (select 1 from public.documents d where d.object_path = name)
  );
