import type { Citation, Message } from "./stream";

// Drain bursts independently of the network reader. Long answers catch up faster.
export function revealAnswer(signal: AbortSignal, render: (message: Message) => void) {
  let text = "";
  let pending = "";
  let citations: Citation[] | undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let resolve: (() => void) | undefined;
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function cancel() {
    clearTimeout(timer);
    pending = "";
    resolve?.();
  }
  signal.addEventListener("abort", cancel, { once: true });

  function tick() {
    timer = undefined;
    if (!pending || signal.aborted) {
      resolve?.();
      return;
    }
    const count = reduced || document.hidden ? pending.length : Math.max(4, Math.ceil(pending.length / 24));
    let end = Math.min(count, pending.length);
    if (end < pending.length && /[\uD800-\uDBFF]/.test(pending[end - 1])) end++;
    text += pending.slice(0, end);
    pending = pending.slice(end);
    render({ role: "assistant", content: text, citations });
    if (!pending && resolve) resolve();
    else timer = setTimeout(tick, 28);
  }

  return {
    push(chunk: string, sources?: Citation[]) {
      if (sources) citations = sources;
      pending += chunk;
      if (timer === undefined) tick();
    },
    async finish(message: Message) {
      citations = message.citations;
      if (message.content.startsWith(text + pending)) {
        pending = message.content.slice(text.length);
        if (pending && !signal.aborted) {
          await new Promise<void>(done => {
            resolve = done;
            if (timer === undefined) tick();
          });
        }
      }
      if (!signal.aborted) render(message);
    },
    cancel,
  };
}
