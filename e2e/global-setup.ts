import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, '..');

export default async function globalSetup() {
  const e2eDataDir = process.env.ONTOLOGY_E2E_DATA_DIR || '/tmp/ontology-workbench-e2e-data';
  fs.rmSync(e2eDataDir, { recursive: true, force: true });

  const pythonBin = path.join(repoRoot, 'backend/.venv/bin/python');
  const materialsDir =
    process.env.ONTOLOGY_MATERIALS_DIR || '/Users/dp/.orca/bots/ontology-workbench/materials';
  const corpusDir =
    process.env.ONTOLOGY_CORPUS_DIR ||
    process.env.WORKBENCH_CORPUS_DIR ||
    '/Users/dp/.orca/bots/ontology-workbench/corpus';

  execFileSync(
    pythonBin,
    [
      '-m',
      'workbench.cli',
      'bootstrap-data',
      '--materials-dir',
      materialsDir,
      '--data-dir',
      e2eDataDir,
    ],
    {
      cwd: repoRoot,
      stdio: 'inherit',
    },
  );

  if (fs.existsSync(corpusDir)) {
    execFileSync(
      pythonBin,
      [
        '-m',
        'workbench.cli',
        'build-corpus',
        '--corpus-dir',
        corpusDir,
        '--data-dir',
        e2eDataDir,
      ],
      {
        cwd: repoRoot,
        stdio: 'inherit',
      },
    );
  }
}
