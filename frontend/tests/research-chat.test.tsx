/**
 * Ask workspace: previous conversations load in the sidebar and reopen with their citations restored.
 * The API module is mocked; no network, no API key.
 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("@/lib/supabase/client", () => ({ createSupabaseBrowserClient: () => ({}) }));

const api = vi.hoisted(() => ({
  listAnswers: vi.fn(),
  getAnswer: vi.fn(),
  deleteAnswer: vi.fn(),
  askLibrary: vi.fn(),
}));
vi.mock("@/lib/api", async (importOriginal) => ({ ...(await importOriginal<object>()), ...api }));

import { ResearchChat, restoreAnswer } from "@/components/research-chat";

const SAVED = {
  id: "a1",
  project_id: null,
  kind: "ask",
  query: "How many participants were included?",
  evidence_sufficient: true,
  provider_model: "gemini",
  fallback_used: false,
  verification_summary: { counts: { supported: 1 } },
  created_at: new Date().toISOString(),
};

const DETAIL = {
  ...SAVED,
  answer_markdown: "Twenty healthy men took part [S1].",
  scope_note: "Based on 1 paper.",
  verifier_model: null,
  limitations: [],
  contradictions: [],
  excluded: {},
  claims: [{ text: "Twenty healthy men took part.", type: "finding", support: "source", citations: ["S1"], status: "supported" }],
  evidence: [
    { id: "S1", chunk_id: "c1", document_id: "d1", document_title: "Recovery sleep and working memory", filename: "peng.pdf", page_start: 3, page_end: 3, content: "Twenty healthy male participants were recruited." },
    { id: "S2", chunk_id: "c2", document_id: "d1", document_title: "Recovery sleep and working memory", filename: "peng.pdf", page_start: 9, page_end: 9, content: "Unrelated discussion passage." },
  ],
};

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  window.history.replaceState(null, "", "/");
});

describe("restoreAnswer", () => {
  it("rebuilds citations from saved evidence, keeping only cited sources", () => {
    const restored = restoreAnswer(DETAIL as never);
    expect(restored.citations.map((c) => c.id)).toEqual(["S1"]);
    expect(restored.citations[0]).toMatchObject({ page_start: 3, quote: "Twenty healthy male participants were recruited." });
  });
});

describe("ResearchChat", () => {
  it("lists previous conversations and reopens one with its sources", async () => {
    api.listAnswers.mockResolvedValue([SAVED]);
    api.getAnswer.mockResolvedValue(DETAIL);
    render(<ResearchChat scopeLabel="your whole library" disabled={false} />);

    const item = await screen.findByRole("button", { name: /How many participants were included\?/ });
    expect(screen.getByText("Today")).toBeTruthy();
    fireEvent.click(item);

    await screen.findByRole("heading", { name: "How many participants were included?" });
    expect(api.getAnswer).toHaveBeenCalledWith("a1");
    expect(window.location.search).toBe("?answer=a1");
    expect(screen.getAllByText(/peng\.pdf|Recovery sleep and working memory/).length).toBeGreaterThan(0);
  });

  it("restores the conversation named in the URL on load", async () => {
    window.history.replaceState(null, "", "/?answer=a1");
    api.listAnswers.mockResolvedValue([SAVED]);
    api.getAnswer.mockResolvedValue(DETAIL);
    render(<ResearchChat scopeLabel="your whole library" disabled={false} />);
    await screen.findByRole("heading", { name: "How many participants were included?" });
  });

  it("shows an empty state, fills the box from a suggestion and validates short questions", async () => {
    api.listAnswers.mockResolvedValue([]);
    render(<ResearchChat scopeLabel="your whole library" disabled={false} />);
    await screen.findByText(/No conversations yet/);

    fireEvent.click(screen.getByRole("button", { name: /What limitations do the authors report\?/ }));
    expect((screen.getByLabelText(/Ask about/) as HTMLTextAreaElement).value).toBe("What limitations do the authors report?");

    fireEvent.change(screen.getByLabelText(/Ask about/), { target: { value: "hi" } });
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/at least 3 characters/);
    expect(api.askLibrary).not.toHaveBeenCalled();
  });

  it("adds a new answer to the sidebar after asking", async () => {
    api.listAnswers.mockResolvedValueOnce([]).mockResolvedValue([SAVED]);
    api.askLibrary.mockResolvedValue({ ...restoreAnswer(DETAIL as never), answer_id: "a1" });
    render(<ResearchChat scopeLabel="your whole library" disabled={false} />);
    await screen.findByText(/No conversations yet/);

    fireEvent.change(screen.getByLabelText(/Ask about/), { target: { value: "How many participants were included?" } });
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));
    await waitFor(() => expect(api.listAnswers).toHaveBeenCalledTimes(2));
    await screen.findByRole("button", { name: /How many participants were included\?/ });
    expect(window.location.search).toBe("?answer=a1");
  });
});
