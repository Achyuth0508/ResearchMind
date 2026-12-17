import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _strip_required(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("must not be blank")
    return value


def _strip_optional(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


class TagResponse(BaseModel):
    id: uuid.UUID
    name: str

    model_config = ConfigDict(from_attributes=True)


class DocumentResponse(BaseModel):
    id: uuid.UUID
    filename: str
    file_size_bytes: int
    mime_type: str
    uploaded_at: datetime
    tags: list[TagResponse] = []
    title: str | None = None
    authors: str | None = None
    publication_year: int | None = None
    doi: str | None = None
    abstract: str | None = None
    page_count: int | None = None
    processing_status: str = "pending"
    processing_error: str | None = None
    embedding_status: str = "none"
    embedding_error: str | None = None
    ocr_page_count: int | None = None
    processed_at: datetime | None = None
    source_type: str = "upload"
    processing_stage: str | None = None
    embedding_done: int | None = None
    embedding_total: int | None = None
    extraction_quality: dict | None = None
    knowledge_status: str = "none"
    knowledge_error: str | None = None
    external_source: str | None = None
    external_id: str | None = None
    external_url: str | None = None
    full_text_url: str | None = None

    model_config = ConfigDict(from_attributes=True)


class DownloadResponse(BaseModel):
    url: str
    expires_in_seconds: int


class ProfileResponse(BaseModel):
    id: uuid.UUID
    email: str | None
    display_name: str | None
    created_at: datetime


class ProfileUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=120)

    _clean = field_validator("display_name")(_strip_optional)


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)

    _clean_name = field_validator("name")(_strip_required)
    _clean_description = field_validator("description")(_strip_optional)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str | None) -> str | None:
        return None if value is None else _strip_required(value)

    _clean_description = field_validator("description")(_strip_optional)


class ProjectResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    created_at: datetime
    updated_at: datetime
    document_count: int = 0


class ProjectDetailResponse(ProjectResponse):
    documents: list[DocumentResponse] = []


class ProjectDocumentLink(BaseModel):
    document_id: uuid.UUID


class NoteCreate(BaseModel):
    content: str = Field(min_length=1, max_length=20000)
    project_id: uuid.UUID | None = None
    document_id: uuid.UUID | None = None

    _clean = field_validator("content")(_strip_required)


class NoteUpdate(BaseModel):
    content: str = Field(min_length=1, max_length=20000)

    _clean = field_validator("content")(_strip_required)


class NoteResponse(BaseModel):
    id: uuid.UUID
    content: str
    project_id: uuid.UUID | None
    document_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TagCreate(BaseModel):
    name: str = Field(min_length=1, max_length=50)

    _clean = field_validator("name")(_strip_required)


class DocumentTagsUpdate(BaseModel):
    tag_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)


# PDF intelligence, search, AI and reports
from typing import Any, Literal  # noqa: E402

ReportKind = Literal[
    "literature_review",
    "comparison",
    "gap_analysis",
    "questions_hypotheses",
    "research_questions",
    "hypotheses",
    "experiment_plan",
    "summary",
]


class SectionSummaryResponse(BaseModel):
    id: uuid.UUID
    ordinal: int
    kind: str
    heading: str | None
    page_start: int
    page_end: int
    preview: str


class SectionDetailResponse(BaseModel):
    id: uuid.UUID
    ordinal: int
    kind: str
    heading: str | None
    page_start: int
    page_end: int
    content: str

    model_config = ConfigDict(from_attributes=True)


class DocumentDetailResponse(DocumentResponse):
    sections: list[SectionSummaryResponse] = []
    chunk_count: int = 0


class AIStatusResponse(BaseModel):
    llm_configured: bool
    embeddings_configured: bool
    chat_model: str | None
    embedding_model: str | None


class ScopeRequest(BaseModel):
    project_id: uuid.UUID | None = None
    document_ids: list[uuid.UUID] | None = Field(default=None, max_length=100)


class SearchRequest(ScopeRequest):
    query: str = Field(min_length=2, max_length=500)
    limit: int = Field(default=10, ge=1, le=30)

    _clean = field_validator("query")(_strip_required)


