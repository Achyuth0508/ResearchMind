"use client";

import { FormEvent, useState } from "react";

import { AINotice, AIResult, documentTitle, useAIRequest, useAIStatus } from "@/components/ai";
import { buttonPrimary, EmptyState, ErrorMessage } from "@/components/ui";
import { CompareFocus, comparePapers, findGaps, generateHypotheses, generateQuestions, ResearchDocument } from "@/lib/api";

const card = "rounded-2xl border border-line bg-white shadow-card p-5 sm:p-6";

function ComparePanel({ documents, disabled }: { documents: ResearchDocument[]; disabled: boolean }) {
  const [selected, setSelected] = useState<string[]>([]);
  const [focus, setFocus] = useState<CompareFocus>("overall");
  const [validation, setValidation] = useState("");
  const state = useAIRequest();

  function toggle(id: string) {
    setSelected((current) => (current.includes(id) ? current.filter((item) => item !== id) : [...current, id]));
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    setValidation("");
    if (selected.length < 2) return setValidation("Select at least 2 papers to compare.");
    if (selected.length > 6) return setValidation("You can compare at most 6 papers at once.");
    void state.run(() => comparePapers(selected, focus), "Could not compare papers.");
  }

  if (documents.length < 2) return <EmptyState title="Add at least 2 papers to compare them" />;

  return (
    <form method="post" onSubmit={onSubmit}>
      <fieldset>
        <legend className="text-sm font-medium text-ink">Papers to compare <span className="font-normal text-slate-500">({selected.length} selected, 2–6)</span></legend>
        <ul className="mt-2 max-h-64 space-y-1 overflow-y-auto">
          {documents.map((doc) => {
            const checked = selected.includes(doc.id);
            const blocked = !checked && selected.length >= 6;
            return (
              <li key={doc.id}>
                <label className={`flex items-center gap-3 rounded-lg px-2 py-1.5 text-sm hover:bg-paper ${blocked ? "opacity-50" : ""}`}>
                  <input type="checkbox" checked={checked} disabled={blocked} onChange={() => toggle(doc.id)} className="h-4 w-4 accent-moss" />
                  <span className="truncate">{documentTitle(doc)}</span>
                  {doc.processing_status !== "ready" && <span className="text-xs text-amber-700">(not ready)</span>}
                </label>
              </li>
            );
          })}
        </ul>
      </fieldset>
      <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-end">
        <label className="block text-sm font-medium text-ink">
          Focus
          <select value={focus} onChange={(event) => setFocus(event.target.value as CompareFocus)} className="field mt-1 py-2">
            <option value="overall">Overall</option>
            <option value="methodology">Methodology</option>
            <option value="findings">Findings</option>
          </select>
        </label>
        <button disabled={disabled || state.busy} className={buttonPrimary}>{state.busy ? "Comparing…" : "Compare papers"}</button>
      </div>
      <ErrorMessage message={validation} className="mt-3" />
      <AIResult state={state} busyLabel="Comparing papers…" />
    </form>
  );
}

function GapsPanel({ projectId, disabled }: { projectId: string; disabled: boolean }) {
  const state = useAIRequest();
  return (
    <div>
      <p className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
        Gaps are relative to the indexed papers in this project only. They are <strong>potential</strong> gaps in this set of papers, not claims about the wider literature — verify them with a proper literature search.
      </p>
      <button
        type="button"
        disabled={disabled || state.busy}
        onClick={() => void state.run(() => findGaps(projectId), "Could not analyze gaps.")}
        className={`${buttonPrimary} mt-3`}
      >
        {state.busy ? "Analyzing…" : "Find potential gaps"}
      </button>
      <AIResult state={state} busyLabel="Analyzing the project's papers for potential gaps…" />
    </div>
  );
}

function QuestionsPanel({ projectId, disabled }: { projectId: string; disabled: boolean }) {
  const [focus, setFocus] = useState("");
  const [validation, setValidation] = useState("");
  const state = useAIRequest();
  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setValidation("");
    const trimmed = focus.trim();
    if (trimmed.length > 500) return setValidation("Focus can be at most 500 characters.");
    const submitter = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
    if (submitter?.value === "hypotheses") {
      void state.run(() => generateHypotheses(projectId, trimmed || undefined), "Could not generate hypotheses.");
    } else {
      void state.run(() => generateQuestions(projectId, trimmed || undefined), "Could not generate questions.");
    }
  }
  return (
    <form method="post" onSubmit={onSubmit}>
      <label htmlFor="questions-focus" className="block text-sm font-medium text-ink">Focus <span className="font-normal text-slate-500">(optional)</span></label>
      <input id="questions-focus" value={focus} onChange={(event) => setFocus(event.target.value)} maxLength={500} placeholder="e.g. low-resource languages" className="field mt-2" />
      <div className="mt-3 flex flex-wrap gap-2">
        <button value="questions" disabled={disabled || state.busy} className={buttonPrimary}>{state.busy ? "Generating…" : "Generate research questions"}</button>
        <button value="hypotheses" disabled={disabled || state.busy} className={buttonPrimary}>Generate hypotheses</button>
      </div>
      <ErrorMessage message={validation} className="mt-3" />
      <AIResult state={state} busyLabel="Generating research questions and hypotheses…" />
    </form>
  );
}

export function ProjectAnalysis({ projectId, documents }: { projectId: string; documents: ResearchDocument[] }) {
  const ai = useAIStatus();
  const disabled = !ai.llmReady || documents.length === 0;
  return (
    <div className="space-y-6">
      <AINotice status={ai.status} error={ai.error} />
      {documents.length === 0 && <EmptyState title="This project has no papers yet" body="Add papers in the Papers tab to analyze them." />}
      <section className={card} aria-labelledby="compare-heading">
        <h3 id="compare-heading" className="text-lg font-semibold text-ink">Compare papers</h3>
        <div className="mt-3"><ComparePanel documents={documents} disabled={!ai.llmReady} /></div>
      </section>
      <section className={card} aria-labelledby="gaps-heading">
        <h3 id="gaps-heading" className="text-lg font-semibold text-ink">Potential research gaps</h3>
        <div className="mt-3"><GapsPanel projectId={projectId} disabled={disabled} /></div>
      </section>
      <section className={card} aria-labelledby="questions-heading">
        <h3 id="questions-heading" className="text-lg font-semibold text-ink">Research questions &amp; hypotheses</h3>
        <div className="mt-3"><QuestionsPanel projectId={projectId} disabled={disabled} /></div>
      </section>
    </div>
  );
}
