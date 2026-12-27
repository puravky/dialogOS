"use client";

import { useEffect, useRef, useState } from "react";
import {
  ArrowDown, ArrowUp, BookOpen, Check, Copy, Menu,
  Plus, Square, X, Search, PanelLeft, LoaderCircle, NotebookPen,
} from "lucide-react";
import { ResearchIcon } from "./research-icons";
import { AccountSettings, SessionRow } from "./sidebar";
import { revealAnswer } from "./reveal";
import { Brand, Mark } from "../brand";
import { Answer, Citations } from "./answer";
import { BriefReview } from "./brief";
import { Attachments } from "./attachments";
import { ChatError, streamAnswer, type Message, type Thread } from "./stream";
import "./chat.css";

type Props = {
  email: string;
  initialDark: boolean;
  initialThreads: Thread[];
  selected?: Thread;
  history: Message[];
  loadError: boolean;
  signOutError: boolean;
};

const phaseLabels = {
  searching: "Searching the web…",
  generating: "Generating…",
  finalizing: "Finalizing…",
};

const prompts = [
  { icon: "compare", title: "Compare approaches", question: "Compare retrieval and fine-tuning for reducing hallucinations in AI. What are the trade-offs?" },
  { icon: "explore", title: "Explore a topic", question: "How does urban tree cover affect heat exposure? Identify the main research questions." },
  { icon: "challenge", title: "Test a hypothesis", question: "What evidence would challenge the claim that remote work improves productivity?" },
] as const;

const pdfPrompts = [
  { icon: "pages", title: "Summarize findings", question: "Summarize the main findings in my documents and cite the relevant pages." },
  { icon: "explore", title: "Examine methods", question: "What methods did the authors use and how do they support the findings?" },
  { icon: "challenge", title: "Find limitations", question: "What limitations or gaps do the authors identify? Cite the relevant passages." },
] as const;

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

