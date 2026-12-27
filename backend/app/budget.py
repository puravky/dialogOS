import json
from collections.abc import Sequence
from functools import cache

import tiktoken
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from app.tracing import record


@cache
def tokenizer() -> tiktoken.Encoding:
    return tiktoken.encoding_for_model("gpt-oss-120b")


def tokens(text: str) -> int:
    return len(tokenizer().encode_ordinary(text))


def question_fits(question: str, budget: int) -> bool:
    # Leave room for instructions, request framing and evidence on any route.
    return tokens(json.dumps(question, ensure_ascii=False)) <= budget // 2


def prompt_messages(
    prompt: str,
    messages: Sequence[BaseMessage],
    budget: int,
    sources: list[dict] | None = None,
) -> list[BaseMessage]:
    question = messages[-1].text
    history: list[BaseMessage] = []
    # Allow for Harmony control tokens and message wrappers.
    base = tokens(prompt) + 64
    payload = {"question": question, "history": [], "excerpts": {}}
    if sources:
        payload["source_types"] = {
            s["number"]: "web" if "url" in s else "PDF" for s in sources
        }

        if dates := {
            s["number"]: s["published"] for s in sources if s.get("published")
        }:
            payload["publication_dates"] = dates

    def encoded() -> str:
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

    if sources:
        # Keep each source represented, including both PDF and web in combined turns.
        width = max(len(s["excerpt"]) for s in sources)
        while True:
            payload["excerpts"] = {s["number"]: s["excerpt"][:width] for s in sources}
            used = base + tokens(encoded())
            if used <= budget or width == 0:
                break
            width //= 2
    else:
        used = base + tokens(question)

    evidence_tokens = used
    # A cancelled turn can leave a question without a matching assistant answer.
    for i in range(len(messages) - 2, 0, -1):
        user, answer = messages[i - 1], messages[i]
        if not isinstance(user, HumanMessage) or not isinstance(answer, AIMessage):
            continue
        if sources:
            pair = [{"role": m.type, "text": m.text} for m in (user, answer)]
            cost = (
                used
                + tokens(json.dumps(pair, ensure_ascii=False, separators=(",", ":")))
                + 2
            )
            if cost > budget:
                break
            payload["history"] = pair + payload["history"]
        else:
            cost = used + tokens(user.text) + tokens(answer.text) + 16
            if cost > budget:
                break
        used = cost
        history[:0] = [user, answer]
    if sources and used > evidence_tokens:
        used = base + tokens(encoded())
    record(
        estimated_input_tokens=used,
        history_turns=len(history) // 2,
        history_trimmed=len(history) < len(messages) - 1,
    )
    system = SystemMessage(content=prompt)
    if sources:
        return [system, HumanMessage(content=encoded())]
    return [system, *history, messages[-1]]
