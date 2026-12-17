/**
 * AI answer view: loading, success, empty results, errors, missing citations, long responses.
 * All AI responses are mocked fixtures shaped like real /api/ai/* payloads; no network, no API key.
 */
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/lib/supabase/client", () => ({ createSupabaseBrowserClient: () => ({}) }));

import { AIAnswerView, AIResult, answerToMarkdown, useAIRequest } from "@/components/ai";
import type { AIAnswer, Citation } from "@/lib/api";

// Realistic fixtures

const SLEEP: Citation = {
  id: "S1",
  chunk_id: "6f1c2a10-0000-4000-8000-000000000001",
  document_id: "0b7e5d3c-0000-4000-8000-0000000000a1",
  document_title: "Sleep-Dependent Memory Consolidation in Adolescents",
  filename: "walker-2021-sleep-memory.pdf",
  page_start: 6,
  page_end: 6,
  quote: "Participants who slept for at least seven hours recalled 21% more word pairs than the sleep-restricted group (p < .01).",
};
const SHIFT: Citation = {
  id: "S2",
  chunk_id: "6f1c2a10-0000-4000-8000-000000000002",
  document_id: "0b7e5d3c-0000-4000-8000-0000000000b2",
  document_title: "Shift Work, Circadian Disruption and Recall Accuracy",
  filename: "chen-2019-shift-work.pdf",
  page_start: 11,
  page_end: 12,
  quote: "No significant difference in delayed recall was observed between rotating-shift and day workers (d = 0.08).",
};
const LIMITS: Citation = {
  id: "S4",
  chunk_id: "6f1c2a10-0000-4000-8000-000000000004",
  document_id: SLEEP.document_id,
  document_title: SLEEP.document_title,
  filename: SLEEP.filename,
  page_start: 9,
  page_end: 9,
  quote: "The sample was limited to 48 secondary-school students from a single district.",
};

const SUCCESS: AIAnswer = {
  answer_markdown: [
    "## Summary",
    "",
    "Longer sleep was associated with better recall in adolescents [S1]. However, a study of adult shift workers found **no significant difference** in delayed recall [S2], so the evidence is mixed.",
    "",
    "## Limitations",
    "",
    "1. The adolescent study used a small, single-district sample [S4].",
    "2. Interpretation: the populations differ, which may explain the contradiction.",
  ].join("\n"),
  evidence_sufficient: true,
  claims: [
    { text: "Sleep of seven or more hours improved word-pair recall by 21%", support: "source", citations: ["S1"] },
    { text: "Shift work showed no significant effect on delayed recall", support: "source", citations: ["S2"] },
    { text: "Age differences between samples may explain the contradiction", support: "inference", citations: [] },
  ],
  citations: [SLEEP, SHIFT, LIMITS],
  limitations: ["Only 2 papers address recall directly."],
  scope_note: 'Based on 3 indexed papers in project "Sleep & cognition". Conclusions do not extend beyond these papers.',
};

const EMPTY: AIAnswer = {
  answer_markdown: "No relevant passages were found in the indexed papers, so no evidence-based answer can be given.",
  evidence_sufficient: false,
  claims: [],
  citations: [],
  limitations: ["No relevant passages were found in the indexed papers, so no evidence-based answer can be given."],
  scope_note: "Based on 0 indexed papers in your library (2 not yet processed). Conclusions do not extend beyond these papers.",
};

/** Model output where some markers do not match a returned citation (e.g. dropped by the server). */
const MISSING_CITATIONS: AIAnswer = {
  ...SUCCESS,
  answer_markdown: "Sleep improves recall [S1]. A meta-analysis reports large effects [S7]. Mixed evidence [S1, S9].",
  claims: [
    { text: "Sleep improves recall", support: "source", citations: ["S1"] },
    { text: "Meta-analysis reports large effects", support: "source", citations: ["S7"] },
  ],
  citations: [SLEEP],
  limitations: ["2 citation(s) produced by the model did not match any retrieved passage and were removed."],
};

function longAnswer(paragraphs: number, sources: number): AIAnswer {
  const citations: Citation[] = Array.from({ length: sources }, (_, i) => ({
    ...SLEEP,
    id: `S${i + 1}`,
    chunk_id: `chunk-${i + 1}`,
    document_id: `doc-${(i % 7) + 1}`,
    document_title: `Paper ${(i % 7) + 1}: Longitudinal study of sleep and learning, cohort ${i + 1}`,
    page_start: (i % 30) + 1,
    page_end: (i % 30) + 2,
    quote: `Finding ${i + 1}: ${"effect sizes were moderate and consistent across follow-up waves. ".repeat(4)}`.slice(0, 300),
  }));
  const body = Array.from(
    { length: paragraphs },
    (_, i) => `### Theme ${i + 1}\n\nParagraph ${i + 1} synthesises evidence across cohorts [S${(i % sources) + 1}].`,
  ).join("\n\n");
  return {
    answer_markdown: `## Literature review\n\n${body}\n\n## Final paragraph\n\nEnd of review [S${sources}].`,
    evidence_sufficient: true,
    claims: citations.slice(0, 10).map((c) => ({ text: `Claim backed by ${c.id}`, support: "source" as const, citations: [c.id] })),
    citations,
    limitations: [],
    scope_note: "Based on 7 indexed papers in project \"Learning\".",
  };
}

