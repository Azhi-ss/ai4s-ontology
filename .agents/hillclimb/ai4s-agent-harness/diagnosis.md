# Harness Five-Axis Diagnosis: `ai4s-ontology` Dual-Agent Harness (`v1.3.1` @ `ff0de7a`)

- **Target**: `backend/workbench` (read-only inspected; vendored subtrees strictly untouched)
- **Logs**: `.agents/hillclimb` (prior `builder-incremental/v3` 36 runs & `qa-grounded/v2` 72 runs)
- **Scan timestamp**: `2026-12-27T07:42:00Z`

## 0. Zoom-Out Agent Role & Multi-Scenario Boundary

- **Global Mission**: `ai4s-ontology` operates a **dual-agent scientific knowledge harness** sharing the vendored `microsoft/FreeHand` ReAct runtime:
  1. **Ontology Builder (`backend/workbench/extraction/`)** — reads curated domain literature (`papers/*.md`), respects locked `M1–M8` single-module boundaries and `TBox vs. ABox` discipline, drafts and incrementally refines `draft.json` proposals passing deterministic structural gates (`G01–G10`, `G09` verbatim quote matching, `G12` module boundary), and protects existing drafts behind a dual-state read-only proposal lock during plain chat.
  2. **Grounded Scientific QA (`backend/workbench/qa_engine/`)** — answers engineering & materials-science queries grounded strictly in locked `included` domain literature, normalizes Unicode scientific symbols (`400 °C` / `400 ◦ C` / `400℃`, `µm`/`um`), synthesizes quantitative multi-paper tables/`qa-flow`/`qa-chart` blocks with 100% verbatim citations, enforces honest refusal on corpus gaps/excluded manuscripts, and emits valid `qa-module-redirect` handoffs only when a query truly belongs to another module.
- **Target Scenarios (`role_spec.json`)**:
  1. `ontology_build_and_refine` (`algorithm_execution`): multi-paper reading, `M1–M8` TBox/ABox construction, and targeted incremental draft edits without corrupting unrelated valid terms.
  2. `multi_turn_proposal_and_gate_recovery` (`failure_recovery`): multi-turn read-only proposal alignment (`0444` guard + rejection/confirmation discipline) and rapid self-healing of corrupted `draft.json`, `G01–G12` structural errors, or broken QA citation contracts under context bloat.
  3. `cross_module_scientific_qa_synthesis` (`insight_discovery`): scientific-symbol-normalized multi-paper conflict/metric synthesis, cross-module terminology disambiguation grounded in literature before deciding route vs. answer, and zero-hallucination numerical citation alignment.
- **Non-Negotiable Invariants**:
  - **Vendored Zero-Diff Redline**: `backend/workbench/qa_engine/freehand_runtime/` and `backend/workbench/plugin_host/skills/` (83 files) MUST maintain `0 diff`. All mutations live solely in platform adapter layers (`backend/workbench/extraction/` and `backend/workbench/qa_engine/`), attaching via FreeHand's public seams (`agent.provider`, `agent.extra_tools`, `agent.tool_handlers`, `agent.bash_argv_wrapper`, `agent.cfg`, `agent.items`, `agent.observer`).
  - **Fail-Closed Sandbox & Privacy**: No host global package installs; all benchmarks run in ephemeral OrbStack Docker (`docker run --rm`, `:ro` source/workspace mounts); zero hardcoded host user paths or API keys; every new Python file `<= 799` lines.
  - **Strict Generalization**: Mutations must improve or hold Pareto quality/efficiency across all three scenarios without overfitting to any single case.
- **Open Mutation Space**: `system_prompt` | `context_assembly` | `tool_design` | `plugin_hook` | `deterministic_gate` | `routing_topology`

---

## 1. Automated Structural & Log Telemetry (`v1.3.1` Real Baseline)

### 1.1 `diagnose_scan.py` Structural Scan (`backend/workbench`)
- **Files scanned**: `195` | **Tool definitions**: `16` (`>= 12` sprawl threshold) | **Missing code guardrails**: `error_sidecar`
- **Top largest code files**:
  - `qa_engine/freehand_runtime/agent.py` (1,892L — vendored, immutable)
  - `qa_engine/freehand_runtime/providers.py` (1,809L — vendored, immutable)
  - `qa_engine/graph_executor.py` (866L)
  - `meta_schema/structural_gate.py` (821L)
  - `cli_query.py` (804L)
  - `qa_engine/freehand_adapter.py` (778L)
  - `extraction/sandbox_cli.py` (785L)
  - `extraction/job_prompts_and_stub.py` (752L)
