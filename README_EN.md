<div align="center">

<img src="./docs/assets/hero-atlas-desk.svg" alt="AI4S Ontology — Scholarly Atlas Drafting Desk" width="100%" />

<br/>

<img src="./frontend/public/logo.svg" alt="AI4S Ontology Logo" width="56" height="56" />

# AI4S Ontology

**Compile scientific literature and engineering standards into verifiable, gated, Git-versioned living ontologies**

[简体中文](./README.md) · [English](./README_EN.md)

`Panorama V1.0 (M1–M8)` · `Scholarly Atlas & AntV G6` · `Seatbelt / bwrap Air-Gapped Sandboxes` · `Dual-Repo Git-Tag Governance`

<br/>

<img src="./docs/assets/status-ledger.svg" alt="AI4S Ontology v1.1.0 Status Ledger" width="100%" />

</div>

## 🧭 Core Workspaces & Dual-Repo Governance

Inspect the platform directly through its five foundational engineering views:

<table>
<tr>
<td width="50%" valign="top">
<a href="./docs/ARCHITECTURE.md"><img src="./docs/assets/card-panorama-m1-m8.svg" alt="Panorama V1.0 M1–M8 Orthogonal Skeleton" width="100%" /></a>
<br/><b>Panorama V1.0 · Orthogonal M1–M8 Spine</b> <sub><a href="./docs/ARCHITECTURE.md">Architecture</a> · <a href="./docs/images/panorama-m1-m8.png">Live Shot</a></sub>
<br/><sub>Decouples physical causality <code>OnticDomain (M1–M5)</code> from observational provenance <code>EpistemicDomain (M6–M8)</code> along strict <code>(Domain × Single Module)</code> coordinates aligned with <code>CHAMEO / SOSA / Pure L0</code>, keeping unbuilt slots explicitly blank.</sub>
</td>
<td width="50%" valign="top">
<a href="./docs/UI-SPEC.md"><img src="./docs/assets/card-atlas-g6.svg" alt="Scholarly Atlas and AntV G6 Graph" width="100%" /></a>
<br/><b>Scholarly Atlas &amp; AntV G6 Graph</b> <sub><a href="./docs/UI-SPEC.md">UI Spec</a> · <a href="./docs/images/ontology-atlas-g6.png">Live Shot</a></sub>
<br/><sub>Renders orthogonal class-inheritance trees, native/inherited attribute cards, and relation topologies on AntV G6 5; <code>AtlasTermInspector</code> unifies modeling rationale, <code>EMMO</code> alignments, verbatim DOI/page anchors, and an inline PDF reader drawer.</sub>
</td>
</tr>
<tr>
<td width="50%" valign="top">
<a href="./docs/EXTRACTION-SPEC.md"><img src="./docs/assets/card-builder-agent.svg" alt="AGENT 01 Ontology Builder" width="100%" /></a>
<br/><b>Ontology Builder · AGENT 01</b> <sub><a href="./docs/EXTRACTION-SPEC.md">Extraction Spec</a> · <a href="./docs/images/dual-agent-workspace.png">Live Shot</a></sub>
<br/><sub>Locks each authoring session to a single module coordinate and loads modeling skills on demand through <code>/search → /build → /refine</code>; enforces <code>G12</code> negative boundary checks and layered review tables before emitting a structured <code>TopicDraftBundle</code>.</sub>
</td>
<td width="50%" valign="top">
<a href="./docs/EXTRACTION-SPEC.md"><img src="./docs/assets/card-qa-agent.svg" alt="AGENT 02 Citation-Bound Knowledge QA" width="100%" /></a>
<br/><b>Citation-Bound Knowledge QA · AGENT 02</b> <sub><a href="./docs/EXTRACTION-SPEC.md">QA Spec</a> · <a href="./docs/images/dual-agent-workspace.png">Live Shot</a></sub>
<br/><sub>Pairs a streaming reading column with a 3-tab research canvas (Evidence Cards / Graph Locator / Full-Text &amp; PDF), combining TBox multi-hop traversal with controlled academic search, deterministic <code>citations.json</code> checks, zero-evidence refusal, and cross-module routing.</sub>
</td>
</tr>
<tr>
<td colspan="2" valign="top">
<a href="./docs/DEPLOYMENT.md"><img src="./docs/assets/card-dual-repo-governance.svg" alt="Dual-Repo Separation, StructuralGate and Container Sandbox Topology" width="100%" /></a>
<br/><b>Dual-Repo Separation, StructuralGate &amp; Tag-Gated Releases</b> <sub><a href="./docs/ARCHITECTURE.md">Dual-Repo Spec</a> · <a href="./docs/DEPLOYMENT.md">Deployment</a></sub>
<br/><sub>Decouples domain-agnostic engine code (<code>ai4s-ontology</code>) from versioned ontology assets (<code>ai4s-ontology-data</code>) via <code>ONTOLOGY_DATA_DIR</code>; validates <code>subgraph_upsert</code> patches and auto-rebases through six deterministic <code>StructuralGate</code> rules before stamping immutable <code>git tag &lt;domain&gt;/&lt;version&gt;</code> releases and compiling zero-link single-file offline <code>atlas.html</code> snapshots.</sub>
</td>
</tr>
</table>

