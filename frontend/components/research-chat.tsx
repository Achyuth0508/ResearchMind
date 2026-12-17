"use client";

import { FormEvent, KeyboardEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";

import { AIAnswerView, useElapsed } from "@/components/ai";
import { ConfirmButton, ErrorMessage } from "@/components/ui";
import { AIAnswer, AnswerSummary, askLibrary, Citation, deleteAnswer, errorMessage, getAnswer, listAnswers } from "@/lib/api";

const MAX_QUESTION = 2000;

const STARTERS = [
  "What are the main findings of these papers?",
  "Which methods and datasets do the papers use?",
  "What limitations do the authors report?",
  "Where do the papers agree, and where do they disagree?",
];

const KIND_LABELS: Record<string, string> = {
  ask: "Question",
  summary: "Summary",
  comparison: "Comparison",
  report: "Report",
  experiment: "Experiment plan",
  gaps: "Research gaps",
  questions: "Research questions",
  hypotheses: "Hypotheses",
};

function kindLabel(kind: string) {
  const base = kind.split(/[:_]/)[0];
  return KIND_LABELS[base] ?? kind.replace(/[_:]/g, " ");
}

function relativeTime(value: string) {
  const minutes = Math.round((Date.now() - new Date(value).getTime()) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  if (days < 7) return `${days} d ago`;
  return new Date(value).toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

function groupLabel(value: string) {
  const date = new Date(value);
  const today = new Date();
  const startOfToday = new Date(today.getFullYear(), today.getMonth(), today.getDate()).getTime();
  if (date.getTime() >= startOfToday) return "Today";
  if (date.getTime() >= startOfToday - 86_400_000) return "Yesterday";
  if (date.getTime() >= startOfToday - 6 * 86_400_000) return "Previous 7 days";
  return "Older";
}

type SavedDetail = AIAnswer & { id: string; created_at?: string; evidence?: unknown[] };

/** Saved answers store every source the model saw as `evidence`; rebuild the cited subset as citations. */
export function restoreAnswer(detail: SavedDetail): AIAnswer {
  if (Array.isArray(detail.citations)) return detail;
  const cited = new Set<string>();
  for (const claim of detail.claims ?? []) for (const id of claim.citations ?? []) cited.add(id);
  for (const label of (detail.answer_markdown ?? "").match(/S\d+/g) ?? []) cited.add(label);
  const citations: Citation[] = [];
  for (const raw of detail.evidence ?? []) {
    const e = raw as Record<string, unknown>;
    const id = String(e.id ?? "");
    if (!id || !cited.has(id)) continue;
    const text = String(e.content ?? "").replace(/\s+/g, " ").trim();
    citations.push({
      id,
      chunk_id: String(e.chunk_id ?? ""),
      document_id: String(e.document_id ?? ""),
      document_title: String(e.document_title ?? ""),
      filename: String(e.filename ?? ""),
      page_start: Number(e.page_start ?? 0),
      page_end: Number(e.page_end ?? e.page_start ?? 0),
      quote: text.length > 300 ? `${text.slice(0, 300)}…` : text,
      source_type: e.source_type as Citation["source_type"],
      extraction_method: e.extraction_method as Citation["extraction_method"],
    });
  }
  return { ...detail, citations, evidence_count: detail.evidence?.length };
}

function answerParam() {
  if (typeof window === "undefined") return null;
  return new URLSearchParams(window.location.search).get("answer");
}

function setAnswerParam(id: string | null) {
  const url = new URL(window.location.href);
  if (id) url.searchParams.set("answer", id);
  else url.searchParams.delete("answer");
  window.history.replaceState(window.history.state, "", url);
}

/**
 * Ask workspace: a conversation sidebar of saved, verified answers plus a large question area.
 * Every answer is persisted server-side, so past conversations can be reopened at any time.
 */
export function ResearchChat({ projectId, scopeLabel, disabled }: { projectId?: string; scopeLabel: string; disabled: boolean }) {
  const [items, setItems] = useState<AnswerSummary[] | null>(null);
  const [listError, setListError] = useState("");
  const [filter, setFilter] = useState("");
  const [activeId, setActiveId] = useState<string | null>(null);
  const [answer, setAnswer] = useState<AIAnswer | null>(null);
  const [asked, setAsked] = useState<{ query: string; created_at?: string; kind?: string } | null>(null);
  const [loadingAnswer, setLoadingAnswer] = useState(false);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const elapsed = useElapsed(busy);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const threadRef = useRef<HTMLDivElement>(null);
  const fieldId = `chat-${projectId ?? "all"}`;

  const loadList = useCallback(async () => {
    try {
      setItems(await listAnswers(projectId));
      setListError("");
    } catch (cause) {
      setListError(errorMessage(cause, "Could not load previous conversations."));
    }
  }, [projectId]);

  const open = useCallback(async (id: string) => {
    setActiveId(id);
    setAnswerParam(id);
    setSidebarOpen(false);
    setError("");
    setAnswer(null);
    setLoadingAnswer(true);
    try {
      const detail = (await getAnswer(id)) as SavedDetail;
      setAnswer(restoreAnswer(detail));
      requestAnimationFrame(() => threadRef.current?.scrollIntoView?.({ behavior: "smooth", block: "start" }));
      setAsked({ query: detail.query ?? "", created_at: detail.created_at, kind: detail.kind ?? undefined });
    } catch (cause) {
      setError(errorMessage(cause, "Could not open this conversation."));
      setActiveId(null);
      setAnswerParam(null);
    } finally {
      setLoadingAnswer(false);
    }
  }, []);

  useEffect(() => {
    void loadList();
    const initial = answerParam();
    if (initial) void open(initial);
  }, [loadList, open]);

  function startNew() {
    setActiveId(null);
    setAnswerParam(null);
    setAnswer(null);
    setAsked(null);
    setError("");
    setQuestion("");
    setSidebarOpen(false);
    inputRef.current?.focus();
  }

  async function submit(text: string) {
    const trimmed = text.trim();
    setError("");
    if (trimmed.length < 3) return setError("Questions must be at least 3 characters.");
    if (trimmed.length > MAX_QUESTION) return setError(`Questions can be at most ${MAX_QUESTION} characters.`);
    setBusy(true);
    setAnswer(null);
    setActiveId(null);
    setAsked({ query: trimmed });
    try {
      const result = await askLibrary({ question: trimmed, project_id: projectId });
      setAnswer(result);
      setQuestion("");
      if (result.answer_id) {
        setActiveId(result.answer_id);
        setAnswerParam(result.answer_id);
      }
      void loadList();
    } catch (cause) {
      setError(errorMessage(cause, "Could not answer the question."));
    } finally {
      setBusy(false);
    }
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    void submit(question);
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      if (!disabled && !busy) void submit(question);
    }
  }

  async function onDelete(id: string) {
    try {
      await deleteAnswer(id);
      if (activeId === id) startNew();
      await loadList();
    } catch (cause) {
      setListError(errorMessage(cause, "Could not delete the conversation."));
    }
  }

  const groups = useMemo(() => {
    const needle = filter.trim().toLowerCase();
    const visible = (items ?? []).filter((a) => !needle || a.query.toLowerCase().includes(needle));
    const map = new Map<string, AnswerSummary[]>();
    for (const item of visible) {
      const key = groupLabel(item.created_at);
      map.set(key, [...(map.get(key) ?? []), item]);
    }
    return Array.from(map.entries());
  }, [items, filter]);

  const showWelcome = !answer && !busy && !loadingAnswer && !error;

  const sidebar = (
    <nav aria-label="Previous conversations" className="flex h-full flex-col">
      <button
        type="button"
        onClick={startNew}
        className="flex w-full items-center justify-center gap-2 rounded-xl bg-ink px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-moss"
      >
        <span aria-hidden="true">+</span> New question
      </button>
      <label htmlFor={`${fieldId}-filter`} className="sr-only">Filter previous conversations</label>
      <input
        id={`${fieldId}-filter`}
        type="search"
        value={filter}
        onChange={(event) => setFilter(event.target.value)}
        placeholder="Filter conversations"
        className="field mt-3 py-2 text-sm"
      />
      <div className="mt-4 min-h-0 flex-1 overflow-y-auto pr-1">
        <ErrorMessage message={listError} />
        {items === null && !listError && <p role="status" className="px-2 text-sm text-slate-500">Loading conversations…</p>}
        {items?.length === 0 && <p className="px-2 text-sm text-slate-500">No conversations yet. Your questions and their verified answers are saved here.</p>}
        {items && items.length > 0 && groups.length === 0 && <p className="px-2 text-sm text-slate-500">No conversations match “{filter}”.</p>}
        {groups.map(([label, entries]) => (
          <div key={label} className="mb-4">
            <p className="px-2 text-xs font-semibold uppercase tracking-wider text-slate-400">{label}</p>
            <ul className="mt-1 space-y-0.5">
              {entries.map((a) => {
                const active = a.id === activeId;
                const counts = a.verification_summary?.counts;
                return (
                  <li key={a.id}>
                    <button
                      type="button"
                      onClick={() => void open(a.id)}
                      aria-current={active ? "true" : undefined}
                      className={`w-full rounded-lg px-2.5 py-2 text-left transition ${active ? "bg-moss/10" : "hover:bg-paper"}`}
                    >
                      <span className={`line-clamp-2 text-sm ${active ? "font-semibold text-ink" : "text-slate-700"}`}>{a.query}</span>
                      <span className="mt-0.5 block text-xs text-slate-500">
                        {kindLabel(a.kind)} · {relativeTime(a.created_at)}
                        {counts ? ` · ${counts.supported ?? 0} supported` : ""}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </div>
    </nav>
  );

  return (
    <div className="grid gap-6 lg:grid-cols-[280px_minmax(0,1fr)]">
      <div className="lg:hidden">
        <button
          type="button"
          onClick={() => setSidebarOpen((v) => !v)}
          aria-expanded={sidebarOpen}
          className="w-full rounded-xl border border-line bg-white px-4 py-2.5 text-left text-sm font-medium text-ink shadow-card"
        >
          Previous conversations {items ? `(${items.length})` : ""} <span aria-hidden="true">{sidebarOpen ? "▴" : "▾"}</span>
        </button>
        {sidebarOpen && <div className="mt-2 max-h-96 rounded-2xl border border-line bg-white p-3 shadow-card">{sidebar}</div>}
      </div>
      <aside className="hidden lg:block">
        <div className="sticky top-24 h-[calc(100vh-8rem)] rounded-2xl border border-line bg-white p-3 shadow-card">{sidebar}</div>
      </aside>

      <div className="min-w-0 space-y-6">
        <form
          method="post"
          onSubmit={onSubmit}
          className="rounded-2xl border border-line bg-white p-4 shadow-card transition focus-within:border-moss/50 focus-within:ring-4 focus-within:ring-moss/10 sm:p-5"
        >
          <label htmlFor={fieldId} className="text-sm font-semibold text-ink">Ask about {scopeLabel}</label>
          <textarea
            id={fieldId}
            ref={inputRef}
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={onKeyDown}
            rows={answer || busy ? 2 : 4}
            maxLength={MAX_QUESTION}
            placeholder="For example: How large were the samples, and how was working memory measured?"
            className="mt-2 w-full resize-y border-0 bg-transparent p-0 text-base leading-relaxed text-ink placeholder:text-slate-400 focus:outline-none focus:ring-0"
          />
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3">
            <p className="text-xs text-slate-500">
              {question.length} / {MAX_QUESTION} · <kbd className="font-sans">Ctrl</kbd> + <kbd className="font-sans">Enter</kbd> to send
            </p>
            <button
              disabled={disabled || busy}
              className="rounded-xl bg-ink px-6 py-2.5 text-sm font-semibold text-white transition hover:bg-moss disabled:cursor-not-allowed disabled:opacity-50"
            >
              {busy ? "Thinking…" : "Ask"}
            </button>
          </div>
        </form>

        {showWelcome && (
          <section aria-label="Suggested questions" className="rounded-2xl border border-dashed border-line bg-white/60 p-5">
            <h3 className="text-sm font-semibold text-ink">Not sure where to start?</h3>
            <p className="mt-1 text-sm text-slate-500">Pick a question to fill the box, then edit it if you like. Answers cite the paper and page for each claim.</p>
            <div className="mt-4 grid gap-2 sm:grid-cols-2">
              {STARTERS.map((text) => (
                <button
                  key={text}
                  type="button"
                  onClick={() => {
                    setQuestion(text);
                    inputRef.current?.focus();
                  }}
                  className="flex items-center justify-between gap-3 rounded-xl border border-line bg-white px-4 py-3 text-left text-sm text-ink transition hover:border-moss/50 hover:bg-moss/5"
                >
                  {text}
                  <span aria-hidden="true" className="text-slate-400">›</span>
                </button>
              ))}
            </div>
          </section>
        )}

        <div ref={threadRef} aria-live="polite" className="scroll-mt-24 space-y-4">
          {asked && (busy || answer || loadingAnswer) && (
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
                <p className="text-xs font-semibold uppercase tracking-wider text-moss">
                  {asked.kind ? kindLabel(asked.kind) : "Question"}
                  {asked.created_at ? ` · ${new Date(asked.created_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}` : ""}
                </p>
                <h3 className="mt-1 line-clamp-4 break-words text-lg font-semibold leading-snug text-ink" title={asked.query}>{asked.query}</h3>
              </div>
              {answer && !busy && (
                <div className="flex flex-wrap gap-2">
                  {(!asked.kind || asked.kind === "ask") && <button
                    type="button"
                    onClick={() => {
                      setQuestion(asked.query);
                      inputRef.current?.focus();
                    }}
                    className="rounded-lg border border-line bg-white px-3 py-1.5 text-sm font-medium text-ink transition hover:border-moss/50"
                  >
                    Edit and ask again
                  </button>}
                  {activeId && <ConfirmButton label="Delete" prompt="Delete this conversation?" onConfirm={() => onDelete(activeId)} />}
                </div>
              )}
            </div>
          )}
          {busy && (
            <p role="status" className="rounded-xl bg-white p-4 text-sm text-slate-600 shadow-card">
              Searching your papers, drafting an answer and checking each claim… ({elapsed}s)
            </p>
          )}
          {loadingAnswer && <p role="status" className="text-sm text-slate-500">Opening conversation…</p>}
          {error && <p role="alert" className="rounded-xl bg-red-50 p-3 text-sm text-red-800">{error}</p>}
          {answer && !busy && <AIAnswerView answer={answer} />}
        </div>
      </div>
    </div>
  );
}
