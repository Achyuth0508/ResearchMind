"use client";

import { useEffect, useState } from "react";

import { AINotice, useAIStatus } from "@/components/ai";
import { SearchPanel } from "@/components/research";
import { ResearchChat } from "@/components/research-chat";
import { ErrorMessage } from "@/components/ui";
import { errorMessage, listProjects, Project } from "@/lib/api";

export default function ResearchPage() {
  const ai = useAIStatus();
  const [projects, setProjects] = useState<Project[]>([]);
  const [scope, setScope] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    listProjects()
      .then(setProjects)
      .catch((cause) => setError(errorMessage(cause, "Could not load projects.")));
  }, []);

  const projectId = scope || undefined;
  const scopeLabel = projectId ? `project “${projects.find((p) => p.id === projectId)?.name ?? ""}”` : "your whole library";

  return (
    <div>
      <p className="text-sm font-semibold uppercase tracking-wider text-moss">Research workspace</p>
      <h1 className="mt-2 text-3xl font-bold text-ink">Ask your library</h1>
      <p className="mt-2 text-slate-600">Ask questions across your papers. Every answer cites its sources, and your past conversations are saved on the left.</p>

      <div className="mt-6 flex flex-col gap-3 rounded-2xl border border-line bg-white shadow-card p-4 sm:flex-row sm:items-center">
        <label htmlFor="scope" className="text-sm font-medium text-ink">Scope</label>
        <select id="scope" value={scope} onChange={(event) => setScope(event.target.value)} className="field py-2 sm:max-w-sm">
          <option value="">All library papers</option>
          {projects.map((project) => (
            <option key={project.id} value={project.id}>Project: {project.name} ({project.document_count})</option>
          ))}
        </select>
        {ai.status && (
          <span className="text-xs text-slate-500 sm:ml-auto">
            {ai.status.llm_configured ? `Model: ${ai.status.chat_model ?? "configured"}` : "AI not configured"}
          </span>
        )}
      </div>
      <ErrorMessage message={error} className="mt-3" />

      <div className="mt-6"><AINotice status={ai.status} error={ai.error} /></div>
      <div className="mt-6">
        <ResearchChat key={`c-${scope}`} projectId={projectId} disabled={!ai.llmReady} scopeLabel={scopeLabel} />
      </div>

      <section className="mt-10 rounded-2xl border border-line bg-white shadow-card p-5 sm:p-6" aria-labelledby="search-heading">
        <h2 id="search-heading" className="text-xl font-semibold text-ink">Search passages</h2>
        <p className="mb-4 mt-1 text-sm text-slate-500">Find exact passages without asking the AI. Uses meaning-based search when embeddings are available, keyword search otherwise.</p>
        <SearchPanel key={`s-${scope}`} projectId={projectId} />
      </section>
    </div>
  );
}
