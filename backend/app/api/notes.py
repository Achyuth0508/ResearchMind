import uuid

from fastapi import APIRouter, Response, status
from sqlalchemy import func, select

from app.api.deps import CurrentContext, commit_or_500, get_owned_or_404
from app.models.document import Document
from app.models.research import Note, ResearchProject
from app.schemas import NoteCreate, NoteResponse, NoteUpdate

router = APIRouter(prefix="/api/notes", tags=["notes"])


@router.get("", response_model=list[NoteResponse])
def list_notes(
    ctx: CurrentContext,
    project_id: uuid.UUID | None = None,
    document_id: uuid.UUID | None = None,
) -> list[Note]:
    query = select(Note).where(Note.owner_user_id == ctx.user.id)
    if project_id is not None:
        query = query.where(Note.project_id == project_id)
    if document_id is not None:
        query = query.where(Note.document_id == document_id)
    return list(ctx.db.scalars(query.order_by(Note.updated_at.desc()).limit(500)))


@router.post("", response_model=NoteResponse, status_code=status.HTTP_201_CREATED)
def create_note(payload: NoteCreate, ctx: CurrentContext) -> Note:
    if payload.project_id is not None:
        get_owned_or_404(ctx, ResearchProject, payload.project_id, "Project")
    if payload.document_id is not None:
        get_owned_or_404(ctx, Document, payload.document_id, "Document")
    note = Note(
        owner_user_id=ctx.user.id,
        project_id=payload.project_id,
        document_id=payload.document_id,
        content=payload.content,
    )
    ctx.db.add(note)
    commit_or_500(ctx, "Could not save note.")
    ctx.db.refresh(note)
    return note


@router.patch("/{note_id}", response_model=NoteResponse)
def update_note(note_id: uuid.UUID, payload: NoteUpdate, ctx: CurrentContext) -> Note:
    note = get_owned_or_404(ctx, Note, note_id, "Note")
    note.content = payload.content
    note.updated_at = func.now()  # type: ignore[assignment]
    commit_or_500(ctx, "Could not update note.")
    ctx.db.refresh(note)
    return note


@router.delete("/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_note(note_id: uuid.UUID, ctx: CurrentContext) -> Response:
    ctx.db.delete(get_owned_or_404(ctx, Note, note_id, "Note"))
    commit_or_500(ctx, "Could not delete note.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
