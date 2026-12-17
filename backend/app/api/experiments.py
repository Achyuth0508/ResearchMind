"""Experiments (verified AI plans) and researcher-recorded results, scoped to the owner's projects."""
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import CurrentContext, ai_rate_limit, commit_or_500, get_owned_or_404
from app.api.intelligence import _run_ai
from app.models.experiment import Experiment, ExperimentResult
from app.models.intelligence import AnswerClaim, ResearchAnswer
from app.models.research import ResearchProject
from app.schemas import AIAnswerResponse
from app.services import research
from app.services.answers import answer_payload, persist_answer
from app.services.retrieval import resolve_scope

router = APIRouter(tags=["experiments"])
VERIFIED = ("supported", "partially_supported")


class ExperimentGenerateRequest(BaseModel):
    hypothesis: str | None = Field(default=None, max_length=2000)
    title: str | None = Field(default=None, max_length=300)


class ExperimentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    hypothesis: str | None = Field(default=None, max_length=2000)
    plan_markdown: str | None = Field(default=None, min_length=1, max_length=200_000)
    status: str | None = Field(default=None, pattern="^(planned|running|completed|abandoned)$")


class ResultCreate(BaseModel):
    result: str = Field(min_length=1, max_length=20_000)
    condition: str | None = Field(default=None, max_length=5000)
    measurements: dict[str, Any] = Field(default_factory=dict)
    observation: str | None = Field(default=None, max_length=20_000)
    interpretation: str | None = Field(default=None, max_length=20_000)
    limitations: str | None = Field(default=None, max_length=20_000)
    supporting_claim_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)


class ResultResponse(BaseModel):
    id: uuid.UUID
    experiment_id: uuid.UUID
    condition: str | None
    measurements: dict[str, Any]
    observation: str | None
    result: str
    interpretation: str | None
    limitations: str | None
    supporting_evidence: list[dict[str, Any]]
    recorded_at: datetime

    model_config = {"from_attributes": True}


class ExperimentResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    answer_id: uuid.UUID | None
    title: str
    hypothesis: str | None
    plan_markdown: str
    motivating_evidence: list[dict[str, Any]]
    status: str
    created_at: datetime
    updated_at: datetime
    results: list[ResultResponse] = []

    model_config = {"from_attributes": True}


class ExperimentCreatedResponse(BaseModel):
    experiment: ExperimentResponse
    answer: AIAnswerResponse


def motivating_evidence(answer: research.GroundedAnswer) -> list[dict[str, Any]]:
    """Only claims that passed verification motivate the plan; each keeps its sources and pages."""
    by_label = {c["id"]: c for c in answer.citations}
    evidence = []
    for claim in answer.claims:
        if claim["status"] not in VERIFIED or claim["type"] != "finding":
            continue
        sources = [by_label[label] for label in claim["citations"] if label in by_label]
        if sources:
            evidence.append({"claim": claim["text"], "status": claim["status"], "sources": [
                {k: s.get(k) for k in ("chunk_id", "document_id", "document_title", "page_start", "page_end", "source_type", "quote")}
                for s in sources
            ]})
    return evidence


def _experiment(ctx: CurrentContext, experiment_id: uuid.UUID) -> Experiment:
    return get_owned_or_404(ctx, Experiment, experiment_id, "Experiment")


def _with_results(ctx: CurrentContext, experiment: Experiment) -> dict[str, Any]:
    results = ctx.db.scalars(
        select(ExperimentResult).where(ExperimentResult.experiment_id == experiment.id,
                                       ExperimentResult.owner_user_id == ctx.user.id)
        .order_by(ExperimentResult.recorded_at)
    )
    data = ExperimentResponse.model_validate(experiment).model_dump()
    data["results"] = [ResultResponse.model_validate(r) for r in results]
    return data


@router.post("/api/projects/{project_id}/experiments", response_model=ExperimentCreatedResponse,
             status_code=status.HTTP_201_CREATED, dependencies=[Depends(ai_rate_limit)])
