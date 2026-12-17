"""Persistence of verified research outputs (answers, summaries, comparisons, gaps, ...).

Each output is stored with its evidence records, exclusions, provider, verifier and per-claim
verification so it can be inspected and reproduced later."""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models.intelligence import AnswerClaim, ResearchAnswer
from app.services.research import GroundedAnswer


def persist_answer(
    db: Session,
    owner_id: uuid.UUID,
    kind: str,
    query: str,
    answer: GroundedAnswer,
    project_id: uuid.UUID | None = None,
) -> ResearchAnswer:
    record = ResearchAnswer(
        id=uuid.uuid4(),
        owner_user_id=owner_id,
        project_id=project_id,
        kind=kind,
        query=query[:4000],
        answer_markdown=answer.answer_markdown,
        evidence_sufficient=answer.evidence_sufficient,
        scope_note=answer.scope_note,
        provider_model=answer.provider_model,
        fallback_used=answer.fallback_used,
        verifier_model=answer.verifier_model,
        evidence=answer.evidence,
        excluded=answer.excluded,
        limitations=answer.limitations,
        verification_summary=answer.verification_summary,
        contradictions=answer.contradictions,
    )
    db.add(record)
    db.flush()
    for claim in answer.claims:
        db.add(
            AnswerClaim(
                answer_id=record.id,
                owner_user_id=owner_id,
                ordinal=claim["ordinal"],
                text=claim["text"],
                claim_type=claim["type"],
                citations=claim["citations"],
                status=claim["status"],
                checks=claim["checks"],
                reason=claim.get("reason"),
                method=claim["method"],
            )
        )
    return record


def answer_payload(record: ResearchAnswer, answer: GroundedAnswer) -> dict[str, Any]:
    return {**answer.as_dict(), "answer_id": record.id, "kind": record.kind, "query": record.query}
