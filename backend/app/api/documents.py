import logging
import os
import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.auth import AuthenticatedUser, apply_rls_context, get_current_user
from app.core.config import get_settings
from app.db.session import get_db
from app.models.document import Document
from app.schemas import DocumentResponse, DownloadResponse
from app.services.processing import process_document_job
from app.services.supabase import get_storage_client, owned_storage_path

router = APIRouter(prefix="/api/documents", tags=["documents"])
logger = logging.getLogger(__name__)
DOWNLOAD_URL_TTL_SECONDS = 300
PDF_HEADER = b"%PDF-"


def validate_pdf(filename: str | None, content_type: str | None, contents: bytes) -> str:
    safe_name = os.path.basename((filename or "").replace("\\", "/")).strip()
    if not safe_name or len(safe_name) > 255 or not safe_name.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="A valid .pdf filename is required.")
    if content_type != "application/pdf":
        raise HTTPException(status_code=400, detail="Only application/pdf files are accepted.")
    if not contents.startswith(PDF_HEADER):
        raise HTTPException(status_code=400, detail="The uploaded file is not a valid PDF.")
    return safe_name


@router.get("", response_model=list[DocumentResponse])
def list_documents(
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[Document]:
    apply_rls_context(db, user)
    return list(
        db.scalars(
            select(Document)
            .where(Document.owner_user_id == user.id)
            .order_by(Document.uploaded_at.desc())
        )
    )


@router.post("", response_model=DocumentResponse, status_code=status.HTTP_201_CREATED)
def upload_document(
    background_tasks: BackgroundTasks,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File(...)],
) -> Document:
    settings = get_settings()
    if file.size is not None and file.size > settings.max_upload_size_bytes:
        raise HTTPException(status_code=413, detail="PDF exceeds the configured upload size limit.")
    contents = file.file.read(settings.max_upload_size_bytes + 1)
    if len(contents) > settings.max_upload_size_bytes:
        raise HTTPException(status_code=413, detail="PDF exceeds the configured upload size limit.")
    filename = validate_pdf(file.filename, file.content_type, contents)

    document_id = uuid.uuid4()
    storage_path = f"{user.id}/{document_id}.pdf"
    storage = get_storage_client().storage.from_(settings.supabase_storage_bucket)
    try:
        storage.upload(
            storage_path,
            contents,
            file_options={"content-type": "application/pdf", "upsert": "false"},
        )
    except Exception as exc:
        logger.exception("Supabase Storage upload failed for user %s.", user.id)
        raise HTTPException(
            status_code=502,
            detail="Could not store the PDF in Supabase Storage.",
        ) from exc

    document = Document(
        id=document_id,
        owner_user_id=user.id,
        filename=filename,
        storage_path=storage_path,
        file_size_bytes=len(contents),
        mime_type="application/pdf",
        processing_status="processing",
        processing_started_at=func.now(),
    )
    try:
        apply_rls_context(db, user)
        db.add(document)
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        try:
            storage.remove([storage_path])
        except Exception:
            logger.exception("Could not clean up orphaned storage object %s.", storage_path)
        logger.exception("Document metadata insert failed for user %s.", user.id)
        raise HTTPException(
            status_code=500,
            detail="Could not save document metadata.",
        ) from exc
    # Extraction and indexing continue after the response; the client polls processing_status.
    background_tasks.add_task(process_document_job, document.id, user, contents)
    return document


@router.get("/{document_id}/download", response_model=DownloadResponse)
def create_download_url(
    document_id: uuid.UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> DownloadResponse:
    apply_rls_context(db, user)
    document = db.scalar(
        select(Document).where(
            Document.id == document_id,
            Document.owner_user_id == user.id,
        )
    )
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")

    settings = get_settings()
    try:
        result = get_storage_client().storage.from_(settings.supabase_storage_bucket).create_signed_url(
            owned_storage_path(user.id, document.id, document.storage_path),
            DOWNLOAD_URL_TTL_SECONDS,
        )
        signed_url = result.get("signedURL") or result.get("signedUrl")
        if not signed_url:
            raise ValueError("Supabase did not return a signed URL.")
    except Exception as exc:
        logger.exception("Could not create download URL for document %s.", document.id)
        raise HTTPException(status_code=502, detail="Could not create a document download link.") from exc
    return DownloadResponse(url=signed_url, expires_in_seconds=DOWNLOAD_URL_TTL_SECONDS)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    document_id: uuid.UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> None:
    apply_rls_context(db, user)
    document = db.scalar(
        select(Document).where(
            Document.id == document_id,
            Document.owner_user_id == user.id,
        )
    )
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")

    settings = get_settings()
    storage = get_storage_client().storage.from_(settings.supabase_storage_bucket)
    try:
        storage.remove([owned_storage_path(user.id, document.id, document.storage_path)])
    except Exception as exc:
        logger.exception("Supabase Storage deletion failed for document %s.", document.id)
        raise HTTPException(status_code=502, detail="Could not delete the stored PDF.") from exc

    try:
        db.delete(document)
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("Document metadata deletion failed for document %s.", document.id)
        raise HTTPException(
            status_code=500,
            detail="The stored PDF was removed, but document metadata could not be deleted.",
        ) from exc
