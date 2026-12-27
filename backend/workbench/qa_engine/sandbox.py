"""System-level OS sandbox (macOS Seatbelt / Linux Bubblewrap & Docker) for FreeHand bash execution."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from workbench.qa_engine.sandbox_linux import (
    AI4S_CORPUS_SYMLINK,
    BWRAP_QA_BRIDGE_SOCKET,
    LEGACY_CORPUS_SYMLINK,
    _build_docker_scope_args,
    _collect_denied_scope_paths,
    _read_head_version_fallback,
    _resolve_corpus_deny_paths,
    build_bwrap_argv,
    build_docker_argv,
    build_strict_docker_argv,
    bwrap_os_ro_args,
    format_allowed_scopes_env,
    probe_bwrap_available,
)

MAX_BASH_OUTPUT_BYTES = 6144
DEFAULT_BASH_TIMEOUT_SEC = 20.0


@dataclass(frozen=True)
class SandboxStatus:
    """Public sandbox runtime availability state."""

    available: bool
    backend: str
    label: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "available": self.available,
            "backend": self.backend,
            "label": self.label,
        }


@dataclass(frozen=True)
class SandboxExecResult:
    """Result from one sandboxed bash execution."""

    exit_code: int
    output: str
    truncated: bool
    duration_ms: int
    backend: str


def _sbpl_path(path: Path) -> str:
    return str(path).replace("\\", "\\\\").replace('"', '\\"')


def _format_sbpl_deny_rules(paths: list[Path]) -> str:
    """Format deduplicated Seatbelt `(literal ...)` / `(subpath ...)` file-read deny rules."""
    seen: list[Path] = []
    for p in paths:
        if p not in seen:
            seen.append(p)
    return "\n".join(
        f'  (literal "{_sbpl_path(p)}")'
        if p.is_file() or p.suffix == ".json"
        else f'  (subpath "{_sbpl_path(p)}")'
        for p in seen
    )


def detect_sandbox_status() -> SandboxStatus:
    """Detect mandatory sandbox backend; never falls back to unsandboxed host shell."""
    pref = (os.environ.get("WORKBENCH_SANDBOX") or "").strip().lower()
    sys_name = platform.system().lower()

    if pref == "bwrap":
        ok, detail = probe_bwrap_available()
        if ok:
            return SandboxStatus(True, "bwrap", "Bubblewrap (bwrap) 已启用")
        return SandboxStatus(False, "unavailable", f"沙箱不可用 ({detail})")

    if pref == "docker":
        if shutil.which("docker"):
            return SandboxStatus(True, "docker", "Docker 已启用")
        return SandboxStatus(False, "unavailable", "沙箱不可用 (docker missing)")

    if pref == "seatbelt" or (not pref and sys_name == "darwin"):
        if Path("/usr/bin/sandbox-exec").is_file():
            return SandboxStatus(True, "seatbelt", "Seatbelt 已启用")
        return SandboxStatus(False, "unavailable", "沙箱不可用 (sandbox-exec missing)")

    if sys_name == "linux":
        bwrap_ok, bwrap_detail = probe_bwrap_available()
        if bwrap_ok:
            return SandboxStatus(True, "bwrap", "Bubblewrap (bwrap) 已启用")
        if shutil.which("docker"):
            return SandboxStatus(True, "docker", "Docker 已启用")
        return SandboxStatus(False, "unavailable", f"沙箱不可用 ({bwrap_detail})")

    return SandboxStatus(False, "unavailable", "沙箱不可用")


def _truncate_utf8(raw_text: str, max_bytes: int = MAX_BASH_OUTPUT_BYTES) -> tuple[str, bool]:
    encoded = raw_text.encode("utf-8", errors="replace")
    if len(encoded) <= max_bytes:
        return raw_text, False
    sliced = encoded[:max_bytes].decode("utf-8", errors="ignore")
    max_kb = max(1, max_bytes // 1024)
    notice = (
        f"\n...[输出已截断至 {max_kb}KB；禁止整份 cat 大 JSON，请改用精确切片或查询："
        "python -m workbench.cli query detail --domain <id> --term <name> [--full] | "
        "query search --domain <id> --q <kw> | "
        "jq '.entity_types[:5]' file.json | rg -n -C 2 '关键词' file.json | head -c 3000 file.txt]..."
    )
    return sliced + notice, True


def _build_clean_env(
    data_dir: Path,
    repo_root: Path,
    session_dir: Path,
    *,
    allowed_scopes: list[dict[str, str]] | None = None,
) -> dict[str, str]:
    import sys

    sess_real = session_dir.resolve()
    tmp_dir = sess_real / ".tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    venv_bin = (repo_root.resolve() / "backend" / ".venv" / "bin")
    active_py_bin = Path(sys.executable).parent
    sys_bin = Path(sys.executable).resolve().parent
    path_parts: list[str] = []
    for cand in (venv_bin, active_py_bin, sys_bin):
        s_cand = str(cand)
        if s_cand and s_cand not in path_parts:
            path_parts.append(s_cand)
    path_parts.append("/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin")
    env = {
        "PATH": ":".join(path_parts),
        "HOME": str(sess_real),
        "TMPDIR": str(tmp_dir),
        "LANG": "en_US.UTF-8",
        "LC_ALL": "en_US.UTF-8",
        "ONTOLOGY_DATA_DIR": str(data_dir.resolve()),
        "PYTHONPATH": str((repo_root.resolve() / "backend")),
    }
    if allowed_scopes is not None:
        env["WORKBENCH_ALLOWED_SCOPES"] = format_allowed_scopes_env(allowed_scopes)
    return env


def _build_seatbelt_profile(
    data_dir: Path,
    repo_root: Path,
    session_dir: Path,
    *,
    allowed_scopes: list[dict[str, str]] | None = None,
    corpus_dir: Path | None = None,
) -> str:
    import sys

    data_real = data_dir.resolve()
    repo_real = repo_root.resolve()
    sess_real = session_dir.resolve()
    venv_dir = repo_real / "backend" / ".venv"
    venv_py = venv_dir / "bin" / "python"
    active_prefix = Path(sys.prefix).resolve()
    active_py_real = Path(sys.executable).resolve().parents[1]
    py_real_dir = venv_py.resolve().parents[1] if venv_py.exists() else active_py_real
    venv_real_dir = venv_dir.resolve() if venv_dir.exists() else active_prefix
    extra_py_allows: list[str] = []
    for extra_p in (active_prefix, active_py_real):
        if extra_p not in (py_real_dir, venv_real_dir) and extra_p.exists():
            extra_py_allows.append(f'  (subpath "{_sbpl_path(extra_p)}")')
    extra_py_allow_str = ("\n" + "\n".join(extra_py_allows)) if extra_py_allows else ""

    deny_paths: list[Path] = [
        data_real / ".git",
        data_real / ".workbench",
        repo_real / ".env",
        repo_real / ".agents",
        *_collect_denied_scope_paths(data_real, allowed_scopes),
        *_resolve_corpus_deny_paths(data_real, repo_real, sess_real, corpus_dir=corpus_dir),
    ]
    deny_rules_str = _format_sbpl_deny_rules(deny_paths)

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
  (subpath "{py_real_dir}")
  (subpath "{venv_real_dir}"){extra_py_allow_str}
  (subpath "{repo_real}")
  (subpath "{data_real}")
  (subpath "{sess_real}")
)
(deny file-read*
{deny_rules_str}
)
(allow file-read*
  (subpath "{sess_real}")
)
(allow file-write*
  (literal "/dev/null")
  (subpath "{sess_real}")
)
(deny file-write*
  (subpath "{data_real}/.git")
  (subpath "{repo_real}")
)
"""


