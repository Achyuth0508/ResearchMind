import uuid
from collections.abc import Callable
from typing import TypeVar

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, status
from sqlalchemy import func, select

from app.api.deps import CurrentContext, ai_rate_limit, commit_or_500, get_owned_or_404
from app.core.config import get_settings
from app.models.document import Document
from app.models.intelligence import AnswerClaim, DocumentChunk, DocumentSection, Report, ResearchAnswer
from app.models.research import ResearchProject
from app.schemas import (
    KnowledgeGraphResponse,
    AnswerDetailResponse,
    AnswerSummaryResponse,
    AIAnswerResponse,
    AIStatusResponse,
    AskRequest,
    CompareRequest,
    DocumentDetailResponse,
    DocumentResponse,
    ProjectAIRequest,
    ReindexResponse,
    QuestionsRequest,
    ReportCreate,
    ReportResponse,
    ReportUpdate,
    SearchRequest,
    SearchResponse,
    SearchResultResponse,
    SectionDetailResponse,
    SectionSummaryResponse,
    SummarizeRequest,
)
from app.services import research
from app.services.answers import answer_payload, persist_answer
from app.services.ai.errors import AIError, AINotConfiguredError
from app.services.ai.providers import chat_configured, get_chat_provider, get_embedding_provider
from app.services.knowledge import knowledge_payload
from app.services.processing import ACTIVE_JOBS, embed_document_job, knowledge_document_job, process_document_job
from app.services.retrieval import resolve_scope, retrieve
from app.services.verification import claim_category

router = APIRouter(tags=["intelligence"])
T = TypeVar("T")

REPORT_TITLES = {
    "literature_review": "Literature review",
    "comparison": "Paper comparison",
    "gap_analysis": "Potential research gaps",
    "questions_hypotheses": "Research questions & hypotheses",
    "experiment_plan": "Experiment plan",
    "summary": "Research summary",
    "research_questions": "Research questions",
    "hypotheses": "Hypotheses",
}


def _run_ai(call: Callable[[], T]) -> T:
    try:
        return call()
    except AIError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


def _answer(
    ctx: CurrentContext, kind: str, query: str, call: Callable[[], research.GroundedAnswer], project_id: uuid.UUID | None = None
) -> dict:
    """Run a verified AI task and persist it (evidence, exclusions, provider, claim verification)."""
    answer = _run_ai(call)
    record = persist_answer(ctx.db, ctx.user.id, kind, query, answer, project_id)
    commit_or_500(ctx, "Could not save the answer.")
    return answer_payload(record, answer)


# Documents: detail, sections, reprocessing

@router.get("/api/documents/{document_id}", response_model=DocumentDetailResponse)
def get_document(document_id: uuid.UUID, ctx: CurrentContext) -> DocumentDetailResponse:
    document = get_owned_or_404(ctx, Document, document_id, "Document")
    sections = ctx.db.scalars(
        select(DocumentSection)
        .where(DocumentSection.document_id == document.id, DocumentSection.owner_user_id == ctx.user.id)
        .order_by(DocumentSection.ordinal)
    )
    chunk_count = ctx.db.scalar(
        select(func.count()).select_from(DocumentChunk).where(
            DocumentChunk.document_id == document.id, DocumentChunk.owner_user_id == ctx.user.id
        )
    ) or 0
    return DocumentDetailResponse(
        **DocumentResponse.model_validate(document).model_dump(),
        sections=[
            SectionSummaryResponse(
                id=s.id, ordinal=s.ordinal, kind=s.kind, heading=s.heading,
                page_start=s.page_start, page_end=s.page_end, preview=s.content[:400],
            )
            for s in sections
        ],
        chunk_count=chunk_count,
    )


@router.get("/api/documents/{document_id}/sections/{section_id}", response_model=SectionDetailResponse)
def get_section(document_id: uuid.UUID, section_id: uuid.UUID, ctx: CurrentContext) -> DocumentSection:
    section = ctx.db.scalar(
        select(DocumentSection).where(
            DocumentSection.id == section_id,
            DocumentSection.document_id == document_id,
            DocumentSection.owner_user_id == ctx.user.id,
        )
    )
    if section is None:
        raise HTTPException(status_code=404, detail="Section not found.")
    return section


@router.post("/api/documents/{document_id}/process", response_model=DocumentResponse, status_code=status.HTTP_202_ACCEPTED)
def reprocess_document(document_id: uuid.UUID, ctx: CurrentContext, background_tasks: BackgroundTasks) -> Document:
    document = get_owned_or_404(ctx, Document, document_id, "Document")
    if document.id in ACTIVE_JOBS:
        raise HTTPException(status_code=409, detail="This paper is already being processed.")
    document.processing_status = "processing"
    document.processing_error = None
    document.processing_started_at = func.now()  # type: ignore[assignment]
    commit_or_500(ctx, "Could not start processing.")
    background_tasks.add_task(process_document_job, document.id, ctx.user)
    return document


