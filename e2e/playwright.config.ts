import { defineConfig } from '@playwright/test';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, '..');
const e2eDataDir = '/tmp/ontology-workbench-e2e-data';

export default defineConfig({
  testDir: __dirname,
  testMatch: '*.spec.ts',
  fullyParallel: false,
  workers: 1,
  timeout: 60_000,
  expect: {
    timeout: 15_000,
  },
  reporter: [['list']],
  globalSetup: path.join(__dirname, 'global-setup.ts'),
  use: {
    baseURL: 'http://127.0.0.1:18765',
    headless: true,
    acceptDownloads: true,
    trace: 'retain-on-failure',
    viewport: { width: 1440, height: 900 },
  },
  webServer: {
    command: `${path.join(repoRoot, 'backend/.venv/bin/uvicorn')} workbench.main:app --host 127.0.0.1 --port 18765`,
    cwd: repoRoot,
    url: 'http://127.0.0.1:18765/api/v1/health',
    reuseExistingServer: false,
    timeout: 30_000,
    env: {
      ...process.env,
      ONTOLOGY_DATA_DIR: e2eDataDir,
      ONTOLOGY_CORPUS_DIR:
        process.env.ONTOLOGY_CORPUS_DIR || '/Users/dp/Projects/ontology-workbench-corpus',
      ONTOLOGY_LLM_OFFLINE: '1',
      WORKBENCH_OWNER: 'dp',
      WORKBENCH_OWNER_EMAIL: 'dp@dpdeMacBook-Pro-5.local',
    },
  },
});