def run_sandboxed_bash(
    command: str,
    *,
    data_dir: Path,
    repo_root: Path,
    session_dir: Path,
    timeout_sec: float = DEFAULT_BASH_TIMEOUT_SEC,
    max_output_bytes: int = MAX_BASH_OUTPUT_BYTES,
    allowed_scopes: list[dict[str, str]] | None = None,
) -> SandboxExecResult:
    """Execute bash inside OS sandbox (Seatbelt or Docker); refuse when unavailable."""
    status = detect_sandbox_status()
    if not status.available:
        return SandboxExecResult(
            exit_code=126,
            output="Sandbox unavailable: refusing unsandboxed bash execution.",
            truncated=False,
            duration_ms=0,
            backend="unavailable",
        )

    session_dir.mkdir(parents=True, exist_ok=True)
    sess_real = session_dir.resolve()
    data_real = data_dir.resolve()
    repo_real = repo_root.resolve()
    clean_env = _build_clean_env(
        data_real, repo_real, sess_real, allowed_scopes=allowed_scopes
    )
    started = time.monotonic()

    if status.backend == "seatbelt":
        profile = _build_seatbelt_profile(
            data_real, repo_real, sess_real, allowed_scopes=allowed_scopes
        )
        argv = ["/usr/bin/sandbox-exec", "-p", profile, "/bin/bash", "-c", command]
        cwd = str(sess_real)
        exec_env = clean_env
    elif status.backend == "bwrap":
        argv = build_bwrap_argv(
            ["/bin/bash", "-c", command],
            data_real=data_real,
            repo_real=repo_real,
            sess_real=sess_real,
            allowed_scopes=allowed_scopes,
        )
        cwd = str(sess_real)
        exec_env = clean_env
    else:
        argv = build_docker_argv(
            command,
            data_real=data_real,
            repo_real=repo_real,
            sess_real=sess_real,
            allowed_scopes=allowed_scopes,
        )
        cwd = str(sess_real)
        exec_env = {"PATH": clean_env["PATH"], "LANG": "en_US.UTF-8"}

    try:
        proc = subprocess.run(
            argv,
            cwd=cwd,
            env=exec_env,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
        combined = proc.stdout or ""
        if proc.stderr:
            combined = f"{combined}\n{proc.stderr}".strip() if combined else proc.stderr
        clipped, was_trunc = _truncate_utf8(combined.strip(), max_output_bytes)
        elapsed_ms = int((time.monotonic() - started) * 1000)
        return SandboxExecResult(
            exit_code=proc.returncode,
            output=clipped,
            truncated=was_trunc,
            duration_ms=elapsed_ms,
            backend=status.backend,
        )
    except subprocess.TimeoutExpired as exc:
        out_raw = ""
        if isinstance(exc.stdout, bytes):
            out_raw = exc.stdout.decode("utf-8", errors="replace")
        elif isinstance(exc.stdout, str):
            out_raw = exc.stdout
        clipped, _ = _truncate_utf8(
            f"{out_raw}\n[Command timed out after {timeout_sec}s]".strip(),
            max_output_bytes,
        )
        elapsed_ms = int((time.monotonic() - started) * 1000)
        return SandboxExecResult(
            exit_code=124,
            output=clipped,
            truncated=True,
            duration_ms=elapsed_ms,
            backend=status.backend,
        )


# ---- Strict sandbox wrappers for vendored FreeHand runtime ----


def build_strict_env(
    data_dir: Path,
    repo_root: Path,
    session_dir: Path,
    *,
    allowed_scopes: list[dict[str, str]] | None = None,
    bridge_port: int | None = None,
    bridge_token: str | None = None,
    bridge_socket_path: Path | None = None,
) -> dict[str, str]:
    """Return a strictly whitelisted subprocess environment with zero host secrets."""
    import sys

    sess_real = session_dir.resolve()
    tmp_dir = sess_real / ".tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    venv_bin = repo_root.resolve() / "backend" / ".venv" / "bin"
    active_py_bin = Path(sys.executable).parent
    sys_bin = Path(sys.executable).resolve().parent
    path_parts: list[str] = []
    for cand in (venv_bin, active_py_bin, sys_bin):
        s_cand = str(cand)
        if s_cand and s_cand not in path_parts:
            path_parts.append(s_cand)
    path_parts.append("/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin")
    env = {
        "PATH": ":".join(path_parts),
        "HOME": str(sess_real),
        "TMPDIR": str(tmp_dir),
        "TEMP": str(tmp_dir),
        "TMP": str(tmp_dir),
        "LANG": "en_US.UTF-8",
        "LC_ALL": "en_US.UTF-8",
        "ONTOLOGY_DATA_DIR": str(data_dir.resolve()),
        "PYTHONPATH": str(repo_root.resolve() / "backend"),
        "FREEHAND_SESSION": str(sess_real),
    }
    if allowed_scopes is not None:
        env["WORKBENCH_ALLOWED_SCOPES"] = format_allowed_scopes_env(allowed_scopes)
    if bridge_socket_path is not None and bridge_token:
        env["QA_SEARCH_BRIDGE_URL"] = f"unix://{BWRAP_QA_BRIDGE_SOCKET}"
        env["QA_SEARCH_BRIDGE_TOKEN"] = bridge_token
    elif bridge_port and bridge_port > 0 and bridge_token:
        env["QA_SEARCH_BRIDGE_URL"] = f"http://127.0.0.1:{int(bridge_port)}"
        env["QA_SEARCH_BRIDGE_TOKEN"] = bridge_token
    return env


def build_strict_seatbelt_profile(
    data_dir: Path,
    repo_root: Path,
    session_dir: Path,
    *,
    trace_dir: Path | None = None,
    allowed_scopes: list[dict[str, str]] | None = None,
    corpus_dir: Path | None = None,
    bridge_port: int | None = None,
) -> str:
    """Build hardened Seatbelt profile denying .workbench/, trace_dir, public internet, and unselected graph scopes."""
    import sys

    data_real = data_dir.resolve()
    repo_real = repo_root.resolve()
    sess_real = session_dir.resolve()
    (sess_real / ".tmp").mkdir(parents=True, exist_ok=True)
    workbench_real = data_real / ".workbench"

    py_dirs: list[Path] = []
    venv_dir = repo_real / "backend" / ".venv"
    venv_py = venv_dir / "bin" / "python"
    if venv_py.exists():
        py_dirs.append(venv_py.resolve().parents[1])
        if venv_dir.resolve() not in py_dirs:
            py_dirs.append(venv_dir.resolve())
    for extra_py in (Path(sys.prefix).resolve(), Path(sys.executable).resolve().parents[1]):
        if extra_py.exists() and extra_py not in py_dirs:
            py_dirs.append(extra_py)

    py_rules = "\n".join(f'  (subpath "{_sbpl_path(p)}")' for p in py_dirs)

    real_home = Path(os.path.expanduser("~"))
    deny_read_paths: list[Path] = [
        workbench_real,
        data_real / ".git",
        repo_real / ".env",
        repo_real / ".agents",
    ]
    for sensitive in (real_home / ".pi", real_home / ".ssh"):
        s_real = sensitive.resolve() if sensitive.exists() else sensitive
        if not (
            repo_real == s_real
            or repo_real.is_relative_to(s_real)
            or data_real == s_real
            or data_real.is_relative_to(s_real)
        ):
            deny_read_paths.append(s_real)
    if trace_dir is not None:
        deny_read_paths.append(trace_dir.resolve())
    deny_read_paths.extend(_collect_denied_scope_paths(data_real, allowed_scopes))
    deny_read_paths.extend(
        _resolve_corpus_deny_paths(data_real, repo_real, sess_real, corpus_dir=corpus_dir)
    )
    deny_read_rules = _format_sbpl_deny_rules(deny_read_paths)

    net_rules = "(deny network*)\n"
    if bridge_port and int(bridge_port) > 0:
        net_rules += (
            "(allow network-outbound\n"
            f'  (remote ip "localhost:{int(bridge_port)}")\n'
            ")\n"
        )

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
  (subpath "{_sbpl_path(repo_real)}")
  (subpath "{_sbpl_path(data_real)}")
)
(deny file-read*
{deny_read_rules}
)
(allow file-read*
  (subpath "{_sbpl_path(sess_real)}")
)
(allow file-write*
  (literal "/dev/null")
  (subpath "{_sbpl_path(sess_real)}")
)
(deny file-write*
  (subpath "{_sbpl_path(data_real / '.git')}")
  (subpath "{_sbpl_path(repo_real)}")
  (subpath "{_sbpl_path(sess_real / 'uploads')}")
  (literal "{_sbpl_path(sess_real / 'CATALOG.md')}")
  (literal "{_sbpl_path(sess_real / 'qa_search.py')}")
  (literal "{_sbpl_path(sess_real / 'qa_cite.py')}")
)
{net_rules}"""


def make_freehand_bash_wrapper(
    *,
    data_dir: Path,
    repo_root: Path,
    session_dir: Path,
    trace_dir: Path | None = None,
    allowed_scopes: list[dict[str, str]] | None = None,
    corpus_dir: Path | None = None,
    bridge_port: int | None = None,
    bridge_token: str | None = None,
    bridge_socket_path: Path | None = None,
) -> Any:
    """Create a bash_argv_wrapper for FreeHand Agent.tool_bash enforcing mandatory OS sandboxing."""

    def _wrap(
        argv: list[str], cwd: str, env: dict[str, str]
    ) -> tuple[list[str], str, dict[str, str]]:
        status = detect_sandbox_status()
        if not status.available:
            raise RuntimeError("Sandbox unavailable: refusing unsandboxed bash execution.")

        session_dir.mkdir(parents=True, exist_ok=True)
        sess_real = session_dir.resolve()
        data_real = data_dir.resolve()
        repo_real = repo_root.resolve()
        strict_env = build_strict_env(
            data_real,
            repo_real,
            sess_real,
            allowed_scopes=allowed_scopes,
            bridge_port=bridge_port,
            bridge_token=bridge_token,
            bridge_socket_path=bridge_socket_path if status.backend == "bwrap" else None,
        )

        if status.backend == "seatbelt":
            profile = build_strict_seatbelt_profile(
                data_real,
                repo_real,
                sess_real,
                trace_dir=trace_dir,
                allowed_scopes=allowed_scopes,
                corpus_dir=corpus_dir,
                bridge_port=bridge_port,
            )
            if len(argv) >= 3 and argv[1] == "-lc":
                inner = [argv[0], "-c", argv[2]]
            else:
                inner = list(argv)
            return (
                ["/usr/bin/sandbox-exec", "-p", profile, *inner],
                str(sess_real),
                strict_env,
            )

        if status.backend == "bwrap":
            if len(argv) >= 3 and argv[1] == "-lc":
                inner = [argv[0], "-c", argv[2]]
            else:
                inner = list(argv)
            bwrap_argv = build_bwrap_argv(
                inner,
                data_real=data_real,
                repo_real=repo_real,
                sess_real=sess_real,
                trace_dir=trace_dir,
                allowed_scopes=allowed_scopes,
                corpus_dir=corpus_dir,
                bridge_socket_path=bridge_socket_path,
            )
            return (bwrap_argv, str(sess_real), strict_env)

        docker_argv = build_strict_docker_argv(
            argv,
            data_real=data_real,
            repo_real=repo_real,
            sess_real=sess_real,
            allowed_scopes=allowed_scopes,
            bridge_port=bridge_port,
            bridge_token=bridge_token,
        )
        return (
            docker_argv,
            str(sess_real),
            {"PATH": strict_env["PATH"], "LANG": "en_US.UTF-8"},
        )

    return _wrap
