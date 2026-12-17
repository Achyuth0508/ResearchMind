"use client";

import { createSupabaseBrowserClient } from "@/lib/supabase/client";

export type Tag = { id: string; name: string };

export type ProcessingStatus = "pending" | "processing" | "ready" | "failed" | "unsupported";
export type EmbeddingStatus = "none" | "pending" | "ready" | "failed" | "disabled";

export type ResearchDocument = {
  id: string;
  filename: string;
  file_size_bytes: number;
  mime_type: string;
  uploaded_at: string;
  tags: Tag[];
  title: string | null;
  authors: string | null;
  publication_year: number | null;
  doi: string | null;
  abstract: string | null;
  page_count: number | null;
  processing_status: ProcessingStatus;
  processing_error: string | null;
  embedding_status: EmbeddingStatus;
  embedding_error: string | null;
  ocr_page_count: number | null;
  processed_at: string | null;
  source_type: "upload" | "external_full_text" | "external_abstract";
  processing_stage: "queued" | "extracting" | "embedding" | "knowledge" | null;
  embedding_done: number | null;
  embedding_total: number | null;
  extraction_quality: { warnings?: string[]; [key: string]: unknown } | null;
  knowledge_status: "none" | "disabled" | "pending" | "ready" | "failed";
  knowledge_error: string | null;
  external_source: string | null;
  external_id: string | null;
  external_url: string | null;
  full_text_url: string | null;
};

export type KGEntity = { id: string; document_id: string | null; type: string; name: string; attributes: Record<string, unknown> | null };
export type KGRelation = {
  id: string;
  document_id: string | null;
  source: string;
  target: string;
  type: string;
  chunk_id: string | null;
  page_start: number | null;
  page_end: number | null;
  quote: string | null;
  method: string;
  attributes: Record<string, unknown> | null;
};
export type KnowledgeGraph = { status: string | null; error: string | null; entities: KGEntity[]; relations: KGRelation[] };

export type SectionSummary = {
  id: string;
  ordinal: number;
  kind: string;
  heading: string | null;
  page_start: number;
  page_end: number;
  preview: string;
};
export type DocumentDetail = ResearchDocument & { sections: SectionSummary[]; chunk_count: number };
export type SectionDetail = Omit<SectionSummary, "preview"> & { content: string };

export type AIStatus = {
  llm_configured: boolean;
  embeddings_configured: boolean;
  chat_model: string | null;
  embedding_model: string | null;
};

export type SearchResult = {
  chunk_id: string;
  document_id: string;
  document_title: string;
  filename: string;
  page_start: number;
  page_end: number;
  section_kind: string;
  heading: string | null;
  content: string;
  score: number;
};
export type SearchMode = "semantic" | "hybrid" | "keyword";
export type SearchResponse = { mode: SearchMode; results: SearchResult[] };

export type Citation = {
  id: string;
  chunk_id: string;
  document_id: string;
  document_title: string;
  filename: string;
  page_start: number;
  page_end: number;
  quote: string;
  source_type?: "upload" | "external_full_text" | "external_abstract";
  extraction_method?: "text" | "ocr" | "abstract";
};
export type ClaimCategory =
  | "source_backed_finding"
  | "evidence_based_interpretation"
  | "proposed_research_question"
  | "proposed_hypothesis"
  | "motivation"
  | "unsupported_factual_assertion"
  | "unverified_statement"
  | "evidence_gap";
export type ClaimStatus = "supported" | "partially_supported" | "unsupported" | "contradicted" | "uncertain" | "not_applicable";
export type Claim = {
  id?: string;
  ordinal?: number;
  text: string;
  type?: "finding" | "interpretation" | "question" | "hypothesis" | "motivation" | "evidence_gap";
  category?: ClaimCategory | null;
  support: "source" | "inference";
  citations: string[];
  status?: ClaimStatus;
  checks?: Record<string, unknown>;
  reason?: string | null;
  method?: string;
};
export type ExcludedPaper = { document_id: string; document_title: string; reason: string };
export type Contradiction = { sources: string[]; kind: "polarity" | "direction" | "internal"; a: string; b: string; pages?: string; note?: string };
export type AIAnswer = {
  answer_id?: string | null;
  kind?: string | null;
  query?: string | null;
  answer_markdown: string;
  evidence_sufficient: boolean;
  claims: Claim[];
  citations: Citation[];
  limitations: string[];
  scope_note: string;
  provider_model?: string | null;
  fallback_used?: boolean;
  verifier_model?: string | null;
  verification_summary?: {
    counts?: Partial<Record<ClaimStatus, number>>;
    categories?: Partial<Record<ClaimCategory, number>>;
    source_inconsistencies?: number;
    claims?: number;
    method?: string;
    semantic_verifier?: string | null;
  };
  contradictions?: Contradiction[];
  excluded?: { papers?: ExcludedPaper[]; passages?: unknown[] };
  evidence_count?: number;
};
export type AnswerSummary = {
  id: string;
  project_id: string | null;
  kind: string;
  query: string;
  evidence_sufficient: boolean;
  provider_model: string | null;
  fallback_used: boolean;
  verification_summary: AIAnswer["verification_summary"];
  created_at: string;
};

