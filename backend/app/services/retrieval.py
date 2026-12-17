"""Scope resolution and hybrid retrieval (semantic + keyword, fused with reciprocal rank fusion)."""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document import Document
from app.models.intelligence import DocumentChunk
from app.models.research import ProjectDocument, ResearchProject
from app.services.ai.errors import AIError
from app.services.ai.providers import get_embedding_provider
from app.services.rerank import get_reranker
from app.services.vector_store import PgVectorStore, ScoredChunk, VectorStore, keyword_search

SearchMode = Literal["semantic", "hybrid", "keyword"]
RRF_K = 60


@dataclass(frozen=True)
class Evidence:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    filename: str
    page_start: int
    page_end: int
    section_kind: str
    heading: str | None
    content: str
    score: float
    source_type: str = "upload"  # upload | external_full_text | external_abstract
    extraction_method: str = "text"  # text | ocr | abstract
    semantic_score: float | None = None  # cosine similarity under the active embedding model
    rerank_score: float | None = None
    term_coverage: float | None = None


def resolve_scope(
    db: Session,
    owner_id: uuid.UUID,
    project_id: uuid.UUID | None = None,
    document_ids: list[uuid.UUID] | None = None,
) -> list[uuid.UUID]:
    """Return the owner's document ids for the requested scope; foreign ids are a 404, never silently mixed."""
    if project_id is not None:
        project = db.scalar(
            select(ResearchProject.id).where(ResearchProject.id == project_id, ResearchProject.owner_user_id == owner_id)
        )
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found.")
        scope = list(
            db.scalars(
                select(ProjectDocument.document_id).where(
                    ProjectDocument.project_id == project_id, ProjectDocument.owner_user_id == owner_id
                )
            )
        )
        if document_ids:
            wanted = set(document_ids)
            if not wanted <= set(scope):
                raise HTTPException(status_code=404, detail="Document not found in this project.")
            scope = [d for d in scope if d in wanted]
        return scope
    if document_ids:
        unique = list(dict.fromkeys(document_ids))
        owned = set(db.scalars(select(Document.id).where(Document.id.in_(unique), Document.owner_user_id == owner_id)))
        if len(owned) != len(unique):
            raise HTTPException(status_code=404, detail="Document not found.")
        return unique
    return list(db.scalars(select(Document.id).where(Document.owner_user_id == owner_id)))


def _fuse(rankings: list[list[ScoredChunk]]) -> dict[uuid.UUID, float]:
    fused: dict[uuid.UUID, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking):
            fused[item.chunk_id] = fused.get(item.chunk_id, 0.0) + 1.0 / (RRF_K + rank + 1)
    return fused


def retrieve_candidates(
    db: Session,
    owner_id: uuid.UUID,
    query: str,
    document_ids: list[uuid.UUID],
    limit: int = 30,
    store: VectorStore | None = None,
    query_vector: list[float] | None = None,
) -> tuple[SearchMode, list[Evidence]]:
    """Stages 1-3: candidate retrieval (keyword + semantic on the active model only) → RRF fusion
    → reranking. Returns ALL reranked candidates (no threshold); selection happens later.
    `query_vector` lets callers embed several sub-questions in one batched request."""
    candidates = max(limit, 20)
    keyword = keyword_search(db, owner_id, query, document_ids, candidates)
    semantic: list[ScoredChunk] = []
    similarities: dict[uuid.UUID, float] = {}
    provider = get_embedding_provider()
    vector_store = store or PgVectorStore(db)
    if provider is not None and document_ids:
        try:
            if query_vector is None:
                query_vector = provider.embed([query], task="query")[0]
            semantic = vector_store.search(owner_id, query_vector, document_ids, candidates, provider.model)
        except AIError:
            semantic = []  # degrade to keyword retrieval rather than failing search
            query_vector = None
    else:
        query_vector = None
    from app.services.knowledge import graph_context_chunks  # local import: knowledge uses retrieval

    graph = [ScoredChunk(chunk_id=c, score=s) for c, s in graph_context_chunks(db, owner_id, query, document_ids)]
    if semantic and keyword:
        mode: SearchMode = "hybrid"
    elif semantic:
        mode = "semantic"
    else:
        mode = "keyword"
    fused = _fuse([ranking for ranking in (semantic, keyword, graph) if ranking])
    # The pool is the UNION of every stage's candidates (bounded by each stage's own limit), so the
    # graph stage can only add candidates; it can never displace keyword/semantic ones before the
    # reranker scores them.
    ranked_ids = sorted(fused, key=fused.__getitem__, reverse=True)
    if query_vector is not None and provider is not None:
        similarities = {c.chunk_id: c.score for c in semantic}
        missing = [cid for cid in ranked_ids if cid not in similarities]
        similarities.update(vector_store.similarities(owner_id, query_vector, missing, provider.model))
    evidence = load_evidence(db, owner_id, ranked_ids, fused, similarities)
    return mode, get_reranker().rerank(query, evidence)


