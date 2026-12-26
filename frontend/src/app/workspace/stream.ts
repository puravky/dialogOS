import { EventSourceParserStream } from "eventsource-parser/stream";
import { createBrowserClient } from "@supabase/ssr";
import { project } from "@/lib/config";

export type Thread = { thread_id: string; title: string };
type Citation = {
  number: number;
  document_id: string;
  filename: string;
  page_number: number;
  chunk_index: number;
  excerpt: string;
} | { number: number; title: string; url: string; excerpt: string };
export type Message = { role: "user" | "assistant"; content: string; citations?: Citation[] };
type Update =
  | { kind: "status"; phase: "searching" | "generating" | "finalizing" }
  | { kind: "token"; content: string }
  | { kind: "done"; thread: Thread; message: Message };

export class ChatError extends Error {}

export async function authorization() {
  if (!project) throw new ChatError("Sign-in is unavailable.");
  const client = createBrowserClient(project.url, project.key);
  const { data: { session } } = await client.auth.getSession();
  if (!session) throw new ChatError("Please sign in again.");
  return "Bearer " + session.access_token;
}

export async function streamAnswer(
  id: string,
  content: string,
  webSearch: boolean,
  allowOpenRouter: boolean,
  signal: AbortSignal,
  update: (event: Update) => void,
) {
  const base = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
  const response = await fetch(base + "/api/threads/" + id + "/messages", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
      Authorization: await authorization(),
    },
    body: JSON.stringify({ content, web_search: webSearch, allow_openrouter: allowOpenRouter }),
    signal,
  });
  if (response.status === 401) throw new ChatError("Please sign in again.");
  if ([409, 413, 429].includes(response.status)) {
    const data = await response.json().catch(() => null);
    throw new ChatError(typeof data?.detail === "string" ? data.detail : "Couldn’t send. Try again shortly.");
  }
  if (!response.ok || !response.body ||
      !response.headers.get("content-type")?.startsWith("text/event-stream")) {
    throw new ChatError("Couldn’t start the response. Check your connection.");
  }

  const reader = response.body
    .pipeThrough(new TextDecoderStream())
    .pipeThrough(new EventSourceParserStream({ maxBufferSize: 1_000_000 }))
    .getReader();
  try {
    while (true) {
      const { done, value } = await reader.read();
      signal.throwIfAborted();
      if (done) break;
      const data = JSON.parse(value.data);
      if (data.version !== "1") break;
      if (value.event === "status" && (data.phase === "searching" || data.phase === "generating" || data.phase === "finalizing")) {
        update({ kind: "status", phase: data.phase });
      } else if (value.event === "token" && typeof data.content === "string") {
        update({ kind: "token", content: data.content });
      } else if (value.event === "done" && data.thread?.thread_id === id &&
          typeof data.thread.title === "string" && data.message?.role === "assistant" &&
          typeof data.message.content === "string") {
        update({ kind: "done", thread: data.thread, message: data.message });
        return;
      } else if (value.event === "error") {
        if (data.code === "model_rate_limited") {
          const seconds = data.retry_after;
          const wait = Number.isSafeInteger(seconds) && seconds > 0
            ? seconds < 60 ? `in ${seconds}s` : `in about ${Math.ceil(seconds / 60)} min`
            : "later";
          throw new ChatError(`The shared AI service is at capacity. Try again ${wait}. Check this session before resending.`);
        }
        throw new ChatError("Generation failed. Check the saved conversation before resending.");
      }
    }
    throw new ChatError("The stream ended before completion.");
  } finally {
    await reader.cancel().catch(() => {});
  }
}
