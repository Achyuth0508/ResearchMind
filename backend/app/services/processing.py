"""Document processing: PDF → sections/passages in Postgres → embeddings in the vector store.

Runs as FastAPI background tasks with their own RLS-scoped sessions.
Reliability rules:
- Extraction results replace the previous sections/passages in ONE transaction (no partial writes,
  no duplicates on reprocessing).
- Failures are recorded on the document with fixed user-safe messages; nothing failed is marked ready.
- Embedding is incremental and resumable: only passages without a vector (or with a vector from a
  different model) are embedded, and each batch is committed, so a quota cut-off keeps progress.
- Jobs interrupted by a restart are detected at startup (`recover_interrupted_jobs`).
"""
from __future__ import annotations

import logging
import threading
import uuid
from dataclasses import dataclass

from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.orm import Session

from app.api.auth import AuthenticatedUser, apply_rls_context
from app.core.config import get_settings
from app.db.session import get_session_factory
from app.models.document import Document
from app.models.intelligence import DocumentChunk, DocumentSection
from app.services.ai.errors import AIError, AIQuotaError
from app.services.ai.providers import EmbeddingProvider, get_embedding_provider
from app.services.pdf.extraction import PDFExtractionError
from app.services.pdf.ocr import get_ocr_engine
from app.services.pdf.pipeline import EXTRACTION_VERSION, PipelineConfig, ProcessedDocument, process_pdf
from app.services.supabase import get_storage_client, owned_storage_path
from app.services.vector_store import PgVectorStore, VectorStore

logger = logging.getLogger(__name__)
# Documents with a job running in this API process (single-process local deployment). After a
# restart the set is empty and `recover_interrupted_jobs` resets stale "processing" rows.
ACTIVE_JOBS: set[uuid.UUID] = set()
_JOBS_LOCK = threading.Lock()
# Bounded concurrency: extraction/OCR is CPU-heavy and embedding shares a per-minute free quota.
_RUN_SLOTS = threading.BoundedSemaphore(max(1, get_settings().max_concurrent_jobs))


def _set_stage(db: Session, document: Document, stage: str | None, commit: bool = True) -> None:
    document.processing_stage = stage
    if commit:
        db.commit()


def _claim(document_id: uuid.UUID) -> bool:
    """Atomically mark a document as having a running job (single API process assumed)."""
    with _JOBS_LOCK:
        if document_id in ACTIVE_JOBS:
            return False
        ACTIVE_JOBS.add(document_id)
        return True
UNSUPPORTED_CODES = {"scanned", "encrypted", "empty", "too_many_pages"}
ERROR_MESSAGES = {
    "corrupted": "The PDF appears to be damaged and could not be read.",
    "encrypted": "The PDF is password-protected. Upload an unprotected copy.",
    "empty": "The PDF contains no extractable text.",
    "scanned": "The PDF looks scanned (images only) and OCR could not recover its text.",
    "too_many_pages": "The PDF has too many pages to process (limit 500).",
    "too_much_text": "The PDF contains too much text to process.",
}
INTERRUPTED = "Processing was interrupted (the API restarted). Use Reprocess to try again."


def pipeline_config() -> PipelineConfig:
    s = get_settings()
    return PipelineConfig(
        chunk_target_tokens=s.chunk_target_tokens,
        chunk_max_tokens=s.chunk_max_tokens,
        chunk_overlap_tokens=s.chunk_overlap_tokens,
        ocr=get_ocr_engine(s.ocr_engine, s.ocr_language),
        ocr_max_pages=s.ocr_max_pages,
        ocr_dpi=s.ocr_dpi,
    )


def _load(db: Session, document_id: uuid.UUID, user: AuthenticatedUser) -> Document | None:
    return db.scalar(select(Document).where(Document.id == document_id, Document.owner_user_id == user.id))


def _download(document: Document) -> bytes:
    bucket = get_storage_client().storage.from_(get_settings().supabase_storage_bucket)
    return bucket.download(owned_storage_path(document.owner_user_id, document.id, document.storage_path))


