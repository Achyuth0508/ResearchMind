"use client";

import { FormEvent, useCallback, useEffect, useRef, useState } from "react";

import { AINotice, CitationList, Markdown, useAIStatus, useElapsed } from "@/components/ai";
import { buttonPrimary, buttonSecondary, ConfirmButton, EmptyState, ErrorMessage, formatDate, LoadingMessage, SuccessMessage } from "@/components/ui";
import { createReport, deleteReport, errorMessage, listReports, Report, ReportKind, updateReport } from "@/lib/api";

export const REPORT_KINDS: { kind: ReportKind; label: string; description: string }[] = [
  { kind: "literature_review", label: "Literature review", description: "Thematic synthesis of the project's papers with citations." },
  { kind: "comparison", label: "Comparison", description: "Side-by-side comparison of aims, methods and findings." },
  { kind: "gap_analysis", label: "Gap analysis", description: "Potential gaps relative to the indexed papers in this project." },
  { kind: "questions_hypotheses", label: "Questions & hypotheses", description: "Candidate research questions and testable hypotheses." },
  { kind: "research_questions", label: "Research questions", description: "Researchable questions, each with why it is worth investigating." },
  { kind: "hypotheses", label: "Hypotheses", description: "Testable hypotheses with variables and evaluation methods (suggestions)." },
  { kind: "experiment_plan", label: "Experiment plan", description: "A proposed study design grounded in the papers' methods." },
  { kind: "summary", label: "Summary", description: "Concise executive summary of the project's papers." },
];

const kindLabel = (kind: ReportKind) => REPORT_KINDS.find((item) => item.kind === kind)?.label ?? kind;

function safeFilename(title: string) {
  return (title.trim().replace(/[^\w\- ]+/g, "").replace(/\s+/g, "-").slice(0, 80) || "report") + ".md";
}

