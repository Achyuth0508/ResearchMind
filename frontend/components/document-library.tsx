"use client";

import Link from "next/link";
import { ChangeEvent, FormEvent, useEffect, useMemo, useState } from "react";

import { documentTitle, EmbeddingBadge, ProcessingBadge, useAIStatus } from "@/components/ai";
import { NotesPanel } from "@/components/notes-panel";
import { ConfirmButton, EmptyState, ErrorMessage, formatDate, LoadingMessage, openDocument, prettySize, SuccessMessage } from "@/components/ui";
import {
  createTag,
  deleteDocument,
  errorMessage,
  isProcessing,
  listDocuments,
  listTags,
  reindexLibrary,
  reprocessDocument,
  ResearchDocument,
  setDocumentTags,
  Tag,
  uploadDocument,
} from "@/lib/api";

export function TagEditor({
  document,
  tags,
  onTagsChange,
  onTagCreated,
}: {
  document: ResearchDocument;
  tags: Tag[];
  onTagsChange: (tags: Tag[]) => void;
  onTagCreated: (tag: Tag) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [name, setName] = useState("");
  const assigned = new Set((document.tags || []).map((tag) => tag.id));

  async function save(ids: string[]) {
    setBusy(true);
    setError("");
    try {
      onTagsChange(await setDocumentTags(document.id, ids));
    } catch (cause) {
      setError(errorMessage(cause, "Could not update tags."));
    } finally {
      setBusy(false);
    }
  }

  async function onCreate(event: FormEvent) {
    event.preventDefault();
    const trimmed = name.trim();
    setError("");
    if (!trimmed) return setError("Enter a tag name.");
    if (trimmed.length > 50) return setError("Tag names can be at most 50 characters.");
    const existing = tags.find((tag) => tag.name.toLowerCase() === trimmed.toLowerCase());
    setBusy(true);
    try {
      const tag = existing ?? (await createTag(trimmed));
      if (!existing) onTagCreated(tag);
      setName("");
      setBusy(false);
      if (!assigned.has(tag.id)) await save([...Array.from(assigned), tag.id]);
    } catch (cause) {
      setError(errorMessage(cause, "Could not create tag."));
      setBusy(false);
    }
  }

  return (
    <div>
      <h3 className="text-sm font-semibold text-ink">Tags</h3>
      {tags.length === 0 ? (
        <p className="mt-2 text-sm text-slate-500">No tags yet. Create your first one below.</p>
      ) : (
        <div className="mt-2 flex flex-wrap gap-2" role="group" aria-label={`Tags for ${document.filename}`}>
          {tags.map((tag) => {
            const on = assigned.has(tag.id);
            return (
              <button
                key={tag.id}
                type="button"
                disabled={busy}
                aria-pressed={on}
                onClick={() => void save(on ? Array.from(assigned).filter((id) => id !== tag.id) : [...Array.from(assigned), tag.id])}
                className={`rounded-full border px-3 py-1 text-xs font-medium disabled:opacity-60 ${
                  on ? "border-moss bg-moss text-white" : "border-line bg-white text-slate-700 hover:border-moss"
                }`}
              >
                {on ? "✓ " : "+ "}{tag.name}
              </button>
            );
          })}
        </div>
      )}
      <form method="post" onSubmit={onCreate} className="mt-3 flex max-w-sm gap-2">
        <label htmlFor={`new-tag-${document.id}`} className="sr-only">New tag name</label>
        <input id={`new-tag-${document.id}`} value={name} onChange={(event) => setName(event.target.value)} maxLength={50} placeholder="New tag" className="field py-2 text-sm" />
        <button disabled={busy} className="shrink-0 rounded-lg border border-line bg-white px-3 py-2 text-sm font-medium hover:bg-paper disabled:opacity-60">
          {busy ? "Saving..." : "Add tag"}
        </button>
      </form>
      <ErrorMessage message={error} className="mt-2" />
    </div>
  );
}

export function DocumentLibrary({ compact = false }: { compact?: boolean }) {
  const [documents, setDocuments] = useState<ResearchDocument[]>([]);
  const [tags, setTags] = useState<Tag[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [search, setSearch] = useState("");
  const [tagFilter, setTagFilter] = useState("");
  const [expanded, setExpanded] = useState<string | null>(null);
  const ai = useAIStatus();
  const unindexed = documents.filter((d) => d.processing_status === "ready" && (d.embedding_status === "disabled" || d.embedding_status === "failed" || d.embedding_status === "none")).length;

  async function onIndexAll() {
    setError("");
    setNotice("");
    try {
      const result = await reindexLibrary();
      setNotice(result.queued ? `Indexing ${result.queued} paper${result.queued === 1 ? "" : "s"} for semantic search…` : "All papers are already indexed.");
      await refresh();
    } catch (cause) {
      setError(errorMessage(cause, "Could not start indexing."));
    }
  }

  async function refresh() {
    setError("");
    try {
      const [docs, allTags] = await Promise.all([listDocuments(), compact ? Promise.resolve([] as Tag[]) : listTags()]);
      setDocuments(docs);
      setTags(allTags);
    } catch (cause) {
      setError(errorMessage(cause, "Could not load documents."));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const anyProcessing = documents.some((d) => isProcessing(d) || d.embedding_status === "pending");
  useEffect(() => {
    if (!anyProcessing) return;
    const timer = window.setInterval(async () => {
      try {
        const docs = await listDocuments();
        setDocuments((current) => {
          const tagsById = new Map(current.map((doc) => [doc.id, doc.tags]));
          return docs.map((doc) => ({ ...doc, tags: doc.tags ?? tagsById.get(doc.id) ?? [] }));
        });
      } catch {
        // Transient polling errors are ignored; the next tick retries.
      }
    }, 2500);
    return () => window.clearInterval(timer);
  }, [anyProcessing]);

  async function onReprocess(document: ResearchDocument) {
    setError("");
    setNotice("");
    try {
      const updated = await reprocessDocument(document.id);
      setDocuments((current) => current.map((item) => (item.id === document.id ? { ...item, ...updated, tags: item.tags } : item)));
      setNotice(`Reprocessing "${document.filename}"…`);
    } catch (cause) {
      setError(errorMessage(cause, "Could not start reprocessing."));
    }
  }

  async function onUpload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    setError("");
    setNotice("");
    setBusy(true);
    try {
      if (file.type !== "application/pdf" || !file.name.toLowerCase().endsWith(".pdf")) {
        throw new Error("Choose a PDF file.");
      }
      if (file.size > 20 * 1024 * 1024) throw new Error("PDFs can be at most 20 MB.");
      await uploadDocument(file);
      setNotice("PDF uploaded. Extracting text and structure in the background…");
      await refresh();
    } catch (cause) {
      setError(errorMessage(cause, "Upload failed."));
    } finally {
      setBusy(false);
      event.target.value = "";
    }
  }

  async function onDownload(document: ResearchDocument) {
    setError("");
    const message = await openDocument(document.id);
    if (message) setError(message);
  }

  async function onDelete(document: ResearchDocument) {
    setError("");
    setNotice("");
    try {
      await deleteDocument(document.id);
      setDocuments((current) => current.filter((item) => item.id !== document.id));
      setNotice(`"${document.filename}" deleted.`);
    } catch (cause) {
      setError(errorMessage(cause, "Could not delete document."));
    }
  }

  const filtered = useMemo(() => {
    const term = search.trim().toLowerCase();
    return documents.filter(
      (document) =>
        (!term || document.filename.toLowerCase().includes(term) || (document.title || "").toLowerCase().includes(term) || (document.authors || "").toLowerCase().includes(term)) &&
        (!tagFilter || (document.tags || []).some((tag) => tag.id === tagFilter)),
    );
  }, [documents, search, tagFilter]);

  const visibleDocuments = compact ? documents.slice(0, 5) : filtered;
  const filtering = !compact && (search.trim() !== "" || tagFilter !== "");

  return (
    <section>
      {!compact && (
        <label className="flex cursor-pointer flex-col items-center rounded-2xl border-2 border-dashed border-line bg-white px-6 py-10 text-center hover:border-moss focus-within:border-moss">
          <span className="text-lg font-semibold text-ink">{busy ? "Uploading PDF..." : "Add a research paper"}</span>
          <span className="mt-2 text-sm text-slate-500">PDF only · up to 20 MB</span>
          <input type="file" accept="application/pdf,.pdf" disabled={busy} onChange={onUpload} className="sr-only" aria-label="Upload a PDF" />
        </label>
      )}
      {!compact && ai.embeddingsReady && unindexed > 0 && (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-white p-4 text-sm">
          <span>{unindexed} paper{unindexed === 1 ? " is" : "s are"} not yet indexed for semantic search.</span>
          <button type="button" onClick={() => void onIndexAll()} className="rounded-lg border border-line px-3 py-2 font-medium hover:bg-paper">Index papers</button>
        </div>
      )}
      <ErrorMessage message={error} className="mt-4" />
      <SuccessMessage message={notice} className="mt-4" />
      {!compact && !loading && documents.length > 0 && (
        <div className="mt-6 flex flex-col gap-3 sm:flex-row">
          <label className="flex-1 text-sm font-medium text-ink">
            <span className="sr-only">Search by filename</span>
            <input type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Filter by title, author or filename..." className="field py-2.5" />
          </label>
          <label className="text-sm font-medium text-ink sm:w-56">
            <span className="sr-only">Filter by tag</span>
            <select value={tagFilter} onChange={(event) => setTagFilter(event.target.value)} className="field py-2.5">
              <option value="">All tags</option>
              {tags.map((tag) => (
                <option key={tag.id} value={tag.id}>{tag.name}</option>
              ))}
            </select>
          </label>
        </div>
      )}
      {loading ? (
        <LoadingMessage label="Loading your documents..." />
      ) : visibleDocuments.length === 0 ? (
        <div className="mt-5">
          {filtering ? (
            <EmptyState title="No papers match your filters" body="Try a different search term or tag.">
              <button type="button" onClick={() => { setSearch(""); setTagFilter(""); }} className="text-sm font-semibold text-moss hover:underline">
                Clear filters
              </button>
            </EmptyState>
          ) : (
            <EmptyState title="No documents yet" body={compact ? undefined : "Upload a PDF to start building your library."} />
          )}
        </div>
      ) : (
        <>
          {filtering && <p className="mt-4 text-sm text-slate-500">Showing {visibleDocuments.length} of {documents.length} papers</p>}
          <div className="mt-4 divide-y divide-line overflow-hidden rounded-2xl border border-line bg-white shadow-card">
            {visibleDocuments.map((document) => {
              const open = expanded === document.id;
              return (
                <article key={document.id} className="px-5 py-4">
                  <div className="flex flex-wrap items-center justify-between gap-4">
                    <div className="min-w-0">
                      <h3 className="truncate font-medium text-ink">
                        <Link href={`/documents/${document.id}`} className="hover:text-moss hover:underline focus:outline-none focus:ring-2 focus:ring-moss/30">
                          {documentTitle(document)}
                        </Link>
                      </h3>
                      <p className="mt-1 text-xs text-slate-500">
                        {document.authors && <span>{document.authors}{document.publication_year ? ` (${document.publication_year})` : ""} · </span>}
                        {document.title && <span>{document.filename} · </span>}
                        {prettySize(document.file_size_bytes)} · {formatDate(document.uploaded_at)}
                        {document.page_count ? ` · ${document.page_count} pages` : ""}
                      </p>
                      <div className="mt-2 flex flex-wrap gap-1.5" aria-live="polite">
                        <ProcessingBadge doc={document} />
                        {document.processing_status === "ready" && <EmbeddingBadge doc={document} />}
                      </div>
                      {(document.tags || []).length > 0 && (
                        <ul className="mt-2 flex flex-wrap gap-1.5" aria-label="Tags">
                          {document.tags.map((tag) => (
                            <li key={tag.id} className="rounded-full bg-moss/10 px-2.5 py-0.5 text-xs font-medium text-moss">{tag.name}</li>
                          ))}
                        </ul>
                      )}
                    </div>
                    <div className="flex shrink-0 flex-wrap gap-2">
                      {!compact && (
                        <button
                          type="button"
                          aria-expanded={open}
                          aria-controls={`doc-panel-${document.id}`}
                          onClick={() => setExpanded(open ? null : document.id)}
                          className="rounded-lg border border-line px-3 py-2 text-sm font-medium hover:bg-paper"
                        >
                          {open ? "Close" : "Tags & notes"}
                        </button>
                      )}
                      <button type="button" onClick={() => void onDownload(document)} className="rounded-lg border border-line px-3 py-2 text-sm font-medium hover:bg-paper">
                        View / download
                      </button>
                      {!compact && !isProcessing(document) && (document.processing_status === "failed" || document.processing_status === "unsupported" || document.embedding_status === "failed") && (
                        <button type="button" onClick={() => void onReprocess(document)} className="rounded-lg border border-line px-3 py-2 text-sm font-medium hover:bg-paper">
                          Reprocess
                        </button>
                      )}
                      {!compact && (
                        <ConfirmButton label="Delete" prompt="Delete permanently?" confirmLabel="Delete" onConfirm={() => onDelete(document)} />
                      )}
                    </div>
                  </div>
                  {open && !compact && (
                    <div id={`doc-panel-${document.id}`} className="mt-4 grid gap-6 border-t border-line pt-4 lg:grid-cols-2">
                      <TagEditor
                        document={document}
                        tags={tags}
                        onTagCreated={(tag) => setTags((current) => [...current, tag].sort((a, b) => a.name.localeCompare(b.name)))}
                        onTagsChange={(next) =>
                          setDocuments((current) => current.map((item) => (item.id === document.id ? { ...item, tags: next } : item)))
                        }
                      />
                      <NotesPanel documentId={document.id} title="Paper notes" />
                    </div>
                  )}
                </article>
              );
            })}
          </div>
        </>
      )}
    </section>
  );
}