def _clear_derived(db: Session, document: Document) -> None:
    db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document.id))
    db.execute(delete(DocumentSection).where(DocumentSection.document_id == document.id))


def store_processed(db: Session, document: Document, processed: ProcessedDocument) -> list[DocumentChunk]:
    """Replace sections/passages and metadata. Caller commits (single transaction)."""
    _clear_derived(db, document)
    section_ids: dict[int, uuid.UUID] = {}
    ocr_pages = set(processed.ocr_pages)
    for section in processed.sections:
        row = DocumentSection(
            id=uuid.uuid4(),
            document_id=document.id,
            owner_user_id=document.owner_user_id,
            ordinal=section.ordinal,
            kind=section.kind,
            heading=section.heading,
            page_start=section.page_start,
            page_end=section.page_end,
            content=section.content,
        )
        db.add(row)
        section_ids[section.ordinal] = row.id
    db.flush()  # sections must exist before passages reference them
    chunks = [
        DocumentChunk(
            id=uuid.uuid4(),
            document_id=document.id,
            owner_user_id=document.owner_user_id,
            section_id=section_ids.get(chunk.section_ordinal),
            ordinal=chunk.ordinal,
            content=chunk.content,
            page_start=chunk.page_start,
            page_end=chunk.page_end,
            section_kind=chunk.section_kind,
            heading=chunk.heading,
            token_count=chunk.token_count,
            extraction_method="abstract" if document.source_type == "external_abstract"
            else "ocr" if ocr_pages and set(range(chunk.page_start, chunk.page_end + 1)) <= ocr_pages else "text",
        )
        for chunk in processed.chunks
    ]
    db.add_all(chunks)
    meta = processed.metadata
    external = document.source_type != "upload"
    # Imported papers keep their catalogue metadata (OpenAlex/Semantic Scholar) over PDF guesses.
    document.title = (document.title if external and document.title else meta.title)
    document.authors = (document.authors if external and document.authors else meta.authors)
    document.publication_year = (document.publication_year if external and document.publication_year else meta.publication_year)
    document.doi = (document.doi if external and document.doi else meta.doi)
    document.page_count = meta.page_count
    document.abstract = (document.abstract if external and document.abstract else processed.abstract)
    document.ocr_page_count = len(processed.ocr_pages)
    document.extraction_version = EXTRACTION_VERSION
    document.processing_status = "ready"
    document.processing_error = None if chunks else "No text passages could be indexed from this PDF."
    document.processed_at = func.now()  # type: ignore[assignment]
    document.extraction_quality = extraction_quality(processed)
    return chunks


def extraction_quality(processed: ProcessedDocument) -> dict:
    """Recorded per document so weak extractions are visible rather than silently trusted."""
    pages = processed.metadata.page_count or 1
    kinds = sorted({s.kind for s in processed.sections})
    chars = sum(len(s.content) for s in processed.sections)
    warnings = []
    if chars / pages < 400:
        warnings.append("little text per page (possible scanned or figure-heavy PDF)")
    if processed.ocr_pages:
        warnings.append(f"{len(processed.ocr_pages)} page(s) read with OCR; recognition errors are possible")
    if not {"methods", "results"} & set(kinds):
        warnings.append("no methods/results sections detected; section labels may be unreliable")
    if not processed.abstract:
        warnings.append("no abstract detected")
    return {
        "pages": processed.metadata.page_count,
        "characters": chars,
        "chars_per_page": round(chars / pages),
        "ocr_pages": list(processed.ocr_pages),
        "sections": len(processed.sections),
        "section_kinds": kinds,
        "passages": len(processed.chunks),
        "has_title": bool(processed.metadata.title),
        "has_authors": bool(processed.metadata.authors),
        "has_doi": bool(processed.metadata.doi),
        "warnings": warnings,
    }


@dataclass
class EmbeddingOutcome:
    embedded: int = 0
    remaining: int = 0


