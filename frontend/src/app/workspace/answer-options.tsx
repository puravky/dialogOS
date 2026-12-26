import { useRef } from "react";
import { Check, X } from "lucide-react";
import { ResearchIcon } from "./research-icons";

type Props = {
  allowed: boolean;
  disabled: boolean;
  onChange: (allowed: boolean) => void;
};

export function AnswerOptions({ allowed, disabled, onChange }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);

  return (
    <>
      <button className="options-trigger" type="button" aria-haspopup="dialog"
        aria-label="Answer settings" title="Answer settings" disabled={disabled}
        onClick={() => dialog.current?.showModal()}>
        <ResearchIcon name="options" />
        {allowed && <span>Backup on</span>}
      </button>
      <dialog className="answer-options" aria-labelledby="settings-title" ref={dialog}
        onClick={event => { if (event.target === dialog.current) dialog.current.close(); }}>
        <div>
          <button type="button" aria-label="Close settings" onClick={() => dialog.current?.close()}><X /></button>
          <h2 id="settings-title">Answer settings</h2>
          <p>Answers use your question, recent conversation and relevant passages from attached PDFs.</p>
          {process.env.NEXT_PUBLIC_OPENROUTER_FALLBACK === "true" &&
            <button type="button" aria-pressed={allowed} aria-label="Allow external backup"
              onClick={() => onChange(!allowed)}>
              <span><strong>Allow external backup</strong>
                If the usual models reach their limits, another provider may receive this question,
                recent history and selected passages. Only enable this for public material.
                Resets after one question.</span>
              <span className="checkbox">{allowed && <Check />}</span>
            </button>}
          <button type="button" className="primary" onClick={() => dialog.current?.close()}>Done</button>
        </div>
      </dialog>
    </>
  );
}
