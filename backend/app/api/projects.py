import uuid

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import delete, func, select

from app.api.deps import CurrentContext, commit_or_500, get_owned_or_404
from app.models.document import Document
from app.models.research import ProjectDocument, ResearchProject
from app.schemas import (
    DocumentResponse,
    ProjectCreate,
    ProjectDetailResponse,
    ProjectDocumentLink,
    ProjectResponse,
    ProjectUpdate,
)

router = APIRouter(prefix="/api/projects", tags=["projects"])


def _count(ctx: CurrentContext, project_id: uuid.UUID) -> int:
    return ctx.db.scalar(
        select(func.count()).select_from(ProjectDocument).where(ProjectDocument.project_id == project_id)
    ) or 0


def _summary(project: ResearchProject, document_count: int) -> ProjectResponse:
    return ProjectResponse(
        id=project.id,
        name=project.name,
        description=project.description,
        created_at=project.created_at,
        updated_at=project.updated_at,
        document_count=document_count,
    )


def _detail(ctx: CurrentContext, project: ResearchProject) -> ProjectDetailResponse:
    documents = list(
        ctx.db.scalars(
            select(Document)
            .join(ProjectDocument, ProjectDocument.document_id == Document.id)
            .where(ProjectDocument.project_id == project.id, Document.owner_user_id == ctx.user.id)
            .order_by(ProjectDocument.added_at.desc())
        )
    )
    return ProjectDetailResponse(
        **_summary(project, len(documents)).model_dump(),
        documents=[DocumentResponse.model_validate(d) for d in documents],
    )


def _touch(project: ResearchProject) -> None:
    project.updated_at = func.now()  # type: ignore[assignment]


@router.get("", response_model=list[ProjectResponse])
def list_projects(ctx: CurrentContext) -> list[ProjectResponse]:
    counts = (
        select(ProjectDocument.project_id, func.count().label("n"))
        .where(ProjectDocument.owner_user_id == ctx.user.id)
        .group_by(ProjectDocument.project_id)
        .subquery()
    )
    rows = ctx.db.execute(
        select(ResearchProject, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.project_id == ResearchProject.id)
        .where(ResearchProject.owner_user_id == ctx.user.id)
        .order_by(ResearchProject.updated_at.desc())
        .limit(500)
    ).all()
    return [_summary(project, count) for project, count in rows]


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectCreate, ctx: CurrentContext) -> ProjectResponse:
    project = ResearchProject(owner_user_id=ctx.user.id, name=payload.name, description=payload.description)
    ctx.db.add(project)
    commit_or_500(ctx, "Could not create project.")
    ctx.db.refresh(project)
    return _summary(project, 0)


@router.get("/{project_id}", response_model=ProjectDetailResponse)
def get_project(project_id: uuid.UUID, ctx: CurrentContext) -> ProjectDetailResponse:
    return _detail(ctx, get_owned_or_404(ctx, ResearchProject, project_id, "Project"))


@router.patch("/{project_id}", response_model=ProjectResponse)
def update_project(project_id: uuid.UUID, payload: ProjectUpdate, ctx: CurrentContext) -> ProjectResponse:
    project = get_owned_or_404(ctx, ResearchProject, project_id, "Project")
    fields = payload.model_fields_set
    if "name" in fields:
        if payload.name is None:
            raise HTTPException(status_code=422, detail="Project name cannot be empty.")
        project.name = payload.name
    if "description" in fields:
        project.description = payload.description
    _touch(project)
    commit_or_500(ctx, "Could not update project.")
    ctx.db.refresh(project)
    return _summary(project, _count(ctx, project.id))


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: uuid.UUID, ctx: CurrentContext) -> Response:
    project = get_owned_or_404(ctx, ResearchProject, project_id, "Project")
    ctx.db.delete(project)  # links and project notes cascade; library papers are kept
    commit_or_500(ctx, "Could not delete project.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{project_id}/documents", response_model=ProjectDetailResponse, status_code=status.HTTP_201_CREATED)
def add_document(project_id: uuid.UUID, payload: ProjectDocumentLink, ctx: CurrentContext) -> ProjectDetailResponse:
    project = get_owned_or_404(ctx, ResearchProject, project_id, "Project")
    get_owned_or_404(ctx, Document, payload.document_id, "Document")
    existing = ctx.db.get(ProjectDocument, (project.id, payload.document_id))
    if existing is not None:
        raise HTTPException(status_code=409, detail="This paper is already in the project.")
    ctx.db.add(ProjectDocument(project_id=project.id, document_id=payload.document_id, owner_user_id=ctx.user.id))
    _touch(project)
    commit_or_500(ctx, "Could not add the paper to the project.")
    ctx.db.refresh(project)
    return _detail(ctx, project)


@router.delete("/{project_id}/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_document(project_id: uuid.UUID, document_id: uuid.UUID, ctx: CurrentContext) -> Response:
    project = get_owned_or_404(ctx, ResearchProject, project_id, "Project")
    result = ctx.db.execute(
        delete(ProjectDocument).where(
            ProjectDocument.project_id == project.id,
            ProjectDocument.document_id == document_id,
            ProjectDocument.owner_user_id == ctx.user.id,
        )
    )
    if result.rowcount == 0:
        ctx.db.rollback()
        raise HTTPException(status_code=404, detail="Paper is not in this project.")
    _touch(project)
    commit_or_500(ctx, "Could not remove the paper from the project.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)



