import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("@/lib/supabase/client", () => ({ createSupabaseBrowserClient: () => ({}) }));

import { AIAnswerView, Markdown, pageLabel } from "@/components/ai";
import type { AIAnswer } from "@/lib/api";

afterEach(cleanup);

const answer: AIAnswer = {
  answer_markdown: "## Findings\n\nSleep improves recall [S1]. Exercise lifts mood [S2].\n\n- **Bold** point",
  evidence_sufficient: true,
  claims: [
    { text: "Sleep improves recall", support: "source", citations: ["S1"] },
    { text: "Effects may generalise", support: "inference", citations: [] },
  ],
  citations: [
    { id: "S1", chunk_id: "c1", document_id: "d1", document_title: "Sleep and Memory", filename: "s.pdf", page_start: 4, page_end: 4, quote: "Sleep strongly predicts performance." },
    { id: "S2", chunk_id: "c2", document_id: "d2", document_title: "Exercise and Mood", filename: "e.pdf", page_start: 2, page_end: 3, quote: "Exercise improved mood." },
  ],
  limitations: ["Small samples."],
  scope_note: "Based on 2 indexed papers in your library.",
};

describe("AIAnswerView", () => {
  it("renders citations with page references, claim support badges and scope", () => {
    render(<AIAnswerView answer={answer} />);
    expect(screen.getAllByText("Sleep and Memory").length).toBeGreaterThan(0);
    expect(screen.getByText(/pp\. 2.3/)).toBeTruthy();
    expect(screen.getAllByText(/From sources/i).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/AI interpretation/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/Based on 2 indexed papers/)).toBeTruthy();
    expect(screen.getByText("Small samples.")).toBeTruthy();
    const links = screen.getAllByRole("link", { name: /Open paper/i });
    expect(links[0].getAttribute("href")).toBe("/documents/d1");
  });

  it("citation chips are interactive and scroll to their source", () => {
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    render(<AIAnswerView answer={answer} />);
    const chip = screen.getAllByRole("button", { name: /S1/ })[0];
    fireEvent.click(chip);
    expect(scroll).toHaveBeenCalled();
  });

  it("warns prominently when evidence is insufficient", () => {
    render(<AIAnswerView answer={{ ...answer, evidence_sufficient: false, citations: [], claims: [] }} />);
    expect(screen.getByText(/Insufficient evidence/i)).toBeTruthy();
  });
});

describe("Markdown renderer", () => {
  it("never renders HTML from model output", () => {
    const { container } = render(
      <Markdown source={'<img src=x onerror="alert(1)"> <script>alert(2)</script> [link](javascript:alert(3))'} />,
    );
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector('a[href^="javascript"]')).toBeNull();
    expect(container.textContent).toContain("<script>");
  });

  it("does not turn unknown citation ids into chips", () => {
    render(<Markdown source="Claim [S9]." knownCitations={new Set(["S1"])} onCitation={() => {}} />);
    expect(screen.queryByRole("button", { name: /S9/ })).toBeNull();
  });
});

it("formats page labels", () => {
  expect(pageLabel(3, 3)).toBe("p. 3");
  expect(pageLabel(3, 5)).toMatch(/pp\. 3.5/);
});