@router.post(
    "/api/documents/{document_id}/embed",
    response_model=DocumentResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(ai_rate_limit)],
)
def reindex_document(document_id: uuid.UUID, ctx: CurrentContext, background_tasks: BackgroundTasks) -> Document:
    """Retry/refresh embeddings only (no re-extraction); resumes after quota errors."""
    document = get_owned_or_404(ctx, Document, document_id, "Document")
    _require_embeddings()
    if document.processing_status != "ready":
        raise HTTPException(status_code=409, detail="Process this paper successfully before indexing it.")
    if document.id in ACTIVE_JOBS:
        raise HTTPException(status_code=409, detail="This paper is already being processed.")
    document.embedding_status = "pending"
    document.embedding_error = None
    commit_or_500(ctx, "Could not start indexing.")
    background_tasks.add_task(embed_document_job, document.id, ctx.user)
    return document


@router.get("/api/documents/{document_id}/knowledge", response_model=KnowledgeGraphResponse)
def document_knowledge(document_id: uuid.UUID, ctx: CurrentContext) -> dict:
    document = get_owned_or_404(ctx, Document, document_id, "Document")
    return {"status": document.knowledge_status, "error": document.knowledge_error,
            **knowledge_payload(ctx.db, ctx.user.id, [document.id])}


@router.get("/api/projects/{project_id}/knowledge", response_model=KnowledgeGraphResponse)
def project_knowledge(project_id: uuid.UUID, ctx: CurrentContext) -> dict:
    ids = resolve_scope(ctx.db, ctx.user.id, project_id=project_id)
    return {"status": None, "error": None, **knowledge_payload(ctx.db, ctx.user.id, ids)}


@router.post(
    "/api/documents/{document_id}/knowledge",
    response_model=DocumentResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(ai_rate_limit)],
)
def rebuild_knowledge(document_id: uuid.UUID, ctx: CurrentContext, background_tasks: BackgroundTasks) -> Document:
    document = get_owned_or_404(ctx, Document, document_id, "Document")
    if not chat_configured():
        raise HTTPException(status_code=503, detail="AI is not configured. Add GEMINI_API_KEY to enable it.")
    if document.processing_status != "ready":
        raise HTTPException(status_code=409, detail="Process this paper successfully before building its knowledge graph.")
    if document.id in ACTIVE_JOBS:
        raise HTTPException(status_code=409, detail="This paper is already being processed.")
    document.knowledge_status = "pending"
    document.knowledge_error = None
    commit_or_500(ctx, "Could not start knowledge extraction.")
    background_tasks.add_task(knowledge_document_job, document.id, ctx.user)
    return document


@router.post(
    "/api/ai/reindex",
    response_model=ReindexResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(ai_rate_limit)],
)
def reindex_library(ctx: CurrentContext, background_tasks: BackgroundTasks) -> ReindexResponse:
    """Queue embedding for every ready paper that is not fully indexed with the current model."""
    provider = _require_embeddings()
    stale = select(DocumentChunk.document_id).where(
        DocumentChunk.owner_user_id == ctx.user.id,
        (DocumentChunk.embedding_model.is_(None)) | (DocumentChunk.embedding_model != provider.model),
    )
    documents = list(
        ctx.db.scalars(
            select(Document).where(
                Document.owner_user_id == ctx.user.id,
                Document.processing_status == "ready",
                Document.id.in_(stale),
            )
        )
    )
    queued = [d for d in documents if d.id not in ACTIVE_JOBS]
    for document in queued:
        document.embedding_status = "pending"
        document.embedding_error = None
    commit_or_500(ctx, "Could not start indexing.")
    for document in queued:
        background_tasks.add_task(embed_document_job, document.id, ctx.user)
    return ReindexResponse(queued=len(queued), embedding_model=provider.model)


def _require_embeddings():  # noqa: ANN202
    provider = get_embedding_provider()
    if provider is None:
        raise HTTPException(status_code=503, detail=AINotConfiguredError().args[0])
    return provider


# Search and AI

@router.get("/api/ai/status", response_model=AIStatusResponse)
def ai_status(ctx: CurrentContext) -> AIStatusResponse:
    settings = get_settings()
    llm = chat_configured()
    embeddings = get_embedding_provider() is not None
    return AIStatusResponse(
        llm_configured=llm,
        embeddings_configured=embeddings,
        chat_model=get_chat_provider().model if llm else None,
        embedding_model=settings.gemini_embedding_model if embeddings else None,
    )


