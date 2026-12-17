"""Research Mode endpoints: external literature search and import into the user's library."""
import logging
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.api.deps import CurrentContext, RateLimiter, ai_rate_limit, get_owned_or_404
from app.core.config import get_settings
from app.models.document import Document
from app.models.research import ProjectDocument, ResearchProject
from app.schemas import DocumentResponse
from app.services import external
from app.services.external import ExternalPaper, ExternalSourceError
from app.services.processing import process_document_job
from app.services.supabase import get_storage_client

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/literature", tags=["research mode"])
literature_rate_limit = RateLimiter(max_calls=40, window_seconds=600)


class ExternalPaperModel(BaseModel):
    external_id: str = Field(min_length=1, max_length=255)
    source: str = Field(pattern="^(openalex|semantic_scholar)$")
    title: str = Field(min_length=1, max_length=2000)
    authors: list[str] = Field(default_factory=list, max_length=30)
    year: int | None = Field(default=None, ge=1000, le=2100)
    doi: str | None = Field(default=None, max_length=255)
    abstract: str | None = Field(default=None, max_length=20000)
    venue: str | None = Field(default=None, max_length=500)
    url: str | None = Field(default=None, max_length=2000)
    pdf_url: str | None = Field(default=None, max_length=2000)
    is_open_access: bool = False
    cited_by_count: int | None = None
    found_in: list[str] = Field(default_factory=list)
    already_imported_document_id: uuid.UUID | None = None


class LiteratureSearchResponse(BaseModel):
    query: str
    results: list[ExternalPaperModel]
    notes: list[str]


class ImportRequest(BaseModel):
    paper: ExternalPaperModel
    project_id: uuid.UUID | None = None
    prefer_full_text: bool = True


class ImportResponse(BaseModel):
    document: DocumentResponse
    full_text: bool
    note: str


def _existing(ctx: CurrentContext, external_id: str, doi: str | None) -> Document | None:
    conditions = [Document.external_id == external_id]
    if doi:
        conditions.append(func.lower(Document.doi) == doi.lower())
    return ctx.db.scalar(select(Document).where(Document.owner_user_id == ctx.user.id, or_(*conditions)).limit(1))


@router.get("/search", response_model=LiteratureSearchResponse, dependencies=[Depends(literature_rate_limit)])
def search(ctx: CurrentContext, q: str = Query(min_length=3, max_length=300), limit: int = Query(15, ge=1, le=25)) -> dict:
    try:
        papers, notes = external.search_literature(q.strip(), limit)
    except ExternalSourceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    dois = [p.doi for p in papers if p.doi]
    ids = [p.external_id for p in papers]
    owned = ctx.db.execute(
        select(Document.id, Document.external_id, func.lower(Document.doi)).where(
            Document.owner_user_id == ctx.user.id,
            or_(Document.external_id.in_(ids), func.lower(Document.doi).in_([d.lower() for d in dois]) if dois else False),
        )
    ).all()
    by_ext = {e: i for i, e, _ in owned if e}
    by_doi = {d: i for i, _, d in owned if d}
    results = []
    for p in papers:
        row = p.as_dict()
        row.pop("score", None)
        row["already_imported_document_id"] = by_ext.get(p.external_id) or (by_doi.get(p.doi.lower()) if p.doi else None)
        results.append(row)
    return {"query": q, "results": results, "notes": notes}


@router.post("/import", response_model=ImportResponse, status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(literature_rate_limit), Depends(ai_rate_limit)])
def import_paper(body: ImportRequest, ctx: CurrentContext, background_tasks: BackgroundTasks) -> dict:
    settings = get_settings()
    # Only the catalogue identity comes from the client; metadata, abstract and PDF link are re-fetched
    # server-side so provenance labels and prompts never carry client-forged content.
    try:
        paper = external.fetch_work(body.paper.source, body.paper.external_id)
    except ExternalSourceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    project = get_owned_or_404(ctx, ResearchProject, body.project_id, "Project") if body.project_id else None
    if _existing(ctx, paper.external_id, paper.doi) is not None:
        raise HTTPException(status_code=409, detail="This paper is already in your library.")

    data: bytes | None = None
    note = ""
    if body.prefer_full_text and paper.pdf_url:
        try:
            data = external.fetch_open_access_pdf(paper.pdf_url, settings.max_upload_size_bytes)
            note = "Open-access full text imported."
        except ExternalSourceError as exc:
            note = f"Full text unavailable ({exc}) — imported as an abstract-only record."
        except Exception:  # noqa: BLE001 - network failures degrade to abstract-only
            logger.warning("Open-access download failed for %s.", paper.external_id)
            note = "Full text could not be downloaded — imported as an abstract-only record."
    full_text = data is not None
    if not full_text:
        if not paper.abstract:
            raise HTTPException(status_code=422, detail="No open-access full text or abstract is available for this paper.")
        data = external.abstract_record_pdf(paper)
        note = note or "No open-access full text — imported as an abstract-only record."

    document_id = uuid.uuid4()
    storage_path = f"{ctx.user.id}/{document_id}.pdf"
    storage = get_storage_client().storage.from_(settings.supabase_storage_bucket)
    try:
        storage.upload(storage_path, data, file_options={"content-type": "application/pdf", "upsert": "false"})
    except Exception as exc:
        logger.exception("Storage upload failed for imported paper (user %s).", ctx.user.id)
        raise HTTPException(status_code=502, detail="Could not store the imported paper.") from exc

    safe_name = "".join(c if c.isalnum() or c in " -_" else "_" for c in paper.title)[:120].strip() or "paper"
    document = Document(
        id=document_id, owner_user_id=ctx.user.id, filename=f"{safe_name}.pdf", storage_path=storage_path,
        file_size_bytes=len(data), mime_type="application/pdf", processing_status="processing",
        processing_started_at=func.now(), source_type="external_full_text" if full_text else "external_abstract",
        title=paper.title, authors=", ".join(paper.authors) or None, publication_year=paper.year, doi=paper.doi,
        abstract=paper.abstract, external_source=paper.source, external_id=paper.external_id,
        external_url=paper.url, full_text_url=paper.pdf_url if full_text else None,
    )
    try:
        ctx.db.add(document)
        ctx.db.flush()
        if project is not None:
            ctx.db.add(ProjectDocument(project_id=project.id, document_id=document_id, owner_user_id=ctx.user.id))
        ctx.db.commit()
    except (IntegrityError, SQLAlchemyError) as exc:
        ctx.db.rollback()
        try:
            storage.remove([storage_path])
        except Exception:
            logger.exception("Could not clean up orphaned storage object %s.", storage_path)
        if isinstance(exc, IntegrityError):
            raise HTTPException(status_code=409, detail="This paper is already in your library.") from exc
        logger.exception("Imported paper insert failed for user %s.", ctx.user.id)
        raise HTTPException(status_code=500, detail="Could not save the imported paper.") from exc
    background_tasks.add_task(process_document_job, document.id, ctx.user, data)
    return {"document": document, "full_text": full_text, "note": note}