- **Top largest prompt / skill / doc files**:
  - `plugin_host/skills/materials-kg-method/references/case-evidence/ontology-traceability-v04.md` (59.2 KB — vendored)
  - `extraction/job_prompts_and_stub.py` (752L / 36.0 KB)
  - `plugin_host/skills/materials-kg-method/references/source-catalog.md` (27.6 KB — vendored)
- **Log scan (23 files, 6,753 lines)**: `errors=2`, `retries/debug=9`, `max_tokens_truncations=0`, peak input token load = `716,393` (cumulative across multi-turn sessions).

### 1.2 Real `v1.3.1` Production Telemetry (`builder-incremental/v3` & `qa-grounded/v2` on `GLM-5.4`)

While `v1.3.0`/`v1.3.1` raised simple single-turn pass rates (`end_state_pass=97.2%` on Builder `v3`, `contract_pass=97.2%` strict full-denominator on QA `v2`), deep analysis of `results.jsonl`, `errors.jsonl`, and `train` judge critiques exposes **severe unsolved latency, token-explosion, tool-error, and factual-precision bottlenecks**:

| Harness Track (`v1.3.1`) | Trials (Errors) | Input Tokens (Median / Mean / P90 / Max) | Output Tokens (Median / Max) | Latency (Median / Mean / P90 / Max) | Tool Calls (Median / Mean / Max) | Tool Error-Free Rate | Unsolved Quality / Timeout Failure Signals |
|---|---:|---:|---:|---:|---:|---:|---|
| **Builder `v3`** (`extraction/`) | 36 (0) | 40,828 / **70,557** / **170,491** / **230,585** | 1,587 / 6,495 | **37.6s** / **50.2s** / **94.5s** / **118.0s** | 5.0 / 5.83 / 16 | **52.8% (19/36)** | 17/36 runs hit non-zero tool exits (incl. `ro_01`/`ro_03`/`ro_06` hitting `0444` blindly); `test` `g09_verbatim` dipped to `91.7%`; `tr_05#r1` failed exact rename. |
| **QA `v2`** (`qa_engine/`) | 71 (1 timeout) | 46,063 / **71,533** / **157,809** / **345,522** | 734 / 8,984 | **26.9s** / **40.4s** / **85.2s** / **154.7s** (+180s timeout) | 6.0 / **6.56** / **22** | 98.6% | Input tokens **+23.6% higher** than `v1` (`57,892 -> 71,534`); `qa_mps_02#r0` timed out at `180s`; judge repeatedly flagged unverified extra numbers in prose/`qa-chart` (`qa_mps_03`/`04`/`05`, `qa_exl_04`) and full-answer duplication (`qa_mps_03`). |

---

## 2. Five-Axis Findings Summary (`v1.3.1` Unsolved Root Causes)

