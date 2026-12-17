"use client";

import Link from "next/link";
import { Fragment, ReactNode, useEffect, useId, useState } from "react";

import { openDocument } from "@/components/ui";
import { AIAnswer, Claim, ClaimStatus, AIStatus, Citation, errorMessage, getAIStatus, ResearchDocument } from "@/lib/api";

export const AI_NOT_CONFIGURED =
  "AI features are not configured — add GEMINI_API_KEY to the backend .env and restart the API.";

/** Loads /api/ai/status once per page session (cached module-level promise). */
export function useAIStatus() {
  const [status, setStatus] = useState<AIStatus | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    getAIStatus()
      .then((value) => alive && setStatus(value))
      .catch((cause) => alive && setError(errorMessage(cause, "Could not check AI status.")));
    return () => {
      alive = false;
    };
  }, []);
  return { status, error, llmReady: status?.llm_configured === true, embeddingsReady: status?.embeddings_configured === true, loading: !status && !error };
}

export function AINotice({ status, error }: { status: AIStatus | null; error: string }) {
  if (error) return <p role="alert" className="rounded-xl bg-amber-50 p-3 text-sm text-amber-900">AI status unavailable: {error}</p>;
  if (status && !status.llm_configured) {
    return <p role="note" className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">{AI_NOT_CONFIGURED}</p>;
  }
  return null;
}

/** Live elapsed-seconds counter while `active` is true. */
export function useElapsed(active: boolean) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    if (!active) return;
    setSeconds(0);
    const started = Date.now();
    const timer = window.setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => window.clearInterval(timer);
  }, [active]);
  return seconds;
}

export function pageLabel(start: number, end: number) {
  return start === end || !end ? `p. ${start}` : `pp. ${start}–${end}`;
}

export function documentTitle(doc: Pick<ResearchDocument, "title" | "filename">) {
  return doc.title?.trim() || doc.filename;
}

const badgeBase = "inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium";

export function ProcessingBadge({ doc }: { doc: Pick<ResearchDocument, "processing_status" | "processing_error"> }) {
  switch (doc.processing_status) {
    case "pending":
    case "processing":
      return <span className={`${badgeBase} animate-pulse bg-sky-50 text-sky-800`}>Processing…</span>;
    case "ready":
      return <span className={`${badgeBase} bg-moss/10 text-moss`}>Ready</span>;
    case "failed":
      return (
        <span className={`${badgeBase} bg-red-50 text-red-800`} title={doc.processing_error || undefined}>
          Failed{doc.processing_error ? `: ${doc.processing_error}` : ""}
        </span>
      );
    case "unsupported":
      return <span className={`${badgeBase} bg-amber-50 text-amber-900`} title="No extractable text (likely a scanned PDF)">Scanned / unsupported</span>;
    default:
      return null;
  }
}

export function EmbeddingBadge({ doc }: { doc: Pick<ResearchDocument, "embedding_status"> }) {
  const map: Record<string, [string, string]> = {
    ready: ["AI index ready", "bg-moss/10 text-moss"],
    pending: ["AI indexing…", "bg-sky-50 text-sky-800"],
    failed: ["AI index failed", "bg-red-50 text-red-800"],
    disabled: ["Keyword search only", "bg-slate-100 text-slate-600"],
  };
  const entry = map[doc.embedding_status];
  if (!entry) return null;
  return <span className={`${badgeBase} ${entry[1]}`}>{entry[0]}</span>;
}

// Minimal safe markdown (no dangerouslySetInnerHTML)

type InlineOptions = { onCitation?: (id: string) => void; knownCitations?: Set<string> };