export function Chat({ email, initialDark, initialThreads, selected, history, loadError, signOutError }: Props) {
  const [threads, setThreads] = useState(initialThreads);
  const [current, setCurrent] = useState(selected);
  const [messages, setMessages] = useState(history);
  const [draft, setDraft] = useState("");
  const [attachmentKey, setAttachmentKey] = useState(0);
  const [uploading, setUploading] = useState(false);
  const [webSearch, setWebSearch] = useState(false);
  const [phase, setPhase] = useState<keyof typeof phaseLabels | null>(null);
  const [notice, setNotice] = useState("");
  const [dark, setDark] = useState(initialDark);
  function toggleTheme() {
    setDark(!dark);
    document.cookie = "dialogos-theme=" + (dark ? "light" : "dark") + "; Path=/; Max-Age=31536000; SameSite=Lax";
  }

  const [open, setOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [filter, setFilter] = useState("");
  const [showJump, setShowJump] = useState(false);
  const menu = useRef<HTMLButtonElement>(null);
  const close = useRef<HTMLButtonElement>(null);
  const query = filter.trim().toLowerCase();
  const visibleThreads = query ? threads.filter(t => t.title.toLowerCase().includes(query)) : threads;
  const starting = !loadError && messages.length === 0;
  const active = useRef<AbortController | null>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const log = useRef<HTMLDivElement>(null);
  const follow = useRef(true);

  useEffect(() => () => active.current?.abort(), []);
  useEffect(() => {
    const el = log.current;
    if (el && follow.current) el.scrollTop = el.scrollHeight;
  }, [messages, phase, notice]);

  useEffect(() => {
    if (!open) return;
    close.current?.focus();
    const desktop = window.matchMedia("(min-width: 761px)");
    const hide = () => setOpen(false);
    desktop.addEventListener("change", hide);
    return () => desktop.removeEventListener("change", hide);
  }, [open]);

  function dismiss() {
    setOpen(false);
    requestAnimationFrame(() => menu.current?.focus());
  }

  function stop() {
    active.current?.abort();
    active.current = null;
    setPhase(null);
    setNotice("Stopped. Partial text may only be visible here.");
  }

  function newSession() {
    follow.current = true;
    setShowJump(false);
    setFilter("");
    setWebSearch(false);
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
    requestAnimationFrame(() => input.current?.focus());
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
    const reveal = revealAnswer(controller.signal, message => setMessages([...turns, message]));
    let completion: Promise<void> | undefined;
    let accepted = false;
    follow.current = true;
    setShowJump(false);
    setMessages(turns);
    setDraft("");
    setNotice("");
    setPhase("generating");

    try {
      await streamAnswer(id, question, webSearch, controller.signal, event => {
        if (controller.signal.aborted) return;
        if (!accepted) {
          accepted = true;
          setWebSearch(false);
          select(current ?? { thread_id: id, title: question.slice(0, 64) });
        }
        if (event.kind === "status") setPhase(event.phase);
        if (event.kind === "token") {
          reveal.push(event.content, event.citations);
        }
        if (event.kind === "done") {
          select(event.thread);
          completion = reveal.finish(event.message);
        }
      });
      await completion;
    } catch (error) {
      if (controller.signal.aborted) return;
      if (!accepted) {
        setMessages(messages);
        setDraft(question);
      }
      setNotice(error instanceof ChatError ? error.message : "Connection interrupted. Check your saved messages.");
    } finally {
      reveal.cancel();
      if (active.current === controller) {
        active.current = null;
        setPhase(null);
        input.current?.focus();
      }
    }
  }

  return (
    <main data-theme={dark ? "dark" : "light"} className={collapsed ? "chat collapsed" : "chat"} onKeyDown={event => {
      if (open && event.key === "Escape") dismiss();
    }}>
      {open && <button className="shade" aria-label="Close menu" tabIndex={-1} onClick={dismiss} />}
      <aside className={open ? "open" : ""}>
        <div className="brand"><Brand />
          <button ref={close} className="mobile" aria-label="Close sidebar" onClick={dismiss}><X /></button>
          <button className="desktop" aria-label="Collapse sidebar" title="Collapse sidebar" onClick={() => setCollapsed(true)}><PanelLeft /></button>
        </div>
        <button className="primary" disabled={loadError} onClick={newSession}><Plus />New session</button>
        <label className="filter"><Search />
          <input type="search" aria-label="Search sessions" placeholder="Search sessions"
            value={filter} onChange={event => setFilter(event.target.value)} />
        </label>
        <small>Research sessions</small>
        <nav aria-label="Research sessions">
          {!visibleThreads.length && <p>{loadError ? "Sessions unavailable" : filter.trim() ? "No matching sessions." : "Your first question or PDF starts a saved session."}</p>}
          {visibleThreads.map(t => (
            <SessionRow key={t.thread_id} thread={t} selected={current?.thread_id === t.thread_id}
              disabled={!!phase || uploading}
              onRename={updated => {
                setThreads(list => [updated, ...list.filter(item => item.thread_id !== updated.thread_id)]);
                if (current?.thread_id === updated.thread_id) setCurrent(updated);
              }}
              onDelete={removedFiles => {
                setThreads(list => list.filter(item => item.thread_id !== t.thread_id));
                if (current?.thread_id === t.thread_id) newSession();
                if (!removedFiles) setNotice("Session deleted. Some PDF files may remain in storage.");
              }} />
          ))}
        </nav>
        <AccountSettings email={email} dark={dark} toggle={toggleTheme} />
        {signOutError && <p role="alert">Sign out failed.</p>}
      </aside>
      <section inert={open}>
        <div className="bar">
          <button ref={menu} className="mobile" aria-label="Open sidebar" onClick={() => setOpen(true)}><Menu /></button>
          {collapsed && <button className="desktop" aria-label="Expand sidebar" title="Expand sidebar" onClick={() => setCollapsed(false)}><PanelLeft /></button>}
          <NotebookPen className="desktop" />
          <strong>{current?.title ?? "New research session"}</strong>
          <button className="quick-new" disabled={loadError} aria-label="New session" onClick={newSession}><Plus /></button>
        </div>
        <div className={starting ? "stage starting" : "stage"}>
          {starting && <div className="welcome">
            <Mark />
            <h1>{current ? "Explore your documents" : <>What are you <em>researching?</em></>}</h1>
            <p>{current ? "Ask a question to see the supporting passages." : "Start with a question or attach a paper."}</p>
          </div>}
          <div className="transcript" ref={log} onScroll={event => {
            const el = event.currentTarget;
            follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 90;
            setShowJump(!follow.current);
          }}>
            {loadError && <div role="alert" className="unavailable">
              <BookOpen /><h2>Couldn’t open this session</h2>
              <p>Check your connection or try another session.</p>
              <a href="/workspace">Reload sessions</a>
            </div>}
            {messages.map((message, i) => (
              <article key={i} className={message.role}>
                {message.role === "assistant" && <small><Mark />dialogOS</small>}
                {message.role === "assistant"
                  ? <Answer text={message.content} sources={message.citations} />
                  : <p>{message.content}</p>}
                {!!message.citations?.length && <div className="sources">Sources</div>}
                {message.citations && <Citations sources={message.citations} />}
                {message.role === "assistant" && (!phase || i < messages.length - 1) &&
                  <CopyAnswer text={message.content} />}
              </article>
            ))}
            {current && messages.some(m => m.citations?.length) &&
              <BriefReview key={current.thread_id} threadId={current.thread_id} />}
            <p role="status">
              {phase && <LoaderCircle className="spin" />}
              {notice || (phase && phaseLabels[phase])}
            </p>
          </div>
          {!loadError && <footer>
            {showJump && !starting && <button className="jump" aria-label="Jump to latest" onClick={() => {
              if (log.current) log.current.scrollTop = log.current.scrollHeight;
            }}><ArrowDown /></button>}
            <form onSubmit={event => { event.preventDefault(); void send(); }}>
              <textarea ref={input} rows={2} maxLength={20000} readOnly={!!phase}
                aria-label="Research question" placeholder={messages.length ? "Ask a follow-up…" : "Ask anything…"}
                value={draft} onChange={event => setDraft(event.target.value)}
                onKeyDown={event => {
                  if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                    event.preventDefault();
                    void send();
                  }
                }} />
              <div className="research-tools">
                <Attachments key={attachmentKey} thread={current} disabled={!!phase}
                  onBusy={setUploading} onCreate={select} />
                <button type="button" disabled={!!phase} aria-pressed={webSearch}
                  onClick={() => setWebSearch(!webSearch)}><ResearchIcon name="web" />Web search</button>
              </div>
              {phase ? <button key="stop" type="button" onClick={stop}><Square fill="currentColor" />Stop</button> :
                <button key="send" aria-label="Send question" disabled={uploading || !draft.trim()}><ArrowUp /></button>}
            </form>
            {starting && <p>AI providers may receive your question, recent history and selected passages. A backup is used automatically if needed.</p>}
            {webSearch && <p>A search query based on this question will be shared externally.</p>}
            {starting && <div className="suggestions">
              {(current ? pdfPrompts : prompts).map(({ icon, title, question }) =>
                <button key={title} disabled={!!draft.trim() || uploading} title={question} onClick={() => {
                  setDraft(question);
                  input.current?.focus();
                }}><ResearchIcon name={icon} />{title}</button>)}
            </div>}
          </footer>}
        </div>
      </section>
    </main>
  );
}