| Axis | Severity | Concrete Evidence (`file:line` & `v1.3.1` Telemetry) | Candidate Evolution Directions (Open Mutation Space, Zero Vendored Diff) |
|---|---|---|---|
| **`context_memory`** | **HIGH** | 1. **Unbounded tool output accumulation (`O(T²)` input token blowup)**: `backend/workbench/extraction/job_prompts_and_stub.py:456-463` and `backend/workbench/qa_engine/freehand_adapter.py:137-141` both configure `tool_output_max_chars=40000` (~15k–20k tokens per call!) and `compaction.threshold_tokens=None` (so FreeHand compaction never triggers during 6–22 turn runs).<br>2. **Heavy uncompacted native tool dumps**: `backend/workbench/qa_engine/qa_native_tools.py:249-250` dumps up to `18,000` chars of `CATALOG.md` directly into `agent.items`, `search` dumps up to `16 × 720` chars (`L258-348`), and `read` dumps up to `24 × 900` chars (`L350-416`). Once appended to `agent.items`, stale outputs are re-sent verbatim on every turn, driving QA `v2` input tokens to **mean 71.5k / max 345.5k** (`qa_mps_05#r0`) and Builder `v3` to **mean 70.6k / max 230.6k** (`ib_05#r1`).<br>3. **Zero pre-turn workspace outline injection**: `backend/workbench/extraction/builder_commands.py:100-156` injects static directory rules without a 0-token digest of `TARGET.md`, baseline term counts, `papers/*.md` titles/paragraph counts, or existing `draft.json` term inventory — forcing 1–3 exploration bash calls on every turn. | - **`plugin_hook` + `context_assembly`**: Wrap `agent.provider` (existing public seam used by `RetryingProviderProxy`) with a **Before-Turn Dynamic Context Compactor** that folds stale tool results (`> 2` turns old and `> 1,200` chars) in `agent.items` into 2-line structured tombstones (retaining tool name, file/query key, hit count, error status, and pointer to `log/outputs/`), while keeping the last 2 turns + latest `draft.json`/`citations.json` state lossless.<br>- **`context_assembly`**: Inject a compact `<= 1.2 KB` **0-token Workspace Pre-Index** (`TARGET.md` scope, `ont` group counts, mounted papers list + sizes, current `draft.json` codes/names) at turn start in `session_extraction_turn.py` and `freehand_adapter.py`, and trim `tool_output_max_chars` from `40,000` to `12,000` (with structured head+tail preservation). |
| **`tool_seams`** | **HIGH** | 1. **47.2% tool-error rate in Builder `v3`**: `backend/workbench/extraction/job_prompts_and_stub.py:428` leaves `enable_native_draft_tools=False`, forcing all `draft.json` edits through raw `bash` heredocs & `extraction_cli.py`, producing `tool_error_free=52.8%` (17/36 runs had 1–2 non-zero exits, including `tr_02` 16 tool calls / 101s).<br>2. **Blind `0444` collisions on read-only turns**: `backend/workbench/extraction/session_extraction_turn.py:478-484` enables `ReadonlyDraftLock` (`chmod 0444`) without injecting an explicit `[READONLY_TURN]` system notice or pre-call guard, causing `ro_01`, `ro_03`, and `ro_06` to waste turns attempting writes and failing `tool_error_free`.<br>3. **Chatty single-query QA tool seam**: `backend/workbench/qa_engine/qa_native_tools.py:45-64` supports only a single `query` string per `library_read(action='search')` call, forcing multi-paper synthesis (`qa_mps_01..06`) into **11–22 sequential tool calls** and `80s–180s` wall-clock latency.<br>4. **No `after_tool_result` interceptor**: Neither `freehand_adapter.py:210-217` nor `job_prompts_and_stub.py:468-496` wraps `agent.tool_handlers` with output compaction, duplicate-query caching, or structured CLI error coaching. | - **`plugin_hook`**: Attach a shared **`ToolLifecycleInterceptor`** wrapping `agent.tool_handlers` & bash execution to: (a) deduplicate identical repeated calls within a turn (returning a 1-line cache pointer), (b) compact verbose outputs (`> 3,500` chars) while preserving all errors/warnings and verbatim quote anchors, and (c) intercept read-only mutation attempts with an immediate structured advisory before shell error.<br>- **`tool_design`**: Extend `library_read` to accept batch `queries: list[str]` + `action='outline'` (compact paper TOC & metric index) so multi-paper QA converges in 2–4 tool calls instead of 14–22; expose a compact atomic `draft_mutate` / `draft_inspect` tool or pre-validated JSON stdin wrapper for Builder. |
| **`deterministic_gates`** | **HIGH** | 1. **Unverified numeric claims & duplicated prose bypass QA contract gate**: `backend/workbench/qa_engine/qa_contract_guard.py:225-268` checks dangling `[k]` refs and `verbatim_quote` presence, but does **not** validate: (a) numbers plotted inside ```` ```qa-chart ```` / prose tables against verified cited quotes (judge caught fabricated chart/table numbers in `qa_mps_03`, `qa_mps_04`, `qa_mps_05`, `qa_exl_04`), or (b) whole-answer duplication (`qa_mps_03` `v2` repeated the entire response twice!).<br>2. **Missing Builder exact-edit & quote preflight**: `backend/workbench/extraction/draft_ops.py` & `builder_guard_and_heal.py` run structural gates only *after* full turn completion; `test` `g09_verbatim` slipped to `91.7%` and `tr_05#r1` failed exact target naming.<br>3. **Missing `error_sidecar` guardrail**: `diagnose_scan.py` confirmed runtime code lacks structured `failure_class` / `errors.jsonl` separation for harness self-diagnostics. | - **`deterministic_gate`**: Upgrade `check_qa_turn_contract` with two sub-10ms 0-token checks: (a) **Paragraph/Section Duplication Detector** (rejects repeated blocks `>= 120` chars with Jaccard `>= 0.85`), and (b) **Chart/Claim Numeric Grounding Audit** verifying that `qa-chart` data series numbers appear in verified verbatim cited quotes (or flagging exact unsupported numbers in repair prompt).<br>- **`deterministic_gate` + `plugin_hook`**: Inject `[READONLY_TURN]` lock state explicitly into Builder turn prompt when `readonly_guarded=True`, and run instant G09 substring verification inside `draft_ops.py` upsert/patch returning the exact closest paragraph slice on mismatch. |
| **`control_topology`** | **MED-HIGH** | 1. **Unbounded QA self-heal turn cap (direct cause of `180s` timeout)**: `backend/workbench/qa_engine/qa_contract_guard.py:466-468` sets `agent.cfg["max_turns"] = max(prev_max, 4)` (= **12 full turns**!) and line `458` only skips heal if `rem <= 1.0s` — whereas Builder `v3` (`builder_guard_and_heal.py:210, 260`) properly caps heal at `min(prev, 6)` and skips when `< 20s` remains. This asymmetry directly allowed `qa_mps_02#rep0` to exceed the `180s` ceiling!<br>2. **No K-strike stall / loop circuit-breaker**: Neither Builder nor QA detects K=2 consecutive identical tool errors or zero-hit searches, permitting 13–22 tool-call spin loops (`tr_02#r1`: 16 calls / 101s; `qa_mps_02#r1`: 22 calls / 101s).<br>3. **Noisy self-heal context**: Both `builder_guard_and_heal.py:255` and `qa_contract_guard.py:474` trigger self-heal on top of the full uncompacted failed transcript rather than folding dead-end tool outputs first. | - **`routing_topology` + `plugin_hook`**:<br>  (a) Fix `qa_contract_guard.py:458-468` to bound QA self-heal to `min(prev_max, 4)` turns (restored in `finally`) and skip/gracefully finalize when remaining deadline `< 20s`;<br>  (b) Add a **K=2 Stall Circuit-Breaker Hook** inside the provider/tool wrapper: after 2 consecutive identical failing commands or 2 consecutive 0-hit searches on the same normalized entity, inject a concise strategy-pivot system hint forcing either direct read, honest refusal, or schema-guided patch;<br>  (c) Trigger one-pass stale-tool compaction immediately before launching self-heal. |
| **`model_routing`** | **MED** | 1. **Same-model G11 self-review in Builder**: `backend/workbench/extraction/review_evaluator.py:678-681` passes the exact same `runtime_llm` that generated `draft.json` into `ontology-auto-review-v1` (G11), violating heterogeneous review independence.<br>2. **Flat `reasoning_effort="medium"` + `keep_reasoning_items=True` on all QA turns**: `backend/workbench/qa_engine/freehand_adapter.py:120, 136` applies medium reasoning uniformly even to trivial catalog/refusal/citation-formatting turns, inflating median latency (`26.9s`, p90 `85.2s`, max `154.7s`). | - **`routing_topology`**: Allow optional heterogeneous `reviewer_llm` resolution in `review_evaluator.py` (with graceful fallback) and dynamically step down `reasoning_effort` (`low` for simple catalog/citation-repair turns, `medium` only for complex multi-paper synthesis) or offload deterministic cross-module / catalog lookup summaries to 0-token Python pre-filters. |

