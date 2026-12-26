"""Strict macOS Seatbelt sandbox for online ontology extraction: denies public internet except localhost loopback bridge."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any

from workbench.config import DEFAULT_CORPUS_DIR, DEFAULT_DATA_DIR
from workbench.qa_engine.sandbox import (
    AI4S_CORPUS_SYMLINK,
    LEGACY_CORPUS_SYMLINK,
    SandboxExecResult,
    bwrap_os_ro_args,
    detect_sandbox_status,
)

BWRAP_EXTRACTION_BRIDGE_SOCKET = "/run/wb-extraction-bridge.sock"


def _sbpl_escape(path: Path) -> str:
    return str(path).replace("\\", "\\\\").replace('"', '\\"')


def build_extraction_sandbox_env(
    *,
    repo_root: Path,
    session_dir: Path,
    bridge_port: int,
    bridge_token: str,
    bridge_socket_path: Path | None = None,
    draft_readonly: bool = False,
) -> dict[str, str]:
    """Build secret-free sandbox environment exposing ONLY the one-time loopback/Unix bridge endpoint."""
    sess_real = session_dir.resolve()
    tmp_dir = sess_real / ".tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    venv_bin = repo_root.resolve() / "backend" / ".venv" / "bin"
    sys_bin = Path(sys.executable).resolve().parent
    path_parts = [str(venv_bin)]
    if str(sys_bin) != str(venv_bin):
        path_parts.append(str(sys_bin))
    path_parts.append("/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin")
    bridge_url = (
        f"unix://{BWRAP_EXTRACTION_BRIDGE_SOCKET}"
        if bridge_socket_path is not None
        else f"http://127.0.0.1:{int(bridge_port)}"
    )
    return {
        "PATH": ":".join(path_parts),
        "HOME": str(sess_real),
        "TMPDIR": str(tmp_dir),
        "LANG": "en_US.UTF-8",
        "LC_ALL": "en_US.UTF-8",
        "PYTHONPATH": str(repo_root.resolve() / "backend"),
        "FREEHAND_SESSION": str(sess_real),
        "EXTRACTION_BRIDGE_URL": bridge_url,
        "EXTRACTION_BRIDGE_TOKEN": bridge_token,
        "EXTRACTION_DRAFT_READONLY": "1" if draft_readonly else "0",
    }


def build_extraction_seatbelt_profile(
    *,
    repo_root: Path,
    session_dir: Path,
    bridge_port: int,
    data_dir: Path | None = None,
    corpus_dir: Path | None = None,
    trace_dir: Path | None = None,
    extra_deny_paths: list[Path] | None = None,
) -> str:
    """Build macOS Seatbelt profile with `(deny default)` + `(deny network*)` + `(allow network-outbound (remote ip "localhost:<port>"))`.

    Strictly denies reading host secrets (`~/.pi`), `data_dir` (including `.workbench`, `.git`, unselected domains),
    `corpus_dir` (including `raw/` and `excluded_pending_review` files), and `trace_dir`, while allowing read-only
    access to `repo_root` (including vendored `plugin_host/skills/`) and read-write access ONLY to `session_dir`.
    """
    repo_real = repo_root.resolve()
    sess_real = session_dir.resolve()

    py_dirs: list[Path] = []
    venv_py = repo_real / "backend" / ".venv" / "bin" / "python"
    if venv_py.exists():
        py_dirs.append(venv_py.resolve().parents[1])
        py_dirs.append((repo_real / "backend" / ".venv").resolve())
    sys_py = Path(sys.executable).resolve().parents[1]
    if sys_py not in py_dirs:
        py_dirs.append(sys_py)

    py_rules = "\n".join(f'  (subpath "{_sbpl_escape(p)}")' for p in py_dirs)

    real_home = Path(os.path.expanduser("~"))
    deny_candidates: list[Path] = [
        repo_real / ".agents",
        DEFAULT_DATA_DIR,
        DEFAULT_CORPUS_DIR,
        AI4S_CORPUS_SYMLINK,
        LEGACY_CORPUS_SYMLINK,
        repo_real / ".env",
        real_home / ".pi",
        real_home / ".ssh",
        real_home / ".orca" / "bots" / "ontology-workbench" / "materials",
    ]
    if data_dir is not None:
        deny_candidates.append(data_dir)
    if corpus_dir is not None:
        deny_candidates.append(corpus_dir)
    if trace_dir is not None:
        deny_candidates.append(trace_dir)
    if extra_deny_paths:
        deny_candidates.extend(extra_deny_paths)

    dedup_denies: list[Path] = []
    for cand in deny_candidates:
        rp = cand.resolve() if cand.exists() else cand
        # Never block repo_real itself if tests run inside a temp workspace; session_dir is explicitly re-allowed below
        if rp == repo_real or repo_real.is_relative_to(rp):
            continue
        if rp not in dedup_denies:
            dedup_denies.append(rp)

    deny_rules = "\n".join(f'  (subpath "{_sbpl_escape(p)}")' for p in dedup_denies)

    return f"""(version 1)
