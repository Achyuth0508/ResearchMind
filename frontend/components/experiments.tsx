"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";

import { AIAnswerView, Markdown, pageLabel } from "@/components/ai";
import { buttonPrimary, buttonSecondary, ConfirmButton, ErrorMessage, LoadingMessage, SuccessMessage } from "@/components/ui";
import {
  addExperimentResult,
  AIAnswer,
  deleteExperiment,
  errorMessage,
  Experiment,
  ExperimentStatus,
  generateExperiment,
  listExperiments,
  updateExperiment,
} from "@/lib/api";

const STATUSES: ExperimentStatus[] = ["planned", "running", "completed", "abandoned"];

function ResultForm({ experiment, onSaved }: { experiment: Experiment; onSaved: () => void }) {
  const [result, setResult] = useState("");
  const [condition, setCondition] = useState("");
  const [interpretation, setInterpretation] = useState("");
  const [limitations, setLimitations] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (!result.trim()) {
      setError("Describe the result.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await addExperimentResult(experiment.id, {
        result: result.trim(),
        condition: condition.trim() || undefined,
        interpretation: interpretation.trim() || undefined,
        limitations: limitations.trim() || undefined,
      });
      setResult("");
      setCondition("");
      setInterpretation("");
      setLimitations("");
      onSaved();
    } catch (cause) {
      setError(errorMessage(cause, "Could not save the result."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={(e) => void onSubmit(e)} className="mt-3 grid gap-2 sm:grid-cols-2">
      <label className="text-sm sm:col-span-2">
        <span className="font-medium text-ink">Result</span>
        <textarea className="field mt-1 min-h-20" value={result} onChange={(e) => setResult(e.target.value)} maxLength={20000} />
      </label>
      <label className="text-sm">
        <span className="font-medium text-ink">Condition</span>
        <input className="field mt-1" value={condition} onChange={(e) => setCondition(e.target.value)} maxLength={5000} />
      </label>
      <label className="text-sm">
        <span className="font-medium text-ink">Limitations</span>
        <input className="field mt-1" value={limitations} onChange={(e) => setLimitations(e.target.value)} maxLength={20000} />
      </label>
      <label className="text-sm sm:col-span-2">
        <span className="font-medium text-ink">Your interpretation</span>
        <input className="field mt-1" value={interpretation} onChange={(e) => setInterpretation(e.target.value)} maxLength={20000} />
      </label>
      <div className="sm:col-span-2">
        <ErrorMessage message={error} />
        <button type="submit" className={buttonSecondary} disabled={busy}>{busy ? "Saving…" : "Record result"}</button>
      </div>
    </form>
  );
}

function ExperimentCard({ experiment, onChanged }: { experiment: Experiment; onChanged: () => void }) {
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);

  async function setStatus(status: ExperimentStatus) {
    try {
      await updateExperiment(experiment.id, { status });
      onChanged();
    } catch (cause) {
      setError(errorMessage(cause, "Could not update the experiment."));
    }
  }

  return (
    <li className="rounded-2xl border border-line bg-white shadow-card p-5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="font-semibold text-ink">{experiment.title}</h3>
          {experiment.hypothesis && <p className="mt-1 text-sm text-slate-600">Hypothesis (proposal): {experiment.hypothesis}</p>}
        </div>
        <div className="flex items-center gap-2">
          <label className="sr-only" htmlFor={`status-${experiment.id}`}>Status</label>
          <select id={`status-${experiment.id}`} className="field py-1 text-sm" value={experiment.status}
            onChange={(e) => void setStatus(e.target.value as ExperimentStatus)}>
            {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
          <ConfirmButton label="Delete" prompt="Delete this experiment and its results?" onConfirm={async () => {
            try {
              await deleteExperiment(experiment.id);
              onChanged();
            } catch (cause) {
              setError(errorMessage(cause, "Could not delete the experiment."));
            }
          }} />
        </div>
      </div>
      <ErrorMessage message={error} />

      <div className="mt-3">
        <h4 className="text-sm font-semibold text-ink">Verified motivating evidence</h4>
        {experiment.motivating_evidence.length === 0 ? (
          <p className="text-sm text-slate-500">No claim in the plan passed verification.</p>
        ) : (
          <ul className="mt-1 space-y-1 text-sm text-slate-700">
            {experiment.motivating_evidence.map((m) => (
              <li key={m.claim}>
                {m.claim.replace(/\s*\[S\d+(?:,\s*S\d+)*\]/g, "")}{" "}
                <span className="text-xs text-slate-500">
                  ({m.status.replace("_", " ")}; {m.sources.map((s) => `${s.document_title}, ${pageLabel(s.page_start, s.page_end)}`).join("; ")})
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>

      <button type="button" className="mt-3 text-sm font-medium text-moss hover:underline" onClick={() => setOpen(!open)} aria-expanded={open}>
        {open ? "Hide plan" : "Show full plan"}
      </button>
      {open && <div className="prose-sm mt-2 rounded-xl bg-paper p-4"><Markdown source={experiment.plan_markdown} /></div>}

      <div className="mt-4">
        <h4 className="text-sm font-semibold text-ink">Results ({experiment.results.length})</h4>
        <ul className="mt-1 space-y-2 text-sm">
          {experiment.results.map((r) => (
            <li key={r.id} className="rounded-xl border border-line p-3">
              <p className="text-ink">{r.result}</p>
              {r.condition && <p className="text-xs text-slate-500">Condition: {r.condition}</p>}
              {r.interpretation && <p className="text-xs text-slate-600">Interpretation: {r.interpretation}</p>}
              {r.limitations && <p className="text-xs text-slate-600">Limitations: {r.limitations}</p>}
            </li>
          ))}
        </ul>
        <ResultForm experiment={experiment} onSaved={onChanged} />
      </div>
    </li>
  );
}

export function ProjectExperiments({ projectId, paperCount, aiReady }: { projectId: string; paperCount: number; aiReady: boolean }) {
  const [experiments, setExperiments] = useState<Experiment[] | null>(null);
  const [hypothesis, setHypothesis] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [lastAnswer, setLastAnswer] = useState<AIAnswer | null>(null);

  const load = useCallback(async () => {
    try {
      setExperiments(await listExperiments(projectId));
    } catch (cause) {
      setError(errorMessage(cause, "Could not load experiments."));
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function onGenerate(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    setLastAnswer(null);
    try {
      const { answer } = await generateExperiment(projectId, hypothesis.trim() || undefined);
      setLastAnswer(answer);
      setNotice("Experiment plan created from verified evidence.");
      setHypothesis("");
      await load();
    } catch (cause) {
      setError(errorMessage(cause, "Could not plan an experiment."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <form onSubmit={(e) => void onGenerate(e)} className="rounded-2xl border border-line bg-white shadow-card p-5">
        <h2 className="text-lg font-semibold text-ink">Plan an experiment</h2>
        <p className="mt-1 text-sm text-slate-600">
          The plan is generated from this project&apos;s papers and every claim is verified. Only supported claims are kept as motivating evidence.
        </p>
        <label htmlFor="exp-hypothesis" className="mt-3 block text-sm font-medium text-ink">Hypothesis to test (optional)</label>
        <input id="exp-hypothesis" className="field mt-1" value={hypothesis} maxLength={2000}
          onChange={(e) => setHypothesis(e.target.value)} placeholder="e.g. Longer sleep improves next-day recall" />
        <button type="submit" className={`${buttonPrimary} mt-3`} disabled={busy || !aiReady || paperCount === 0}>
          {busy ? "Planning…" : "Generate plan"}
        </button>
        {!aiReady && <p className="mt-2 text-sm text-slate-500">AI is not configured.</p>}
        {aiReady && paperCount === 0 && <p className="mt-2 text-sm text-slate-500">Add papers to this project first.</p>}
        <div className="mt-3 space-y-2">
          <ErrorMessage message={error} />
          <SuccessMessage message={notice} />
        </div>
      </form>
      {lastAnswer && (
        <details className="rounded-2xl border border-line bg-white shadow-card p-5">
          <summary className="cursor-pointer text-sm font-semibold text-ink">Verification details of the new plan</summary>
          <div className="mt-3"><AIAnswerView answer={lastAnswer} /></div>
        </details>
      )}
      {experiments === null && !error && <LoadingMessage label="Loading experiments…" />}
      {experiments && experiments.length === 0 && <p className="text-sm text-slate-500">No experiments yet.</p>}
      {experiments && experiments.length > 0 && (
        <ul className="space-y-4">
          {experiments.map((e) => <ExperimentCard key={e.id} experiment={e} onChanged={() => void load()} />)}
        </ul>
      )}
    </div>
  );
}