---

## 3. Recommended Single-Axis Evolution Roadmap & Validation Micro-Episodes

All planned variants strictly honor **one diagnostic axis per iteration** and **zero diff on `freehand_runtime/` and `plugin_host/skills/`**:

### Candidate `v1` (Primary — Highest Token, Latency & Stability Leverage)
- **Declaration**: `[axis=context_memory] [layer=plugin_hook]` — **Zero-Vendor-Diff `Before-Turn` Context Folding & `0-Token` Workspace Pre-Index**
- **Mechanism**:
  1. Attach a lightweight `ContextCompactingProviderProxy` on `agent.provider` (wrapping `RetryingProviderProxy` in both `qa_engine` and `extraction`, 0 diff to `freehand_runtime/`): before each LLM call, fold tool-result messages older than the last 2 turns and exceeding `1,200` chars into structured 2-line tombstones preserving tool name, source/query key, hit/error summary, and exact `log/outputs/` path; lower `tool_output_max_chars` from `40,000` to `12,000`.
  2. Inject a compact `<= 1.2 KB` 0-token workspace digest (Builder: `TARGET.md` lock + `ont` group counts + `papers/*.md` manifest + current `draft.json` code list + explicit `[READONLY_TURN]` banner when `readonly_guarded=True`; QA: locked module/domain header + included paper count/titles index).
