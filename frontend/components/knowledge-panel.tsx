"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { buttonSecondary, ErrorMessage, LoadingMessage, SuccessMessage } from "@/components/ui";
import { errorMessage, getDocumentKnowledge, rebuildKnowledge, type KnowledgeGraph, type ResearchDocument } from "@/lib/api";

const TYPE_LABELS: Record<string, string> = {
  finding: "Findings",
  method: "Methods",
  dataset: "Datasets",
  variable: "Variables",
  condition: "Conditions",
  limitation: "Limitations",
  topic: "Topics",
  research_question: "Research questions",
  hypothesis: "Hypotheses",
};

export function PipelineProgress({ doc }: { doc: ResearchDocument }) {
  const stage = doc.processing_stage;
  const warnings = doc.extraction_quality?.warnings ?? [];
  return (
    <div className="space-y-1 text-sm text-slate-600" aria-live="polite">
      {stage && (
        <p role="status">
          {stage === "queued" && "Waiting for a free processing slot…"}
          {stage === "extracting" && "Extracting text, sections and passages…"}
          {stage === "embedding" &&
            `Building semantic index${doc.embedding_total ? ` (${doc.embedding_done ?? 0} of ${doc.embedding_total} passages)` : "…"}`}
          {stage === "knowledge" && "Extracting findings, methods and limitations…"}
        </p>
      )}
      {warnings.map((w) => (
        <p key={w} className="text-amber-800">Extraction note: {w}</p>
      ))}
    </div>
  );
}

/** Quote-verified knowledge graph for one paper: every relation links to its page and exact quote. */
export function KnowledgePanel({ doc, aiReady, onStarted }: { doc: ResearchDocument; aiReady: boolean; onStarted: (d: ResearchDocument) => void }) {
  const [graph, setGraph] = useState<KnowledgeGraph | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      setGraph(await getDocumentKnowledge(doc.id));
      setError("");
    } catch (cause) {
      setError(errorMessage(cause, "Could not load the knowledge graph."));
    } finally {
      setLoading(false);
    }
  }, [doc.id]);

  useEffect(() => {
    void load();
  }, [load, doc.knowledge_status]);

  async function onRebuild() {
    setError("");
    setNotice("");
    try {
      onStarted(await rebuildKnowledge(doc.id));
      setNotice("Knowledge extraction started.");
    } catch (cause) {
      setError(errorMessage(cause, "Could not start knowledge extraction."));
    }
  }

  const entities = graph?.entities ?? [];
  const byId = new Map(entities.map((e) => [e.id, e]));
  const groups = Object.keys(TYPE_LABELS)
    .map((type) => ({ type, items: entities.filter((e) => e.type === type) }))
    .filter((g) => g.items.length);
  const evidenceFor = (entityId: string) => (graph?.relations ?? []).filter((r) => r.target === entityId && r.quote);
  const crossLinks = (graph?.relations ?? []).filter((r) => r.method === "heuristic" || r.method === "llm-checked");
  const busy = doc.knowledge_status === "pending";

  return (
    <section aria-labelledby="knowledge-heading" className="rounded-2xl border border-line bg-white shadow-card p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="knowledge-heading" className="text-lg font-semibold text-ink">Structured knowledge</h2>
        {aiReady && doc.processing_status === "ready" && (
          <button type="button" className={buttonSecondary} disabled={busy} onClick={() => void onRebuild()}>
            {busy ? "Extracting…" : entities.length > 1 ? "Rebuild" : "Extract knowledge"}
          </button>
        )}
      </div>
      <p className="mt-1 text-xs text-slate-500">
        AI-proposed entities are kept only when their supporting quote appears word-for-word in the paper.
      </p>
      <div className="mt-3 space-y-3">
        {loading && <LoadingMessage label="Loading knowledge…" />}
        <ErrorMessage message={error} />
        <SuccessMessage message={notice} />
        {doc.knowledge_status === "failed" && doc.knowledge_error && (
          <p role="alert" className="rounded-xl bg-amber-50 p-3 text-sm text-amber-900">Knowledge extraction failed: {doc.knowledge_error}</p>
        )}
        {!loading && !error && groups.length === 0 && (
          <p className="text-sm text-slate-500">
            {doc.knowledge_status === "disabled" || !aiReady
              ? "Knowledge extraction needs AI to be configured."
              : busy
                ? "Extracting…"
                : "No verified findings, methods or limitations yet."}
          </p>
        )}
        {groups.map((g) => (
          <div key={g.type}>
            <h3 className="text-sm font-semibold text-ink">{TYPE_LABELS[g.type]}</h3>
            <ul className="mt-1 space-y-2">
              {g.items.map((e) => {
                const ev = evidenceFor(e.id)[0];
                const direction = typeof e.attributes?.direction === "string" && e.attributes.direction !== "none" ? e.attributes.direction : null;
                return (
                  <li key={e.id} className="text-sm text-slate-800">
                    {e.name}
                    {direction && <span className="ml-2 rounded bg-paper px-1.5 text-xs text-slate-600">{direction}</span>}
                    {ev && (
                      <span className="mt-0.5 block text-xs text-slate-500">
                        “{ev.quote}” —{" "}
                        <Link className="text-moss hover:underline" href={`/documents/${doc.id}/view?page=${ev.page_start}&quote=${encodeURIComponent(ev.quote ?? "")}`}>
                          p. {ev.page_start}
                          {ev.page_end && ev.page_end !== ev.page_start ? `–${ev.page_end}` : ""}
                        </Link>
                      </span>
                    )}
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
        {crossLinks.length > 0 && (
          <div>
            <h3 className="text-sm font-semibold text-ink">Links to other papers (heuristic)</h3>
            <ul className="mt-1 space-y-1 text-sm">
              {crossLinks.map((r) => (
                <li key={r.id} className={r.type === "contradicts" ? "text-rose-800" : "text-slate-700"}>
                  “{byId.get(r.source)?.name ?? byId.get(r.target)?.name}” {r.type === "contradicts" ? "may contradict" : "agrees with"} a finding in another paper in your library
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </section>
  );
}
