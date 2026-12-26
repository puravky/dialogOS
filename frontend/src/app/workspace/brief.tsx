import { Check, Download, NotebookPen } from "lucide-react";
import { useEffect, useState } from "react";
import { authorization, type Message } from "./stream";
import { Answer } from "./answer";

type Brief = {
  id: string;
  status: "pending" | "approved" | "rejected";
  text: string;
  citations: NonNullable<Message["citations"]>;
};

export function BriefReview({ threadId }: { threadId: string }) {
  const url = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000") +
    "/api/threads/" + threadId + "/brief";
  const [brief, setBrief] = useState<Brief | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const res = await fetch(url, { headers: { Authorization: await authorization() },
          signal: controller.signal, cache: "no-store" });
        if (!res.ok) throw new Error();
        const saved: Brief | null = await res.json();
        setBrief(saved);
        setText(saved?.text ?? "");
      } catch {
        if (!controller.signal.aborted) setError("Couldn’t load the brief. Reload this session.");
      } finally {
        if (!controller.signal.aborted) setBusy(false);
      }
    }
    void load();
    return () => controller.abort();
  }, [url]);

  async function act(action: "draft" | "approve" | "reject" | "export") {
    setBusy(true);
    setError("");
    try {
      const decision = action === "approve" || action === "reject";
      const res = await fetch(url + (decision ? "/decision" : action === "export" ? "/export" : ""), {
        method: action === "export" ? "GET" : "POST",
        headers: { Authorization: await authorization(), "Content-Type": "application/json" },
        body: decision ? JSON.stringify({ id: brief?.id, action, text }) : undefined,
      });
      if (!res.ok) {
        const data = await res.json();
        setError(typeof data.detail === "string" ? data.detail : "Couldn’t update the brief.");
      } else if (action === "export") {
        const link = document.createElement("a");
        link.href = URL.createObjectURL(await res.blob());
        link.download = "research-brief.md";
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
      } else {
        const saved: Brief = await res.json();
        setBrief(saved);
        setText(saved.text);
      }
    } catch {
      setError("Couldn’t confirm the action. Reload to check the brief.");
    } finally {
      setBusy(false);
    }
  }

  return <div className="brief" aria-busy={busy}>
    {brief && brief.status !== "rejected" && <>
      <h2>{brief.status === "approved" ? "Approved brief" : "Review brief"}</h2>
      {brief.status === "approved" ? <Answer text={brief.text} /> : <>
        <p>Check each claim and keep the numbered citations. Approval is final for this session.</p>
        <textarea aria-label="Brief draft" value={text} maxLength={50000} disabled={busy}
          onChange={e => setText(e.target.value)} />
        {text !== brief.text && <p className="unsaved" role="status">Unsaved edits. Approve to save changes before leaving.</p>}
      </>}
      {brief.citations.map(c => <details className="citation" key={c.number}>
        <summary>[{c.number}] {"url" in c ? c.title : c.filename + " · Page " + c.page_number}</summary>
        <p>{c.excerpt}</p>
        {"url" in c && <a href={c.url} target="_blank" rel="noopener noreferrer">Open source ↗</a>}
      </details>)}
    </>}
    <div className="brief-actions">
      {brief?.status === "approved" ?
        <button disabled={busy} onClick={() => act("export")}><Download />Download Markdown</button> :
        brief?.status === "pending" ? <>
          <button disabled={busy || !text.trim()} onClick={() => act("approve")}><Check />Approve brief</button>
          <button disabled={busy} onClick={() => act("reject")}>Reject draft</button>
        </> : <button disabled={busy} onClick={() => act("draft")}><NotebookPen />Draft brief from latest cited answer</button>}
    </div>
    {error && <p role="alert">{error}</p>}
  </div>;
}