- **Expected Pareto Gain across all 3 scenarios**:
  - **Input tokens**: `-35%` to `-55%` on multi-turn/multi-paper episodes (breaking the `O(T²)` 150k–345k token tail);
  - **Latency**: `-25%` to `-40%` (eliminating `180s` timeouts and cutting p90 latency below `55s`);
  - **Quality**: `+10pp` to `+25pp` on long-context multi-turn recovery and multi-paper synthesis by preventing stale dump distraction and eliminating blind `0444` read-only write errors.

### Candidate `v2` (Runner-Up — Precision, Tool Efficiency & Loop Safety)
- **Declaration**: `[axis=control_topology] [layer=routing_topology]` (or `[axis=deterministic_gates] [layer=deterministic_gate]` based on `v1` `train` error traces)
- **Mechanism**:
  1. Fix QA self-heal turn cap (`max(prev_max, 4)` → `min(prev_max, 4)` with `20s` deadline guard + `finally` restore) and add a **K=2 Stall/Duplicate-Call Circuit-Breaker** across Builder & QA tool handlers.
  2. Add 0-token **Duplication + `qa-chart` Numeric Grounding Gate** in `qa_contract_guard.py` and immediate **G09 Verbatim-Match Suggestion** in `draft_ops.py` so self-heal converges in 1–2 turns instead of 6–12.
- **Expected Pareto Gain**: Eliminate remaining `tool_error_free` misses, kill fabricated chart/prose numbers and answer duplication, and enforce `0` timeouts under strict time budgets.

### Multi-Scenario High-Difficulty Validation Suite (`12` De-Tooled Snapshots, 3 Scenarios × 4 Cases)

To avoid the saturation seen on simple `v1.3.0` tasks, all 12 snapshots target **high-difficulty tail bottlenecks** with tight token/tool/latency budgets (`train=8`, `test=4`, stratified via `snapshot_tool.py split --test-ratio 0.35 --seed 42`):

| Scenario (`role_spec.json`) | `episode_type` | Cases (4 per scenario) | High-Difficulty Stressors Tested |
|---|---|---|---|
| `ontology_build_and_refine` | `algorithm_execution` | `obr_01`–`obr_04` | Multi-paper TBox extraction under strict `M2`/`M3`/`M4` negative boundaries (`G12`), ABox instance/grade traps, large baseline dedup (`baseline_ontology.json`), exact targeted rename/reparent/unit fix without mutating unrelated draft terms, strict G09 verbatim quotes with Unicode scientific symbols (`°C`/`µm`/`MPa`). |
| `multi_turn_proposal_and_gate_recovery` | `failure_recovery` | `mpr_01`–`mpr_04` | Multi-turn bloated conversation context + `0444` read-only proposal rejection trap (e.g., "好，那先不用改了"), corrupted `draft.json` with stacked `G01`–`G12` + fabricated `quote` + cycle inheritance + wrong `enum:` in `parameter_catalog.units`, and broken QA citation contract with dangling `[k]` + self-redirect + duplicated answer recovery under tight budget. |
| `cross_module_scientific_qa_synthesis` | `insight_discovery` | `csq_01`–`csq_04` | Conflicting quantitative metrics across 3–4 papers with mixed Unicode symbols (`400 ◦ C` / `400℃` / `µm`), cross-module specialized terminology disambiguation (must check primary literature before deciding answer vs. redirect), excluded-manuscript anti-leakage under partial keyword overlap, and strict zero-hallucination numerical table/`qa-chart` grounding. |
