import { LogOut, Mail, MessageSquare, Moon, Pencil, Settings, Sun, Trash2 } from "lucide-react";
import { useRef, useState } from "react";
import { apiBase } from "@/lib/config";
import { signOut } from "../actions";
import { authorization, type Thread } from "./stream";

export function AccountSettings({ email, dark, toggle }: {
  email: string;
  dark: boolean;
  toggle: () => void;
}) {
  const [open, setOpen] = useState(false);
  return <div className="settings">
    {open && <div className="preferences" id="preferences">
      <div title={email}><Mail size={16} /><strong>{email}</strong></div>
      <button role="switch" aria-checked={dark} onClick={toggle}>
        {dark ? <Sun /> : <Moon />}Dark mode<span className="switch-track" />
      </button>
      <form action={signOut}><button><LogOut />Sign out</button></form>
    </div>}
    <button aria-expanded={open} aria-controls="preferences" onClick={() => setOpen(!open)}>
      <Settings />Settings
    </button>
  </div>;
}

type Props = {
  thread: Thread;
  selected: boolean;
  disabled: boolean;
  onRename: (thread: Thread) => void;
  onDelete: (removedFiles: boolean) => void;
};

export function SessionRow({ thread, selected, disabled, onRename, onDelete }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [deleting, setDeleting] = useState(false);
  const [title, setTitle] = useState(thread.title);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  function open(remove: boolean) {
    setDeleting(remove);
    setTitle(thread.title);
    setError("");
    dialog.current?.showModal();
  }

  async function save() {
    if (busy || disabled || (!deleting && !title.trim())) return;
    setBusy(true);
    setError("");
    try {
      const response = await fetch(apiBase + "/api/threads/" + thread.thread_id, {
        method: deleting ? "DELETE" : "PATCH",
        headers: { Authorization: await authorization(), "Content-Type": "application/json" },
        body: deleting ? undefined : JSON.stringify({ title: title.trim() }),
      });
      if (!response.ok) {
        setError(response.status === 409 ? "Session busy. Try again shortly." : "Couldn’t update this session. Reload and try again.");
        return;
      }
      const result = await response.json();
      dialog.current?.close();
      if (deleting) onDelete(result.files_removed);
      else onRename(result);
    } catch {
      setError("Couldn’t confirm this change. Reload to check the session.");
    } finally {
      setBusy(false);
    }
  }

  return <div className="session-row">
    <a href={"?thread=" + thread.thread_id} title={thread.title} aria-current={selected ? "page" : undefined}>
      <MessageSquare /><strong>{thread.title}</strong>
    </a>
    <button title="Rename session" aria-label={"Rename " + thread.title} disabled={disabled} onClick={() => open(false)}><Pencil /></button>
    <button title="Delete session" aria-label={"Delete " + thread.title} disabled={disabled} onClick={() => open(true)}><Trash2 /></button>
    <dialog ref={dialog} aria-label={deleting ? "Delete session" : "Rename session"}
      onKeyDown={e => e.stopPropagation()} onCancel={e => { if (busy) e.preventDefault(); }}>
      <form onSubmit={e => { e.preventDefault(); void save(); }}>
        <h2>{deleting ? "Delete session?" : "Rename session"}</h2>
        {deleting ? <p>“{thread.title}” and its messages, PDFs and brief will be permanently deleted.</p> :
          <input aria-label="Session title" maxLength={100} value={title} autoFocus
            onFocus={e => e.target.select()} onChange={e => setTitle(e.target.value)} />}
        {error && <p role="alert">{error}</p>}
        <div>
          <button type="button" disabled={busy} onClick={() => dialog.current?.close()}>Cancel</button>
          <button className={deleting ? "danger" : "primary"} disabled={busy || (!deleting && !title.trim())}>
            {busy ? "Working…" : deleting ? "Delete" : "Save"}
          </button>
        </div>
      </form>
    </dialog>
  </div>;
}
