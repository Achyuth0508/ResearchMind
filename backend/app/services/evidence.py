"""Evidence selection: thresholds, duplicate handling, source diversity, context budget and
transparent disclosure of every paper/passage that was left out."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from collections.abc import Callable
from typing import Any

from app.services.retrieval import Evidence, dedupe

MIN_RELEVANCE = 0.30  # rerank score below this is not sent to the model as evidence
# Keyword-only mode (no embeddings): every candidate already matched the full-text query, and scores are
# term coverage alone (no semantic component), so the same evidence scores lower.
KEYWORD_MIN_RELEVANCE = 0.15
MAX_PASSAGE_CHARS = 4000  # > the longest chunk the chunker emits, so passages are never cut mid-way
DEFAULT_CHAR_BUDGET = 48_000


@dataclass
class EvidenceSelection:
    selected: list[Evidence]
    excluded_passages: list[dict[str, Any]] = field(default_factory=list)
    excluded_papers: list[dict[str, Any]] = field(default_factory=list)

    def disclosure(self) -> dict[str, Any]:
        return {"papers": self.excluded_papers, "passages": self.excluded_passages[:50]}


def _passage_ref(e: Evidence, reason: str) -> dict[str, Any]:
    return {
        "chunk_id": str(e.chunk_id),
        "document_id": str(e.document_id),
        "document_title": e.document_title,
        "page_start": e.page_start,
        "page_end": e.page_end,
        "score": e.rerank_score,
        "reason": reason,
    }


def select_evidence(
    ranked: list[Evidence],
    scope_titles: dict[uuid.UUID, str],
    *,
    max_passages: int = 10,
    per_document: int = 4,
    char_budget: int = DEFAULT_CHAR_BUDGET,
    min_relevance: float | None = MIN_RELEVANCE,
    indexed_documents: set[uuid.UUID] | None = None,
) -> EvidenceSelection:
    """Pick evidence in rank order. Every dropped candidate and every in-scope paper without
    selected evidence is reported with a reason, so nothing disappears silently."""
    selection = EvidenceSelection(selected=[])
    kept = dedupe(ranked)
    kept_ids = {e.chunk_id for e in kept}
    selection.excluded_passages.extend(
        _passage_ref(e, "near-duplicate of a higher-ranked passage") for e in ranked if e.chunk_id not in kept_ids
    )
    if min_relevance is not None and kept and all(e.semantic_score is None for e in kept):
        min_relevance = min(min_relevance, KEYWORD_MIN_RELEVANCE)
    per_doc: dict[uuid.UUID, int] = {}
    used = 0
    budget_hit_docs: set[uuid.UUID] = set()
    threshold_docs: set[uuid.UUID] = set()
    for e in kept:
        if min_relevance is not None and (e.rerank_score or 0.0) < min_relevance:
            selection.excluded_passages.append(_passage_ref(e, "below relevance threshold"))
            threshold_docs.add(e.document_id)
            continue
        if len(selection.selected) >= max_passages:
            selection.excluded_passages.append(_passage_ref(e, "passage limit reached"))
            budget_hit_docs.add(e.document_id)
            continue
        if per_doc.get(e.document_id, 0) >= per_document:
            selection.excluded_passages.append(_passage_ref(e, "per-paper limit (source diversity)"))
            continue
        size = min(len(e.content), MAX_PASSAGE_CHARS)
        if used + size > char_budget:
            selection.excluded_passages.append(_passage_ref(e, "context budget reached"))
            budget_hit_docs.add(e.document_id)
            continue
        selection.selected.append(e)
        per_doc[e.document_id] = per_doc.get(e.document_id, 0) + 1
        used += size
    for document_id, title in scope_titles.items():
        if document_id in per_doc:
            continue
        if indexed_documents is not None and document_id not in indexed_documents:
            reason = "not processed/indexed yet"
        elif document_id in budget_hit_docs:
            reason = "relevant passages excluded by the context budget"
        elif document_id in threshold_docs:
            reason = "no passage met the relevance threshold"
        else:
            reason = "no matching passage retrieved"
        selection.excluded_papers.append({"document_id": str(document_id), "document_title": title, "reason": reason})
    return selection


# Multi-question evidence gathering

SINGLE_QUESTION_PASSAGES = 10
MULTI_QUESTION_TOTAL = 28
MULTI_QUESTION_CHAR_BUDGET = 64_000


def per_document_cap(max_passages: int, documents: int) -> int:
    """Source diversity matters when several papers compete; with one paper in scope a per-paper cap
    only throws relevant evidence away (real-paper evaluation: 4 passages for an 8-question request)."""
    if documents <= 1:
        return max_passages
    return max(4, -(-max_passages // documents))


def _interleave(parts: list[EvidenceSelection], limit: int) -> EvidenceSelection:
    """Merge the selections of one question's retrieval variants (whole question, then each named measure)."""
    if len(parts) == 1:
        return parts[0]
    merged = EvidenceSelection(selected=[], excluded_passages=[p for part in parts for p in part.excluded_passages],
                               excluded_papers=parts[0].excluded_papers)
    seen: set[uuid.UUID] = set()
    queues = [list(part.selected) for part in parts]
    while any(queues) and len(merged.selected) < limit:
        for queue in queues:
            while queue:
                e = queue.pop(0)
                if e.chunk_id not in seen:
                    seen.add(e.chunk_id)
                    merged.selected.append(e)
                    break
            if len(merged.selected) >= limit:
                break
    return merged