@router.post("/api/search", response_model=SearchResponse)
def search(payload: SearchRequest, ctx: CurrentContext) -> SearchResponse:
    scope = resolve_scope(ctx.db, ctx.user.id, payload.project_id, payload.document_ids)
    mode, evidence = retrieve(ctx.db, ctx.user.id, payload.query, scope, limit=payload.limit)
    return SearchResponse(mode=mode, results=[SearchResultResponse(**e.__dict__) for e in evidence])


def _scope_label(ctx: CurrentContext, project_id: uuid.UUID | None) -> str:
    if project_id is None:
        return "your library"
    project = get_owned_or_404(ctx, ResearchProject, project_id, "Project")
    return f'project "{project.name}"'


@router.post("/api/ai/ask", response_model=AIAnswerResponse, dependencies=[Depends(ai_rate_limit)])
def ask(payload: AskRequest, ctx: CurrentContext) -> dict:
    label = _scope_label(ctx, payload.project_id)
    scope = resolve_scope(ctx.db, ctx.user.id, payload.project_id, payload.document_ids)
    return _answer(ctx, "ask", payload.question, lambda: research.ask(ctx.db, ctx.user.id, payload.question, scope, label), payload.project_id)


@router.post("/api/ai/summarize", response_model=AIAnswerResponse, dependencies=[Depends(ai_rate_limit)])
def summarize(payload: SummarizeRequest, ctx: CurrentContext) -> dict:
    document = get_owned_or_404(ctx, Document, payload.document_id, "Document")
    return _answer(ctx, "summary", document.title or document.filename, lambda: research.summarize(ctx.db, ctx.user.id, document))


@router.post("/api/ai/compare", response_model=AIAnswerResponse, dependencies=[Depends(ai_rate_limit)])
def compare(payload: CompareRequest, ctx: CurrentContext) -> dict:
    scope = resolve_scope(ctx.db, ctx.user.id, document_ids=payload.document_ids)
    if len(scope) < 2:
        raise HTTPException(status_code=422, detail="Select at least two different papers to compare.")
    return _answer(ctx, "comparison", f"Compare ({payload.focus}): {len(scope)} papers", lambda: research.compare(ctx.db, ctx.user.id, scope, payload.focus))


@router.post("/api/ai/gaps", response_model=AIAnswerResponse, dependencies=[Depends(ai_rate_limit)])
def gaps(payload: ProjectAIRequest, ctx: CurrentContext) -> dict:
    label = _scope_label(ctx, payload.project_id)
    scope = resolve_scope(ctx.db, ctx.user.id, payload.project_id)
    return _answer(ctx, "gaps", f"Potential gaps in {label}", lambda: research.gaps(ctx.db, ctx.user.id, scope, label), payload.project_id)


@router.post("/api/ai/questions", response_model=AIAnswerResponse, dependencies=[Depends(ai_rate_limit)])
def questions(payload: QuestionsRequest, ctx: CurrentContext) -> dict:
    label = _scope_label(ctx, payload.project_id)
    scope = resolve_scope(ctx.db, ctx.user.id, payload.project_id)
    return _answer(ctx, "questions", payload.focus or f"Research questions for {label}", lambda: research.questions(ctx.db, ctx.user.id, scope, label, payload.focus), payload.project_id)


@router.post("/api/ai/hypotheses", response_model=AIAnswerResponse, dependencies=[Depends(ai_rate_limit)])
def hypotheses(payload: QuestionsRequest, ctx: CurrentContext) -> dict:
    label = _scope_label(ctx, payload.project_id)
    scope = resolve_scope(ctx.db, ctx.user.id, payload.project_id)
    return _answer(ctx, "hypotheses", payload.focus or f"Hypotheses for {label}", lambda: research.hypotheses(ctx.db, ctx.user.id, scope, label, payload.focus), payload.project_id)


# Reports

@router.get("/api/projects/{project_id}/reports", response_model=list[ReportResponse])
def list_reports(project_id: uuid.UUID, ctx: CurrentContext) -> list[Report]:
    get_owned_or_404(ctx, ResearchProject, project_id, "Project")
    return list(
        ctx.db.scalars(
            select(Report)
            .where(Report.project_id == project_id, Report.owner_user_id == ctx.user.id)
            .order_by(Report.updated_at.desc())
        )
    )


