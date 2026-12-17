"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { AINotice, AIResult, documentTitle, EmbeddingBadge, pageLabel, ProcessingBadge, useAIRequest, useAIStatus } from "@/components/ai";
import { TagEditor } from "@/components/document-library";
import { KnowledgePanel, PipelineProgress } from "@/components/knowledge-panel";
import { NotesPanel } from "@/components/notes-panel";
import { buttonPrimary, buttonSecondary, ErrorMessage, formatDate, LoadingMessage, openDocument, prettySize, SuccessMessage } from "@/components/ui";
import {
  DocumentDetail,
  errorMessage,
  getDocument,
  getSection,
  isProcessing,
  listTags,
  reindexDocument,
  reprocessDocument,
  SectionDetail,
  SectionSummary,
  summarizeDocument,
  Tag,
} from "@/lib/api";

function SectionItem({ documentId, section }: { documentId: string; section: SectionSummary }) {
  const [open, setOpen] = useState(false);
  const [detail, setDetail] = useState<SectionDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const panelId = `section-${section.id}`;

  async function toggle() {
    const next = !open;
    setOpen(next);
    if (next && !detail && !loading) {
      setLoading(true);
      setError("");
      try {
        setDetail(await getSection(documentId, section.id));
      } catch (cause) {
        setError(errorMessage(cause, "Could not load section."));
      } finally {
        setLoading(false);
      }
    }
  }

  return (
    <li className="py-3">
      <button
        type="button"
        onClick={() => void toggle()}
        aria-expanded={open}
        aria-controls={panelId}
        className="flex w-full items-start justify-between gap-3 rounded-lg text-left focus:outline-none focus:ring-2 focus:ring-moss/30"
      >
        <span className="min-w-0">
          <span className="font-medium text-ink">{section.heading || section.kind.replace(/_/g, " ")}</span>
          <span className="ml-2 text-xs uppercase tracking-wider text-slate-400">{section.kind.replace(/_/g, " ")}</span>
          {!open && section.preview && <span className="mt-1 block truncate text-sm text-slate-500">{section.preview}</span>}
        </span>
        <span className="shrink-0 text-xs text-slate-500">{pageLabel(section.page_start, section.page_end)} {open ? "▲" : "▼"}</span>
      </button>
      {open && (
        <div id={panelId} className="mt-3 rounded-xl bg-paper p-4" aria-live="polite">
          {loading && <p role="status" className="text-sm text-slate-500">Loading section…</p>}
          <ErrorMessage message={error} />
          {detail && <p className="whitespace-pre-wrap text-sm leading-relaxed text-slate-800">{detail.content}</p>}
        </div>
      )}
    </li>
  );
}

