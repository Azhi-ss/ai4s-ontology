# Vendored FreeHand Runtime

- **Upstream repository**: https://github.com/microsoft/FreeHand
- **Upstream commit**: `7d37015`
- **License**: MIT (verbatim copy in [`LICENSE`](./LICENSE))

## Vendored Files

Copied verbatim from `microsoft/FreeHand@7d37015`:

- `src/freehand/runtime/__init__.py` → `__init__.py`
- `src/freehand/runtime/agent.py` → `agent.py` *(modified: 1 hook added; see below)*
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

Only one behavioral seam was added in `agent.py` so the host application can wrap `bash` commands in a mandatory OS sandbox (macOS Seatbelt `sandbox-exec` / Linux Docker) and a whitelisted subprocess environment without altering FreeHand's loop, prompt, tool schema, transcript handling, compaction, or calltrace.

1. **`agent.py` line 754 (`Agent.__init__`)**:
   - Added attribute:
     `self.bash_argv_wrapper: Callable[[list[str], str, dict[str, str]], tuple[list[str], str, dict[str, str]]] | None = None`
   - **Why**: Allow the Ontology Workbench adapter (`workbench/qa_engine/freehand_adapter.py`) to inject `sandbox.make_freehand_bash_wrapper(...)`. When `None` (default), behavior is identical to upstream FreeHand.

2. **`agent.py` lines 1519–1525 (`Agent.tool_bash`)**:
   - Replaced direct `subprocess.Popen(argv, cwd=cwd, ..., env=env)` with:
     ```python
     argv = [shell, "-lc", cmd]
     exec_cwd, exec_env = cwd, env
     if self.bash_argv_wrapper is not None:
         argv, exec_cwd, exec_env = self.bash_argv_wrapper(argv, exec_cwd, exec_env)
     p = subprocess.Popen(argv, cwd=exec_cwd, stdout=f, stderr=subprocess.STDOUT,
                          stdin=subprocess.DEVNULL, start_new_session=True, env=exec_env)
     ```
   - **Why**: Route every `bash` tool invocation through the OS sandbox wrapper (`sandbox-exec -p <profile>` on macOS, `docker run --network none --read-only` on Linux) with a strict environment whitelist and fail-closed refusal when no sandbox is available.
