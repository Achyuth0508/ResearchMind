import { mkdirSync } from "node:fs";

import { FIXTURE_DIR, runBackendScript, STATE_FILE } from "./support";

export default async function globalSetup() {
  mkdirSync(FIXTURE_DIR, { recursive: true });
  runBackendScript(["-m", "scripts.e2e_users", "create", STATE_FILE]);
  // Realistic academic PDFs generated with PyMuPDF (same builder as the backend tests).
  runBackendScript([
    "-c",
    [
      "import sys",
      "from tests.test_intelligence import build_topic_paper",
      "open(sys.argv[1], 'wb').write(build_topic_paper('Sleep and Memory Consolidation', 'sleep'))",
      "open(sys.argv[2], 'wb').write(build_topic_paper('Exercise and Mood in Students', 'exercise'))",
      "open(sys.argv[3], 'wb').write(b'%PDF-1.7 broken file')",
    ].join("\n"),
    `${FIXTURE_DIR}/sleep-paper.pdf`,
    `${FIXTURE_DIR}/exercise-paper.pdf`,
    `${FIXTURE_DIR}/corrupted.pdf`,
  ]);
}