// Harness: the real useAIRequest + AIResult, driven by controllable promises

type Deferred = { resolve: (a: AIAnswer) => void; reject: (e: unknown) => void };
let pending: Deferred[] = [];

function mockRequest(): Promise<AIAnswer> {
  return new Promise<AIAnswer>((resolve, reject) => pending.push({ resolve, reject }));
}

function Harness() {
  const state = useAIRequest();
  return (
    <div>
      <button type="button" onClick={() => void state.run(mockRequest, "Could not get an answer.")}>Ask</button>
      <AIResult state={state} busyLabel="Searching your papers and drafting an answer" />
    </div>
  );
}

async function settle(fn: (d: Deferred) => void) {
  await act(async () => {
    fn(pending.shift()!);
  });
}

beforeEach(() => {
  pending = [];
  Element.prototype.scrollIntoView = vi.fn();
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

// Loading

describe("loading state", () => {
  it("shows an accessible live status with elapsed seconds while the request runs", async () => {
    vi.useFakeTimers();
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));

    const status = screen.getByText(/Searching your papers and drafting an answer/);
    expect(status.getAttribute("role")).toBe("status");
    expect(status.textContent).toMatch(/\(0s\)/);
    expect(status.closest("[aria-live='polite']")).not.toBeNull();

    await act(async () => {
      vi.advanceTimersByTime(3200);
    });
    expect(screen.getByText(/Searching your papers/).textContent).toMatch(/\(3s\)/);
    expect(screen.queryByRole("article")).toBeNull(); // no partial answer while loading

    await settle((d) => d.resolve(SUCCESS));
    expect(screen.queryByText(/Searching your papers/)).toBeNull();
    expect(screen.getByRole("article")).toBeTruthy();
  });

  it("hides the previous answer while a new request is loading", async () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));
    await settle((d) => d.resolve(SUCCESS));
    expect(screen.getByText(/Longer sleep was associated/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Ask" }));
    expect(screen.getByText(/Searching your papers/)).toBeTruthy();
    expect(screen.queryByText(/Longer sleep was associated/)).toBeNull();
  });
});

// Successful answers

describe("successful answer", () => {
  it("renders headings, numbered lists, bold text and citation chips from the markdown", async () => {
    render(<AIAnswerView answer={SUCCESS} />);
    // Markdown headings are shifted one level down (the page owns the h1): "##" renders as h3.
    expect(screen.getByRole("heading", { level: 3, name: "Summary" })).toBeTruthy();
    expect(screen.getAllByRole("heading", { level: 3, name: "Limitations" })).toHaveLength(2); // answer + section
    expect(screen.getByText("no significant difference").tagName).toBe("STRONG");
    expect(screen.getAllByRole("listitem").length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByRole("button", { name: /S1/ }).length).toBeGreaterThan(0);
  });

  it("lists every source with title, filename, page references and quote", () => {
    render(<AIAnswerView answer={SUCCESS} />);
    const sources = within(screen.getByRole("region", { name: "Citations" }));
    expect(sources.getByText(/walker-2021-sleep-memory\.pdf · p\. 6$/)).toBeTruthy();
    expect(sources.getByText(/chen-2019-shift-work\.pdf · pp\. 11.12$/)).toBeTruthy();
    expect(sources.getByText(/walker-2021-sleep-memory\.pdf · p\. 9$/)).toBeTruthy();
    expect(sources.getByText(/recalled 21% more word pairs/)).toBeTruthy();
    const openPaper = sources.getAllByRole("link", { name: "Open paper" });
    expect(openPaper.map((a) => a.getAttribute("href"))).toEqual([
      `/documents/${SLEEP.document_id}`,
      `/documents/${SHIFT.document_id}`,
      `/documents/${SLEEP.document_id}`,
    ]);
  });

  it("separates source-backed claims from AI interpretation", () => {
    render(<AIAnswerView answer={SUCCESS} />);
    const claims = within(screen.getByRole("region", { name: "Claims" })).getAllByRole("listitem");
    expect(claims).toHaveLength(3);
    expect(within(claims[0]).getByText("From sources")).toBeTruthy();
    expect(within(claims[2]).getByText("AI interpretation")).toBeTruthy();
    expect(within(claims[2]).queryByRole("button")).toBeNull();
  });

  it("clicking a citation chip scrolls to and highlights that source", () => {
    render(<AIAnswerView answer={SUCCESS} />);
    const claims = within(screen.getByRole("region", { name: "Claims" }));
    fireEvent.click(claims.getByRole("button", { name: "Go to citation S2" }));
    expect(Element.prototype.scrollIntoView).toHaveBeenCalledTimes(1);
    const item = screen.getByText(/chen-2019-shift-work\.pdf/).closest("li")!;
    expect(item.className).toMatch(/ring-2/);
  });

  it("shows the scope note and limitations, and no insufficient-evidence warning", () => {
    render(<AIAnswerView answer={SUCCESS} />);
    expect(screen.getByText(/Based on 3 indexed papers in project "Sleep & cognition"/)).toBeTruthy();
    expect(screen.getByText("Only 2 papers address recall directly.")).toBeTruthy();
    expect(screen.queryByText("Insufficient evidence")).toBeNull();
  });

  it("copy-to-markdown keeps citations and page references", () => {
    const md = answerToMarkdown(SUCCESS);
    expect(md).toContain("[S1]");
    expect(md).toMatch(/Sleep-Dependent Memory Consolidation in Adolescents/);
    expect(md).toMatch(/pp\. 11.12/);
  });
});

