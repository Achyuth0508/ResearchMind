import { expect, test, type Page } from "@playwright/test";

import { paperPath, signIn, users } from "./support";

test.describe.configure({ mode: "serial" });

const PROJECT = `Sleep research ${Date.now()}`;

function row(page: Page, text: string | RegExp) {
  return page.locator("article").filter({ hasText: text }).first();
}

async function upload(page: Page, file: string) {
  await page.goto("/documents");
  await page.getByLabel("Upload a PDF").setInputFiles(paperPath(file));
  await expect(page.getByRole("status").filter({ hasText: /uploaded/i }).first()).toBeVisible();
}

test("upload papers, see processing complete, open the paper view", async ({ page }) => {
  await signIn(page, users().alice);
  await upload(page, "sleep-paper.pdf");
  await upload(page, "exercise-paper.pdf");

  // Background extraction finishes and the library updates by polling (no reload).
  const sleepRow = row(page, "Sleep and Memory Consolidation");
  await expect(sleepRow).toBeVisible({ timeout: 60_000 });
  await expect(sleepRow.getByText("Ready")).toBeVisible({ timeout: 60_000 });
  await expect(row(page, "Exercise and Mood in Students").getByText("Ready")).toBeVisible({ timeout: 60_000 });

  await sleepRow.getByRole("link", { name: /Sleep and Memory Consolidation/ }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Sleep and Memory Consolidation" })).toBeVisible();
  await expect(page.getByText("This study examines sleep").first()).toBeVisible();
  // Section outline with page references; expanding loads full section text.
  await page.getByRole("button", { name: /3 Results/ }).click();
  await expect(page.getByText(/strongly predicts performance/).first()).toBeVisible();
  await expect(page.getByText(/p\. 2/).first()).toBeVisible();
  // AI is not configured in this environment: the action is disabled with an explanation.
  await expect(page.getByRole("button", { name: "Summarize with AI" })).toBeDisabled();
  await expect(page.getByText(/GEMINI_API_KEY/).first()).toBeVisible();
  // Structured knowledge section degrades gracefully without AI.
  await expect(page.getByRole("heading", { name: "Structured knowledge" })).toBeVisible();
  await expect(page.getByText("Knowledge extraction needs AI to be configured.")).toBeVisible();
  // In-app PDF viewer opens the stored PDF (signed URL) at a requested physical page.
  const paperUrl = page.url();
  await page.goto(`${paperUrl}/view?page=2&quote=${encodeURIComponent("strongly predicts performance")}`);
  await expect(page.getByText("Showing page 2")).toBeVisible();
  await expect(page.getByText(/Cited passage: .strongly predicts performance/)).toBeVisible();
  await expect(page.locator('iframe[title="PDF page 2"]')).toHaveAttribute("src", /#page=2$/);
});

test("discover literature page validates input and is reachable from navigation", async ({ page }) => {
  await signIn(page, users().alice);
  await page.getByRole("link", { name: "Discover" }).first().click();
  await expect(page.getByRole("heading", { level: 1, name: "Discover literature" })).toBeVisible();
  await page.getByLabel("Search query").fill("ab");
  await page.getByRole("button", { name: "Search" }).click();
  await expect(page.getByText("Enter at least 3 characters.")).toBeVisible();
});

test("corrupted PDF is reported as failed, not ready", async ({ page }) => {
  await signIn(page, users().alice);
  await page.goto("/documents");
  await page.getByLabel("Upload a PDF").setInputFiles(paperPath("corrupted.pdf"));
  const corrupted = row(page, "corrupted.pdf");
  await expect(corrupted.getByText(/failed|unsupported/i).first()).toBeVisible({ timeout: 60_000 });
  await expect(corrupted.getByRole("button", { name: "Reprocess" })).toBeVisible();
  await corrupted.getByRole("button", { name: "Delete" }).click();
  await corrupted.getByRole("button", { name: "Delete" }).last().click();
  await expect(page.locator("article").filter({ hasText: "corrupted.pdf" })).toHaveCount(0);
});

test("non-PDF uploads are rejected", async ({ page }) => {
  await signIn(page, users().alice);
  await page.goto("/documents");
  await page.getByLabel("Upload a PDF").setInputFiles({ name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("hi") });
  await expect(page.getByRole("alert").first()).toContainText(/pdf/i);
});

test("tags and notes on papers, filtering the library", async ({ page }) => {
  await signIn(page, users().alice);
  await page.goto("/documents");
  const sleepRow = row(page, "Sleep and Memory Consolidation");
  await sleepRow.getByRole("button", { name: "Tags & notes" }).click();
  await sleepRow.getByLabel("New tag name").fill("memory");
  await sleepRow.getByRole("button", { name: "Add tag" }).click();
  await expect(sleepRow.getByText("memory").first()).toBeVisible();

  await sleepRow.getByLabel("New note").fill("Check sample size against meta-analysis.");
  await sleepRow.getByRole("button", { name: "Add note" }).click();
  await expect(sleepRow.getByText("Check sample size against meta-analysis.")).toBeVisible();

  await page.getByLabel("Filter by tag").selectOption({ label: "memory" });
  await expect(row(page, "Sleep and Memory Consolidation")).toBeVisible();
  await expect(page.locator("article").filter({ hasText: "Exercise and Mood" })).toHaveCount(0);
  await page.getByLabel("Filter by tag").selectOption({ label: "All tags" });

  await page.getByPlaceholder("Filter by title, author or filename...").fill("exercise");
  await expect(row(page, "Exercise and Mood in Students")).toBeVisible();
  await expect(page.locator("article").filter({ hasText: "Sleep and Memory" })).toHaveCount(0);
});

test("create, edit and use a research project with papers and notes", async ({ page }) => {
  await signIn(page, users().alice);
  await page.goto("/projects");
  await page.getByRole("button", { name: /New project|Create your first project/ }).first().click();
  await page.getByLabel(/Name/).fill(PROJECT);
  await page.getByLabel(/Description/).fill("Does sleep improve memory?");
  await page.getByRole("button", { name: "Create project" }).click();
  await page.getByRole("link", { name: new RegExp(PROJECT) }).first().click();
  await expect(page.getByRole("heading", { level: 1, name: PROJECT })).toBeVisible();

  // The same paper can be added to the project from the library.
  for (const title of ["Sleep and Memory Consolidation", "Exercise and Mood in Students"]) {
    const picker = page.getByLabel("Add a paper from your library");
    const value = await picker.locator("option", { hasText: title }).getAttribute("value");
    await picker.selectOption(value!);
    await page.getByRole("button", { name: "Add paper" }).click();
    await expect(page.getByText(title).first()).toBeVisible();
  }

  await page.getByRole("button", { name: "Edit" }).first().click();
  await page.getByLabel(/Description/).fill("Effects of sleep and exercise on cognition.");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Effects of sleep and exercise on cognition.")).toBeVisible();

  await page.getByRole("tab", { name: /Notes/ }).click();
  await page.getByLabel("New note").fill("Focus on adolescents next.");
  await page.getByRole("button", { name: "Add note" }).click();
  await expect(page.getByText("Focus on adolescents next.")).toBeVisible();
  await page.reload();
  await page.getByRole("tab", { name: /Notes/ }).click();
  await expect(page.getByText("Focus on adolescents next.")).toBeVisible();

  // Analysis and reports degrade gracefully without an AI key.
  await page.getByRole("tab", { name: /Compare/ }).click();
  await expect(page.getByText(/GEMINI_API_KEY/).first()).toBeVisible();
  await page.getByRole("tab", { name: /Reports/ }).click();
  await expect(page.getByText(/GEMINI_API_KEY/).first()).toBeVisible();
  await page.getByRole("tab", { name: /Experiments/ }).click();
  await expect(page.getByText("AI is not configured.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Generate plan" })).toBeDisabled();
  await expect(page.getByText("No experiments yet.")).toBeVisible();
});

test("search the library works without AI (keyword mode) with page references", async ({ page }) => {
  await signIn(page, users().alice);
  await page.goto("/research");
  await page.getByRole("searchbox").first().fill("strongly predicts performance");
  await page.getByRole("button", { name: /^Search/ }).first().click();
  await expect(page.getByText(/keyword/i).first()).toBeVisible();
  await expect(page.getByText("Sleep and Memory Consolidation").first()).toBeVisible();
  await expect(page.getByText(/p\. 2/).first()).toBeVisible();
});

test("another user cannot see or reach Alice's research", async ({ page, browser }) => {
  // Capture Alice's ids first.
  await signIn(page, users().alice);
  await page.goto("/documents");
  const paperHref = await row(page, "Sleep and Memory Consolidation").getByRole("link").first().getAttribute("href");
  await page.goto("/projects");
  const projectHref = await page.getByRole("link", { name: new RegExp(PROJECT) }).first().getAttribute("href");
  expect(paperHref).toMatch(/\/documents\//);
  expect(projectHref).toMatch(/\/projects\//);

  const bobContext = await browser.newContext();
  const bobPage = await bobContext.newPage();
  await signIn(bobPage, users().bob);
  await bobPage.goto("/documents");
  await expect(bobPage.getByText("Sleep and Memory Consolidation")).toHaveCount(0);
  await bobPage.goto("/projects");
  await expect(bobPage.getByText(PROJECT)).toHaveCount(0);

  await bobPage.goto(projectHref!);
  await expect(bobPage.getByRole("alert").first()).toContainText(/not found/i);
  await bobPage.goto(paperHref!);
  await expect(bobPage.getByRole("alert").first()).toContainText(/not found/i);

  await bobPage.goto("/research");
  await bobPage.getByRole("searchbox").first().fill("strongly predicts performance");
  await bobPage.getByRole("button", { name: /^Search/ }).first().click();
  await expect(bobPage.getByText("Sleep and Memory Consolidation")).toHaveCount(0);
  await bobContext.close();
});

test("delete project keeps papers; delete paper removes it", async ({ page }) => {
  await signIn(page, users().alice);
  await page.goto("/projects");
  await page.getByRole("link", { name: new RegExp(PROJECT) }).first().click();
  await page.getByRole("button", { name: "Delete project" }).click();
  await page.getByRole("group", { name: /Delete project/ }).getByRole("button", { name: "Delete" }).click();
  await expect(page).toHaveURL(/\/projects$/);
  await expect(page.getByText(PROJECT)).toHaveCount(0);

  await page.goto("/documents");
  const exerciseRow = row(page, "Exercise and Mood in Students");
  await expect(exerciseRow).toBeVisible();
  await exerciseRow.getByRole("button", { name: "Delete" }).click();
  await exerciseRow.getByRole("button", { name: "Delete" }).last().click();
  await expect(page.locator("article").filter({ hasText: "Exercise and Mood" })).toHaveCount(0);
  await page.reload();
  await expect(row(page, "Sleep and Memory Consolidation")).toBeVisible();
  await expect(page.locator("article").filter({ hasText: "Exercise and Mood" })).toHaveCount(0);
});
