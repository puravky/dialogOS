"use client";

import { useEffect, useRef, useState } from "react";
import { ArrowUp, BookOpen, Check, Copy, Globe, LogOut, Menu, MessageSquare, Plus, Square, X } from "lucide-react";
import { signOut } from "../actions";
import { Answer } from "./answer";
import { BriefReview } from "./brief";
import { Attachments } from "./attachments";
import { ChatError, streamAnswer, type Message, type Thread } from "./stream";
import "./chat.css";

type Props = {
  email: string;
  initialThreads: Thread[];
  selected?: Thread;
  history: Message[];
  loadError: boolean;
  signOutError: boolean;
};

const prompts = [
  "Compare two approaches to reducing hallucinations in AI.",
  "Help me turn a broad topic into a research question.",
  "What evidence would challenge my hypothesis?",
];

function CopyAnswer({ text }: { text: string }) {
  const [label, setLabel] = useState("Copy");
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setLabel("Copied");
    } catch {
      setLabel("Select the text to copy");
    }
  }
  return <button onClick={copy}>{label === "Copied" ? <Check /> : <Copy />} {label}</button>;
}

export function Chat({ email, initialThreads, selected, history, loadError, signOutError }: Props) {
  const [threads, setThreads] = useState(initialThreads);
  const [current, setCurrent] = useState(selected);
  const [messages, setMessages] = useState(history);
  const [draft, setDraft] = useState("");
  const [attachmentKey, setAttachmentKey] = useState(0);
  const [uploading, setUploading] = useState(false);
  const [allowOpenRouter, setAllowOpenRouter] = useState(false);
  const [webSearch, setWebSearch] = useState(false);
  const [phase, setPhase] = useState<"searching" | "generating" | "finalizing" | null>(null);
  const [notice, setNotice] = useState("");
  const [open, setOpen] = useState(false);
  const active = useRef<AbortController | null>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const log = useRef<HTMLDivElement>(null);
  const follow = useRef(true);

  useEffect(() => () => active.current?.abort(), []);
  useEffect(() => {
    const el = log.current;
    if (el && follow.current) el.scrollTop = el.scrollHeight;
  }, [messages, phase, notice]);

  function stop() {
    active.current?.abort();
    active.current = null;
    setPhase(null);
    setNotice("Stopped. Partial text may only be visible here.");
  }

  function newSession() {
    setWebSearch(false);
    setAllowOpenRouter(false);
    setAttachmentKey(key => key + 1);
    setUploading(false);
    active.current?.abort();
    active.current = null;
    setCurrent(undefined);
    setMessages([]);
    setDraft("");
    setPhase(null);
    setNotice("");
    setOpen(false);
    window.history.replaceState(null, "", "/workspace");
    input.current?.focus();
  }

  function select(thread: Thread) {
    setCurrent(thread);
    setThreads(list => [thread, ...list.filter(t => t.thread_id !== thread.thread_id)]);
    window.history.replaceState(null, "", "/workspace?thread=" + thread.thread_id);
  }

  async function send() {
    const question = draft.trim();
    if (!question || active.current || loadError || uploading) return;
    const id = current?.thread_id ?? crypto.randomUUID();
    const controller = new AbortController();
    active.current = controller;
    const turns: Message[] = [...messages, { role: "user", content: question }];
    let answer = "";
    let accepted = false;
    follow.current = true;
    setMessages(turns);
    setDraft("");
    setNotice("");
    setPhase("generating");

    try {
      await streamAnswer(id, question, webSearch, allowOpenRouter, controller.signal, event => {
        if (controller.signal.aborted) return;
        if (!accepted) {
          accepted = true;
          setWebSearch(false);
          setAllowOpenRouter(false);
          select(current ?? { thread_id: id, title: question.slice(0, 64) });
        }
        if (event.kind === "status") setPhase(event.phase);
        if (event.kind === "token") {
          answer += event.content;
          setMessages([...turns, { role: "assistant", content: answer }]);
        }
        if (event.kind === "done") {
          select(event.thread);
          setMessages([...turns, event.message]);
        }
      });
    } catch (error) {
      if (controller.signal.aborted) return;
      if (!accepted) {
        setMessages(messages);
        setDraft(question);
      }
      setNotice(error instanceof ChatError ? error.message : "Connection interrupted. Check your saved messages.");
    } finally {
      if (active.current === controller) {
        active.current = null;
        setPhase(null);
        input.current?.focus();
      }
    }
  }

  return (
    <main className="chat" onKeyDown={event => {
      if (event.key === "Escape") setOpen(false);
    }}>
      {open && <button className="shade" aria-label="Close menu" onClick={() => setOpen(false)} />}
      <aside className={open ? "open" : ""}>
        <div className="brand"><BookOpen />dialogOS
          <button className="mobile" aria-label="Close sidebar" onClick={() => setOpen(false)}><X /></button>
        </div>
        <button className="primary" disabled={loadError} onClick={newSession}><Plus />New session</button>
        <small>Research sessions</small>
        <nav aria-label="Research sessions">
          {!threads.length && <p>{loadError ? "Sessions unavailable" : "Your sessions will appear here."}</p>}
          {threads.map(t => (
            <a key={t.thread_id} href={"?thread=" + t.thread_id}
              aria-current={current?.thread_id === t.thread_id ? "page" : undefined}>
              <MessageSquare /><strong>{t.title}</strong>
            </a>
          ))}
        </nav>
        <form action={signOut}>
          <strong>{email}</strong>
          <button aria-label="Sign out" title="Sign out"><LogOut /></button>
          {signOutError && <p role="alert">Sign out failed.</p>}
        </form>
      </aside>
      <section>
        <div className="bar">
          <button className="mobile" aria-label="Open sidebar" onClick={() => setOpen(true)}><Menu /></button>
          <strong>{current?.title ?? "New research session"}</strong>
          <button className="mobile" disabled={loadError} aria-label="New session" onClick={newSession}><Plus /></button>
        </div>
        <div className="transcript" ref={log} onScroll={event => {
          const el = event.currentTarget;
          follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 90;
        }}>
          {loadError ? <p role="alert">Couldn’t open this session. <a href="/workspace">Reload sessions</a></p> :
            !messages.length && <div className="welcome">
              <BookOpen size={38} />
              <h1>What are you researching?</h1>
              <p>Start with a question or try a prompt below.</p>
              {prompts.map(prompt => <button key={prompt} onClick={() => {
                setDraft(prompt);
                input.current?.focus();
              }}>{prompt}</button>)}
            </div>}
          {messages.map((message, i) => (
            <article key={i} className={message.role}>
              {message.role === "assistant" && <small>dialogOS</small>}
              {message.role === "assistant"
                ? <Answer text={message.content} />
                : <p>{message.content}</p>}
              {message.citations?.map(source => (
                <details className="citation" key={source.number}>
                  <summary>
                    [{source.number}] {"url" in source
                      ? source.title + " · " + new URL(source.url).hostname
                      : source.filename + " · Page " + source.page_number + " · Passage " + (source.chunk_index + 1)}
                  </summary>
                  <p>{source.excerpt}</p>
                  {"url" in source && <a href={source.url} target="_blank" rel="noopener noreferrer">Open source ↗</a>}
                </details>
              ))}
              {message.role === "assistant" && (!phase || i < messages.length - 1) &&
                <CopyAnswer text={message.content} />}
            </article>
          ))}
          {current && messages.some(m => m.citations?.length) &&
            <BriefReview key={current.thread_id} threadId={current.thread_id} />}
          <p role="status">{notice || (phase === "searching" ? "Searching the web…" : phase === "finalizing" ? "Finalizing…" : phase && "Generating…")}</p>
        </div>
        {!loadError && <footer>
          <div className="research-tools">
            <button className="web-search" disabled={!!phase} aria-pressed={webSearch}
              onClick={() => setWebSearch(!webSearch)}><Globe />Web search</button>
            {process.env.NEXT_PUBLIC_OPENROUTER_FALLBACK === "true" &&
              <button className="web-search" disabled={!!phase} aria-pressed={allowOpenRouter}
                onClick={() => setAllowOpenRouter(!allowOpenRouter)}>Allow OpenRouter backup</button>}
            <Attachments key={attachmentKey} thread={current} disabled={!!phase}
              onBusy={setUploading} onCreate={select} />
          </div>
          <form onSubmit={event => { event.preventDefault(); void send(); }}>
            <textarea ref={input} rows={2} maxLength={20000} readOnly={!!phase}
              aria-label="Research question" placeholder="Ask a research question…"
              value={draft} onChange={event => setDraft(event.target.value)}
              onKeyDown={event => {
                if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                  event.preventDefault();
                  void send();
                }
              }} />
            {phase ? <button key="stop" type="button" onClick={stop}><Square fill="currentColor" />Stop</button> :
              <button key="send" aria-label="Send question" disabled={uploading || !draft.trim()}><ArrowUp /></button>}
          </form>
          {allowOpenRouter && <p role="note">If Groq reaches its limit, OpenRouter and its model provider may receive this question, recent history and source excerpts. Only use public, non-sensitive material.</p>}
          <p>{webSearch ? "A query based on this question goes to Tavily. Leave out private details. PDF excerpts go to Groq."
            : "PDFs are saved to this session. Selected passages go to Groq when you ask a question."}</p>
        </footer>}
      </section>
    </main>
  );
}
