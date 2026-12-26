import { Check, FileText, LoaderCircle, Plus } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { authorization, ChatError, type Thread } from "./stream";

type Pdf = { id: string; filename: string };
const documents = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000") + "/api/documents/";

type Props = {
  thread?: Thread;
  disabled: boolean;
  onBusy: (busy: boolean) => void;
  onCreate: (thread: Thread) => void;
};

export function Attachments({ thread, disabled, onBusy, onCreate }: Props) {
  const picker = useRef<HTMLInputElement>(null);
  const active = useRef<AbortController | null>(null);
  const [files, setFiles] = useState<Pdf[]>([]);
  const [pending, setPending] = useState("");
  const [error, setError] = useState("");
  const id = thread?.thread_id;

  useEffect(() => () => active.current?.abort(), []);
  useEffect(() => {
    if (!id) return;
    const controller = new AbortController();
    async function load() {
      try {
        const res = await fetch(documents + id, {
          headers: { Authorization: await authorization() },
          signal: controller.signal,
        });
        if (!res.ok) throw new Error();
        const saved: Pdf[] = await res.json();
        if (!controller.signal.aborted) {
          setFiles(current => [...current, ...saved.filter(doc =>
            !current.some(file => file.id === doc.id))]);
        }
      } catch {
        if (!controller.signal.aborted) setError("Couldn’t load attachments.");
      }
    }
    void load();
    return () => controller.abort();
  }, [id]);

  async function attach(file: File) {
    if (disabled || active.current) return;
    if (file.size > 5 * 1024 * 1024) return setError("Choose a PDF up to 5 MiB.");
    const controller = new AbortController();
    active.current = controller;
    const threadId = id ?? crypto.randomUUID();
    setError("");
    setPending(file.name);
    onBusy(true);
    try {
      const res = await fetch(documents + threadId, {
        method: "POST",
        headers: {
          "Content-Type": "application/pdf",
          "X-Filename": encodeURIComponent(file.name),
          Authorization: await authorization(),
        },
        body: file,
        signal: controller.signal,
      });
      if (!res.ok) {
        const { detail } = await res.json();
        if (typeof detail === "string") throw new ChatError(detail);
        throw new Error();
      }
      const doc: Pdf = await res.json();
      if (controller.signal.aborted) return;
      setFiles(current => [doc, ...current.filter(item => item.id !== doc.id)]);
      if (!id) onCreate({ thread_id: threadId, title: Array.from(doc.filename).slice(0, 100).join("") });
    } catch (e) {
      if (!controller.signal.aborted) {
        setError(e instanceof ChatError ? e.message : "Couldn’t confirm upload. Reload to check attachments.");
      }
    } finally {
      if (!controller.signal.aborted) {
        active.current = null;
        setPending("");
        onBusy(false);
      }
    }
  }

  return <div className="attachments">
    <input hidden type="file" accept=".pdf,application/pdf" ref={picker}
      aria-label="Choose PDF" disabled={disabled || !!pending} onChange={event => {
        const file = event.target.files?.[0];
        event.target.value = "";
        if (file) void attach(file);
      }} />
    <button type="button" disabled={disabled || !!pending} onClick={() => picker.current?.click()}
      aria-label="Attach PDF" title="Attach PDF · Up to 5 MiB and 100 pages. Relevant passages are shared with the answering model.">
      <Plus />
    </button>
    <div className="files" aria-live="polite">
      {pending && <span><LoaderCircle className="spin" /><strong>{pending}</strong> Processing…</span>}
      {files.map(doc => <span key={doc.id} title={doc.filename}>
        <FileText /><strong>{doc.filename}</strong><Check aria-label="Ready" />
      </span>)}
    </div>
    {error && <div role="alert">{error}</div>}
  </div>;
}