def embed_queries(queries: list[str]) -> list[list[float] | None]:
    """One batched embedding request for several (sub-)questions; None entries mean keyword-only."""
    provider = get_embedding_provider()
    if provider is None or not queries:
        return [None] * len(queries)
    try:
        vectors = provider.embed(queries, task="query")
    except AIError:
        return [None] * len(queries)
    return list(vectors) if len(vectors) == len(queries) else [None] * len(queries)


def retrieve(
    db: Session,
    owner_id: uuid.UUID,
    query: str,
    document_ids: list[uuid.UUID],
    limit: int = 10,
    store: VectorStore | None = None,
    min_relevance: float | None = None,
) -> tuple[SearchMode, list[Evidence]]:
    """Reranked, de-duplicated passages (optionally thresholded), best first."""
    mode, ranked = retrieve_candidates(db, owner_id, query, document_ids, max(limit * 3, 20), store)
    kept = dedupe(ranked)
    if min_relevance is not None:
        kept = [e for e in kept if (e.rerank_score or 0.0) >= min_relevance]
    return mode, kept[:limit]


def _tokens(text: str) -> set[str]:
    return {w for w in "".join(c.lower() if c.isalnum() else " " for c in text).split() if len(w) > 2}


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?", text))


def dedupe(evidence: list[Evidence], threshold: float = 0.6) -> list[Evidence]:
    """Drop passages that largely repeat a higher-ranked passage (e.g. overlapping chunks). A passage that
    reports numbers the other does not (a different result, a different statistic) is never a duplicate:
    two Results paragraphs share most of their wording but not their test statistics (real-paper evaluation)."""
    kept: list[tuple[Evidence, set[str], set[str]]] = []
    for item in evidence:
        words = _tokens(item.content)
        numbers = _numbers(item.content)
        duplicate = any(
            other.document_id == item.document_id
            and words
            and len(words & other_words) / max(1, min(len(words), len(other_words))) >= threshold
            and not (numbers - other_numbers)
            for other, other_words, other_numbers in kept
        )
        if not duplicate:
            kept.append((item, words, numbers))
    return [item for item, _, _ in kept]


def load_evidence(
    db: Session,
    owner_id: uuid.UUID,
    chunk_ids: list[uuid.UUID],
    scores: dict[uuid.UUID, float] | None = None,
    similarities: dict[uuid.UUID, float] | None = None,
) -> list[Evidence]:
    if not chunk_ids:
        return []
    rows = db.execute(
        select(DocumentChunk, Document.title, Document.filename, Document.source_type)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(DocumentChunk.id.in_(chunk_ids), DocumentChunk.owner_user_id == owner_id)
    ).all()
    by_id = {
        chunk.id: Evidence(
            chunk_id=chunk.id,
            document_id=chunk.document_id,
            document_title=title or filename,
            filename=filename,
            page_start=chunk.page_start,
            page_end=chunk.page_end,
            section_kind=chunk.section_kind,
            heading=chunk.heading,
            content=chunk.content,
            score=round((scores or {}).get(chunk.id, 0.0), 4),
            source_type=source_type,
            extraction_method=chunk.extraction_method,
            semantic_score=(similarities or {}).get(chunk.id),
        )
        for chunk, title, filename, source_type in rows
    }
    return [by_id[c] for c in chunk_ids if c in by_id]


def representative_chunks(
    db: Session, owner_id: uuid.UUID, document_id: uuid.UUID, kinds: tuple[str, ...], per_kind: int = 2
) -> list[Evidence]:
    """Deterministic evidence for whole-paper tasks: first chunks of key sections (no full-document dumps)."""
    chunks = list(
        db.scalars(
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document_id, DocumentChunk.owner_user_id == owner_id)
            .order_by(DocumentChunk.ordinal)
        )
    )
    picked: list[uuid.UUID] = []
    for kind in kinds:
        picked.extend([c.id for c in chunks if c.section_kind == kind][:per_kind])
    if not picked:
        picked = [c.id for c in chunks[:4]]
    return load_evidence(db, owner_id, list(dict.fromkeys(picked)))
