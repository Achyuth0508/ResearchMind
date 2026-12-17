"""Query analysis for retrieval: multi-question decomposition and section intent.

Why: a researcher often sends several questions in one message ("Q1 ... Q2 ... Q8 ..."). Retrieving
once for the concatenated text ranks passages against a blurred mixture of all questions, so specific
questions (participant counts, task types, statistics) lose to whichever topic dominates the text.
Each sub-question is therefore retrieved separately and the evidence is merged with a fair share per
question. Section intent maps a question to the paper sections that normally answer it (participant
counts live in Methods, test statistics in Results) and is used as a reranking prior, never as a filter.
"""
from __future__ import annotations

import re

MAX_SUBQUESTIONS = 10

_MARKER_RE = re.compile(r"(?:(?<=\s)|^)(?:Q\s?\d{1,2}|Question\s\d{1,2}|\d{1,2})\s?[.):]\s+", re.I)
_HEADER_RE = re.compile(r"^\s*(?:test|part|section|task)\s*\d+\b", re.I)

# section intent: (pattern over the question, section kinds that typically hold the answer)
_INTENTS: list[tuple[re.Pattern[str], tuple[str, ...]]] = [
    (re.compile(r"\b(?:participants?|subjects?|sample size|how many|recruit\w*|demograph\w*|volunteers?|"
                r"patients?|cohort|age range|inclusion|exclusion|n\s?=)\b", re.I), ("methods",)),
    (re.compile(r"\b(?:design|procedure|protocol|tasks?|stimul\w*|paradigm|measured|measures?|instruments?|"
                r"conditions?|groups?|randomi[sz]\w*|apparatus|recordings?|how (?:was|were|did)|method\w*|"
                r"dataset|data collection|setup|set-up)\b", re.I), ("methods",)),
    (re.compile(r"\b(?:statistic\w*|significan\w*|p[- ]?values?|effect sizes?|anova|t-test|regression|"
                r"results?|accuracy|performance|differences?|outcomes?|findings?|observed|changes?|"
                r"increase\w*|decrease\w*|improv\w*|recover\w*|restor\w*)\b", re.I), ("results",)),
    (re.compile(r"\b(?:limitations?|weakness\w*|shortcomings?|caveats?|threats? to validity|biases?)\b", re.I),
     ("limitations", "discussion")),
    (re.compile(r"\b(?:objectives?|aims?|purpose|goals?|research questions?|hypothes[ie]s|motivation|"
                r"why (?:was|did))\b", re.I), ("abstract", "introduction")),
    (re.compile(r"\b(?:conclu\w*|implications?|interpret\w*|explain\w* (?:the )?(?:findings|results))\b", re.I),
     ("discussion", "conclusion")),
    (re.compile(r"\b(?:future|follow-?up|propose\w*|next steps?|open questions?)\b", re.I),
     ("limitations", "discussion", "conclusion")),
]
STATISTICAL_RE = re.compile(
    r"\b(?:statistic\w*|significan\w*|p[- ]?values?|effect sizes?|anova|t-test|regression|confidence interval|"
    r"how (?:much|large)|by how much|numbers?|percent\w*)\b",
    re.I,
)
# A passage that carries test statistics (tables and results paragraphs).
STAT_PASSAGE_RE = re.compile(r"(?:\bp\s?[<=>≤≥]\s?0?\.\d|\b[Ft]\s?\(\s?\d+|\bη2|\bχ2|\bchi-square|\bSD\b|\bM\s?\(SD\))")


def split_questions(text: str) -> list[str]:
    """Split a multi-question request into its questions. A single question is returned unchanged.

    Recognises numbered questions ("Q2.", "2)", "Question 3:") and one-question-per-line lists; drops
    short header lines ("Test 4 — Statistical accuracy") that carry no question of their own."""
    lines = [line.strip() for line in text.replace("\r", "").split("\n") if line.strip()]
    parts: list[tuple[str, bool]] = []  # (text, introduced by its own number marker)
    for line in lines:
        marked = bool(_MARKER_RE.match(line))
        pieces = [p.strip() for p in _MARKER_RE.split(line) if p and p.strip()]
        for i, piece in enumerate(pieces or [line]):
            parts.append((piece, marked or i > 0))
    questions: list[tuple[str, bool]] = []
    for part, marked in parts:
        words = part.split()
        if _HEADER_RE.match(part) and "?" not in part and len(words) <= 8:
            continue  # "Test 3 — Technical understanding"
        if "?" not in part and len(words) < 6:
            continue
        questions.append((part, marked))
    if len(questions) <= 1:
        return [text.strip()]
    merged: list[str] = []
    for q, marked in questions:
        # An unnumbered instruction line following a question belongs to that question.
        if merged and not marked and "?" not in q and not _QUESTION_START.match(q):
            merged[-1] = f"{merged[-1]} {q}"
        else:
            merged.append(q)
    return merged[:MAX_SUBQUESTIONS] if len(merged) > 1 else [text.strip()]