def _passages_needing_embedding(db: Session, document: Document, model: str) -> list[DocumentChunk]:
    return list(
        db.scalars(
            select(DocumentChunk)
            .where(
                DocumentChunk.document_id == document.id,
                DocumentChunk.owner_user_id == document.owner_user_id,
                or_(DocumentChunk.embedding_model.is_(None), DocumentChunk.embedding_model != model),
            )
            .order_by(DocumentChunk.ordinal)
        )
    )


def embed_document(
    db: Session,
    document: Document,
    provider: EmbeddingProvider | None = None,
    store: VectorStore | None = None,
    commit_each_batch: bool = True,
) -> EmbeddingOutcome:
    """Embed passages that lack a vector for the current model. Never marks failures as ready."""
    provider = provider or get_embedding_provider()
    if provider is None:
        document.embedding_status = "disabled"
        document.embedding_error = None
        return EmbeddingOutcome()
    pending = _passages_needing_embedding(db, document, provider.model)
    if not pending:
        has_chunks = db.scalar(select(func.count()).select_from(DocumentChunk).where(DocumentChunk.document_id == document.id))
        document.embedding_status = "ready" if has_chunks else "none"
        document.embedding_error = None
        return EmbeddingOutcome()

    document.embedding_status = "pending"
    document.embedding_error = None
    document.embedding_total = len(pending)
    document.embedding_done = 0
    if commit_each_batch:
        db.commit()
    vector_store = store or PgVectorStore(db)
    title = document.title or document.filename
    batch_size = max(1, get_settings().gemini_embedding_batch_size)
    outcome = EmbeddingOutcome(remaining=len(pending))
    for start in range(0, len(pending), batch_size):
        batch = pending[start : start + batch_size]
        texts = [f"{c.heading}\n{c.content}" if c.heading else c.content for c in batch]
        try:
            vectors = provider.embed(texts, task="document", titles=[title] * len(batch))
        except AIError as exc:
            document.embedding_status = "failed"
            document.embedding_error = (
                f"{exc} {outcome.embedded} of {outcome.embedded + outcome.remaining} passages were embedded; "
                "use Retry indexing to continue."
                if isinstance(exc, AIQuotaError)
                else str(exc)
            )
            logger.warning("Embedding failed for document %s: %s", document.id, type(exc).__name__)
            if commit_each_batch:
                db.commit()
            return outcome
        vector_store.upsert(document.owner_user_id, {c.id: v for c, v in zip(batch, vectors, strict=True)}, provider.model)
        outcome.embedded += len(batch)
        outcome.remaining -= len(batch)
        document.embedding_done = outcome.embedded
        if commit_each_batch:
            db.commit()  # keep progress if a later batch hits a quota limit
    document.embedding_status = "ready"
    document.embedding_error = None
    return outcome


def run_processing(db: Session, document: Document, data: bytes | None = None) -> None:
    """Extract + index one document inside an RLS-scoped session; commits progress and outcome."""
    try:
        _set_stage(db, document, "extracting")
        pdf_bytes = data if data is not None else _download(document)
        processed = process_pdf(pdf_bytes, pipeline_config())
    except PDFExtractionError as exc:
        _clear_derived(db, document)
        document.processing_status = "unsupported" if exc.code in UNSUPPORTED_CODES else "failed"
        document.processing_error = ERROR_MESSAGES.get(exc.code, "The PDF could not be processed.")
        document.embedding_status = "none"
        document.embedding_error = None
        document.processed_at = func.now()  # type: ignore[assignment]
        document.processing_stage = None
        db.commit()
        return
    store_processed(db, document, processed)
    document.embedding_status = "pending"
    document.processing_stage = "embedding"
    db.commit()  # extraction is durable even if embedding fails later
    embed_document(db, document)
    _set_stage(db, document, "knowledge")
    from app.services.knowledge import run_knowledge_extraction

    run_knowledge_extraction(db, document)
    document.processing_stage = None
    db.commit()


def _job_session(user: AuthenticatedUser) -> Session:
    db = get_session_factory()()
    apply_rls_context(db, user)
    return db