function downloadMarkdown(report: Report) {
  const blob = new Blob([`# ${report.title}\n\n${report.content}\n`], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = safeFilename(report.title);
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function ReportEditor({ report, onSaved, onClose, onDeleted }: { report: Report; onSaved: (r: Report) => void; onClose: () => void; onDeleted: () => void }) {
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(report.title);
  const [content, setContent] = useState(report.content);
  const [preview, setPreview] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function onSave(event: FormEvent) {
    event.preventDefault();
    setError("");
    setNotice("");
    const trimmed = title.trim();
    if (!trimmed) return setError("Title is required.");
    if (trimmed.length > 200) return setError("Titles can be at most 200 characters.");
    if (content.length > 200000) return setError("Reports can be at most 200,000 characters.");
    setSaving(true);
    try {
      const saved = await updateReport(report.id, { title: trimmed, content });
      onSaved(saved);
      setEditing(false);
      setNotice("Report saved.");
    } catch (cause) {
      setError(errorMessage(cause, "Could not save report."));
    } finally {
      setSaving(false);
    }
  }

  async function onDelete() {
    setError("");
    try {
      await deleteReport(report.id);
      onDeleted();
    } catch (cause) {
      setError(errorMessage(cause, "Could not delete report."));
    }
  }

  return (
    <article className="print-area rounded-2xl border border-line bg-white shadow-card p-5 sm:p-6">
      <div className="no-print flex flex-wrap items-center justify-between gap-2">
        <button type="button" onClick={onClose} className="text-sm font-semibold text-moss hover:underline">← All reports</button>
        <div className="flex flex-wrap gap-2">
          {!editing && <button type="button" onClick={() => setEditing(true)} className={buttonSecondary}>Edit</button>}
          <button type="button" onClick={() => downloadMarkdown(report)} className={buttonSecondary}>Download .md</button>
          <button type="button" onClick={() => window.print()} className={buttonSecondary}>Print</button>
          <ConfirmButton label="Delete" prompt="Delete this report?" confirmLabel="Delete" onConfirm={onDelete} />
        </div>
      </div>
      <ErrorMessage message={error} className="no-print mt-3" />
      <SuccessMessage message={notice} className="no-print mt-3" />
      {editing ? (
        <form method="post" onSubmit={onSave} className="mt-4" noValidate>
          <label className="block text-sm font-medium text-ink">
            Title
            <input value={title} onChange={(event) => setTitle(event.target.value)} maxLength={200} className="field mt-2" />
          </label>
          <div className="mt-4 flex items-center gap-2" role="tablist" aria-label="Editor mode">
            <button type="button" role="tab" aria-selected={!preview} onClick={() => setPreview(false)} className={`rounded-lg px-3 py-1.5 text-sm font-medium ${!preview ? "bg-moss/10 text-moss" : "text-slate-600 hover:bg-paper"}`}>Write</button>
            <button type="button" role="tab" aria-selected={preview} onClick={() => setPreview(true)} className={`rounded-lg px-3 py-1.5 text-sm font-medium ${preview ? "bg-moss/10 text-moss" : "text-slate-600 hover:bg-paper"}`}>Preview</button>
            <span className="ml-auto text-xs text-slate-500">{content.length.toLocaleString()} / 200,000</span>
          </div>
          {preview ? (
            <div className="mt-2 min-h-[20rem] rounded-xl border border-line p-4"><Markdown source={content} /></div>
          ) : (
            <>
              <label htmlFor={`report-content-${report.id}`} className="sr-only">Report content (Markdown)</label>
              <textarea id={`report-content-${report.id}`} value={content} onChange={(event) => setContent(event.target.value)} rows={20} className="field mt-2 resize-y font-mono text-sm" />
            </>
          )}
          <div className="mt-4 flex gap-2">
            <button disabled={saving} className={buttonPrimary}>{saving ? "Saving…" : "Save report"}</button>
            <button type="button" onClick={() => { setEditing(false); setTitle(report.title); setContent(report.content); }} className={buttonSecondary}>Cancel</button>
          </div>
        </form>
      ) : (
        <>
          <p className="mt-5 text-xs font-semibold uppercase tracking-wider text-moss">{kindLabel(report.kind)}</p>
          <h3 className="mt-1 text-2xl font-bold text-ink">{report.title}</h3>
          <p className="mt-1 text-xs text-slate-500">Created {formatDate(report.created_at)} · Updated {formatDate(report.updated_at)}</p>
          <div className="mt-5"><Markdown source={report.content} /></div>
          {report.citations.length > 0 && (
            <section className="mt-8" aria-label="Sources">
              <h4 className="text-sm font-semibold uppercase tracking-wider text-slate-500">Sources</h4>
              <CitationList citations={report.citations} idPrefix={`report-${report.id}`} />
            </section>
          )}
        </>
      )}
    </article>
  );
}

export function ProjectReports({ projectId, paperCount }: { projectId: string; paperCount: number }) {
  const ai = useAIStatus();
  const [reports, setReports] = useState<Report[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [kind, setKind] = useState<ReportKind>("literature_review");
  const [title, setTitle] = useState("");
  const [generating, setGenerating] = useState(false);
  const [openId, setOpenId] = useState<string | null>(null);
  const requestToken = useRef(0);
  const elapsed = useElapsed(generating);

  const load = useCallback(async () => {
    setError("");
    try {
      setReports(await listReports(projectId));
    } catch (cause) {
      setError(errorMessage(cause, "Could not load reports."));
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
    return () => {
      requestToken.current += 1; // ignore in-flight generation after unmount
    };
  }, [load]);

  async function onGenerate(event: FormEvent) {
    event.preventDefault();
    setError("");
    setNotice("");
    const trimmed = title.trim();
    if (trimmed.length > 200) return setError("Titles can be at most 200 characters.");
    const token = ++requestToken.current;
    setGenerating(true);
    try {
      const report = await createReport(projectId, { kind, ...(trimmed ? { title: trimmed } : {}) });
      if (token !== requestToken.current) return;
      setReports((current) => [report, ...current.filter((item) => item.id !== report.id)]);
      setTitle("");
      setNotice(`Report “${report.title}” generated.`);
      setOpenId(report.id);
    } catch (cause) {
      if (token === requestToken.current) setError(errorMessage(cause, "Could not generate report."));
    } finally {
      if (token === requestToken.current) setGenerating(false);
    }
  }

  function onStopWaiting() {
    requestToken.current += 1;
    setGenerating(false);
    setNotice("Stopped waiting. If the server finishes the report it will appear here after a refresh.");
    window.setTimeout(() => void load(), 0);
  }

  const open = reports.find((report) => report.id === openId) ?? null;
  if (open) {
    return (
      <ReportEditor
        key={open.id}
        report={open}
        onClose={() => setOpenId(null)}
        onSaved={(saved) => setReports((current) => current.map((item) => (item.id === saved.id ? saved : item)))}
        onDeleted={() => {
          setReports((current) => current.filter((item) => item.id !== open.id));
          setOpenId(null);
          setNotice("Report deleted.");
        }}
      />
    );
  }

  const selectedKind = REPORT_KINDS.find((item) => item.kind === kind);

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-line bg-white shadow-card p-5 sm:p-6" aria-labelledby="generate-heading">
        <h3 id="generate-heading" className="text-lg font-semibold text-ink">Generate a report</h3>
        <div className="mt-3"><AINotice status={ai.status} error={ai.error} /></div>
        <form method="post" onSubmit={onGenerate} className="mt-3">
          <fieldset disabled={generating}>
            <legend className="text-sm font-medium text-ink">Report type</legend>
            <div className="mt-2 grid gap-2 sm:grid-cols-2">
              {REPORT_KINDS.map((item) => (
                <label key={item.kind} className={`flex cursor-pointer gap-3 rounded-xl border p-3 text-sm focus-within:ring-2 focus-within:ring-moss/30 ${kind === item.kind ? "border-moss bg-moss/5" : "border-line hover:bg-paper"}`}>
                  <input type="radio" name="report-kind" value={item.kind} checked={kind === item.kind} onChange={() => setKind(item.kind)} className="mt-0.5 accent-moss" />
                  <span>
                    <span className="block font-medium text-ink">{item.label}</span>
                    <span className="block text-xs text-slate-500">{item.description}</span>
                  </span>
                </label>
              ))}
            </div>
            <label className="mt-4 block text-sm font-medium text-ink">
              Title <span className="font-normal text-slate-500">(optional)</span>
              <input value={title} onChange={(event) => setTitle(event.target.value)} maxLength={200} placeholder={selectedKind?.label} className="field mt-2" />
            </label>
          </fieldset>
          <div className="mt-4 flex flex-wrap items-center gap-3">
            <button disabled={!ai.llmReady || generating || paperCount === 0} className={buttonPrimary}>
              {generating ? "Generating…" : "Generate report"}
            </button>
            {generating && <button type="button" onClick={onStopWaiting} className={buttonSecondary}>Stop waiting</button>}
            <span className="text-xs text-slate-500">Uses all {paperCount} paper{paperCount === 1 ? "" : "s"} in this project. Typically takes 30–90 seconds.</span>
          </div>
          <div aria-live="polite" className="mt-3">
            {generating && (
              <p role="status" className="rounded-xl bg-paper p-3 text-sm text-slate-600">
                Generating {selectedKind?.label.toLowerCase()}… {elapsed}s elapsed. You can keep this tab open while it works.
              </p>
            )}
          </div>
        </form>
      </section>

      <ErrorMessage message={error} />
      <SuccessMessage message={notice} />

      <section aria-labelledby="reports-heading">
        <h3 id="reports-heading" className="text-lg font-semibold text-ink">Saved reports <span className="text-base font-normal text-slate-500">({reports.length})</span></h3>
        {loading ? (
          <LoadingMessage label="Loading reports..." />
        ) : reports.length === 0 ? (
          <div className="mt-3"><EmptyState title="No reports yet" body="Generate your first report above." /></div>
        ) : (
          <ul className="mt-3 divide-y divide-line overflow-hidden rounded-2xl border border-line bg-white shadow-card">
            {reports.map((report) => (
              <li key={report.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
                <div className="min-w-0">
                  <button type="button" onClick={() => setOpenId(report.id)} className="truncate text-left font-medium text-ink hover:text-moss hover:underline">
                    {report.title}
                  </button>
                  <p className="mt-1 text-xs text-slate-500">{kindLabel(report.kind)} · {formatDate(report.created_at)} · {report.citations.length} sources</p>
                </div>
                <div className="flex gap-2">
                  <button type="button" onClick={() => setOpenId(report.id)} className={buttonSecondary}>Open</button>
                  <button type="button" onClick={() => downloadMarkdown(report)} className={buttonSecondary}>Download</button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
