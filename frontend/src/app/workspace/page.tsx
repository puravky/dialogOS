import { cookies } from "next/headers";
import { apiBase } from "@/lib/config";
import { Brand } from "../brand";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { setTimeout as delay } from "node:timers/promises";
import { authClient } from "@/lib/auth";
import { Chat } from "./chat";
import type { Thread, Message } from "./stream";

async function read<T>(path: string, token: string): Promise<T[] | null> {
  // The first session list request can wake a sleeping Render instance.
  const loadingSessions = path === "/api/threads";
  const deadline = Date.now() + (loadingSessions ? 70_000 : 8_000);
  while (true) {
    const remaining = deadline - Date.now();
    if (remaining <= 0) return null;
    try {
      const response = await fetch(apiBase + path, {
        headers: { Authorization: "Bearer " + token },
        cache: "no-store",
        signal: AbortSignal.timeout(Math.min(remaining, 15_000)),
      });
      // A waking service can serve an HTML loading page with a successful status.
      const html = response.headers.get("content-type")?.includes("text/html");
      if (response.ok && !html) return await response.json();
      if (!response.ok && ![502, 503, 504].includes(response.status)) return null;
      await response.body?.cancel();
    } catch (error) {
      if (!(error instanceof Error) || !["TimeoutError", "TypeError"].includes(error.name)) {
        return null;
      }
    }
    const pause = Math.min(4000, deadline - Date.now());
    if (!loadingSessions || pause <= 0) return null;
    await delay(pause);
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
      initialDark={(await cookies()).get("dialogos-theme")?.value === "dark"}
      initialThreads={threads ?? []}
      selected={selected}
      history={messages ?? []}
      loadError={!threads || messages === null || (!!query.thread && !selected)}
      signOutError={query.error === "signout"}
    />
  );
}

export default function Workspace(props: PageProps<"/workspace">) {
  return (
    <Suspense fallback={
      <main className="loading" role="status">
        <div>
          <Brand />
          <h2>Opening your workspace…</h2>
          <p>If the server has been idle, this can take about a minute.</p>
        </div>
      </main>
    }>
      <Sessions {...props} />
    </Suspense>
  );
}
