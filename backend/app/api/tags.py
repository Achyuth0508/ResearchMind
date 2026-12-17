import uuid

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentContext, commit_or_500, get_owned_or_404
from app.models.document import Document
from app.models.research import DocumentTag, Tag
from app.schemas import DocumentTagsUpdate, TagCreate, TagResponse

router = APIRouter(tags=["tags"])


@router.get("/api/tags", response_model=list[TagResponse])
def list_tags(ctx: CurrentContext) -> list[Tag]:
    return list(ctx.db.scalars(select(Tag).where(Tag.owner_user_id == ctx.user.id).order_by(Tag.name)))


@router.post("/api/tags", response_model=TagResponse, status_code=status.HTTP_201_CREATED)
def create_tag(payload: TagCreate, ctx: CurrentContext) -> Tag:
    duplicate = ctx.db.scalar(select(Tag).where(Tag.owner_user_id == ctx.user.id, Tag.name == payload.name))
    if duplicate is not None:
        raise HTTPException(status_code=409, detail="A tag with this name already exists.")
    tag = Tag(owner_user_id=ctx.user.id, name=payload.name)
    ctx.db.add(tag)
    try:
        ctx.db.flush()  # a concurrent duplicate hits uq_tags_owner_name here
    except IntegrityError as exc:
        ctx.db.rollback()
        raise HTTPException(status_code=409, detail="A tag with this name already exists.") from exc
    commit_or_500(ctx, "Could not create tag.")
    ctx.db.refresh(tag)
    return tag


@router.delete("/api/tags/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_tag(tag_id: uuid.UUID, ctx: CurrentContext) -> Response:
    ctx.db.delete(get_owned_or_404(ctx, Tag, tag_id, "Tag"))
    commit_or_500(ctx, "Could not delete tag.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/api/documents/{document_id}/tags", response_model=list[TagResponse])
def set_document_tags(document_id: uuid.UUID, payload: DocumentTagsUpdate, ctx: CurrentContext) -> list[Tag]:
    document = get_owned_or_404(ctx, Document, document_id, "Document")
    wanted = set(payload.tag_ids)
    tags = list(ctx.db.scalars(select(Tag).where(Tag.owner_user_id == ctx.user.id, Tag.id.in_(wanted)))) if wanted else []
    if len(tags) != len(wanted):
        raise HTTPException(status_code=404, detail="Tag not found.")
    ctx.db.execute(
        delete(DocumentTag).where(DocumentTag.document_id == document.id, DocumentTag.owner_user_id == ctx.user.id)
    )
    for tag in tags:
        ctx.db.add(DocumentTag(document_id=document.id, tag_id=tag.id, owner_user_id=ctx.user.id))
    commit_or_500(ctx, "Could not update tags.")
    return sorted(tags, key=lambda t: t.name)
