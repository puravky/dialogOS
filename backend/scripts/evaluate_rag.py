"""Small synthetic regression set. No user documents or database required."""

import argparse
import asyncio
import re
from dataclasses import dataclass
from statistics import mean

import numpy as np
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI

from app.config import get_settings
from app.embeddings import MODEL, embed_chunks
from app.graph import draft_from_sources, extract_text
from app.retrieval import MISSING, TOP_K, cited_answer

# Each page is one short passage. Labels stay stable when the ranking changes.
PAGES = {
    "trial:1": "The original Alder trial report recorded 137 volunteers.",
    "trial:2": "Alder participants completed a follow-up survey after 42 days.",
    "trial:3": "The Alder project used wrist sensors to measure sleep duration.",
    "audit:1": "The independent audit counted 159 volunteers in the same Alder trial.",
    "audit:2": "Auditors excluded 17 incomplete survey forms from Alder analysis.",
    "audit:3": "The audit recommends quarterly checks of the wrist sensors.",
    "birch:1": "The Birch study recruited 218 volunteers for its sleep study.",
    "birch:2": "Birch participants returned for a follow-up survey after 90 days.",
    "birch:3": "The Birch team monitored sleep using bedside cameras.",
}


@dataclass(frozen=True)
class Case:
    question: str
    pages: tuple[str, ...] = ()
    facts: tuple[str, ...] = ()


CASES = [
    Case("How many days until the Alder follow-up survey?", ("trial:2",), ("42",)),
    Case("How many incomplete forms did the audit exclude?", ("audit:2",), ("17",)),
    Case("What equipment monitored sleep in Birch?", ("birch:3",), ("bedside",)),
    Case("How many volunteers joined Birch?", ("birch:1",), ("218",)),
    Case("How often should Alder sensors be checked?", ("audit:3",), ("quarterly",)),
    Case(
        "Compare the conflicting Alder volunteer counts in the report and audit.",
        ("trial:1", "audit:1"),
        ("137", "159"),
    ),
    Case(
        "Compare follow-up delays in days for Alder and Birch.",
        ("trial:2", "birch:2"),
        ("42", "90"),
    ),
    Case("Which city hosted the Alder trial?"),
    Case("What was the Birch study budget in dollars?"),
]


def recall(case: Case, found: list[str]) -> float:
    return len(set(case.pages).intersection(found)) / len(case.pages)


def contains_facts(text: str, facts: tuple[str, ...]) -> bool:
    # A citation number must never count as a factual value.
    body = re.sub(r"\[\d+\]", "", text)
    return all(re.search(rf"\b{re.escape(f)}\b", body, re.I) for f in facts)


async def evaluate(live: bool) -> None:
    model = None
    if live:
        settings = get_settings()
        if not settings.groq_api_key:
            raise SystemExit("Set DIALOGOS_GROQ_API_KEY to run --live")
        model = ChatOpenAI(
            model=settings.llm_model,
            api_key=settings.groq_api_key,
            base_url=str(settings.llm_base_url),
            temperature=0,
        )
        print(settings.llm_model)
    print(MODEL)
    labels = list(PAGES)
    # embed_chunks returns unit vectors, so dot products give cosine similarity.
    matrix = np.asarray(embed_chunks(list(PAGES.values())))
    questions = embed_chunks([case.question for case in CASES])
    scores: dict[str, list[float]] = {f"Recall@{TOP_K}": []}
    for case, query in zip(CASES, questions, strict=True):
        order = np.argsort(-(matrix @ query), kind="stable")[:TOP_K]
        found = [labels[i] for i in order]
        print(
            f"\n{case.question}\n  Expected {case.pages or 'abstention'}, found {found}"
        )
        if case.pages:
            scores[f"Recall@{TOP_K}"].append(recall(case, found))
        if model is None:
            continue
        sources = [
            {"number": n, "excerpt": PAGES[key], "label": key}
            for n, key in enumerate(found, 1)
        ]
        draft = await draft_from_sources(
            model, [HumanMessage(content=case.question)], sources
        )
        answer = cited_answer(draft, sources)
        text = extract_text(answer.content)
        if text == MISSING:
            print(f"  Before validation: {draft!r}")
        cited = {s["label"] for s in answer.additional_kwargs.get("citations", [])}
        print(f"  {text}\n  Cited {sorted(cited)}")
        if case.pages:
            scores.setdefault("All expected facts present", []).append(
                contains_facts(text, case.facts)
            )
            scores.setdefault("Exact citation set", []).append(cited == set(case.pages))
        else:
            scores.setdefault("Abstention", []).append(text == MISSING)
    print()
    for name, values in scores.items():
        print(f"{name}: {mean(values):.1%} ({len(values)} questions)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Also call Groq per case")
    asyncio.run(evaluate(parser.parse_args().live))