// Empty results

describe("empty results", () => {
  it("warns about insufficient evidence and states that no sources were cited", () => {
    render(<AIAnswerView answer={EMPTY} />);
    expect(screen.getByRole("alert").textContent).toMatch(/Insufficient evidence/);
    expect(screen.getByText("No sources were cited.")).toBeTruthy();
    expect(screen.queryByRole("region", { name: "Claims" })).toBeNull();
    expect(screen.queryByRole("region", { name: "Citations" })).toBeNull();
    expect(screen.getByText(/2 not yet processed/)).toBeTruthy();
  });
});

// Errors

describe("errors", () => {
  it.each([
    ["AI not configured (503)", new Error("AI features are not configured. Add GEMINI_API_KEY to the backend .env and restart the API."), /GEMINI_API_KEY/],
    ["provider timeout (504)", new Error("The AI provider took too long to respond. Please try again."), /took too long/],
    ["rate limited (429)", new Error("Too many AI requests. Please wait a few minutes and try again."), /Too many AI requests/],
    ["non-Error rejection", "boom", /Could not get an answer\./],
  ])("shows the server message for %s", async (_label, error, expected) => {
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));
    await settle((d) => d.reject(error));
    expect(screen.getByRole("alert").textContent).toMatch(expected);
    expect(screen.queryByText(/Searching your papers/)).toBeNull();
  });

  it("does not leave a stale answer on screen next to a new error", async () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));
    await settle((d) => d.resolve(SUCCESS));
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));
    await settle((d) => d.reject(new Error("The AI provider request failed. Please try again.")));
    expect(screen.getByRole("alert").textContent).toMatch(/request failed/);
    expect(screen.queryByText(/Longer sleep was associated/)).toBeNull();
  });

  it("clears a previous error once a retry succeeds", async () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));
    await settle((d) => d.reject(new Error("Temporary failure")));
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));
    await settle((d) => d.resolve(SUCCESS));
    expect(screen.queryByText("Temporary failure")).toBeNull();
    expect(screen.getByRole("article")).toBeTruthy();
  });
});

// Missing citations

