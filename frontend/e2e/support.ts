import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";

import { expect, type Page } from "@playwright/test";

export const STATE_FILE = path.join(__dirname, ".state", "users.json");
export const FIXTURE_DIR = path.join(__dirname, ".state");
export const BACKEND = path.join(__dirname, "..", "..", "backend");
export const PYTHON = path.join(BACKEND, "..", ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");

export type E2EUser = { id: string; email: string; password: string };
export type E2EState = { users: E2EUser[]; autoconfirm: boolean; extra_emails?: string[] };

export function runBackendScript(args: string[]) {
  return execFileSync(PYTHON, args, { cwd: BACKEND, encoding: "utf-8", stdio: ["ignore", "pipe", "pipe"] });
}

export function readState(): E2EState {
  if (!existsSync(STATE_FILE)) throw new Error("E2E users were not created.");
  return JSON.parse(readFileSync(STATE_FILE, "utf-8")) as E2EState;
}

export function users() {
  const [alice, bob] = readState().users;
  return { alice, bob };
}

export async function signIn(page: Page, user: E2EUser) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(user.email);
  await page.getByLabel("Password").fill(user.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/dashboard/);
}

export const paperPath = (name: string) => path.join(FIXTURE_DIR, name);
