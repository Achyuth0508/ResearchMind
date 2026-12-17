"""Shared helpers for the manually labelled real-paper evaluation sets (tests and the live evaluation script)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).parent / "fixtures" / "papers"


def load_eval(name: str = "peng2023_recovery_sleep") -> dict[str, Any]:
    data = json.loads((FIXTURES / f"{name}.eval.json").read_text(encoding="utf-8"))
    data["pdf_bytes"] = (FIXTURES / data["paper"]["file"]).read_bytes()
    return data


def norm(text: str) -> str:
    return " ".join(text.replace(" ", " ").split()).lower()


def matches(content: str, anchor: dict[str, Any], page_start: int | None = None, page_end: int | None = None) -> bool:
    if norm(anchor["anchor"]) not in norm(content):
        return False
    if page_start is None:
        return True
    return page_start <= anchor["page"] <= (page_end or page_start)


@dataclass
class RetrievalScore:
    question: str
    recall: float
    precision: float
    missing: list[str]
    selected: int


def score_retrieval(item: dict[str, Any], passages: list[tuple[str, int, int]]) -> RetrievalScore:
    """passages: (content, page_start, page_end). Recall over `required`; precision = share of selected
    passages that contain any required or relevant anchor."""
    found = [a for a in item["required"] if any(matches(c, a, ps, pe) for c, ps, pe in passages)]
    missing = [a["anchor"] for a in item["required"] if a not in found]
    labels = item["required"] + item["relevant"]
    useful = sum(1 for c, ps, pe in passages if any(matches(c, a, ps, pe) for a in labels))
    return RetrievalScore(
        question=item["id"],
        recall=len(found) / len(item["required"]) if item["required"] else 1.0,
        precision=useful / len(passages) if passages else 0.0,
        missing=missing,
        selected=len(passages),
    )


def combined_request(data: dict[str, Any]) -> str:
    """The evaluator's original single message: all eight questions with their test headers."""
    headers = {
        "Q3": "Test 3 — Technical understanding", "Q4": "Test 4 — Statistical accuracy",
        "Q5": "Test 5 — Important verification test", "Q6": "Test 6 — Findings extraction",
        "Q7": "Test 7 — Critical analysis", "Q8": "Test 8 — Research intelligence",
    }
    lines = []
    for item in data["questions"]:
        if item["id"] in headers:
            lines.append(headers[item["id"]])
        prefix = "" if item["id"] == "Q1" else f"{item['id']}. "
        lines.append(prefix + item["question"])
    return "\n".join(lines)


def mentions(text: str, alternatives: list[str]) -> bool:
    low = text.lower()
    return any(a.lower() in low for a in alternatives)


COMPLETE_RECOVERY_ASSERTION = re.compile(
    r"\b(?:completely|fully) (?:restored|recovered|reversed)|returned to (?:baseline|normal)|full recovery|complete recovery",
    re.I,
)