describe("missing citations", () => {
  it("only links markers that have a matching source", () => {
    render(<AIAnswerView answer={MISSING_CITATIONS} />);
    const body = screen.getByText(/A meta-analysis reports large effects/).closest("p")!;
    expect(within(body).queryByRole("button", { name: /S7/ })).toBeNull();
    expect(within(body).queryByRole("button", { name: /S9/ })).toBeNull();
    expect(within(body).getAllByRole("button", { name: /S1/ }).length).toBeGreaterThan(0);
  });

  it("disables claim chips that point at a missing source and shows the server's note", () => {
    render(<AIAnswerView answer={MISSING_CITATIONS} />);
    const claims = within(screen.getByRole("region", { name: "Claims" }));
    expect((claims.getByRole("button", { name: "Go to citation S7" }) as HTMLButtonElement).disabled).toBe(true);
    expect((claims.getByRole("button", { name: "Go to citation S1" }) as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(claims.getByRole("button", { name: "Go to citation S7" }));
    expect(Element.prototype.scrollIntoView).not.toHaveBeenCalled();
    expect(screen.getByText(/did not match any retrieved passage and were removed/)).toBeTruthy();
  });

  it("handles citations without a quote", () => {
    render(<AIAnswerView answer={{ ...SUCCESS, citations: [{ ...SLEEP, quote: "" }], claims: [] }} />);
    expect(screen.getByText(/walker-2021-sleep-memory\.pdf · p\. 6/)).toBeTruthy();
    expect(screen.queryByRole("blockquote")).toBeNull();
  });
});

// Long responses

describe("long responses", () => {
  it("renders a long literature review completely, without truncation, in reasonable time", () => {
    const answer = longAnswer(120, 40);
    const started = performance.now();
    render(<AIAnswerView answer={answer} />);
    const elapsed = performance.now() - started;

    expect(screen.getAllByRole("heading", { level: 4, name: /^Theme \d+$/ })).toHaveLength(120);
    expect(screen.getByText(/End of review/)).toBeTruthy();
    const sources = within(screen.getByRole("region", { name: "Citations" }));
    expect(sources.getAllByRole("link", { name: "Open paper" })).toHaveLength(40);
    expect(sources.getAllByText(/· pp\. 10.11$/)).toHaveLength(2); // S10 and S40 (pages cycle every 30)
    expect(elapsed).toBeLessThan(2000);
  });

  it("keeps very long single paragraphs and quotes intact", () => {
    const paragraph = "This sentence is repeated to build a very long paragraph. ".repeat(400);
    render(<AIAnswerView answer={{ ...SUCCESS, answer_markdown: `${paragraph}[S1]` }} />);
    const text = screen.getByText(/This sentence is repeated/).textContent || "";
    expect(text.length).toBeGreaterThanOrEqual(paragraph.trim().length);
  });
});

// Output categories and source inconsistencies (real-paper evaluation, Q6/Q8)

describe("explicit output categories", () => {
  const CATEGORIZED: AIAnswer = {
    ...SUCCESS,
    claims: [
      {
        text: "Following recovery sleep, the researchers observed a significant decrease in N2 latency [S1].",
        support: "source", citations: ["S1"], type: "finding", status: "partially_supported", category: "source_backed_finding",
        checks: { source_inconsistency: { source_says: "trend", pages: "p. 6", p_values: ["p = 0.11"] } },
        reason: "Source inconsistency: the cited discussion text states a significant effect, while the paper's results report only a non-significant trend (p = 0.11).",
      },
      {
        text: "Proposed question: Does the restorative effect depend on working-memory load?",
        support: "inference", citations: [], type: "question", status: "not_applicable", category: "proposed_research_question",
        checks: { motivation: { grounded: true } },
      },
      {
        text: "Motivation: the authors did not assess tasks of varying difficulty [S1].",
        support: "source", citations: ["S1"], type: "motivation", status: "supported", category: "motivation",
      },
      {
        text: "Hypothesis: Female participants recover differently.",
        support: "inference", citations: [], type: "hypothesis", status: "not_applicable", category: "proposed_hypothesis",
        checks: { motivation: { grounded: false } },
      },
      {
        text: "Participant counts are not provided in the passages.",
        support: "inference", citations: [], type: "evidence_gap", status: "not_applicable", category: "evidence_gap",
      },
    ],
    contradictions: [
      { sources: ["S1"], kind: "internal", a: "a significant decrease in N2 latency", b: "showed a decreasing trend after the 8 h RS (p = 0.11)", pages: "p. 6" },
    ],
    verification_summary: {
      counts: { supported: 1, partially_supported: 1, not_applicable: 3 },
      categories: { source_backed_finding: 1, proposed_research_question: 1, proposed_hypothesis: 1, motivation: 1, evidence_gap: 1 },
      source_inconsistencies: 1,
      method: "deterministic+semantic",
    },
  };

  it("labels proposals as proposals, never as unsupported findings", () => {
    render(<AIAnswerView answer={CATEGORIZED} />);
    const claims = within(screen.getByRole("region", { name: "Claims" }));
    expect(claims.getByText("Proposed research question · motivation verified")).toBeTruthy();
    expect(claims.getByText("Proposed hypothesis · motivation unverified")).toBeTruthy();
    expect(claims.getByText("Motivation · verified")).toBeTruthy();
    expect(claims.getByText("Not in the sources")).toBeTruthy();
    expect(claims.queryByText("Not supported")).toBeNull();
  });

  it("shows a source inconsistency separately from contradictions between papers", () => {
    render(<AIAnswerView answer={CATEGORIZED} />);
    expect(screen.getByText("Source inconsistency")).toBeTruthy();
    const section = within(screen.getByRole("region", { name: "Inconsistencies within a source" }));
    expect(section.getByText(/decreasing trend after the 8 h RS \(p = 0.11\)/)).toBeTruthy();
    expect(screen.queryByRole("region", { name: "Possible contradictions" })).toBeNull();
    expect(screen.getByText(/1 source inconsistency/)).toBeTruthy();
    expect(screen.getByText(/1 proposed questions · 1 proposed hypotheses/)).toBeTruthy();
  });
});
