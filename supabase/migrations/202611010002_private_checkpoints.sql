create schema dialogos_private;
revoke all on schema dialogos_private from public, anon, authenticated;

-- Only FastAPI should change the link between a session and its checkpoints.
revoke insert, update, delete on public.chat_sessions from authenticated;