<details>
<summary><b>📸 Live High-Resolution Interface Screenshots (Panorama · AntV G6 Atlas · Domain Agents · Team Sign-In)</b></summary>
<br/>
<table>
<tr>
<td width="50%" valign="top">
<img src="./docs/images/panorama-m1-m8.png" alt="Panorama V1.0 Live Screenshot" width="100%" />
<br/><sub><b>Panorama V1.0</b> · <code>OnticDomain × EpistemicDomain</code> orthogonal alignment view</sub>
</td>
<td width="50%" valign="top">
<img src="./docs/images/ontology-atlas-g6.png" alt="Interactive Ontology Atlas Live Screenshot" width="100%" />
<br/><sub><b>Scholarly Atlas</b> · AntV G6 inheritance tree &amp; <code>AtlasTermInspector</code> verbatim provenance</sub>
</td>
</tr>
<tr>
<td width="50%" valign="top">
<img src="./docs/images/dual-agent-workspace.png" alt="Domain Agents Plaza Live Screenshot" width="100%" />
<br/><sub><b>Domain Agents Hub</b> · Ontology Builder &amp; Citation-Bound Knowledge QA entry</sub>
</td>
<td width="50%" valign="top">
<img src="./docs/images/formal-login.png" alt="Formal Team Sign-In Live Screenshot" width="100%" />
<br/><sub><b>Controlled Team Sign-In</b> · Server-hosted API keys &amp; admin-governed access</sub>
</td>
</tr>
</table>
</details>

## ⚡ Quick Start & Deployment

Tag-pinned multi-arch Docker deployment (`ai4s-ontology + Caddy 2` with unbuffered SSE) for Linux servers or Apple Silicon Mac mini (OrbStack):

```bash
./deploy.sh                  # 1. Initialize .env with random admin password & HMAC signing secret
$EDITOR .env                 # 2. Configure LLM endpoint/key plus HOST_DATA_DIR & HOST_CORPUS_DIR
./deploy.sh                  # 3. Build from latest Git tag, start stack & run fail-closed bwrap check
./deploy.sh v1.1.0           # 4. Deploy a specific release tag or roll back in one command
```

Local single-user development (auth-free by default, protected by macOS Seatbelt sandboxing) and verification:

```bash
make install                 # Create Python 3.12 venv and install backend, frontend & Playwright deps
make bootstrap               # (Optional) Idempotently initialize ../ai4s-ontology-data from materials
make build && make dev-backend
make test && make e2e        # Run backend contract tests & isolated-port Playwright E2E suite
```

- **Controlled Team Access**: Enabling `WORKBENCH_AUTH_ENABLED=true` enforces admin-managed team accounts (`scrypt` + HMAC `HttpOnly` cookies) while keeping all LLM and search API keys strictly on the server.
- **Smooth Path Compatibility**: Configuration resolves `ONTOLOGY_CONFIG_DIR` first, then `~/.ai4s-ontology/` (with automatic fallback to `~/.ontology-workbench/`), while sibling data and corpus paths default to `../ai4s-ontology-data` and `../ai4s-ontology-corpus`.

<div align="center">
<br/>
<img src="./docs/assets/archival-strip.svg" alt="AI4S Ontology Archival Monograph Emblems" width="92%" />
<br/><br/>
<sub>Deep Dives → <a href="./GLOSSARY.md">Glossary</a> · <a href="./docs/ARCHITECTURE.md">Architecture Blueprint</a> · <a href="./docs/EXTRACTION-SPEC.md">Extraction &amp; Verbatim Gate Spec</a> · <a href="./docs/UI-SPEC.md">UI Spec</a> · <a href="./docs/DEPLOYMENT.md">Docker Deployment</a> · <a href="./docs/adr/">ADR 0001–0016</a> · <a href="./CHANGELOG.md">Changelog (v1.1.0)</a></sub>
</div>

## License

This **code repository** (`ai4s-ontology`) is licensed under **AGPL-3.0-only** (GNU Affero General Public License v3.0); the verbatim text is in [`LICENSE`](./LICENSE). Original licenses of bundled third-party components, and the parts whose re-licensing is not confirmed, are listed in [`NOTICE`](./NOTICE).

**Ontology data, source papers and extraction snapshots are not covered by this code license**: they are not part of this repository, and are governed separately by the independent ontology-asset data repository (`ai4s-ontology-data`) and the read-only out-of-Git corpus directory (`ai4s-ontology-corpus`).