def passage_quota(questions: int) -> tuple[int, int, int]:
    """(passages per question, total passages, character budget) for a request with n questions."""
    if questions <= 1:
        return SINGLE_QUESTION_PASSAGES, SINGLE_QUESTION_PASSAGES, DEFAULT_CHAR_BUDGET
    per_question = max(3, min(6, MULTI_QUESTION_TOTAL // questions))
    return per_question, min(MULTI_QUESTION_TOTAL, per_question * questions), MULTI_QUESTION_CHAR_BUDGET


def select_for_questions(
    questions: list[str],
    rank: Callable[[str, list[float] | None], list[Evidence]],
    scope_titles: dict[uuid.UUID, str],
    documents: int,
    vectors: list[list[float] | None] | None = None,
    indexed_documents: set[uuid.UUID] | None = None,
) -> tuple[EvidenceSelection, list[dict[str, Any]]]:
    """Per-question evidence selection merged round-robin. `rank(query, vector)` returns reranked candidates
    (the database pipeline in the app; an in-memory pool in offline evaluation)."""
    from app.services.query import retrieval_queries

    per_question, total, char_budget = passage_quota(len(questions))
    variants = [retrieval_queries(q) for q in questions]
    vector_iter = iter(vectors or [None] * sum(len(v) for v in variants))
    selections: list[EvidenceSelection] = []
    for group in variants:
        parts = [
            select_evidence(
                rank(query, next(vector_iter)), scope_titles, max_passages=per_question,
                per_document=per_document_cap(per_question, documents), indexed_documents=indexed_documents,
            )
            for query in group
        ]
        selections.append(_interleave(parts, per_question))
    merged = EvidenceSelection(selected=[])
    chosen: dict[uuid.UUID, list[int]] = {}
    used = 0
    queues = [list(s.selected) for s in selections]
    while any(queues) and len(merged.selected) < total:
        for qi, queue in enumerate(queues):
            while queue:
                e = queue.pop(0)
                if e.chunk_id in chosen:
                    chosen[e.chunk_id].append(qi)
                    continue
                size = min(len(e.content), MAX_PASSAGE_CHARS)
                if used + size > char_budget or len(merged.selected) >= total:
                    merged.excluded_passages.append(_passage_ref(e, "context budget reached"))
                    continue
                merged.selected.append(e)
                chosen[e.chunk_id] = [qi]
                used += size
                break
    for queue in queues:  # anything left after the total was reached
        merged.excluded_passages.extend(_passage_ref(e, "passage limit reached") for e in queue if e.chunk_id not in chosen)
    seen_excluded: set[str] = {p["chunk_id"] for p in merged.excluded_passages}
    for s in selections:
        for ref in s.excluded_passages:
            if ref["chunk_id"] not in seen_excluded and uuid.UUID(ref["chunk_id"]) not in chosen:
                merged.excluded_passages.append(ref)
                seen_excluded.add(ref["chunk_id"])
    covered = {e.document_id for e in merged.selected}
    reasons: dict[str, str] = {}
    for s in selections:
        for paper in s.excluded_papers:
            reasons.setdefault(paper["document_id"], paper["reason"])
    merged.excluded_papers = [
        {"document_id": str(d), "document_title": t, "reason": reasons.get(str(d), "no matching passage retrieved")}
        for d, t in scope_titles.items() if d not in covered
    ]
    diagnostics = [
        {
            "question": q,
            "selected_chunk_ids": [str(e.chunk_id) for e in s.selected],
            "kept_in_context": [str(e.chunk_id) for e in s.selected if qi in chosen.get(e.chunk_id, [])],
        }
        for qi, (q, s) in enumerate(zip(questions, selections))
    ]
    return merged, diagnostics


def gather_question_evidence(
    db: Any,
    owner_id: uuid.UUID,
    questions: list[str],
    document_ids: list[uuid.UUID],
    scope_titles: dict[uuid.UUID, str],
    indexed_documents: set[uuid.UUID] | None = None,
) -> tuple[EvidenceSelection, list[dict[str, Any]]]:
    """Retrieve and select evidence for each sub-question separately (hybrid retrieval + reranking), then
    merge round-robin so every question gets its share of the context."""
    from app.services.query import retrieval_queries
    from app.services.retrieval import embed_queries, retrieve_candidates

    queries = [v for q in questions for v in retrieval_queries(q)]

    def rank(query: str, vector: list[float] | None) -> list[Evidence]:
        return retrieve_candidates(db, owner_id, query, document_ids, limit=30, query_vector=vector)[1]

    return select_for_questions(questions, rank, scope_titles, len(document_ids), embed_queries(queries), indexed_documents)