function renderInline(text: string, options: InlineOptions, keyPrefix: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  const pattern = /(\*\*[^*]+\*\*|\*[^*\s][^*]*\*|\[S\d+(?:\s*,\s*S\d+)*\])/g;
  let last = 0;
  let match: RegExpExecArray | null;
  let index = 0;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > last) nodes.push(text.slice(last, match.index));
    const token = match[0];
    const key = `${keyPrefix}-${index++}`;
    if (token.startsWith("**")) {
      nodes.push(<strong key={key}>{renderInline(token.slice(2, -2), options, key)}</strong>);
    } else if (token.startsWith("*")) {
      nodes.push(<em key={key}>{renderInline(token.slice(1, -1), options, key)}</em>);
    } else {
      const ids = token.slice(1, -1).split(",").map((part) => part.trim());
      nodes.push(
        <Fragment key={key}>
          {ids.map((id) =>
            options.onCitation && (!options.knownCitations || options.knownCitations.has(id)) ? (
              <button
                key={id}
                type="button"
                onClick={() => options.onCitation?.(id)}
                className="mx-0.5 inline-flex items-center rounded-md bg-moss/10 px-1.5 py-0 align-baseline text-xs font-semibold text-moss hover:bg-moss hover:text-white focus:outline-none focus:ring-2 focus:ring-moss/40"
                aria-label={`Go to citation ${id}`}
              >
                {id}
              </button>
            ) : (
              <span key={id} className="mx-0.5 rounded-md bg-slate-100 px-1.5 text-xs font-semibold text-slate-600">{id}</span>
            ),
          )}
        </Fragment>,
      );
    }
    last = match.index + token.length;
  }
  if (last < text.length) nodes.push(text.slice(last));
  return nodes;
}

export function Markdown({ source, onCitation, knownCitations }: { source: string } & InlineOptions) {
  const lines = source.replace(/\r\n/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  const options = { onCitation, knownCitations };
  let i = 0;
  let key = 0;
  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();
    if (!trimmed) {
      i++;
      continue;
    }
    const heading = /^(#{1,6})\s+(.*)$/.exec(trimmed);
    if (heading) {
      const level = heading[1].length;
      const content = renderInline(heading[2], options, `h${key}`);
      const k = key++;
      if (level === 1) blocks.push(<h2 key={k} className="mt-5 text-xl font-semibold text-ink first:mt-0">{content}</h2>);
      else if (level === 2) blocks.push(<h3 key={k} className="mt-5 text-lg font-semibold text-ink first:mt-0">{content}</h3>);
      else blocks.push(<h4 key={k} className="mt-4 font-semibold text-ink first:mt-0">{content}</h4>);
      i++;
      continue;
    }
    if (/^[-*+]\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^[-*+]\s+/.test(lines[i].trim())) items.push(lines[i++].trim().replace(/^[-*+]\s+/, ""));
      const k = key++;
      blocks.push(
        <ul key={k} className="mt-3 list-disc space-y-1 pl-6">
          {items.map((item, n) => <li key={n}>{renderInline(item, options, `u${k}-${n}`)}</li>)}
        </ul>,
      );
      continue;
    }
    if (/^\d+[.)]\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^\d+[.)]\s+/.test(lines[i].trim())) items.push(lines[i++].trim().replace(/^\d+[.)]\s+/, ""));
      const k = key++;
      blocks.push(
        <ol key={k} className="mt-3 list-decimal space-y-1 pl-6">
          {items.map((item, n) => <li key={n}>{renderInline(item, options, `o${k}-${n}`)}</li>)}
        </ol>,
      );
      continue;
    }
    const para: string[] = [];
    while (i < lines.length) {
      const t = lines[i].trim();
      if (!t || /^#{1,6}\s/.test(t) || /^[-*+]\s+/.test(t) || /^\d+[.)]\s+/.test(t)) break;
      para.push(t);
      i++;
    }
    const k = key++;
    blocks.push(<p key={k} className="mt-3 leading-relaxed first:mt-0">{renderInline(para.join(" "), options, `p${k}`)}</p>);
  }
  return <div className="text-[15px] text-slate-800">{blocks}</div>;
}

// Answer view

export function answerToMarkdown(answer: AIAnswer) {
  const parts = [answer.answer_markdown.trim()];
  if (answer.citations.length) {
    parts.push("\n## Sources");
    answer.citations.forEach((c) => parts.push(`- [${c.id}] ${c.document_title || c.filename}, ${pageLabel(c.page_start, c.page_end)}: "${c.quote}"`));
  }
  if (answer.limitations.length) {
    parts.push("\n## Limitations");
    answer.limitations.forEach((l) => parts.push(`- ${l}`));
  }
  if (answer.scope_note) parts.push(`\n_${answer.scope_note}_`);
  return parts.join("\n");
}

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [state, setState] = useState("");
  return (
    <span className="inline-flex items-center gap-2">
      <button
        type="button"
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(text);
            setState("Copied");
          } catch {
            setState("Copy failed");
          }
          window.setTimeout(() => setState(""), 2000);
        }}
        className="rounded-lg border border-line bg-white px-3 py-1.5 text-sm font-medium text-ink hover:bg-paper"
      >
        {label}
      </button>
      <span role="status" className="text-xs text-slate-500">{state}</span>
    </span>
  );
}