_QUESTION_START = re.compile(
    r"^(?:what|how|why|which|who|when|where|did|does|do|is|are|was|were|can|could|describe|explain|identify|list|"
    r"propose|compare|summari[sz]e|based on)\b",
    re.I,
)


PROPOSAL_REQUEST_RE = re.compile(
    r"\b(?:propose|suggest|generate|formulate|follow-?up (?:research |studies|study|questions?)|future (?:research|"
    r"work|studies|directions?)|research gaps?|next steps?|testable hypothes[ie]s)\b",
    re.I,
)
LIMITATIONS_REQUEST_RE = re.compile(r"\b(?:limitations?|weakness\w*|shortcomings?|caveats?|threats? to validity)\b", re.I)
# Passages where authors state limitations or open problems (headed or not: often inside the Discussion).
LIMITATION_PASSAGE_RE = re.compile(
    r"\b(?:limitations?|(?:did|do|does) not (?:assess|measure|examine|include|investigate|use|control)|only (?:male|female|"
    r"healthy|young)|caution should|further (?:studies|research|work) (?:is|are) (?:required|needed)|future (?:studies|"
    r"research|work)|remains? unclear|generali[sz]\w*|small sample)\b",
    re.I,
)


QUANTITY_REQUEST_RE = re.compile(r"\b(?:how many|number of (?:participants|subjects|patients|samples)|sample size)\b", re.I)
COUNT_PASSAGE_RE = re.compile(
    r"\b\d+\s+(?:[\w-]+\s){0,4}?(?:participants|subjects|students|patients|volunteers|adults|children|individuals|"
    r"men|women|males|females|mice|rats|respondents)\b|\(\s?\d+ (?:participants|subjects)\)|\bn\s?=\s?\d+",
    re.I,
)
_IDENTIFIER_PAIR_RE = re.compile(r"\b([A-Z][A-Za-z]?\d{1,3}|[A-Z]{2,6})\s+(and|or|&)\s+([A-Z][A-Za-z]?\d{1,3}|[A-Z]{2,6})\b")


EXTENT_REQUEST_RE = re.compile(
    r"\b(?:complete(?:ly)?|full(?:y)?|entire(?:ly)?|to (?:normal|baseline)|back to|fully recover\w*|reverse[sd]?)\b", re.I
)
# Passages that bound the size of an effect: comparisons with baseline, "limited", "partial", "remained".
EXTENT_PASSAGE_RE = re.compile(
    r"\b(?:baseline|limited (?:effects?|restorative)|effects? .{0,20}limited|partial(?:ly)?|not fully|did not fully|"
    r"remain(?:ed|s)? (?:impaired|below|lower|elevated)|restor\w* .{0,60}(?:baseline|normal))\b",
    re.I,
)


def wants_extent(question: str) -> bool:
    return bool(EXTENT_REQUEST_RE.search(question))


def wants_quantity(question: str) -> bool:
    return bool(QUANTITY_REQUEST_RE.search(question))


def retrieval_queries(question: str, limit: int = 4) -> list[str]:
    """Retrieval variants for one question: the whole question, each of its sentences when it asks several
    things ("Describe the design. How many participants ...?"), and each named measure when it asks about
    two ("the N2 and P3 components") — papers report each of these in its own passage."""
    variants = [question]
    sentences = [s.strip() for s in re.split(r"(?<=[.?!])\s+(?=[A-Z])", question) if len(s.split()) >= 4]
    if len(sentences) > 1:
        variants.extend(sentences)
    m = _IDENTIFIER_PAIR_RE.search(question)
    if m:
        first, _, second = m.groups()
        variants.append(question[: m.start()] + first + question[m.end():])
        variants.append(question[: m.start()] + second + question[m.end():])
    return list(dict.fromkeys(variants))[:limit]


def wants_limitations(question: str) -> bool:
    return bool(PROPOSAL_REQUEST_RE.search(question) or LIMITATIONS_REQUEST_RE.search(question))


def section_intents(question: str) -> set[str]:
    if PROPOSAL_REQUEST_RE.search(question):
        # "propose a hypothesis" asks for new directions: they rest on limitations and conclusions,
        # not on the paper's own hypothesis statement.
        return {"limitations", "discussion", "conclusion"}
    kinds: set[str] = set()
    for pattern, sections in _INTENTS:
        if pattern.search(question):
            kinds.update(sections)
    return kinds


def wants_statistics(question: str) -> bool:
    return bool(STATISTICAL_RE.search(question))