export type ReportKind =
  | "literature_review"
  | "comparison"
  | "gap_analysis"
  | "questions_hypotheses"
  | "research_questions"
  | "hypotheses"
  | "experiment_plan"
  | "summary";
export type Report = {
  id: string;
  project_id: string;
  kind: ReportKind;
  title: string;
  content: string;
  citations: Citation[];
  created_at: string;
  updated_at: string;
};
export type CompareFocus = "overall" | "methodology" | "findings";

export function isProcessing(doc: Pick<ResearchDocument, "processing_status">) {
  return doc.processing_status === "pending" || doc.processing_status === "processing";
}

export type Profile = { id: string; email: string | null; display_name: string | null; created_at: string };

export type Project = {
  id: string;
  name: string;
  description: string | null;
  created_at: string;
  updated_at: string;
  document_count: number;
};

export type ProjectDetail = Project & { documents: ResearchDocument[] };

export type Note = {
  id: string;
  content: string;
  project_id: string | null;
  document_id: string | null;
  created_at: string;
  updated_at: string;
};

const apiUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function authenticatedFetch(path: string, init?: RequestInit) {
  const { data, error } = await createSupabaseBrowserClient().auth.getSession();
  if (error) throw new Error(error.message);
  const token = data.session?.access_token;
  if (!token) throw new Error("Your session has expired. Please sign in again.");

  const response = await fetch(`${apiUrl}${path}`, {
    ...init,
    headers: {
      ...(init?.headers || {}),
      Authorization: `Bearer ${token}`,
    },
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    const detail = typeof body?.detail === "string" ? body.detail : "";
    throw new Error(detail || `Request failed (${response.status}).`);
  }
  return response;
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await authenticatedFetch(path, init);
  return (await response.json()) as T;
}

async function requestNoContent(path: string, init?: RequestInit): Promise<void> {
  await authenticatedFetch(path, init);
}

function jsonInit(method: string, body: unknown): RequestInit {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

// Documents
export async function listDocuments() {
  return requestJson<ResearchDocument[]>("/api/documents");
}

export async function uploadDocument(file: File) {
  const form = new FormData();
  form.append("file", file);
  return requestJson<ResearchDocument>("/api/documents", { method: "POST", body: form });
}

export async function getDownloadUrl(documentId: string) {
  return requestJson<{ url: string; expires_in_seconds: number }>(`/api/documents/${documentId}/download`);
}

export async function deleteDocument(documentId: string) {
  await requestNoContent(`/api/documents/${documentId}`, { method: "DELETE" });
}

export async function setDocumentTags(documentId: string, tagIds: string[]) {
  return requestJson<Tag[]>(`/api/documents/${documentId}/tags`, jsonInit("PUT", { tag_ids: tagIds }));
}

export async function getDocument(documentId: string) {
  return requestJson<DocumentDetail>(`/api/documents/${documentId}`);
}

export async function getSection(documentId: string, sectionId: string) {
  return requestJson<SectionDetail>(`/api/documents/${documentId}/sections/${sectionId}`);
}

export async function reprocessDocument(documentId: string) {
  return requestJson<ResearchDocument>(`/api/documents/${documentId}/process`, { method: "POST" });
}

export async function reindexDocument(documentId: string) {
  return requestJson<ResearchDocument>(`/api/documents/${documentId}/embed`, { method: "POST" });
}

export async function getDocumentKnowledge(documentId: string) {
  return requestJson<KnowledgeGraph>(`/api/documents/${documentId}/knowledge`);
}

export async function getProjectKnowledge(projectId: string) {
  return requestJson<KnowledgeGraph>(`/api/projects/${projectId}/knowledge`);
}

export async function rebuildKnowledge(documentId: string) {
  return requestJson<ResearchDocument>(`/api/documents/${documentId}/knowledge`, { method: "POST" });
}

// Research Mode (external literature)
export type ExternalPaper = {
  external_id: string;
  source: "openalex" | "semantic_scholar";
  title: string;
  authors: string[];
  year: number | null;
  doi: string | null;
  abstract: string | null;
  venue: string | null;
  url: string | null;
  pdf_url: string | null;
  is_open_access: boolean;
  cited_by_count: number | null;
  found_in: string[];
  already_imported_document_id: string | null;
};
export type LiteratureSearch = { query: string; results: ExternalPaper[]; notes: string[] };
export type ImportResult = { document: ResearchDocument; full_text: boolean; note: string };

export async function searchLiterature(query: string, limit = 15) {
  const params = new URLSearchParams({ q: query, limit: String(limit) });
  return requestJson<LiteratureSearch>(`/api/literature/search?${params}`);
}

export async function importLiterature(paper: ExternalPaper, projectId?: string) {
  return requestJson<ImportResult>("/api/literature/import", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ paper, project_id: projectId || null, prefer_full_text: true }),
  });
}

