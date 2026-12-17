import { expect, test } from "@playwright/test";

import { readState, signIn, users } from "./support";

test("protected routes redirect anonymous visitors to login", async ({ page }) => {
  for (const route of ["/dashboard", "/projects", "/documents", "/research", "/discover", "/settings"]) {
    await page.goto(route);
    await expect(page).toHaveURL(new RegExp(`/login\\?next=${encodeURIComponent(route).replace("/", "%2F")}`));
  }
});

test("login, session persistence across reload and navigation, logout", async ({ page }) => {
  const { alice } = users();
  await signIn(page, alice);
  await expect(page.getByText("E2E Alice").first()).toBeVisible();

  await page.reload();
  await expect(page).toHaveURL(/\/dashboard/);
  for (const [link, heading] of [
    ["Projects", /projects/i],
    ["Documents", /documents/i],
    ["Research", /search & ask/i],
    ["Settings", /settings/i],
  ] as const) {
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: link }).click();
    await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
  }

  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login/);
  await page.goto("/dashboard");
  await expect(page).toHaveURL(/\/login/);
});

test("wrong password shows an error and stays on login", async ({ page }) => {
  const { alice } = users();
  await page.goto("/login");
  await page.getByLabel("Email").fill(alice.email);
  await page.getByLabel("Password").fill("definitely-wrong-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("status").or(page.getByRole("alert")).first()).toContainText(/invalid/i);
  await expect(page).toHaveURL(/\/login/);
});

test("registration through the UI", async ({ page }) => {
  test.skip(!readState().autoconfirm, "Supabase requires email confirmation; UI registration would email a fake address.");
  const email = `e2e-register-${Date.now()}@example.com`;
  // teardown removes UI-registered users listed in extra_emails
  const { writeFileSync } = await import("node:fs");
  const { STATE_FILE } = await import("./support");
  const state = readState();
  writeFileSync(STATE_FILE, JSON.stringify({ ...state, extra_emails: [...(state.extra_emails || []), email] }));
  await page.goto("/register");
  await page.getByLabel("Display name").fill("New Researcher");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("a-strong-passw0rd!");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/dashboard/);
});

test("settings: update display name", async ({ page }) => {
  const { bob } = users();
  await signIn(page, bob);
  await page.goto("/settings");
  const field = page.getByLabel(/display name/i);
  await field.fill("Dr. Bob Tester");
  await page.getByRole("button", { name: /save/i }).first().click();
  await expect(page.getByText("Dr. Bob Tester").first()).toBeVisible();
  await page.reload();
  await expect(page.getByLabel(/display name/i)).toHaveValue("Dr. Bob Tester");
});
