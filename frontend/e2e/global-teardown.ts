import { existsSync, rmSync } from "node:fs";

import { FIXTURE_DIR, runBackendScript, STATE_FILE } from "./support";

export default async function globalTeardown() {
  if (existsSync(STATE_FILE)) runBackendScript(["-m", "scripts.e2e_users", "delete", STATE_FILE]);
  rmSync(FIXTURE_DIR, { recursive: true, force: true });
}
