create table public.chat_sessions (
  thread_id uuid primary key,
  user_id uuid not null references auth.users (id) on delete cascade,
  title text not null default 'New Chat',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint chat_sessions_title_length check (char_length(title) between 1 and 100)
);

create index chat_sessions_user_updated_idx
  on public.chat_sessions (user_id, updated_at desc);

alter table public.chat_sessions enable row level security;

revoke all on table public.chat_sessions from anon, authenticated;
grant select, insert, update, delete on table public.chat_sessions to authenticated;

create policy "Users can read their chat sessions"
  on public.chat_sessions for select to authenticated
  using ((select auth.uid()) = user_id);

create policy "Users can create their chat sessions"
  on public.chat_sessions for insert to authenticated
  with check ((select auth.uid()) = user_id);

create policy "Users can update their chat sessions"
  on public.chat_sessions for update to authenticated
  using ((select auth.uid()) = user_id)
  with check ((select auth.uid()) = user_id);

create policy "Users can delete their chat sessions"
  on public.chat_sessions for delete to authenticated
  using ((select auth.uid()) = user_id);
