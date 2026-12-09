# Vendored FreeHand Runtime

- **Upstream repository**: https://github.com/microsoft/FreeHand
- **Upstream commit**: `7d37015`
- **License**: MIT (verbatim copy in [`LICENSE`](./LICENSE))

## Vendored Files

Copied verbatim from `microsoft/FreeHand@7d37015`:

- `src/freehand/runtime/__init__.py` → `__init__.py`
- `src/freehand/runtime/agent.py` → `agent.py` *(modified: 2 minimal host seams added; see below)*
- `src/freehand/runtime/auth.py` → `auth.py`
- `src/freehand/runtime/calltrace.py` → `calltrace.py`
- `src/freehand/runtime/compaction.py` → `compaction.py`
- `src/freehand/runtime/copilot.py` → `copilot.py`
- `src/freehand/runtime/progress.py` → `progress.py`
- `src/freehand/runtime/providers.py` → `providers.py`
- `src/freehand/runtime/run.sh` → `run.sh`
- `src/freehand/runtime/shellenv.py` → `shellenv.py`
- `src/freehand/runtime/wsclient.py` → `wsclient.py`
- `src/freehand/prompt.md` → `prompt.md` *(unchanged)*
- `LICENSE` → `LICENSE` *(unchanged)*

All files other than `agent.py` — including `prompt.md` and `tool_specs()` in `agent.py` — are **zero-diff** against `7d37015`.

## Modifications

Two surgical seams were added in `agent.py` (with zero change to default behavior when unset):

1. **OS sandbox wrapper seam (`bash_argv_wrapper`)**:
   - `agent.py` line 754 (`Agent.__init__`): `self.bash_argv_wrapper = None`
   - `agent.py` lines 1521–1527 (`Agent.tool_bash`): route `[shell, "-lc", cmd]` through `self.bash_argv_wrapper` when injected so every `bash` command runs inside macOS Seatbelt `sandbox-exec` or Linux Docker with a strict environment whitelist.

2. **Host-injected Function Calling tool seam (`extra_tools` / `tool_handlers`)**:
   - `agent.py` lines 755–756 (`Agent.__init__`) and line 767 (`Agent.tools`): `self.extra_tools = []`, `self.tool_handlers = {}`, returning `[*tool_specs(self.user), *self.extra_tools]`.
   - `agent.py` lines 1836–1844 (`Agent.run_turn`): dispatch registered `name in self.tool_handlers` alongside `bash` while preserving FreeHand's native `observe("tool_start"/"tool_end")`, `journal`, `transcript.json`, `[harness] turn …` status line, compaction, and `calltrace`.
