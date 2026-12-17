"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";

import { AINotice, documentTitle, EmbeddingBadge, ProcessingBadge, useAIStatus } from "@/components/ai";
import { ProjectExperiments } from "@/components/experiments";
import { NotesPanel } from "@/components/notes-panel";
import { ProjectAnalysis } from "@/components/project-analysis";
import { ProjectReports } from "@/components/reports";
import { ResearchChat } from "@/components/research-chat";
import { buttonPrimary, buttonSecondary, ConfirmButton, EmptyState, ErrorMessage, formatDate, LoadingMessage, openDocument, prettySize, SuccessMessage } from "@/components/ui";
import {
  addDocumentToProject,
  deleteProject,
  errorMessage,
  getProject,
  listDocuments,
  ProjectDetail,
  removeDocumentFromProject,
  ResearchDocument,
  updateProject,
} from "@/lib/api";

type Tab = "ask" | "papers" | "analysis" | "experiments" | "reports" | "notes";
const TABS: { id: Tab; label: string }[] = [
  { id: "ask", label: "Ask" },
  { id: "papers", label: "Papers" },
  { id: "analysis", label: "Compare & gaps" },
  { id: "experiments", label: "Experiments" },
  { id: "reports", label: "Reports" },
  { id: "notes", label: "Notes" },
];