// Experiments
export type EvidenceSource = {
  chunk_id: string;
  document_id: string;
  document_title: string;
  page_start: number;
  page_end: number;
  source_type: string;
  quote: string;
};
export type MotivatingEvidence = { claim: string; status: ClaimStatus; sources: EvidenceSource[] };
export type ExperimentResult = {
  id: string;
  experiment_id: string;
  condition: string | null;
  measurements: Record<string, unknown>;
  observation: string | null;
  result: string;
  interpretation: string | null;
  limitations: string | null;
  supporting_evidence: { claim_id: string; claim: string; status: ClaimStatus }[];
  recorded_at: string;
};
export type ExperimentStatus = "planned" | "running" | "completed" | "abandoned";
export type Experiment = {
  id: string;
  project_id: string;
  answer_id: string | null;
  title: string;
  hypothesis: string | null;
  plan_markdown: string;
  motivating_evidence: MotivatingEvidence[];
  status: ExperimentStatus;
  created_at: string;
  updated_at: string;
  results: ExperimentResult[];
};
export type ResultInput = {
  result: string;
  condition?: string;
  observation?: string;
  interpretation?: string;
  limitations?: string;
  measurements?: Record<string, unknown>;
  supporting_claim_ids?: string[];
};

export async function listExperiments(projectId: string) {
  return requestJson<Experiment[]>(`/api/projects/${projectId}/experiments`);
}

export async function generateExperiment(projectId: string, hypothesis?: string) {
  return requestJson<{ experiment: Experiment; answer: AIAnswer }>(`/api/projects/${projectId}/experiments`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ hypothesis: hypothesis || null }),
  });
}

