import { redirect } from "next/navigation";
import { Suspense } from "react";
import { authClient } from "@/lib/auth";
import { Chat } from "./chat";
import type { Thread, Message } from "./stream";

async function read<T>(path: string, token: string): Promise<T[] | null> {
  const base = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
  try {
    const response = await fetch(base + path, {
      headers: { Authorization: "Bearer " + token },
      cache: "no-store",
      signal: AbortSignal.timeout(8000),
    });
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}

async function Sessions({ searchParams }: PageProps<"/workspace">) {
  const client = await authClient();
  if (!client) redirect("/");
  const { data: { user } } = await client.auth.getUser();
  if (!user) redirect("/");
  const { data: { session } } = await client.auth.getSession();
  if (!session) redirect("/");

  const query = await searchParams;
  const threads = await read<Thread>("/api/threads", session.access_token);
  const selected = query.thread
    ? threads?.find(t => t.thread_id === query.thread)
    : undefined;
  const messages = selected && await read<Message>(
    "/api/threads/" + selected.thread_id + "/messages", session.access_token
  );

  return (
    <Chat
      key={user.id + ":" + (selected?.thread_id ?? "new")}
      email={user.email ?? "Account"}
      initialThreads={threads ?? []}
      selected={selected}
      history={messages ?? []}
      loadError={!threads || messages === null || (!!query.thread && !selected)}
      signOutError={query.error === "signout"}
    />
  );
}

export default function Workspace(props: PageProps<"/workspace">) {
  return <Suspense fallback={<p>Loading sessions…</p>}><Sessions {...props} /></Suspense>;
}