export function CitationList({ citations, highlighted, idPrefix }: { citations: Citation[]; highlighted?: string | null; idPrefix: string }) {
  const [error, setError] = useState("");
  if (!citations.length) return null;
  return (
    <div>
      <ol className="mt-3 space-y-3">
        {citations.map((c) => (
          <li
            key={c.id}
            id={`${idPrefix}-${c.id}`}
            tabIndex={-1}
            className={`rounded-xl border p-4 transition-colors focus:outline-none ${highlighted === c.id ? "border-moss bg-moss/5 ring-2 ring-moss/30" : "border-line bg-white"}`}
          >
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="text-sm font-semibold text-ink">
                  <span className="mr-2 rounded-md bg-moss/10 px-1.5 py-0.5 text-xs text-moss">{c.id}</span>
                  {c.document_title || c.filename}
                </p>
                <p className="mt-1 text-xs text-slate-500">{c.filename} · {pageLabel(c.page_start, c.page_end)}</p>
              </div>
              <div className="flex shrink-0 gap-2 text-sm">
                <Link href={`/documents/${c.document_id}`} className="font-semibold text-moss hover:underline">Open paper</Link>
                <Link
                  href={`/documents/${c.document_id}/view?page=${c.page_start}&quote=${encodeURIComponent((c.quote || "").slice(0, 200))}`}
                  className="font-semibold text-moss hover:underline"
                >
                  View page {c.page_start}
                </Link>
              </div>
            </div>
            {c.quote && <blockquote className="mt-2 border-l-2 border-line pl-3 text-sm text-slate-700">“{c.quote}”</blockquote>}
          </li>
        ))}
      </ol>
      {error && <p role="alert" className="mt-2 rounded-xl bg-red-50 p-3 text-sm text-red-800">{error}</p>}
    </div>
  );
}

const STATUS_STYLES: Record<ClaimStatus, [string, string]> = {
  supported: ["Verified", "bg-moss text-white"],
  partially_supported: ["Partially supported", "border border-amber-300 bg-amber-50 text-amber-900"],
  unsupported: ["Not supported", "bg-red-600 text-white"],
  contradicted: ["Contradicted", "bg-red-800 text-white"],
  uncertain: ["Unverified", "border border-slate-300 bg-white text-slate-700"],
  not_applicable: ["Interpretation", "border border-sky-300 bg-sky-50 text-sky-900"],
};

const PROPOSAL_STYLE = "border border-violet-300 bg-violet-50 text-violet-900";
const CATEGORY_LABELS: Partial<Record<NonNullable<Claim["category"]>, string>> = {
  proposed_research_question: "Proposed research question",
  proposed_hypothesis: "Proposed hypothesis",
  motivation: "Motivation",
  evidence_based_interpretation: "Interpretation",
  evidence_gap: "Not in the sources",
};

