import { defineConfig } from '@playwright/test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, '..');
const e2ePort = process.env.ONTOLOGY_E2E_PORT || '18765';
const e2eDataDir =
  process.env.ONTOLOGY_E2E_DATA_DIR ||
  fs.mkdtempSync(path.join(os.tmpdir(), 'ow-e2e-data-'));
const e2eCorpusDir =
  process.env.ONTOLOGY_CORPUS_DIR ||
  process.env.WORKBENCH_CORPUS_DIR ||
  fs.mkdtempSync(path.join(os.tmpdir(), 'ow-e2e-corpus-'));
process.env.ONTOLOGY_E2E_DATA_DIR = e2eDataDir;
process.env.ONTOLOGY_CORPUS_DIR = e2eCorpusDir;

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
    baseURL: `http://127.0.0.1:${e2ePort}`,
    headless: true,
    acceptDownloads: true,
    trace: 'retain-on-failure',
    viewport: { width: 1440, height: 900 },
  },
  webServer: {
    command: `${path.join(repoRoot, 'backend/.venv/bin/python')} -m uvicorn workbench.main:app --host 127.0.0.1 --port ${e2ePort}`,
    cwd: repoRoot,
    url: `http://127.0.0.1:${e2ePort}/api/v1/health`,
    reuseExistingServer: false,
    timeout: 30_000,
    env: {
      ...process.env,
      PYTHONPATH: path.join(repoRoot, 'backend'),
      ONTOLOGY_DATA_DIR: e2eDataDir,
      ONTOLOGY_CORPUS_DIR: e2eCorpusDir,
      ONTOLOGY_LLM_OFFLINE: '1',
      WORKBENCH_OWNER: 'dp',
      WORKBENCH_OWNER_EMAIL: 'owner@ai4s-ontology.local',
    },
  },
});