def process_document_job(document_id: uuid.UUID, user: AuthenticatedUser, data: bytes | None = None) -> None:
    """Background entry point: full extraction + indexing."""
    if not _claim(document_id):
        return
    db = _job_session(user)
    slot = False
    try:
        document = _load(db, document_id, user)
        if document is None:
            return
        _set_stage(db, document, "queued")
        _RUN_SLOTS.acquire()
        slot = True
        try:
            run_processing(db, document, data)
        except Exception:  # noqa: BLE001 — record the failure instead of leaving "processing" forever
            logger.exception("Processing failed for document %s.", document_id)
            db.rollback()
            document = _load(db, document_id, user)
            if document is not None:
                document.processing_status = "failed"
                document.processing_error = "Unexpected error while processing this PDF. Try reprocessing."
                if document.embedding_status == "pending":
                    document.embedding_status = "failed"
                document.processing_stage = None
                db.commit()
    finally:
        if slot:
            _RUN_SLOTS.release()
        ACTIVE_JOBS.discard(document_id)
        db.close()


def embed_document_job(document_id: uuid.UUID, user: AuthenticatedUser) -> None:
    """Background entry point: (re)embed passages only — no re-extraction."""
    if not _claim(document_id):
        return
    db = _job_session(user)
    try:
        document = _load(db, document_id, user)
        if document is None or document.processing_status != "ready":
            return
        with _RUN_SLOTS:
            try:
                _set_stage(db, document, "embedding")
                embed_document(db, document)
                if document.knowledge_status in ("none", "disabled", "failed"):
                    _set_stage(db, document, "knowledge")
                    from app.services.knowledge import run_knowledge_extraction

                    run_knowledge_extraction(db, document)
                document.processing_stage = None
                db.commit()
            except Exception:  # noqa: BLE001
                logger.exception("Embedding job failed for document %s.", document_id)
                db.rollback()
                document = _load(db, document_id, user)
                if document is not None:
                    document.embedding_status = "failed"
                    document.embedding_error = "Unexpected error while indexing this paper. Try again."
                    document.processing_stage = None
                    db.commit()
    finally:
        ACTIVE_JOBS.discard(document_id)
        db.close()


def knowledge_document_job(document_id: uuid.UUID, user: AuthenticatedUser) -> None:
    """Background entry point: rebuild the paper's knowledge graph only."""
    if not _claim(document_id):
        return
    db = _job_session(user)
    try:
        document = _load(db, document_id, user)
        if document is None or document.processing_status != "ready":
            return
        with _RUN_SLOTS:
            from app.services.knowledge import run_knowledge_extraction

            _set_stage(db, document, "knowledge")
            run_knowledge_extraction(db, document)
            document.processing_stage = None
            db.commit()
    except Exception:  # noqa: BLE001
        logger.exception("Knowledge job failed for document %s.", document_id)
        db.rollback()
    finally:
        ACTIVE_JOBS.discard(document_id)
        db.close()


def recover_interrupted_jobs(db: Session) -> int:
    """Startup maintenance (connection-owner role): no job can be running in a fresh process,
    so anything still marked processing/pending was interrupted. Returns rows updated."""
    processing = db.execute(
        update(Document)
        .where(Document.processing_status == "processing")
        .values(processing_status="failed", processing_error=INTERRUPTED, processing_stage=None)
    ).rowcount
    embedding = db.execute(
        update(Document)
        .where(Document.embedding_status == "pending")
        .values(embedding_status="failed", embedding_error=INTERRUPTED)
    ).rowcount
    db.commit()
    return int(processing or 0) + int(embedding or 0)


def recover_on_startup() -> None:
    settings = get_settings()
    if not settings.database_configured:
        return
    try:
        with get_session_factory()() as db:
            db.execute(text("SET statement_timeout = 15000"))
            count = recover_interrupted_jobs(db)
            if count:
                logger.warning("Recovered %s interrupted processing/indexing job(s).", count)
    except Exception:  # noqa: BLE001 — never block API startup
        logger.warning("Could not check for interrupted processing jobs at startup.")