function ClaimBadge({ claim }: { claim: Claim }) {
  const categoryLabel = claim.category ? CATEGORY_LABELS[claim.category] : undefined;
  if (claim.category === "proposed_research_question" || claim.category === "proposed_hypothesis") {
    const grounded = (claim.checks?.motivation as { grounded?: boolean } | undefined)?.grounded;
    return (
      <span className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-semibold ${PROPOSAL_STYLE}`}>
        {categoryLabel}
        {grounded === false ? " · motivation unverified" : grounded ? " · motivation verified" : ""}
      </span>
    );
  }
  if (claim.category === "evidence_gap") {
    return <span className="shrink-0 rounded-full border border-slate-300 bg-white px-2.5 py-0.5 text-xs font-semibold text-slate-700">{categoryLabel}</span>;
  }
  if (claim.category === "motivation" && claim.status && STATUS_STYLES[claim.status]) {
    const [label, style] = STATUS_STYLES[claim.status];
    return <span className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-semibold ${style}`}>Motivation · {label.toLowerCase()}</span>;
  }
  if (claim.checks?.source_inconsistency) {
    return <span className="shrink-0 rounded-full border border-orange-400 bg-orange-50 px-2.5 py-0.5 text-xs font-semibold text-orange-900">Source inconsistency</span>;
  }
  if (!claim.status) {
    return (
      <span className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-semibold ${claim.support === "source" ? "bg-moss text-white" : "border border-amber-300 bg-amber-50 text-amber-900"}`}>
        {claim.support === "source" ? "From sources" : "AI interpretation"}
      </span>
    );
  }
  const [label, style] = STATUS_STYLES[claim.status];
  const text = claim.status === "not_applicable" && claim.type === "hypothesis" ? "Hypothesis (suggestion)" : label;
  return <span className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-semibold ${style}`}>{text}</span>;
}

function VerificationSummary({ answer }: { answer: AIAnswer }) {
  const summary = answer.verification_summary;
  if (!summary?.counts && !answer.provider_model) return null;
  const counts = summary?.counts ?? {};
  return (
    <section aria-label="Verification summary" className="mt-5 rounded-xl border border-line bg-paper p-3 text-xs text-slate-700">
      {summary?.counts && (
        <p>
          <span className="font-semibold">Claim verification ({summary.method === "deterministic+semantic" ? "deterministic checks + second-model review" : "deterministic checks only"}):</span>{" "}
          {counts.supported ?? 0} verified · {counts.partially_supported ?? 0} partial · {counts.unsupported ?? 0} not supported · {counts.contradicted ?? 0} contradicted · {counts.uncertain ?? 0} unverified
        </p>
      )}
      {summary?.categories && (
        <p className="mt-1">
          <span className="font-semibold">Output categories:</span>{" "}
          {summary.categories.source_backed_finding ?? 0} source-backed findings · {summary.categories.evidence_based_interpretation ?? 0} interpretations ·{" "}
          {summary.categories.proposed_research_question ?? 0} proposed questions · {summary.categories.proposed_hypothesis ?? 0} proposed hypotheses ·{" "}
          {summary.categories.unsupported_factual_assertion ?? 0} unsupported assertions
          {!!summary.source_inconsistencies && <> · <span className="font-semibold text-orange-800">{summary.source_inconsistencies} source inconsistenc{summary.source_inconsistencies === 1 ? "y" : "ies"}</span></>}
        </p>
      )}
      {answer.provider_model && (
        <p className="mt-1">
          Generated by <span className="font-semibold">{answer.provider_model}</span>
          {answer.fallback_used && <span className="font-semibold text-amber-800"> (fallback provider — the primary model was unavailable)</span>}
          {answer.verifier_model && <> · reviewed by {answer.verifier_model}</>}
        </p>
      )}
    </section>
  );
}

export function AIAnswerView({ answer }: { answer: AIAnswer }) {
  const idPrefix = `cite-${useId().replace(/:/g, "")}`;
  const [highlighted, setHighlighted] = useState<string | null>(null);
  const known = new Set(answer.citations.map((c) => c.id));

  function goTo(id: string) {
    setHighlighted(id);
    const el = document.getElementById(`${idPrefix}-${id}`);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "center" });
      el.focus({ preventScroll: true });
    }
  }

  return (
    <article className="rounded-2xl border border-line bg-white shadow-card p-5 sm:p-6">
      {!answer.evidence_sufficient && (
        <div role="alert" className="mb-4 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
          <p className="font-semibold">Insufficient evidence</p>
          <p className="mt-1">The indexed papers do not contain enough evidence to fully answer this. Treat the response below with caution.</p>
        </div>
      )}
      <div className="flex flex-wrap items-center justify-between gap-2">
        {answer.scope_note ? <p className="text-xs font-medium uppercase tracking-wider text-slate-500">{answer.scope_note}</p> : <span />}
        <CopyButton text={answerToMarkdown(answer)} label="Copy answer" />
      </div>
      <div className="mt-4">
        <Markdown source={answer.answer_markdown} onCitation={goTo} knownCitations={known} />
      </div>

      <VerificationSummary answer={answer} />

      {answer.claims.length > 0 && (
        <section className="mt-6" aria-label="Claims">
          <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-500">Claims and verification</h3>
          <ul className="mt-3 space-y-2">
            {answer.claims.map((claim, n) => (
              <li key={n} className="flex flex-col gap-2 rounded-xl bg-paper p-3 text-sm sm:flex-row sm:items-start">
                <ClaimBadge claim={claim} />
                <span className="text-slate-800">
                  {claim.text}
                  {claim.reason && <span className="mt-1 block text-xs text-slate-500">{claim.reason}</span>}
                  {claim.citations.map((id) => (
                    <button
                      key={id}
                      type="button"
                      onClick={() => goTo(id)}
                      disabled={!known.has(id)}
                      className="ml-1 rounded-md bg-moss/10 px-1.5 text-xs font-semibold text-moss hover:bg-moss hover:text-white disabled:opacity-50"
                      aria-label={`Go to citation ${id}`}
                    >
                      {id}
                    </button>
                  ))}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {answer.citations.length > 0 ? (
        <section className="mt-6" aria-label="Citations">
          <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-500">Sources</h3>
          <CitationList citations={answer.citations} highlighted={highlighted} idPrefix={idPrefix} />
        </section>
      ) : (
        <p className="mt-6 text-sm text-slate-500">No sources were cited.</p>
      )}

      {!!answer.contradictions?.some((c) => c.kind === "internal") && (
        <section className="mt-6" aria-label="Inconsistencies within a source">
          <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-500">Inconsistencies within a source</h3>
          <p className="mt-1 text-xs text-slate-500">
            The paper states this result differently in different sections (e.g. the abstract or discussion vs. the reported statistics). Rely on the detailed results.
          </p>
          <ul className="mt-2 space-y-2 text-sm">
            {answer.contradictions.filter((c) => c.kind === "internal").map((c, n) => (
              <li key={n} className="rounded-xl border border-orange-200 bg-orange-50 p-3 text-orange-900">
                <span className="font-semibold">Stated:</span> “{c.a}” <span className="font-semibold">Detailed results{c.pages ? ` (${c.pages})` : ""}:</span> “{c.b}”
              </li>
            ))}
          </ul>
        </section>
      )}

      {!!answer.contradictions?.some((c) => c.kind !== "internal") && (
        <section className="mt-6" aria-label="Possible contradictions">
          <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-500">Possible contradictions between papers</h3>
          <p className="mt-1 text-xs text-slate-500">Detected automatically from opposite polarity or direction of effect. Review before relying on them.</p>
          <ul className="mt-2 space-y-2 text-sm">
            {answer.contradictions.filter((c) => c.kind !== "internal").map((c, n) => (
              <li key={n} className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-amber-900">
                <span className="font-semibold">{c.sources.join(" vs ")}</span>: “{c.a}” — “{c.b}”
              </li>
            ))}
          </ul>
        </section>
      )}

      {!!answer.excluded?.papers?.length && (
        <section className="mt-6" aria-label="Excluded papers">
          <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-500">Papers not used as evidence</h3>
          <ul className="mt-2 list-disc space-y-1 pl-6 text-sm text-slate-700">
            {answer.excluded.papers.map((p) => <li key={p.document_id}>{p.document_title} — {p.reason}</li>)}
          </ul>
        </section>
      )}

      {answer.limitations.length > 0 && (
        <section className="mt-6" aria-label="Limitations">
          <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-500">Limitations</h3>
          <ul className="mt-2 list-disc space-y-1 pl-6 text-sm text-slate-700">
            {answer.limitations.map((item, n) => <li key={n}>{item}</li>)}
          </ul>
        </section>
      )}
    </article>
  );
}

/** Runs an AI request with loading/elapsed/error state, rendering the answer. */
export function useAIRequest() {
  const [answer, setAnswer] = useState<AIAnswer | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const elapsed = useElapsed(busy);
  async function run(fn: () => Promise<AIAnswer>, fallback = "The AI request failed.") {
    setBusy(true);
    setError("");
    setAnswer(null); // never show a previous answer next to a new request's result or error
    try {
      setAnswer(await fn());
    } catch (cause) {
      setError(errorMessage(cause, fallback));
    } finally {
      setBusy(false);
    }
  }
  return { answer, busy, error, elapsed, run, setError };
}

export function AIResult({ state, busyLabel }: { state: ReturnType<typeof useAIRequest>; busyLabel: string }) {
  return (
    <div className="mt-4" aria-live="polite">
      {state.busy && (
        <p role="status" className="rounded-xl bg-paper p-3 text-sm text-slate-600">
          {busyLabel} ({state.elapsed}s)
        </p>
      )}
      {state.error && <p role="alert" className="rounded-xl bg-red-50 p-3 text-sm text-red-800">{state.error}</p>}
      {state.answer && !state.busy && <AIAnswerView answer={state.answer} />}
    </div>
  );
}