def generate_experiment(project_id: uuid.UUID, body: ExperimentGenerateRequest, ctx: CurrentContext) -> dict:
    project = get_owned_or_404(ctx, ResearchProject, project_id, "Project")
    scope = resolve_scope(ctx.db, ctx.user.id, project_id=project.id)
    if not scope:
        raise HTTPException(status_code=409, detail="Add papers to this project before planning an experiment.")
    answer = _run_ai(lambda: research.experiment_plan(ctx.db, ctx.user.id, scope, project.name, body.hypothesis))
    record = persist_answer(ctx.db, ctx.user.id, "experiment_plan", body.hypothesis or f"Experiment plan for {project.name}", answer, project.id)
    if not answer.evidence_sufficient:
        commit_or_500(ctx, "Could not save the answer.")
        raise HTTPException(status_code=422, detail="The project's papers did not provide verified evidence for an experiment plan.")
    experiment = Experiment(
        owner_user_id=ctx.user.id, project_id=project.id, answer_id=record.id,
        title=(body.title or (f"Test: {body.hypothesis}" if body.hypothesis else f"Experiment plan — {project.name}"))[:300],
        hypothesis=body.hypothesis, plan_markdown=answer.answer_markdown, motivating_evidence=motivating_evidence(answer),
    )
    ctx.db.add(experiment)
    commit_or_500(ctx, "Could not save the experiment.")
    return {"experiment": _with_results(ctx, experiment), "answer": answer_payload(record, answer)}


@router.get("/api/projects/{project_id}/experiments", response_model=list[ExperimentResponse])
def list_experiments(project_id: uuid.UUID, ctx: CurrentContext) -> list[dict]:
    get_owned_or_404(ctx, ResearchProject, project_id, "Project")
    rows = ctx.db.scalars(
        select(Experiment).where(Experiment.project_id == project_id, Experiment.owner_user_id == ctx.user.id)
        .order_by(Experiment.created_at.desc()).limit(100)
    )
    return [_with_results(ctx, e) for e in rows]


@router.get("/api/experiments/{experiment_id}", response_model=ExperimentResponse)
def get_experiment(experiment_id: uuid.UUID, ctx: CurrentContext) -> dict:
    return _with_results(ctx, _experiment(ctx, experiment_id))


@router.patch("/api/experiments/{experiment_id}", response_model=ExperimentResponse)
def update_experiment(experiment_id: uuid.UUID, body: ExperimentUpdate, ctx: CurrentContext) -> dict:
    experiment = _experiment(ctx, experiment_id)
    for key, value in body.model_dump(exclude_unset=True).items():
        if value is not None or key == "hypothesis":
            setattr(experiment, key, value)
    experiment.updated_at = func.now()  # type: ignore[assignment]
    commit_or_500(ctx, "Could not update the experiment.")
    ctx.db.refresh(experiment)
    return _with_results(ctx, experiment)


@router.delete("/api/experiments/{experiment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_experiment(experiment_id: uuid.UUID, ctx: CurrentContext) -> Response:
    ctx.db.delete(_experiment(ctx, experiment_id))
    commit_or_500(ctx, "Could not delete the experiment.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/api/experiments/{experiment_id}/results", response_model=ResultResponse, status_code=status.HTTP_201_CREATED)
def add_result(experiment_id: uuid.UUID, body: ResultCreate, ctx: CurrentContext) -> ExperimentResult:
    experiment = _experiment(ctx, experiment_id)
    supporting: list[dict[str, Any]] = []
    if body.supporting_claim_ids:
        claims = list(ctx.db.scalars(
            select(AnswerClaim).join(ResearchAnswer, ResearchAnswer.id == AnswerClaim.answer_id).where(
                AnswerClaim.id.in_(body.supporting_claim_ids), AnswerClaim.owner_user_id == ctx.user.id,
                ResearchAnswer.project_id == experiment.project_id)))
        if len(claims) != len(set(body.supporting_claim_ids)):
            raise HTTPException(status_code=404, detail="Claim not found.")
        rejected = [c for c in claims if c.status not in VERIFIED]
        if rejected:
            raise HTTPException(status_code=422, detail="Only supported or partially supported claims can be linked as evidence.")
        supporting = [{"claim_id": str(c.id), "answer_id": str(c.answer_id), "claim": c.text, "status": c.status,
                       "citations": c.citations} for c in claims]
    result = ExperimentResult(
        owner_user_id=ctx.user.id, experiment_id=experiment.id, condition=body.condition,
        measurements=body.measurements, observation=body.observation, result=body.result,
        interpretation=body.interpretation, limitations=body.limitations, supporting_evidence=supporting,
    )
    ctx.db.add(result)
    commit_or_500(ctx, "Could not save the result.")
    ctx.db.refresh(result)
    return result


@router.delete("/api/experiments/{experiment_id}/results/{result_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_result(experiment_id: uuid.UUID, result_id: uuid.UUID, ctx: CurrentContext) -> Response:
    _experiment(ctx, experiment_id)
    result = get_owned_or_404(ctx, ExperimentResult, result_id, "Result")
    if result.experiment_id != experiment_id:
        raise HTTPException(status_code=404, detail="Result not found.")
    ctx.db.delete(result)
    commit_or_500(ctx, "Could not delete the result.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