@router.post(
    "/api/projects/{project_id}/reports",
    response_model=ReportResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(ai_rate_limit)],
)
def create_report(project_id: uuid.UUID, payload: ReportCreate, ctx: CurrentContext) -> Report:
    project = get_owned_or_404(ctx, ResearchProject, project_id, "Project")
    scope = resolve_scope(ctx.db, ctx.user.id, project.id, payload.document_ids)
    if not scope:
        raise HTTPException(status_code=422, detail="Add papers to this project before generating a report.")
    answer = _run_ai(lambda: research.report(ctx.db, ctx.user.id, payload.kind, scope, project.name))
    record = persist_answer(ctx.db, ctx.user.id, f"report:{payload.kind}", project.name, answer, project.id)
    content = answer.answer_markdown  # verified text: rejected claims stay visibly marked
    if answer.limitations:
        content += "\n\n## Limitations of this report\n" + "\n".join(f"- {item}" for item in answer.limitations)
    summary = answer.verification_summary.get("counts", {})
    verification = (
        f"Verification: {summary.get('supported', 0)} supported, {summary.get('partially_supported', 0)} partially supported, "
        f"{summary.get('unsupported', 0)} unsupported, {summary.get('contradicted', 0)} contradicted, "
        f"{summary.get('uncertain', 0)} unverified ({answer.verification_summary.get('method', 'n/a')}). "
        f"Generated by {answer.provider_model or 'unknown model'}{' (fallback provider)' if answer.fallback_used else ''}."
    )
    content = f"> {answer.scope_note}\n>\n> {verification}\n\n{content}"
    report = Report(
        owner_user_id=ctx.user.id,
        project_id=project.id,
        kind=payload.kind,
        title=payload.title or f"{REPORT_TITLES[payload.kind]} — {project.name}"[:200],
        content=content,
        citations=answer.citations,
        answer_id=record.id,
    )
    ctx.db.add(report)
    commit_or_500(ctx, "Could not save the report.")
    ctx.db.refresh(report)
    return report


@router.get("/api/reports/{report_id}", response_model=ReportResponse)
def get_report(report_id: uuid.UUID, ctx: CurrentContext) -> Report:
    return get_owned_or_404(ctx, Report, report_id, "Report")


@router.patch("/api/reports/{report_id}", response_model=ReportResponse)
def update_report(report_id: uuid.UUID, payload: ReportUpdate, ctx: CurrentContext) -> Report:
    report = get_owned_or_404(ctx, Report, report_id, "Report")
    if payload.title is not None:
        report.title = payload.title
    if payload.content is not None:
        report.content = payload.content
    report.updated_at = func.now()  # type: ignore[assignment]
    commit_or_500(ctx, "Could not update the report.")
    ctx.db.refresh(report)
    return report


@router.delete("/api/reports/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_report(report_id: uuid.UUID, ctx: CurrentContext) -> Response:
    ctx.db.delete(get_owned_or_404(ctx, Report, report_id, "Report"))
    commit_or_500(ctx, "Could not delete the report.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# Persisted answers

@router.get("/api/answers", response_model=list[AnswerSummaryResponse])
def list_answers(ctx: CurrentContext, project_id: uuid.UUID | None = None, limit: int = 50) -> list[ResearchAnswer]:
    query = select(ResearchAnswer).where(ResearchAnswer.owner_user_id == ctx.user.id)
    if project_id is not None:
        get_owned_or_404(ctx, ResearchProject, project_id, "Project")
        query = query.where(ResearchAnswer.project_id == project_id)
    return list(ctx.db.scalars(query.order_by(ResearchAnswer.created_at.desc()).limit(max(1, min(limit, 200)))))


@router.get("/api/answers/{answer_id}", response_model=AnswerDetailResponse)
def get_answer(answer_id: uuid.UUID, ctx: CurrentContext) -> AnswerDetailResponse:
    record = get_owned_or_404(ctx, ResearchAnswer, answer_id, "Answer")
    claims = ctx.db.scalars(
        select(AnswerClaim)
        .where(AnswerClaim.answer_id == record.id, AnswerClaim.owner_user_id == ctx.user.id)
        .order_by(AnswerClaim.ordinal)
    )
    return AnswerDetailResponse(
        **AnswerSummaryResponse.model_validate(record).model_dump(),
        answer_markdown=record.answer_markdown,
        scope_note=record.scope_note,
        verifier_model=record.verifier_model,
        evidence=record.evidence,
        excluded=record.excluded,
        limitations=record.limitations,
        contradictions=record.contradictions,
        claims=[
            {"id": c.id, "ordinal": c.ordinal, "text": c.text, "type": c.claim_type, "citations": c.citations, "status": c.status,
             "checks": c.checks, "reason": c.reason, "method": c.method,
             "category": claim_category(c.claim_type, c.status, c.checks),
             "support": "source" if c.status in ("supported", "partially_supported") else "inference"}
            for c in claims
        ],
    )


@router.delete("/api/answers/{answer_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_answer(answer_id: uuid.UUID, ctx: CurrentContext) -> Response:
    record = get_owned_or_404(ctx, ResearchAnswer, answer_id, "Answer")
    ctx.db.delete(record)
    commit_or_500(ctx, "Could not delete the answer.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