export async function updateExperiment(id: string, patch: Partial<Pick<Experiment, "title" | "hypothesis" | "plan_markdown" | "status">>) {
  return requestJson<Experiment>(`/api/experiments/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  });
}

export async function deleteExperiment(id: string) {
  return requestNoContent(`/api/experiments/${id}`, { method: "DELETE" });
}

export async function addExperimentResult(id: string, input: ResultInput) {
  return requestJson<ExperimentResult>(`/api/experiments/${id}/results`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export async function reindexLibrary() {
  return requestJson<{ queued: number; embedding_model: string }>("/api/ai/reindex", { method: "POST" });
}

// AI & search
let aiStatusPromise: Promise<AIStatus> | null = null;
export function getAIStatus(): Promise<AIStatus> {
  if (!aiStatusPromise) {
    aiStatusPromise = requestJson<AIStatus>("/api/ai/status").catch((cause) => {
      aiStatusPromise = null;
      throw cause;
    });
  }
  return aiStatusPromise;
}

export async function searchLibrary(input: { query: string; project_id?: string; document_ids?: string[]; limit?: number }) {
  return requestJson<SearchResponse>("/api/search", jsonInit("POST", input));
}

export async function askLibrary(input: { question: string; project_id?: string; document_ids?: string[] }) {
  return requestJson<AIAnswer>("/api/ai/ask", jsonInit("POST", input));
}

export async function summarizeDocument(documentId: string) {
  return requestJson<AIAnswer>("/api/ai/summarize", jsonInit("POST", { document_id: documentId }));
}

export async function comparePapers(documentIds: string[], focus: CompareFocus) {
  return requestJson<AIAnswer>("/api/ai/compare", jsonInit("POST", { document_ids: documentIds, focus }));
}

export async function findGaps(projectId: string) {
  return requestJson<AIAnswer>("/api/ai/gaps", jsonInit("POST", { project_id: projectId }));
}

export async function generateQuestions(projectId: string, focus?: string) {
  return requestJson<AIAnswer>("/api/ai/questions", jsonInit("POST", { project_id: projectId, ...(focus ? { focus } : {}) }));
}

// Reports
export async function generateHypotheses(projectId: string, focus?: string) {
  return requestJson<AIAnswer>("/api/ai/hypotheses", jsonInit("POST", { project_id: projectId, ...(focus ? { focus } : {}) }));
}

export async function listAnswers(projectId?: string) {
  return requestJson<AnswerSummary[]>(`/api/answers${projectId ? `?project_id=${encodeURIComponent(projectId)}` : ""}`);
}

export async function getAnswer(answerId: string) {
  return requestJson<AIAnswer & { id: string; evidence: unknown[] }>(`/api/answers/${answerId}`);
}

export async function deleteAnswer(answerId: string) {
  await requestNoContent(`/api/answers/${answerId}`, { method: "DELETE" });
}

export async function listReports(projectId: string) {
  return requestJson<Report[]>(`/api/projects/${projectId}/reports`);
}

export async function createReport(projectId: string, input: { kind: ReportKind; title?: string; document_ids?: string[] }) {
  return requestJson<Report>(`/api/projects/${projectId}/reports`, jsonInit("POST", input));
}

export async function getReport(reportId: string) {
  return requestJson<Report>(`/api/reports/${reportId}`);
}

export async function updateReport(reportId: string, input: { title?: string; content?: string }) {
  return requestJson<Report>(`/api/reports/${reportId}`, jsonInit("PATCH", input));
}

export async function deleteReport(reportId: string) {
  await requestNoContent(`/api/reports/${reportId}`, { method: "DELETE" });
}

// Profile
export async function getProfile() {
  return requestJson<Profile>("/api/profile");
}

export async function updateProfile(displayName: string | null) {
  return requestJson<Profile>("/api/profile", jsonInit("PATCH", { display_name: displayName }));
}

// Projects
export async function listProjects() {
  return requestJson<Project[]>("/api/projects");
}

export async function createProject(input: { name: string; description?: string | null }) {
  return requestJson<Project>("/api/projects", jsonInit("POST", input));
}

export async function getProject(projectId: string) {
  return requestJson<ProjectDetail>(`/api/projects/${projectId}`);
}

export async function updateProject(projectId: string, input: { name?: string; description?: string | null }) {
  return requestJson<Project>(`/api/projects/${projectId}`, jsonInit("PATCH", input));
}

export async function deleteProject(projectId: string) {
  await requestNoContent(`/api/projects/${projectId}`, { method: "DELETE" });
}

export async function addDocumentToProject(projectId: string, documentId: string) {
  return requestJson<ProjectDetail>(`/api/projects/${projectId}/documents`, jsonInit("POST", { document_id: documentId }));
}

export async function removeDocumentFromProject(projectId: string, documentId: string) {
  await requestNoContent(`/api/projects/${projectId}/documents/${documentId}`, { method: "DELETE" });
}

// Notes
export async function listNotes(filters: { project_id?: string; document_id?: string } = {}) {
  const params = new URLSearchParams();
  if (filters.project_id) params.set("project_id", filters.project_id);
  if (filters.document_id) params.set("document_id", filters.document_id);
  const query = params.toString();
  return requestJson<Note[]>(`/api/notes${query ? `?${query}` : ""}`);
}

export async function createNote(input: { content: string; project_id?: string | null; document_id?: string | null }) {
  return requestJson<Note>("/api/notes", jsonInit("POST", input));
}

export async function updateNote(noteId: string, content: string) {
  return requestJson<Note>(`/api/notes/${noteId}`, jsonInit("PATCH", { content }));
}

export async function deleteNote(noteId: string) {
  await requestNoContent(`/api/notes/${noteId}`, { method: "DELETE" });
}

// Tags
export async function listTags() {
  return requestJson<Tag[]>("/api/tags");
}

export async function createTag(name: string) {
  return requestJson<Tag>("/api/tags", jsonInit("POST", { name }));
}

export async function deleteTag(tagId: string) {
  await requestNoContent(`/api/tags/${tagId}`, { method: "DELETE" });
}

export function errorMessage(cause: unknown, fallback: string) {
  return cause instanceof Error && cause.message ? cause.message : fallback;
}
