import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, '..');

function ensureEmptyOrNewDir(dirPath: string, label: string) {
  if (fs.existsSync(dirPath)) {
    const entries = fs.readdirSync(dirPath);
    if (entries.length > 0) {
      throw new Error(
        `Refusing destructive reset of non-empty ${label} directory: ${dirPath}. Pass a fresh nonexistent path.`,
      );
    }
  } else {
    fs.mkdirSync(dirPath, { recursive: true });
  }
}

export default async function globalSetup() {
  const e2eDataDir = process.env.ONTOLOGY_E2E_DATA_DIR;
  if (!e2eDataDir) {
    throw new Error('ONTOLOGY_E2E_DATA_DIR must be set (fresh empty/nonexistent path).');
  }
  ensureEmptyOrNewDir(e2eDataDir, 'ONTOLOGY_E2E_DATA_DIR');

  const pythonBin = path.join(repoRoot, 'backend/.venv/bin/python');
  const materialsDir =
    process.env.ONTOLOGY_MATERIALS_DIR || '/Users/dp/.orca/bots/ontology-workbench/materials';
  const sharedRawCorpus = '/Users/dp/.orca/bots/ontology-workbench/corpus/raw';
  const corpusDir =
    process.env.ONTOLOGY_CORPUS_DIR || process.env.WORKBENCH_CORPUS_DIR;
  if (!corpusDir) {
    throw new Error('ONTOLOGY_CORPUS_DIR must be set (fresh empty/nonexistent path).');
  }

  if (path.resolve(corpusDir) !== '/Users/dp/.orca/bots/ontology-workbench/corpus') {
    ensureEmptyOrNewDir(corpusDir, 'ONTOLOGY_CORPUS_DIR');
    if (fs.existsSync(sharedRawCorpus)) {
      try {
        execFileSync('cp', ['-cR', sharedRawCorpus, path.join(corpusDir, 'raw')]);
      } catch {
        fs.cpSync(sharedRawCorpus, path.join(corpusDir, 'raw'), { recursive: true });
      }
    }
  }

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
