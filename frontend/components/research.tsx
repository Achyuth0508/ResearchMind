"use client";

import Link from "next/link";
import { FormEvent, ReactNode, useState } from "react";

import { pageLabel } from "@/components/ai";
import { buttonPrimary, EmptyState, ErrorMessage } from "@/components/ui";
import { errorMessage, SearchResponse, searchLibrary } from "@/lib/api";

function escapeRegExp(value: string) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** Highlights query terms as <mark> React nodes (no HTML injection). */
export function Highlight({ text, query }: { text: string; query: string }) {
  const terms = Array.from(new Set(query.toLowerCase().split(/\s+/).filter((term) => term.length >= 2))).slice(0, 12);
  if (!terms.length) return <>{text}</>;
  const pattern = new RegExp(`(${terms.map(escapeRegExp).join("|")})`, "gi");
  const parts = text.split(pattern);
  const nodes: ReactNode[] = parts.map((part, n) =>
    n % 2 === 1 ? <mark key={n} className="rounded bg-amber-100 px-0.5 text-ink">{part}</mark> : part,
  );
  return <>{nodes}</>;
}

const modeStyles: Record<string, string> = {
  semantic: "bg-moss text-white",
  hybrid: "bg-moss/15 text-moss",
  keyword: "bg-slate-100 text-slate-700",
};

export function SearchPanel({ projectId, label = "Search passages" }: { projectId?: string; label?: string }) {
  const [query, setQuery] = useState("");
  const [submitted, setSubmitted] = useState("");
  const [response, setResponse] = useState<SearchResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const trimmed = query.trim();
    setError("");
    if (trimmed.length < 2) return setError("Enter at least 2 characters to search.");
    if (trimmed.length > 500) return setError("Search queries can be at most 500 characters.");
    setBusy(true);
    try {
      setResponse(await searchLibrary({ query: trimmed, project_id: projectId, limit: 15 }));
      setSubmitted(trimmed);
    } catch (cause) {
      setError(errorMessage(cause, "Search failed."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label={label}>
      <form method="post" onSubmit={onSubmit} className="flex flex-col gap-2 sm:flex-row" role="search">
        <label htmlFor={`search-${projectId ?? "all"}`} className="sr-only">{label}</label>
        <input
          id={`search-${projectId ?? "all"}`}
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          maxLength={500}
          placeholder="e.g. effect of sample size on transformer fine-tuning"
          className="field"
        />
        <button disabled={busy} className={`${buttonPrimary} shrink-0`}>{busy ? "Searching…" : "Search"}</button>
      </form>
      <div aria-live="polite" className="mt-4">
        {busy && <p role="status" className="text-sm text-slate-500">Searching your papers…</p>}
        <ErrorMessage message={error} />
        {response && !busy && (
          <>
            <p role="status" className="flex flex-wrap items-center gap-2 text-sm text-slate-600">
              <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold capitalize ${modeStyles[response.mode] ?? modeStyles.keyword}`}>{response.mode} search</span>
              {response.results.length} result{response.results.length === 1 ? "" : "s"} for “{submitted}”
            </p>
            {response.mode === "keyword" && (
              <p className="mt-2 text-xs text-slate-500">Keyword matching only — semantic search needs AI embeddings to be configured and papers indexed.</p>
            )}
            {response.results.length === 0 ? (
              <div className="mt-4"><EmptyState title="No matching passages" body="Try different wording, or make sure your papers have finished processing." /></div>
            ) : (
              <ol className="mt-4 space-y-3">
                {response.results.map((result) => (
                  <li key={result.chunk_id} className="rounded-xl border border-line bg-white p-4">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0">
                        <Link href={`/documents/${result.document_id}`} className="font-semibold text-ink hover:text-moss hover:underline">
                          {result.document_title || result.filename}
                        </Link>
                        <p className="mt-0.5 text-xs text-slate-500">
                          {result.heading || result.section_kind.replace(/_/g, " ")} · {pageLabel(result.page_start, result.page_end)}
                        </p>
                      </div>
                      <span className="shrink-0 rounded-md bg-paper px-2 py-0.5 text-xs tabular-nums text-slate-600" title="Relevance score">
                        score {result.score.toFixed(3)}
                      </span>
                    </div>
                    <p className="mt-2 line-clamp-5 text-sm leading-relaxed text-slate-700">
                      <Highlight text={result.content} query={submitted} />
                    </p>
                  </li>
                ))}
              </ol>
            )}
          </>
        )}
      </div>
    </section>
  );
}
