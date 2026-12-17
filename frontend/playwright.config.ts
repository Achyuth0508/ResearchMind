import { defineConfig, devices } from "@playwright/test";

/** E2E against the real local stack: Next.js dev + FastAPI + the dev Supabase project.
 *  Throwaway users are created in globalSetup and deleted (with their files) in globalTeardown. */
const python = process.platform === "win32" ? "..\\.venv\\Scripts\\python" : "../.venv/bin/python";

export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  globalSetup: "./e2e/global-setup.ts",
  globalTeardown: "./e2e/global-teardown.ts",
  use: {
    baseURL: "http://localhost:3000",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: `${python} -m uvicorn app.main:app --port 8000`,
      cwd: "../backend",
      // The E2E suite covers the no-AI-key experience and must never spend real AI quota: blank the keys
      // for this server (process env overrides the root .env). Stop any dev API on :8000 before running.
      env: { ...process.env, GEMINI_API_KEY: "", FALLBACK_CHAT_API_KEY: "" } as Record<string, string>,
      url: "http://localhost:8000/health",
      reuseExistingServer: true,
      timeout: 60_000,
    },
    {
      // dev:clean wipes .next first: OneDrive sync corrupts it between runs (readlink EINVAL).
      command: "npm run dev:clean -- -p 3000",
      url: "http://localhost:3000/login",
      reuseExistingServer: true,
      timeout: 120_000,
    },
  ],
});
