"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";

import { buttonPrimary, buttonSecondary, ErrorMessage, LoadingMessage, SuccessMessage } from "@/components/ui";
import { errorMessage, ExternalPaper, importLiterature, listProjects, Project, searchLiterature } from "@/lib/api";

const SOURCE_LABEL: Record<string, string> = { openalex: "OpenAlex", semantic_scholar: "Semantic Scholar" };

export default function DiscoverPage() {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<ExternalPaper[] | null>(null);
  const [notes, setNotes] = useState<string[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState("");
  const [busy, setBusy] = useState(false);
  const [importing, setImporting] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [expanded, setExpanded] = useState<string | null>(null);

  useEffect(() => {
    listProjects().then(setProjects).catch(() => setProjects([]));
  }, []);

  async function onSearch(event: FormEvent) {
    event.preventDefault();
    const q = query.trim();
    if (q.length < 3) {
      setError("Enter at least 3 characters.");
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const response = await searchLiterature(q);
      setResults(response.results);
      setNotes(response.notes);
    } catch (cause) {
      setError(errorMessage(cause, "Literature search failed."));
    } finally {
      setBusy(false);
    }
  }

  async function onImport(paper: ExternalPaper) {
    setImporting(paper.external_id);
    setError("");
    setNotice("");
    try {
      const result = await importLiterature(paper, projectId || undefined);
      setNotice(`${result.note} “${paper.title}” is being processed in your library.`);
      setResults((rows) => rows?.map((r) => (r.external_id === paper.external_id ? { ...r, already_imported_document_id: result.document.id } : r)) ?? null);
    } catch (cause) {
      setError(errorMessage(cause, "Could not import this paper."));
    } finally {
      setImporting(null);
    }
  }

  return (
    <div>
      <p className="text-sm font-semibold uppercase tracking-wider text-moss">Research mode</p>
      <h1 className="mt-2 text-3xl font-bold text-ink">Discover literature</h1>
      <p className="mt-2 text-slate-600">
        Search OpenAlex and Semantic Scholar, then import papers into your library. Open-access PDFs are imported as full
        text; otherwise only the abstract is imported and labelled as such.
      </p>

      <form onSubmit={(e) => void onSearch(e)} className="mt-6 flex flex-col gap-3 rounded-2xl border border-line bg-white shadow-card p-4 sm:flex-row" role="search">
        <label htmlFor="lit-query" className="sr-only">Search query</label>
        <input id="lit-query" value={query} onChange={(e) => setQuery(e.target.value)} maxLength={300}
          placeholder="e.g. sleep deprivation working memory adolescents" className="field flex-1" />
        <label htmlFor="lit-project" className="sr-only">Import into project</label>
        <select id="lit-project" value={projectId} onChange={(e) => setProjectId(e.target.value)} className="field py-2 sm:max-w-xs">
          <option value="">Import to library only</option>
          {projects.map((p) => <option key={p.id} value={p.id}>Import into: {p.name}</option>)}
        </select>
        <button type="submit" className={buttonPrimary} disabled={busy}>{busy ? "Searching…" : "Search"}</button>
      </form>

      <div className="mt-4 space-y-2">
        <ErrorMessage message={error} />
        <SuccessMessage message={notice} />
        {notes.map((n) => <p key={n} className="text-sm text-amber-800">{n}</p>)}
      </div>

      {busy && <div className="mt-6"><LoadingMessage label="Searching external catalogues…" /></div>}
      {!busy && results && results.length === 0 && <p className="mt-6 text-sm text-slate-500">No papers matched this search.</p>}
      {!busy && results && results.length > 0 && (
        <ol className="mt-6 space-y-3">
          {results.map((p) => (
            <li key={p.external_id} className="rounded-2xl border border-line bg-white shadow-card p-5">
              <h2 className="font-semibold text-ink">{p.title}</h2>
              <p className="mt-1 text-sm text-slate-600">
                {p.authors.slice(0, 6).join(", ")}{p.authors.length > 6 ? " et al." : ""}
                {p.year ? ` · ${p.year}` : ""}{p.venue ? ` · ${p.venue}` : ""}
              </p>
              <div className="mt-2 flex flex-wrap gap-2 text-xs">
                <span className={`rounded px-2 py-0.5 ${p.pdf_url ? "bg-emerald-50 text-emerald-800" : "bg-amber-50 text-amber-900"}`}>
                  {p.pdf_url ? "Open-access PDF listed" : "Abstract only"}
                </span>
                {p.found_in.map((s) => <span key={s} className="rounded bg-paper px-2 py-0.5 text-slate-600">{SOURCE_LABEL[s] ?? s}</span>)}
                {p.cited_by_count != null && <span className="text-slate-500">{p.cited_by_count} citations</span>}
                {p.doi && <a className="text-moss hover:underline" href={`https://doi.org/${encodeURI(p.doi)}`} target="_blank" rel="noopener noreferrer">doi:{p.doi}</a>}
              </div>
              {p.abstract && (
                <p className="mt-3 text-sm leading-relaxed text-slate-700">
                  {expanded === p.external_id || p.abstract.length < 400 ? p.abstract : `${p.abstract.slice(0, 400)}…`}
                  {p.abstract.length >= 400 && (
                    <button type="button" className="ml-1 font-medium text-moss hover:underline"
                      onClick={() => setExpanded(expanded === p.external_id ? null : p.external_id)}>
                      {expanded === p.external_id ? "Less" : "More"}
                    </button>
                  )}
                </p>
              )}
              <div className="mt-3">
                {p.already_imported_document_id ? (
                  <Link href={`/documents/${p.already_imported_document_id}`} className={buttonSecondary}>In your library — open</Link>
                ) : (
                  <button type="button" className={buttonSecondary} disabled={importing !== null || (!p.abstract && !p.pdf_url)}
                    onClick={() => void onImport(p)}>
                    {importing === p.external_id ? "Importing…" : !p.abstract && !p.pdf_url ? "Nothing to import" : "Import"}
                  </button>
                )}
              </div>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