class SearchResultResponse(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    filename: str
    page_start: int
    page_end: int
    section_kind: str
    heading: str | None
    content: str
    score: float


class SearchResponse(BaseModel):
    mode: Literal["semantic", "hybrid", "keyword"]
    results: list[SearchResultResponse]


class CitationResponse(BaseModel):
    id: str
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    filename: str
    page_start: int
    page_end: int
    quote: str
    source_type: str = "upload"
    extraction_method: str = "text"


ClaimStatus = Literal["supported", "partially_supported", "unsupported", "contradicted", "uncertain", "not_applicable"]


class ClaimResponse(BaseModel):
    id: uuid.UUID | None = None
    ordinal: int = 0
    text: str
    type: Literal["finding", "interpretation", "question", "hypothesis", "motivation", "evidence_gap"] = "finding"
    # source_backed_finding | evidence_based_interpretation | proposed_research_question | proposed_hypothesis |
    # motivation | unsupported_factual_assertion | unverified_statement | evidence_gap
    category: str | None = None
    support: Literal["source", "inference"]
    citations: list[str]
    status: ClaimStatus = "uncertain"
    checks: dict[str, Any] = Field(default_factory=dict)
    reason: str | None = None
    method: str = "deterministic"


class AIAnswerResponse(BaseModel):
    answer_id: uuid.UUID | None = None
    kind: str | None = None
    query: str | None = None
    answer_markdown: str
    evidence_sufficient: bool
    claims: list[ClaimResponse]
    citations: list[CitationResponse]
    limitations: list[str]
    scope_note: str
    provider_model: str | None = None
    fallback_used: bool = False
    verifier_model: str | None = None
    verification_summary: dict[str, Any] = Field(default_factory=dict)
    contradictions: list[dict[str, Any]] = Field(default_factory=list)
    excluded: dict[str, Any] = Field(default_factory=dict)
    evidence_count: int = 0


class AnswerSummaryResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID | None
    kind: str
    query: str
    evidence_sufficient: bool
    provider_model: str | None
    fallback_used: bool
    verification_summary: dict[str, Any]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AnswerDetailResponse(AnswerSummaryResponse):
    answer_markdown: str
    scope_note: str
    verifier_model: str | None
    evidence: list[dict[str, Any]]
    excluded: dict[str, Any]
    limitations: list[str]
    contradictions: list[dict[str, Any]]
    claims: list[dict[str, Any]]


class AskRequest(ScopeRequest):
    question: str = Field(min_length=3, max_length=2000)

    _clean = field_validator("question")(_strip_required)


class SummarizeRequest(BaseModel):
    document_id: uuid.UUID


class CompareRequest(BaseModel):
    document_ids: list[uuid.UUID] = Field(min_length=2, max_length=6)
    focus: Literal["overall", "methodology", "findings"] = "overall"


class ProjectAIRequest(BaseModel):
    project_id: uuid.UUID


class QuestionsRequest(ProjectAIRequest):
    focus: str | None = Field(default=None, max_length=500)

    _clean = field_validator("focus")(_strip_optional)


class ReindexResponse(BaseModel):
    queued: int
    embedding_model: str


class ReportCreate(BaseModel):
    kind: ReportKind
    title: str | None = Field(default=None, max_length=200)
    document_ids: list[uuid.UUID] | None = Field(default=None, max_length=50)

    _clean = field_validator("title")(_strip_optional)


class ReportUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = Field(default=None, max_length=200000)

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str | None) -> str | None:
        return None if value is None else _strip_required(value)


class ReportResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    kind: ReportKind
    title: str
    content: str
    citations: list[CitationResponse]
    answer_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class KGEntityResponse(BaseModel):
    id: str
    document_id: str | None = None
    type: str
    name: str
    attributes: dict | None = None


class KGRelationResponse(BaseModel):
    id: str
    document_id: str | None = None
    source: str
    target: str
    type: str
    chunk_id: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    quote: str | None = None
    method: str
    attributes: dict | None = None


class KnowledgeGraphResponse(BaseModel):
    status: str | None = None
    error: str | None = None
    entities: list[KGEntityResponse] = []
    relations: list[KGRelationResponse] = []