export default function ProjectDetailPage() {
  const params = useParams<{ id: string }>();
  const projectId = params.id;
  const router = useRouter();
  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [library, setLibrary] = useState<ResearchDocument[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [saving, setSaving] = useState(false);
  const [selected, setSelected] = useState("");
  const [adding, setAdding] = useState(false);
  const [tab, setTab] = useState<Tab | null>(null);
  const ai = useAIStatus();

  const load = useCallback(async () => {
    setLoadError("");
    try {
      const [detail, docs] = await Promise.all([getProject(projectId), listDocuments()]);
      setProject(detail);
      setLibrary(docs);
      // Open on the Ask workspace when there are papers to ask about (or a saved conversation is linked).
      const linked = new URLSearchParams(window.location.search).has("answer");
      setTab((current) => current ?? (detail.documents.length > 0 || linked ? "ask" : "papers"));
    } catch (cause) {
      setLoadError(errorMessage(cause, "Could not load project."));
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  const available = useMemo(() => {
    const linked = new Set(project?.documents.map((doc) => doc.id) ?? []);
    return library.filter((doc) => !linked.has(doc.id));
  }, [library, project]);

  function startEdit() {
    if (!project) return;
    setName(project.name);
    setDescription(project.description ?? "");
    setError("");
    setEditing(true);
  }

  async function onSave(event: FormEvent) {
    event.preventDefault();
    if (!project) return;
    setError("");
    setNotice("");
    const trimmedName = name.trim();
    const trimmedDescription = description.trim();
    if (!trimmedName) return setError("Project name is required.");
    if (trimmedName.length > 200) return setError("Project names can be at most 200 characters.");
    if (trimmedDescription.length > 2000) return setError("Descriptions can be at most 2000 characters.");
    setSaving(true);
    try {
      const updated = await updateProject(project.id, { name: trimmedName, description: trimmedDescription || null });
      setProject({ ...project, ...updated });
      setEditing(false);
      setNotice("Project updated.");
    } catch (cause) {
      setError(errorMessage(cause, "Could not update project."));
    } finally {
      setSaving(false);
    }
  }

  async function onDeleteProject() {
    if (!project) return;
    setError("");
    try {
      await deleteProject(project.id);
      router.push("/projects");
    } catch (cause) {
      setError(errorMessage(cause, "Could not delete project."));
    }
  }

  async function onAdd(event: FormEvent) {
    event.preventDefault();
    if (!project) return;
    setError("");
    setNotice("");
    if (!selected) return setError("Choose a paper to add.");
    setAdding(true);
    try {
      setProject(await addDocumentToProject(project.id, selected));
      setSelected("");
      setNotice("Paper added to project.");
    } catch (cause) {
      setError(errorMessage(cause, "Could not add paper."));
    } finally {
      setAdding(false);
    }
  }

  async function onRemove(doc: ResearchDocument) {
    if (!project) return;
    setError("");
    setNotice("");
    try {
      await removeDocumentFromProject(project.id, doc.id);
      setProject({
        ...project,
        documents: project.documents.filter((item) => item.id !== doc.id),
        document_count: Math.max(0, project.document_count - 1),
      });
      setNotice(`"${doc.filename}" removed from project. It is still in your library.`);
    } catch (cause) {
      setError(errorMessage(cause, "Could not remove paper."));
    }
  }

  async function onOpen(doc: ResearchDocument) {
    setError("");
    const message = await openDocument(doc.id);
    if (message) setError(message);
  }

  if (loading) return <LoadingMessage label="Loading project..." />;
  if (loadError || !project) {
    return (
      <div>
        <ErrorMessage message={loadError || "Project not found."} />
        <Link href="/projects" className="mt-4 inline-block text-sm font-semibold text-moss hover:underline">← Back to projects</Link>
      </div>
    );
  }

  return (
    <div>
      <Link href="/projects" className="text-sm font-semibold text-moss hover:underline">← All projects</Link>

      <section className="mt-4 rounded-2xl border border-line bg-white shadow-card p-6">
        {editing ? (
          <form method="post" onSubmit={onSave} noValidate>
            <label className="block text-sm font-medium text-ink">
              Name
              <input value={name} onChange={(event) => setName(event.target.value)} maxLength={200} required className="field mt-2" autoFocus />
            </label>
            <label className="mt-4 block text-sm font-medium text-ink">
              Description
              <textarea value={description} onChange={(event) => setDescription(event.target.value)} maxLength={2000} rows={3} className="field mt-2 resize-y" />
            </label>
            <div className="mt-4 flex gap-2">
              <button disabled={saving} className={buttonPrimary}>{saving ? "Saving..." : "Save changes"}</button>
              <button type="button" onClick={() => setEditing(false)} className={buttonSecondary}>Cancel</button>
            </div>
          </form>
        ) : (
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="min-w-0">
              <p className="text-sm font-semibold uppercase tracking-wider text-moss">Project</p>
              <h1 className="mt-1 break-words text-3xl font-bold text-ink">{project.name}</h1>
              <p className="mt-2 whitespace-pre-wrap text-slate-600">{project.description || <span className="text-slate-400">No description</span>}</p>
              <p className="mt-3 text-xs text-slate-500">
                Created {formatDate(project.created_at)} · Updated {formatDate(project.updated_at)}
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <button type="button" onClick={startEdit} className={buttonSecondary}>Edit</button>
              <ConfirmButton label="Delete project" prompt="Delete project? Papers stay in your library." confirmLabel="Delete" onConfirm={onDeleteProject} />
            </div>
          </div>
        )}
      </section>

      <ErrorMessage message={error} className="mt-4" />
      <SuccessMessage message={notice} className="mt-4" />

      <div role="tablist" aria-label="Project sections" className="mt-8 flex gap-1 overflow-x-auto border-b border-line">
        {TABS.map((item) => (
          <button
            key={item.id}
            id={`tab-${item.id}`}
            type="button"
            role="tab"
            aria-selected={tab === item.id}
            aria-controls={`panel-${item.id}`}
            onClick={() => setTab(item.id)}
            className={`-mb-px whitespace-nowrap border-b-2 px-4 py-2.5 text-sm font-medium focus:outline-none focus-visible:ring-2 focus-visible:ring-moss/30 ${
              tab === item.id ? "border-moss text-moss" : "border-transparent text-slate-600 hover:text-ink"
            }`}
          >
            {item.label}
            {item.id === "papers" && <span className="ml-1 text-slate-400">({project.documents.length})</span>}
          </button>
        ))}
      </div>

      {tab === "ask" && (
        <div id="panel-ask" role="tabpanel" aria-labelledby="tab-ask" className="mt-6 space-y-4">
          <AINotice status={ai.status} error={ai.error} />
          {project.documents.length === 0 && <EmptyState title="This project has no papers yet" body="Add papers in the Papers tab, then ask questions about them here." />}
          <ResearchChat projectId={project.id} scopeLabel="this project's papers" disabled={!ai.llmReady || project.documents.length === 0} />
        </div>
      )}
      {tab === "analysis" && (
        <div id="panel-analysis" role="tabpanel" aria-labelledby="tab-analysis" className="mt-6">
          <ProjectAnalysis projectId={project.id} documents={project.documents} />
        </div>
      )}
      {tab === "experiments" && (
        <div id="panel-experiments" role="tabpanel" aria-labelledby="tab-experiments" className="mt-6">
          <ProjectExperiments projectId={project.id} paperCount={project.documents.length} aiReady={ai.llmReady} />
        </div>
      )}
      {tab === "reports" && (
        <div id="panel-reports" role="tabpanel" aria-labelledby="tab-reports" className="mt-6">
          <ProjectReports projectId={project.id} paperCount={project.documents.length} />
        </div>
      )}
      {tab === "notes" && (
        <section id="panel-notes" role="tabpanel" aria-labelledby="tab-notes" className="mt-6 rounded-2xl border border-line bg-white shadow-card p-5">
          <NotesPanel projectId={project.id} title="Project notes" />
        </section>
      )}
      {tab === "papers" && (
      <div id="panel-papers" role="tabpanel" aria-labelledby="tab-papers" className="mt-6">
        <section aria-labelledby="papers-heading">
          <h2 id="papers-heading" className="text-xl font-semibold text-ink">
            Papers <span className="text-base font-normal text-slate-500">({project.documents.length})</span>
          </h2>
          <form method="post" onSubmit={onAdd} className="mt-3 flex flex-col gap-2 sm:flex-row">
            <label htmlFor="add-paper" className="sr-only">Add a paper from your library</label>
            <select id="add-paper" value={selected} onChange={(event) => setSelected(event.target.value)} disabled={available.length === 0} className="field py-2.5">
              <option value="">{available.length === 0 ? (library.length === 0 ? "Your library is empty" : "All library papers are already linked") : "Add a paper from your library..."}</option>
              {available.map((doc) => (
                <option key={doc.id} value={doc.id}>{documentTitle(doc)}</option>
              ))}
            </select>
            <button disabled={adding || !selected} className={`${buttonPrimary} shrink-0`}>{adding ? "Adding..." : "Add paper"}</button>
          </form>
          {library.length === 0 && (
            <p className="mt-2 text-sm text-slate-500">
              <Link href="/documents" className="font-semibold text-moss hover:underline">Upload a PDF</Link> to your library first.
            </p>
          )}
          <div className="mt-4">
            {project.documents.length === 0 ? (
              <EmptyState title="No papers in this project" body="Add papers from your library using the picker above." />
            ) : (
              <ul className="divide-y divide-line overflow-hidden rounded-2xl border border-line bg-white shadow-card">
                {project.documents.map((doc) => (
                  <li key={doc.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
                    <div className="min-w-0">
                      <Link href={`/documents/${doc.id}`} className="block truncate font-medium text-ink hover:text-moss hover:underline">{documentTitle(doc)}</Link>
                      <p className="mt-1 text-xs text-slate-500">{doc.authors ? `${doc.authors} · ` : ""}{prettySize(doc.file_size_bytes)} · {formatDate(doc.uploaded_at)}</p>
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        <ProcessingBadge doc={doc} />
                        {doc.processing_status === "ready" && <EmbeddingBadge doc={doc} />}
                      </div>
                      {(doc.tags || []).length > 0 && (
                        <ul className="mt-2 flex flex-wrap gap-1.5" aria-label="Tags">
                          {doc.tags.map((tag) => (
                            <li key={tag.id} className="rounded-full bg-moss/10 px-2.5 py-0.5 text-xs font-medium text-moss">{tag.name}</li>
                          ))}
                        </ul>
                      )}
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <button type="button" onClick={() => void onOpen(doc)} className={buttonSecondary}>View / download</button>
                      <ConfirmButton label="Remove" prompt="Remove from project?" confirmLabel="Remove" onConfirm={() => onRemove(doc)} />
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>
      </div>
      )}
    </div>
  );
}
