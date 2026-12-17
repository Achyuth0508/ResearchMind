"""Vector storage abstraction.

`VectorStore` is the seam: the pgvector implementation keeps vectors next to chunk rows in
Postgres; a Qdrant implementation could be added later without touching retrieval or prompts.
Every search requires the owner id and an explicit document scope — there is no unscoped search.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from app.db.types import to_vector_literal


@dataclass(frozen=True)
class ScoredChunk:
    chunk_id: uuid.UUID
    score: float


class VectorStore(Protocol):
    def upsert(self, owner_id: uuid.UUID, vectors: dict[uuid.UUID, list[float]], model: str) -> None: ...

    def search(
        self, owner_id: uuid.UUID, query: list[float], document_ids: list[uuid.UUID], limit: int, model: str
    ) -> list[ScoredChunk]: ...

    def similarities(
        self, owner_id: uuid.UUID, query: list[float], chunk_ids: list[uuid.UUID], model: str
    ) -> dict[uuid.UUID, float]: ...


class PgVectorStore:
    def __init__(self, db: Session) -> None:
        self.db = db

    def upsert(self, owner_id: uuid.UUID, vectors: dict[uuid.UUID, list[float]], model: str) -> None:
        statement = text(
            "UPDATE public.document_chunks SET embedding = CAST(:embedding AS extensions.vector), "
            "embedding_model = :model WHERE id = :id AND owner_user_id = :owner"
        )
        for chunk_id, vector in vectors.items():
            self.db.execute(
                statement,
                {"embedding": to_vector_literal(vector), "model": model, "id": chunk_id, "owner": owner_id},
            )

    def search(
        self, owner_id: uuid.UUID, query: list[float], document_ids: list[uuid.UUID], limit: int, model: str
    ) -> list[ScoredChunk]:
        """Nearest passages by cosine similarity. Only vectors of `model` are compared: vectors from
        different embedding models live in incompatible spaces and must never be mixed."""
        if not document_ids:
            return []
        statement = text(
            "SELECT id, 1 - (embedding OPERATOR(extensions.<=>) CAST(:query AS extensions.vector)) AS score "
            "FROM public.document_chunks "
            "WHERE owner_user_id = :owner AND document_id IN :documents AND embedding IS NOT NULL "
            "AND embedding_model = :model "
            "ORDER BY embedding OPERATOR(extensions.<=>) CAST(:query AS extensions.vector) "
            "LIMIT :limit"
        ).bindparams(bindparam("documents", expanding=True))
        rows = self.db.execute(
            statement,
            {
                "query": to_vector_literal(query),
                "owner": owner_id,
                "documents": document_ids,
                "limit": limit,
                "model": model,
            },
        ).all()
        return [ScoredChunk(chunk_id=row[0], score=float(row[1])) for row in rows]

    def similarities(
        self, owner_id: uuid.UUID, query: list[float], chunk_ids: list[uuid.UUID], model: str
    ) -> dict[uuid.UUID, float]:
        """Cosine similarity of specific passages to the query (for reranking keyword-only hits)."""
        if not chunk_ids:
            return {}
        statement = text(
            "SELECT id, 1 - (embedding OPERATOR(extensions.<=>) CAST(:query AS extensions.vector)) "
            "FROM public.document_chunks "
            "WHERE owner_user_id = :owner AND id IN :ids AND embedding IS NOT NULL AND embedding_model = :model"
        ).bindparams(bindparam("ids", expanding=True))
        rows = self.db.execute(
            statement, {"query": to_vector_literal(query), "owner": owner_id, "ids": chunk_ids, "model": model}
        ).all()
        return {row[0]: float(row[1]) for row in rows}


def keyword_search(
    db: Session, owner_id: uuid.UUID, query: str, document_ids: list[uuid.UUID], limit: int
) -> list[ScoredChunk]:
    """Postgres full-text search; works without any AI provider."""
    if not document_ids:
        return []
    statement = text(
        "SELECT id, ts_rank_cd(search_vector, q) AS score "
        "FROM public.document_chunks, websearch_to_tsquery('english', :query) AS q "
        "WHERE owner_user_id = :owner AND document_id IN :documents AND search_vector @@ q "
        "ORDER BY score DESC LIMIT :limit"
    ).bindparams(bindparam("documents", expanding=True))
    rows = db.execute(statement, {"query": query, "owner": owner_id, "documents": document_ids, "limit": limit}).all()
    if rows:
        return [ScoredChunk(chunk_id=row[0], score=float(row[1])) for row in rows]
    # Fall back to OR-semantics so natural-language questions still match some passages.
    words = [w for w in "".join(c if c.isalnum() else " " for c in query.lower()).split() if len(w) > 2][:20]
    if not words:
        return []
    statement = text(
        "SELECT id, ts_rank_cd(search_vector, q) AS score "
        "FROM public.document_chunks, to_tsquery('english', :tsq) AS q "
        "WHERE owner_user_id = :owner AND document_id IN :documents AND search_vector @@ q "
        "ORDER BY score DESC LIMIT :limit"
    ).bindparams(bindparam("documents", expanding=True))
    rows = db.execute(
        statement, {"tsq": " | ".join(words), "owner": owner_id, "documents": document_ids, "limit": limit}
    ).all()
    return [ScoredChunk(chunk_id=row[0], score=float(row[1])) for row in rows]
