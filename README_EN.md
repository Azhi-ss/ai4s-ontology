<div align="center">

<img src="./frontend/public/logo.svg" alt="AI4S Ontology Logo" width="76" height="76" />

# AI4S Ontology

**Controlled Scientific Ontology Construction, Interactive Atlas & Evolution Platform for AI for Science**

[简体中文](./README.md) · [English](./README_EN.md)

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-296b68?style=flat-square)](#quick-start)
[![React 18 + Vite](https://img.shields.io/badge/Frontend-React%2018%20%2B%20Vite-296b68?style=flat-square)](#tech-stack)
[![AntV G6 5](https://img.shields.io/badge/Graph-AntV%20G6%205-b57750?style=flat-square)](#2-interactive-ontology-atlas-scholarly-atlas--antv-g6)
[![Docker + bwrap](https://img.shields.io/badge/Sandbox-Seatbelt%20%2F%20bwrap%20%2F%20Docker-5c6b66?style=flat-square)](#docker--team-deployment-tag-based-release--rollback)

</div>

---

**AI4S Ontology** is a TBox ontology engineering platform built for AI for Science and materials research teams. It unifies a top-level **M1–M8 scientific ontology skeleton**, **interactive multi-domain graph inspection**, an **evidence-grounded dual-agent harness**, and **dual-repository controlled release governance** under the restrained **Scholarly Atlas** design system (Warm Paper `#f4f1ea` · Ivory `#fffcf6` · Celadon `#296b68` · Copper `#b57750`).

## Interface Showcase

### Panorama V1.0 Skeleton (`M1–M8`)
![AI4S Ontology Panorama V1.0](./docs/images/panorama-m1-m8.png)

### Interactive Ontology Atlas (Scholarly Atlas & AntV G6)
![AI4S Ontology Interactive Atlas](./docs/images/ontology-atlas-g6.png)

### Dual-Agent Workspace (Ontology Builder & Knowledge QA)
![AI4S Ontology Dual-Agent Workspace](./docs/images/dual-agent-workspace.png)

---

## System Architecture

The platform enforces **Dual-Repo Physical Separation** and **least-privilege OS sandboxing**: this repository (`ai4s-ontology`) contains strictly domain-agnostic engine code, UI, and validation contracts, while domain ontology snapshots, domain-specific extraction rules, and immutable Git release tags live in a dedicated external asset repository (`ai4s-ontology-data`).

```mermaid
flowchart LR
    subgraph Client["Frontend Workbench (React 18 + TypeScript + AntV G6)"]
        UI1["Panorama Skeleton (V1.0 M1-M8)"]
        UI2["Ontology Atlas (Scholarly Atlas & Inspector)"]
        UI3["Dual Agents (QA Split Canvas & Builder)"]
        UI4["Review & Release (Diff & Release Center)"]
    end

    subgraph Backend["FastAPI Backend (Python 3.12 + SQLite WAL/FTS5)"]
        Auth["Team Auth (scrypt + HMAC Cookie)"]
        Meta["Meta-Schema & Gates (StructuralGate)"]
        Gov["Governance Engine (Review & Git Tagging)"]
        Harness["Dual-Agent Harness (Session Isolation + OS Sandbox)"]
        Export["Offline Compiler (Zero-Link Single-File HTML)"]
    end

    subgraph Storage["Dual-Repo Separated Storage"]
        DataRepo["Domain Asset Repo (ai4s-ontology-data)"]
        Corpus["Read-Only Corpus (External Paper Corpus)"]
        StateDB["Index & Review State (.workbench/state.sqlite3)"]
    end

    Client --> Auth
    Auth --> Meta
    Auth --> Gov
    Auth --> Harness
    Meta --> Export
    Gov --> DataRepo
    Gov --> StateDB
    Harness --> DataRepo
    Harness -. "Manifest-Gated Read-Only" .-> Corpus
```

---

## Four Core Capabilities

### 1. Panorama V1.0 Ontology Skeleton (`M1–M8`)
- **Orthogonal Ontic ⊥ Epistemic Decoupling**: Separates `OnticDomain` (**M1 Composition → M2 Process → M3 Structure → M4 Property → M5 Performance**) from `EpistemicDomain` (**M6 MethodTool → M7 CognitiveActivity → M8 ObservationData**).
- **`(Domain × Single Module)` Coordinate System**: Mounts cross-domain materials graphs (e.g., steel, aluminum alloys, LFP cathodes, and future domains) cleanly by module alongside upper-level standard alignments (CHAMEO / SOSA / Pure L0), keeping unbuilt modules explicitly blank.

### 2. Interactive Ontology Atlas (Scholarly Atlas & AntV G6)
- **Orthogonal Hierarchy Tree & Relation Topology**: Powered by **AntV G6 5** to visualize class inheritance chains, native vs. inherited attribute cards, and cross-module shared objects with instant M1–M8 module filtering.
- **Evidence-First Term Inspector (`AtlasTermInspector`)**: Displays term definitions, modeling rationale, external standard IRI alignments (e.g., EMMO), verbatim DOI evidence anchors with page/paragraph locations, an inline literature reader/PDF drawer, and one-click actions to ask questions or file change proposals from any node.

### 3. Minimalist Dual-Agent Harness
- **Per-Session Isolation & OS Sandboxing**: Concurrent sessions are isolated by `session_id` and executed inside network-isolated OS sandboxes (**macOS Seatbelt** or **Linux/Docker `bubblewrap`**), protecting server secrets and unincluded corpus files.
- **Knowledge QA Agent**: Split research canvas pairing a streaming reading view with a tabbed evidence/graph/literature workbench; uses the ontology graph as a silent retrieval backbone supplemented by controlled academic web search, strictly citing verifiable evidence and refusing unsupported claims.
- **Ontology Builder Agent**: On-demand skill loading with a `/search` → `/build` → `/refine` workflow that confirms modeling design before generating structured `TopicDraftBundle` drafts for formal review.

### 4. Dual-Repo Separation & Controlled Release Governance
- **Physical Code/Data Boundary**: Mounts `ai4s-ontology-data` via `ONTOLOGY_DATA_DIR`, allowing new scientific domains to onboard without touching platform code.
- **Deterministic Structural Gates & Git-Tagged Releases**: Supports `subgraph_upsert` incremental merges and `full_snapshot` reconciliation, automatic patch rebasing, six deterministic `StructuralGate` checks (including verbatim evidence verification), owner approval/rejection audit trails, and automatic `git tag <domain>/<version>` releases.
- **Zero-External-Link Offline HTML Compiler**: Compiles any release or draft into a self-contained single-file interactive HTML snapshot usable completely offline.

---

## Tech Stack

| Layer | Technologies |
| --- | --- |
| **Frontend** | React 18 · TypeScript 5 · Vite 5 · AntV G6 5 · KaTeX · Scholarly Atlas CSS Tokens |
| **Backend** | Python 3.12 · FastAPI · Pydantic v2 · SQLite (WAL + FTS5) · Uvicorn |
| **Security & Isolation** | `scrypt` password hashing + HMAC-SHA256 `HttpOnly` cookies · macOS Seatbelt / Linux `bubblewrap` |
| **Deployment** | Multi-arch Docker (`linux/amd64`, `linux/arm64`) · Caddy 2 (unbuffered SSE) · Git-tag deploy script |

---

## Repository Layout

```text
ai4s-ontology/
├── backend/                     # FastAPI backend & core ontology engines
│   ├── pyproject.toml           # Python package metadata (ai4s-ontology)
│   ├── workbench/
│   │   ├── main.py              # FastAPI entry point, API routes & SPA hosting
│   │   ├── auth.py              # Built-in team authentication, RBAC & rate limiting
│   │   ├── config.py            # Environment settings & smooth path fallback
│   │   ├── meta_schema/         # Meta-Schema contracts, Atlas V1, gates & offline HTML
│   │   ├── governance/          # Snapshot store, SQLite WAL/FTS5, proposals & Git releases
│   │   ├── extraction/          # Builder agent session runtime, academic search & sandbox
│   │   ├── qa_engine/           # QA agent, in-memory graph tool, sandbox bridge & LLM config
│   │   └── plugin_host/         # TopicDraftBundle importer & on-demand modeling skills
│   └── tests/                   # Backend unit & contract regression test suite
├── frontend/                    # React + Vite + TypeScript web application
│   ├── public/                  # Vector emblem (logo.svg) & browser icon (favicon.svg)
│   └── src/
│       ├── components/          # Panorama, AntV G6 Atlas, Dual Agents, Auth & Releases
│       └── styles/              # Scholarly Atlas unified CSS tokens & stylesheets
├── e2e/                         # Playwright end-to-end verification suite
├── docs/                        # Architecture blueprint, deployment guide, ADRs & screenshots
├── Dockerfile                   # Multi-arch production container (with bwrap & poppler-utils)
├── docker-compose.yml           # Dual-container stack (ai4s-ontology + Caddy)
├── deploy.sh                    # Tag-based deployment & rollback script
└── Makefile                     # Common dev, build, and test targets
```

---

## Quick Start

### Prerequisites
- Python `>= 3.11` (`3.12` + `uv` recommended)
- Node.js `>= 20` (`22` recommended)
- `poppler-utils` (`pdftotext` for PDF parsing) and `ripgrep` (`rg`)

### Local Development

```bash
# 1. Clone the platform repository
git clone https://github.com/Azhi-ss/ai4s-ontology.git
cd ai4s-ontology

# 2. Install backend virtualenv, frontend, and E2E dependencies
make install

# 3. (Optional) Bootstrap a standalone ontology asset repository from read-only materials
backend/.venv/bin/python -m workbench.cli bootstrap-data \
  --materials-dir /path/to/materials \
  --data-dir /path/to/ai4s-ontology-data

# 4. Build the frontend bundle and launch the same-origin full-stack server
make build
ONTOLOGY_DATA_DIR=/path/to/ai4s-ontology-data \
  backend/.venv/bin/uvicorn workbench.main:app --host 127.0.0.1 --port 8000
```

> **Backward-Compatible Configuration Paths**: LLM and search configuration resolves `ONTOLOGY_CONFIG_DIR` first, then defaults to `~/.ai4s-ontology/` with automatic fallback to `~/.ontology-workbench/` if present. Sibling data and corpus defaults similarly prefer `ai4s-ontology-data` / `ai4s-ontology-corpus` while falling back to legacy directory names.

---

## Testing & Verification

```bash
# Frontend TypeScript check & production build
npm --prefix frontend run build

# Full backend unit & contract test suite
make test
# or: backend/.venv/bin/python -m pytest backend/tests -v

# Full Playwright E2E suite (runs on an isolated ephemeral port)
make e2e
```

---

## Docker & Team Deployment (Tag-Based Release / Rollback)

With `WORKBENCH_AUTH_ENABLED=true`, the platform presents a formal Scholarly Atlas sign-in gate backed by built-in team accounts while keeping all LLM/search API keys strictly server-side.

![AI4S Ontology Formal Sign-In](./docs/images/formal-login.png)

```bash
# 1. First run: generates .env with random admin password and signing secret
./deploy.sh

# 2. Edit .env to configure LLM endpoints/keys and HOST_DATA_DIR / HOST_CORPUS_DIR
$EDITOR .env

# 3. Build and deploy from the latest Git release tag with health & bwrap fail-closed checks
./deploy.sh

# 4. Deploy a pinned tag or roll back to a previous release tag
./deploy.sh v1.1.0
```

For full deployment topology, automatic HTTPS via Caddy, AppArmor troubleshooting, and backup procedures, see [docs/DEPLOYMENT.md](./docs/DEPLOYMENT.md).

## Documentation

- [GLOSSARY.md](./GLOSSARY.md) — Domain terminology & bounded contexts
- [docs/ARCHITECTURE.md](./docs/ARCHITECTURE.md) — Architecture blueprint & dual-repo spec
- [docs/DEPLOYMENT.md](./docs/DEPLOYMENT.md) — Team Docker deployment & migration guide
- [CHANGELOG.md](./CHANGELOG.md) — Release history
