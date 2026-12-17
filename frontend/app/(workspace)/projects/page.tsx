"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";

import { buttonPrimary, EmptyState, ErrorMessage, formatDate, LoadingMessage, SuccessMessage } from "@/components/ui";
import { createProject, errorMessage, listProjects, Project } from "@/lib/api";

export default function ProjectsPage() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [formError, setFormError] = useState("");
  const [notice, setNotice] = useState("");
  const [saving, setSaving] = useState(false);
  const [showForm, setShowForm] = useState(false);

  useEffect(() => {
    listProjects()
      .then(setProjects)
      .catch((cause: unknown) => setLoadError(errorMessage(cause, "Could not load projects.")))
      .finally(() => setLoading(false));
  }, []);

  async function onCreate(event: FormEvent) {
    event.preventDefault();
    setFormError("");
    setNotice("");
    const trimmedName = name.trim();
    const trimmedDescription = description.trim();
    if (!trimmedName) return setFormError("Give your project a name.");
    if (trimmedName.length > 200) return setFormError("Project names can be at most 200 characters.");
    if (trimmedDescription.length > 2000) return setFormError("Descriptions can be at most 2000 characters.");
    setSaving(true);
    try {
      const project = await createProject({ name: trimmedName, description: trimmedDescription || null });
      setProjects((current) => [project, ...current]);
      setName("");
      setDescription("");
      setShowForm(false);
      setNotice(`Project "${project.name}" created.`);
    } catch (cause) {
      setFormError(errorMessage(cause, "Could not create project."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-sm font-semibold uppercase tracking-wider text-moss">Research projects</p>
          <h1 className="mt-2 text-3xl font-bold text-ink">Projects</h1>
          <p className="mt-2 text-slate-600">Group papers and notes around a research question.</p>
        </div>
        {!showForm && (
          <button type="button" onClick={() => setShowForm(true)} className={buttonPrimary}>New project</button>
        )}
      </div>

      {showForm && (
        <form method="post" onSubmit={onCreate} noValidate className="mt-6 rounded-2xl border border-line bg-white shadow-card p-6">
          <h2 className="font-semibold text-ink">Create a project</h2>
          <label className="mt-4 block text-sm font-medium text-ink">
            Name <span className="text-red-700" aria-hidden>*</span>
            <input value={name} onChange={(event) => setName(event.target.value)} required maxLength={200} className="field mt-2" placeholder="e.g. Transformer efficiency survey" autoFocus />
          </label>
          <label className="mt-4 block text-sm font-medium text-ink">
            Description <span className="font-normal text-slate-500">(optional)</span>
            <textarea value={description} onChange={(event) => setDescription(event.target.value)} maxLength={2000} rows={3} className="field mt-2 resize-y" placeholder="What is this project investigating?" />
          </label>
          <p className="mt-1 text-right text-xs text-slate-500">{description.length}/2000</p>
          <ErrorMessage message={formError} className="mt-3" />
          <div className="mt-4 flex gap-2">
            <button disabled={saving} className={buttonPrimary}>{saving ? "Creating..." : "Create project"}</button>
            <button type="button" onClick={() => { setShowForm(false); setFormError(""); }} className="rounded-xl px-4 py-2.5 text-sm font-medium text-slate-700 hover:bg-paper">
              Cancel
            </button>
          </div>
        </form>
      )}

      <SuccessMessage message={notice} className="mt-6" />
      <ErrorMessage message={loadError} className="mt-6" />

      <div className="mt-6">
        {loading ? (
          <LoadingMessage label="Loading projects..." />
        ) : !loadError && projects.length === 0 ? (
          <EmptyState title="No projects yet" body="Create a project to organize papers and notes for a research question.">
            {!showForm && <button type="button" onClick={() => setShowForm(true)} className={buttonPrimary}>Create your first project</button>}
          </EmptyState>
        ) : (
          <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {projects.map((project) => (
              <li key={project.id}>
                <Link href={`/projects/${project.id}`} className="flex h-full flex-col rounded-2xl border border-line bg-white shadow-card p-5 transition hover:border-moss hover:shadow-sm focus:outline-none focus:ring-2 focus:ring-moss/30">
                  <h2 className="font-semibold text-ink">{project.name}</h2>
                  <p className="mt-2 line-clamp-3 flex-1 text-sm text-slate-600">{project.description || <span className="text-slate-400">No description</span>}</p>
                  <div className="mt-4 flex items-center justify-between text-xs text-slate-500">
                    <span className="rounded-full bg-moss/10 px-2.5 py-0.5 font-medium text-moss">
                      {project.document_count} {project.document_count === 1 ? "paper" : "papers"}
                    </span>
                    <span>Updated {formatDate(project.updated_at)}</span>
                  </div>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