(deny default)
(allow process*)
(allow signal (target self))
(allow sysctl-read)
(allow mach-lookup)
(allow file-read-metadata)
(allow file-read*
  (literal "/")
  (subpath "/usr")
  (subpath "/bin")
  (subpath "/sbin")
  (subpath "/System")
  (subpath "/Library")
  (subpath "/opt/homebrew")
  (subpath "/private/etc")
  (subpath "/private/var/db")
  (subpath "/private/var/select")
  (subpath "/dev")
{py_rules}
  (subpath "{_sbpl_escape(repo_real)}")
)
(deny file-read*
{deny_rules}
)
(allow file-read*
  (subpath "{_sbpl_escape(sess_real)}")
)
(allow file-write*
  (literal "/dev/null")
  (subpath "{_sbpl_escape(sess_real)}")
)
(deny file-write*
  (subpath "{_sbpl_escape(repo_real)}")
  (subpath "{_sbpl_escape(sess_real / 'skills')}")
)
(deny network*)
(allow network-outbound
  (remote ip "localhost:{int(bridge_port)}")
)
"""


def build_extraction_bwrap_argv(
    cmd_argv: list[str],
    *,
    repo_root: Path,
    session_dir: Path,
    bridge_socket_path: Path | None = None,
    trace_dir: Path | None = None,
    extra_deny_paths: list[Path] | None = None,
) -> list[str]:
    """Build hardened Linux `bwrap` argv for online extraction: denies internet, host data, vault, and audit dirs."""
    repo_real = repo_root.resolve()
    sess_real = session_dir.resolve()
    (sess_real / ".tmp").mkdir(parents=True, exist_ok=True)
    extra_ro: list[Path] = []
    venv_dir = repo_real / "backend" / ".venv"
    venv_py = venv_dir / "bin" / "python"
    if venv_py.exists():
        extra_ro.append(venv_py.resolve().parents[1])
        extra_ro.append(venv_dir.resolve())
    extra_ro.append(Path(sys.executable).resolve().parents[1])

    args = bwrap_os_ro_args(extra_ro_dirs=extra_ro)
    args.extend(["--ro-bind", str(repo_real), str(repo_real)])
    dotenv_path = repo_real / ".env"
    if dotenv_path.exists() or dotenv_path.is_symlink():
        args.extend(["--ro-bind", "/dev/null", str(dotenv_path)])
    agents_dir = repo_real / ".agents"
    if agents_dir.is_dir():
        args.extend(["--tmpfs", str(agents_dir)])
    elif agents_dir.exists() or agents_dir.is_symlink():
        args.extend(["--ro-bind", "/dev/null", str(agents_dir)])

    # Extraction sandbox never mounts data_dir or corpus_dir at all (zero host graph/corpus access)
    args.extend(["--bind", str(sess_real), str(sess_real)])
    for ro_rel in (
        "baseline",
        "baseline_ontology.json",
        "prompt.md",
        "extraction_cli.py",
        "skills",
    ):
        ro_path = sess_real / ro_rel
        if ro_path.exists():
            args.extend(["--ro-bind", str(ro_path), str(ro_path)])

    for deny_p in [trace_dir, *(extra_deny_paths or [])]:
        if deny_p is None:
            continue
        d_real = deny_p.resolve()
        try:
            d_real.relative_to(sess_real)
        except ValueError:
            continue
        if d_real.is_dir():
            args.extend(["--tmpfs", str(d_real)])
        elif d_real.exists():
            args.extend(["--ro-bind", "/dev/null", str(d_real)])

    if bridge_socket_path is not None and bridge_socket_path.exists():
        args.extend(["--bind", str(bridge_socket_path.resolve()), BWRAP_EXTRACTION_BRIDGE_SOCKET])

    args.extend(["--chdir", str(sess_real), "--"])
    args.extend(cmd_argv)
    return args


def make_extraction_freehand_bash_wrapper(
    *,
    repo_root: Path,
    session_dir: Path,
    bridge_port: int,
    bridge_token: str,
    bridge_socket_path: Path | None = None,
    data_dir: Path | None = None,
    corpus_dir: Path | None = None,
    trace_dir: Path | None = None,
    extra_deny_paths: list[Path] | None = None,
    draft_readonly: bool = False,
) -> Any:
    """Return `Agent.bash_argv_wrapper` enforcing Seatbelt (macOS) or Bubblewrap (Linux)."""

    def _wrap(
        argv: list[str], cwd: str, env: dict[str, str]
    ) -> tuple[list[str], str, dict[str, str]]:
        status = detect_sandbox_status()
        if not status.available or status.backend not in {"seatbelt", "bwrap"}:
            raise RuntimeError(
                f"Extraction sandbox requires macOS Seatbelt or Linux bwrap, got {status.backend!r}."
            )
        session_dir.mkdir(parents=True, exist_ok=True)
        sess_real = session_dir.resolve()
        strict_env = build_extraction_sandbox_env(
            repo_root=repo_root,
            session_dir=sess_real,
            bridge_port=bridge_port,
            bridge_token=bridge_token,
            bridge_socket_path=bridge_socket_path if status.backend == "bwrap" else None,
            draft_readonly=draft_readonly,
        )
        if len(argv) >= 3 and argv[1] == "-lc":
            inner = [argv[0], "-c", argv[2]]
        else:
            inner = list(argv)

        if status.backend == "bwrap":
            bwrap_argv = build_extraction_bwrap_argv(
                inner,
                repo_root=repo_root,
                session_dir=sess_real,
                bridge_socket_path=bridge_socket_path,
                trace_dir=trace_dir,
                extra_deny_paths=extra_deny_paths,
            )
            return (bwrap_argv, str(sess_real), strict_env)

        profile = build_extraction_seatbelt_profile(
            repo_root=repo_root,
            session_dir=sess_real,
            bridge_port=bridge_port,
            data_dir=data_dir,
            corpus_dir=corpus_dir,
            trace_dir=trace_dir,
            extra_deny_paths=extra_deny_paths,
        )
        return (
            ["/usr/bin/sandbox-exec", "-p", profile, *inner],
            str(sess_real),
            strict_env,
        )

    return _wrap


def run_extraction_sandboxed_command(
    command: str,
    *,
    repo_root: Path,
    session_dir: Path,
    bridge_port: int,
    bridge_token: str,
    bridge_socket_path: Path | None = None,
    data_dir: Path | None = None,
    corpus_dir: Path | None = None,
    timeout_sec: float = 20.0,
) -> SandboxExecResult:
    """Run a single bash command inside the extraction OS sandbox (Seatbelt on macOS, bwrap on Linux)."""
    status = detect_sandbox_status()
    wrapper = make_extraction_freehand_bash_wrapper(
        repo_root=repo_root,
        session_dir=session_dir,
        bridge_port=bridge_port,
        bridge_token=bridge_token,
        bridge_socket_path=bridge_socket_path,
        data_dir=data_dir,
        corpus_dir=corpus_dir,
    )
    argv, cwd, exec_env = wrapper(["/bin/bash", "-lc", command], str(session_dir), {})
    t0 = time.monotonic()
    proc = subprocess.run(
        argv,
        cwd=cwd,
        env=exec_env,
        capture_output=True,
        text=True,
        timeout=timeout_sec,
        check=False,
    )
    out = "\n".join(p for p in ((proc.stdout or "").strip(), (proc.stderr or "").strip()) if p)
    return SandboxExecResult(
        exit_code=proc.returncode,
        output=out,
        truncated=False,
        duration_ms=int((time.monotonic() - t0) * 1000),
        backend=status.backend,
    )