export default function DocumentPage() {
  const { id } = useParams<{ id: string }>();
  const [doc, setDoc] = useState<DocumentDetail | null>(null);
  const [tags, setTags] = useState<Tag[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const ai = useAIStatus();
  const summary = useAIRequest();

  const load = useCallback(async () => {
    try {
      const detail = await getDocument(id);
      setDoc(detail);
      setLoadError("");
    } catch (cause) {
      setLoadError(errorMessage(cause, "Could not load paper."));
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    void load();
    listTags().then(setTags).catch(() => setTags([]));
  }, [load]);

  const processing = doc ? isProcessing(doc) : false;
  const polling = processing || doc?.embedding_status === "pending" || doc?.knowledge_status === "pending" || !!doc?.processing_stage;
  useEffect(() => {
    if (!polling) return;
    const timer = window.setInterval(() => void load(), 2500);
    return () => window.clearInterval(timer);
  }, [polling, load]);

  async function onReprocess() {
    if (!doc) return;
    setError("");
    setNotice("");
    try {
      const updated = await reprocessDocument(doc.id);
      setDoc({ ...doc, ...updated, tags: doc.tags });
      setNotice("Reprocessing started.");
    } catch (cause) {
      setError(errorMessage(cause, "Could not start reprocessing."));
    }
  }

  async function onReindex() {
    if (!doc) return;
    setError("");
    setNotice("");
    try {
      const updated = await reindexDocument(doc.id);
      setDoc({ ...doc, ...updated, tags: doc.tags });
      setNotice("Indexing started.");
    } catch (cause) {
      setError(errorMessage(cause, "Could not start indexing."));
    }
  }

  if (loading) return <LoadingMessage label="Loading paper..." />;
  if (loadError || !doc) {
    return (
      <div>
        <ErrorMessage message={loadError || "Paper not found."} />
        <Link href="/documents" className="mt-4 inline-block text-sm font-semibold text-moss hover:underline">← Back to documents</Link>
      </div>
    );
  }

  const canSummarize = ai.llmReady && doc.processing_status === "ready";

  return (
    <div>
      <Link href="/documents" className="text-sm font-semibold text-moss hover:underline">← All documents</Link>

      <header className="mt-4 rounded-2xl border border-line bg-white shadow-card p-6">
        <p className="text-sm font-semibold uppercase tracking-wider text-moss">Paper</p>
        <h1 className="mt-1 break-words text-3xl font-bold leading-tight text-ink">{documentTitle(doc)}</h1>
        {doc.authors && <p className="mt-2 text-slate-700">{doc.authors}</p>}
        <dl className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-sm text-slate-500">
          {doc.publication_year && (<div><dt className="sr-only">Year</dt><dd>{doc.publication_year}</dd></div>)}
          {doc.doi && (
            <div>
              <dt className="sr-only">DOI</dt>
              <dd>
                <a href={`https://doi.org/${encodeURI(doc.doi)}`} target="_blank" rel="noopener noreferrer" className="font-medium text-moss hover:underline">
                  doi:{doc.doi}
                </a>
              </dd>
            </div>
          )}
          {doc.page_count != null && (<div><dt className="sr-only">Pages</dt><dd>{doc.page_count} pages</dd></div>)}
          <div><dt className="sr-only">File</dt><dd>{doc.filename} · {prettySize(doc.file_size_bytes)}</dd></div>
          <div><dt className="sr-only">Uploaded</dt><dd>Uploaded {formatDate(doc.uploaded_at)}</dd></div>
        </dl>
        <div className="mt-4 flex flex-wrap items-center gap-2" aria-live="polite">
          <ProcessingBadge doc={doc} />
          {doc.source_type === "external_abstract" && (
            <span className="rounded-full bg-amber-50 px-2.5 py-0.5 text-xs font-medium text-amber-900">Abstract only — not full text</span>
          )}
          {doc.source_type === "external_full_text" && (
            <span className="rounded-full bg-paper px-2.5 py-0.5 text-xs font-medium text-slate-700">Imported open-access full text</span>
          )}
          {doc.external_url && /^https?:\/\//i.test(doc.external_url) && (
            <a href={doc.external_url} target="_blank" rel="noopener noreferrer" className="text-xs font-medium text-moss hover:underline">Source record</a>
          )}
          {doc.processing_status === "ready" && <EmbeddingBadge doc={doc} />}
          {doc.processing_status === "ready" && <span className="text-xs text-slate-500">{doc.chunk_count} indexed passages</span>}
        </div>
        <div className="mt-5 flex flex-wrap gap-2">
          <button type="button" onClick={async () => setError(await openDocument(doc.id))} className={buttonSecondary}>Open PDF</button>
          <button type="button" onClick={() => void onReprocess()} disabled={processing} className={buttonSecondary}>
            {processing ? "Processing…" : "Reprocess"}
          </button>
          {ai.embeddingsReady && doc.processing_status === "ready" && doc.embedding_status !== "ready" && doc.embedding_status !== "pending" && (
            <button type="button" onClick={() => void onReindex()} className={buttonSecondary}>
              {doc.embedding_status === "failed" ? "Retry indexing" : "Index for semantic search"}
            </button>
          )}
          <button
            type="button"
            disabled={!canSummarize || summary.busy}
            onClick={() => void summary.run(() => summarizeDocument(doc.id), "Could not summarize paper.")}
            className={buttonPrimary}
          >
            {summary.busy ? "Summarizing…" : "Summarize with AI"}
          </button>
        </div>
        <div className="mt-4 space-y-2">
          <PipelineProgress doc={doc} />
          <AINotice status={ai.status} error={ai.error} />
          {ai.llmReady && doc.processing_status !== "ready" && (
            <p className="text-sm text-slate-500">AI summary becomes available once processing finishes successfully.</p>
          )}
          {doc.embedding_status === "failed" && doc.embedding_error && (
            <p role="alert" className="rounded-xl bg-amber-50 p-3 text-sm text-amber-900">Semantic indexing failed: {doc.embedding_error}</p>
          )}
          {!!doc.ocr_page_count && (
            <p className="text-sm text-slate-500">Text on {doc.ocr_page_count} scanned page{doc.ocr_page_count === 1 ? "" : "s"} was recognised with OCR; check quotes against the PDF.</p>
          )}
          <ErrorMessage message={error} />
          <SuccessMessage message={notice} />
        </div>
      </header>

      <AIResult state={summary} busyLabel="Summarizing paper with AI…" />

      <div className="mt-8">
        <KnowledgePanel doc={doc} aiReady={ai.llmReady} onStarted={(updated) => setDoc({ ...doc, ...updated, tags: doc.tags })} />
      </div>

      <div className="mt-8 grid gap-8 lg:grid-cols-5">
        <div className="space-y-8 lg:col-span-3">
          <section aria-labelledby="abstract-heading" className="rounded-2xl border border-line bg-white shadow-card p-6">
            <h2 id="abstract-heading" className="text-lg font-semibold text-ink">Abstract</h2>
            {doc.abstract ? (
              <p className="mt-3 whitespace-pre-wrap leading-relaxed text-slate-800">{doc.abstract}</p>
            ) : (
              <p className="mt-3 text-sm text-slate-500">{processing ? "Extracting…" : "No abstract was detected."}</p>
            )}
          </section>
          <section aria-labelledby="outline-heading" className="rounded-2xl border border-line bg-white shadow-card p-6">
            <h2 id="outline-heading" className="text-lg font-semibold text-ink">
              Outline <span className="text-base font-normal text-slate-500">({doc.sections.length})</span>
            </h2>
            {processing ? (
              <p role="status" className="mt-3 text-sm text-slate-500">Extracting sections… this page updates automatically.</p>
            ) : doc.processing_status === "failed" ? (
              <p role="alert" className="mt-3 rounded-xl bg-red-50 p-3 text-sm text-red-800">Processing failed{doc.processing_error ? `: ${doc.processing_error}` : "."} Try reprocessing.</p>
            ) : doc.processing_status === "unsupported" ? (
              <p className="mt-3 rounded-xl bg-amber-50 p-3 text-sm text-amber-900">{doc.processing_error ?? "No extractable text was found — this looks like a scanned PDF."}</p>
            ) : doc.sections.length === 0 ? (
              <p className="mt-3 text-sm text-slate-500">No sections were detected.</p>
            ) : (
              <ol className="mt-2 divide-y divide-line">
                {doc.sections.map((section) => <SectionItem key={section.id} documentId={doc.id} section={section} />)}
              </ol>
            )}
          </section>
        </div>
        <aside className="space-y-8 lg:col-span-2">
          <section className="rounded-2xl border border-line bg-white shadow-card p-5" aria-label="Tags">
            <TagEditor
              document={doc}
              tags={tags}
              onTagCreated={(tag) => setTags((current) => [...current, tag].sort((a, b) => a.name.localeCompare(b.name)))}
              onTagsChange={(next) => setDoc((current) => (current ? { ...current, tags: next } : current))}
            />
          </section>
          <section className="rounded-2xl border border-line bg-white shadow-card p-5" aria-label="Paper notes">
            <NotesPanel documentId={doc.id} title="Paper notes" />
          </section>
        </aside>
      </div>
    </div>
  );
}
