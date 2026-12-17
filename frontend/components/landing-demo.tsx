"use client";

import { useState } from "react";

/**
 * Landing-page walkthrough of one real question on an open-access paper used in our evaluation
 * (Peng et al., 2023, CC BY). Static content: no request to the backend or any AI provider.
 */

type Status = "supported" | "inconsistent" | "proposal";

const SOURCES = {
  S1: {
    page: "page 6 (Results)",
    text: "After the 36 h TSD, the N2 latency (p = 0.01) increased significantly and showed a decreasing trend after the 8 h RS (p = 0.11).",
  },
  S2: {
    page: "page 1 (Abstract)",
    text: "…we observed a significant decrease in N2 latency after 8 h of RS…",
  },
  S3: {
    page: "page 10 (Limitations)",
    text: "In addition, our study included only male volunteers, and caution should be exercised when attempting to extend our findings to female individuals.",
  },
} as const;

type SourceId = keyof typeof SOURCES;

const CLAIMS: { text: string; cites: SourceId[]; status: Status; note: string }[] = [
  {
    text: "N2 latency rose significantly after 36 hours without sleep (p = 0.01).",
    cites: ["S1"],
    status: "supported",
    note: "The p-value and the direction of the change both match the cited results.",
  },
  {
    text: "The abstract describes a significant decrease in N2 latency after recovery sleep.",
    cites: ["S2", "S1"],
    status: "inconsistent",
    note: "The abstract calls this significant, but the paper's own results report only a trend (p = 0.11). It is flagged instead of presented as fact.",
  },
  {
    text: "New question: do women show the same recovery pattern?",
    cites: ["S3"],
    status: "proposal",
    note: "This is a suggestion, not a finding. Its basis, a male-only sample, is confirmed in the paper's limitations.",
  },
];

const BADGE: Record<Status, { label: string; className: string }> = {
  supported: { label: "Supported", className: "bg-emerald-50 text-emerald-800 ring-emerald-200" },
  inconsistent: { label: "Source inconsistency", className: "bg-amber-50 text-amber-900 ring-amber-200" },
  proposal: { label: "New idea, basis confirmed", className: "bg-sky-50 text-sky-800 ring-sky-200" },
};

const STEPS = ["Ask", "Retrieve", "Verify"] as const;

export function LandingDemo() {
  const [step, setStep] = useState<(typeof STEPS)[number]>("Verify");
  const [active, setActive] = useState(1);
  const claim = CLAIMS[active];

  return (
    <div className="card overflow-hidden shadow-lift">
      <div className="flex items-center justify-between border-b border-line bg-paper/60 px-5 py-3">
        <div className="flex gap-1.5" aria-hidden>
          <span className="h-2.5 w-2.5 rounded-full bg-[#e5c3b5]" />
          <span className="h-2.5 w-2.5 rounded-full bg-[#e8dcae]" />
          <span className="h-2.5 w-2.5 rounded-full bg-[#b9d3c2]" />
        </div>
        <div role="tablist" aria-label="Walkthrough step" className="flex rounded-lg bg-white p-0.5 text-xs font-semibold ring-1 ring-line">
          {STEPS.map((name, index) => (
            <button
              key={name}
              role="tab"
              aria-selected={step === name}
              onClick={() => setStep(name)}
              className={`rounded-md px-3 py-1.5 transition ${step === name ? "bg-ink text-white" : "text-slate-500 hover:text-ink"}`}
            >
              {index + 1}. {name}
            </button>
          ))}
        </div>
      </div>

      <div className="p-5 sm:p-6">
        <div className="rounded-xl bg-paper px-4 py-3 text-sm">
          <span className="font-semibold text-moss">Question: </span>
          <span className="text-ink">Did recovery sleep significantly change N2 latency?</span>
        </div>

        {step === "Ask" && (
          <div key="ask" className="mt-5 animate-fade-up space-y-3 text-sm text-slate-600">
            <p>ResearchMind breaks your question into its key terms and searches only the papers in your project.</p>
            <div className="flex flex-wrap gap-2">
              {["N2 latency", "recovery sleep (RS)", "significance", "Results section"].map((tag) => (
                <span key={tag} className="rounded-full border border-line bg-white px-3 py-1 text-xs font-medium text-ink">{tag}</span>
              ))}
            </div>
            <p className="text-xs text-slate-500">Abbreviations are expanded automatically, so &ldquo;RS&rdquo; also matches &ldquo;recovery sleep&rdquo;.</p>
          </div>
        )}

        {step === "Retrieve" && (
          <ol key="retrieve" className="mt-5 animate-fade-up space-y-2.5">
            {(Object.keys(SOURCES) as SourceId[]).map((id) => (
              <li key={id} className="flex gap-3 rounded-xl border border-line p-3 text-sm">
                <span className="font-mono text-xs font-semibold text-moss">{id}</span>
                <div className="min-w-0 flex-1">
                  <p className="text-xs font-medium text-slate-500">{SOURCES[id].page}</p>
                  <p className="mt-0.5 line-clamp-2 text-ink">{SOURCES[id].text}</p>
                </div>
              </li>
            ))}
            <li className="text-xs text-slate-500">The best-matching passages, ranked by relevance. Each one keeps its page number.</li>
          </ol>
        )}

        {step === "Verify" && (
          <div key="verify" className="mt-5 animate-fade-up">
            <ul className="space-y-2">
              {CLAIMS.map((item, index) => (
                <li key={item.text}>
                  <button
                    onClick={() => setActive(index)}
                    aria-pressed={active === index}
                    className={`w-full rounded-xl border p-3 text-left text-sm transition ${
                      active === index ? "border-moss/50 bg-moss/[0.04] ring-2 ring-moss/10" : "border-line hover:border-moss/30"
                    }`}
                  >
                    <span className="text-ink">{item.text}</span>{" "}
                    {item.cites.map((c) => (
                      <span key={c} className="ml-0.5 rounded bg-paper px-1 font-mono text-[11px] font-semibold text-moss">{c}</span>
                    ))}
                    <span className={`mt-2 block w-fit rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ${BADGE[item.status].className}`}>
                      {BADGE[item.status].label}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
            <div className="mt-4 rounded-xl bg-ink p-4 text-sm text-white/90">
              <p className="text-xs font-semibold uppercase tracking-wider text-emerald-300">How it was checked</p>
              <p className="mt-1">{claim.note}</p>
              <div className="mt-3 border-t border-white/10 pt-3 text-xs leading-relaxed text-white/60">
                <p className="font-semibold text-white/80">Source {claim.cites[0]}, {SOURCES[claim.cites[0]].page}</p>
                <p className="mt-1">&ldquo;{SOURCES[claim.cites[0]].text}&rdquo;</p>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
