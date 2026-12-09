"""System-level OS sandbox (macOS Seatbelt / Linux Docker) for FreeHand bash execution."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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


def format_allowed_scopes_env(allowed_scopes: list[dict[str, str]] | None) -> str:
    """Serialize locked graph scopes to non-sensitive WORKBENCH_ALLOWED_SCOPES env string."""
    if not allowed_scopes:
        return ""
    tokens: list[str] = []
    seen: set[str] = set()
    for item in allowed_scopes:
        did = str(item.get("domain_id") or "").strip()
        ver = str(item.get("version") or "").strip()
        if not did:
            continue
        tok = f"{did}@{ver}" if ver else did
        if tok not in seen:
            seen.add(tok)
            tokens.append(tok)
    return ",".join(tokens)


def _collect_denied_scope_paths(
    data_real: Path, allowed_scopes: list[dict[str, str]] | None
) -> list[Path]:
    """Compute unselected domain directories and unselected release subdirectories to deny."""
    if not allowed_scopes:
        return []
    allowed_domains: set[str] = set()
    allowed_versions_by_domain: dict[str, set[str]] = {}
    for item in allowed_scopes:
        did = str(item.get("domain_id") or "").strip()
        ver = str(item.get("version") or "").strip()
        if not did:
            continue
        allowed_domains.add(did)
        if ver:
            allowed_versions_by_domain.setdefault(did, set()).add(ver)

    if not allowed_domains:
        return []

    domains_root = data_real / "domains"
    if not domains_root.is_dir():
        return []

    denied: list[Path] = []
    for entry in sorted(domains_root.iterdir()):
        if not entry.is_dir():
            continue
        if entry.name not in allowed_domains:
            denied.append(entry.resolve())
            continue
        allowed_vers = allowed_versions_by_domain.get(entry.name) or set()
        if allowed_vers:
            rel_root = entry / "releases"
            if rel_root.is_dir():
                for rel_entry in sorted(rel_root.iterdir()):
                    if rel_entry.is_dir() and rel_entry.name not in allowed_vers:
                        denied.append(rel_entry.resolve())
    return denied


def _sbpl_path(path: Path) -> str:
    return str(path).replace("\\", "\\\\").replace('"', '\\"')


def _build_docker_scope_args(
    data_real: Path, allowed_scopes: list[dict[str, str]] | None
) -> tuple[list[str], list[str]]:
    """Build tmpfs mask mounts and WORKBENCH_ALLOWED_SCOPES env args for Docker sandboxes."""
    extra_mounts: list[str] = []
    extra_envs: list[str] = []
    scopes_env = format_allowed_scopes_env(allowed_scopes)
    if scopes_env:
        extra_envs.extend(["-e", f"WORKBENCH_ALLOWED_SCOPES={scopes_env}"])
    for denied in _collect_denied_scope_paths(data_real, allowed_scopes):
        try:
            rel = denied.relative_to(data_real)
            extra_mounts.extend(
                ["--mount", f"type=tmpfs,destination=/data/{rel.as_posix()},tmpfs-mode=000"]
            )
        except ValueError:
            continue
    return extra_mounts, extra_envs


def detect_sandbox_status() -> SandboxStatus:
    """Detect mandatory sandbox backend; never falls back to unsandboxed host shell."""
    pref = (os.environ.get("WORKBENCH_SANDBOX") or "").strip().lower()
    sys_name = platform.system().lower()

    if pref == "docker":
        if shutil.which("docker"):
            return SandboxStatus(True, "docker", "Docker 已启用")
        return SandboxStatus(False, "unavailable", "沙箱不可用 (docker missing)")

    if pref == "seatbelt" or (not pref and sys_name == "darwin"):
        if Path("/usr/bin/sandbox-exec").is_file():
            return SandboxStatus(True, "seatbelt", "Seatbelt 已启用")
        return SandboxStatus(False, "unavailable", "沙箱不可用 (sandbox-exec missing)")

    if sys_name == "linux" and shutil.which("docker"):
        return SandboxStatus(True, "docker", "Docker 已启用")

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
    sess_real = session_dir.resolve()
    tmp_dir = sess_real / ".tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    venv_bin = (repo_root.resolve() / "backend" / ".venv" / "bin")
    env = {
        "PATH": f"{venv_bin}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        "HOME": str(sess_real),
        "TMPDIR": str(tmp_dir),
        "LANG": "en_US.UTF-8",
        "LC_ALL": "en_US.UTF-8",
        "ONTOLOGY_DATA_DIR": str(data_dir.resolve()),
        "PYTHONPATH": str((repo_root.resolve() / "backend")),
    }
    scopes_env = format_allowed_scopes_env(allowed_scopes)
    if scopes_env:
        env["WORKBENCH_ALLOWED_SCOPES"] = scopes_env
    return env


def _build_seatbelt_profile(
    data_dir: Path,
    repo_root: Path,
    session_dir: Path,
    *,
    allowed_scopes: list[dict[str, str]] | None = None,
) -> str:
    data_real = data_dir.resolve()
    repo_real = repo_root.resolve()
    sess_real = session_dir.resolve()
    venv_py = repo_real / "backend" / ".venv" / "bin" / "python"
    py_real_dir = venv_py.resolve().parents[1] if venv_py.exists() else venv_py.parent

    extra_denies = _collect_denied_scope_paths(data_real, allowed_scopes)
    extra_deny_rules = "".join(f'\n  (subpath "{_sbpl_path(p)}")' for p in extra_denies)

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
  (subpath "{repo_real}")
  (subpath "{data_real}")
  (subpath "{sess_real}")
)
(deny file-read*
  (literal "{data_real}/.workbench/llm_config.json")
  (subpath "{data_real}/.workbench/sessions"){extra_deny_rules}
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


def build_docker_argv(
    command: str,
    *,
    data_real: Path,
    repo_real: Path,
    sess_real: Path,
    allowed_scopes: list[dict[str, str]] | None = None,
) -> list[str]:
    """Build hardened Docker invocation isolating .workbench secrets and network."""
    extra_mounts, extra_envs = _build_docker_scope_args(data_real, allowed_scopes)
    extra_args = [*extra_mounts, *extra_envs]

    return [
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        "--read-only",
        "--cpus=1",
        "--memory=512m",
        "--pids-limit=64",
        "-v",
        f"{data_real}:/data:ro",
        "--mount",
        "type=tmpfs,destination=/data/.workbench/sessions,tmpfs-mode=000",
        "-v",
        "/dev/null:/data/.workbench/llm_config.json:ro",
        *extra_args,
        "-v",
        f"{repo_real}:/app:ro",
        "-v",
        f"{sess_real}:/session:rw",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=64m",
        "-e",
        "ONTOLOGY_DATA_DIR=/data",
        "-e",
        "PYTHONPATH=/app/backend",
        "-e",
        "HOME=/session",
        "-w",
        "/session",
        os.environ.get("WORKBENCH_SANDBOX_IMAGE", "python:3.12-slim"),
        "/bin/bash",
        "-c",
        command,
    ]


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
) -> dict[str, str]:
    """Return a strictly whitelisted subprocess environment with zero host secrets."""
    sess_real = session_dir.resolve()
    tmp_dir = sess_real / ".tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    venv_bin = repo_root.resolve() / "backend" / ".venv" / "bin"
    env = {
        "PATH": f"{venv_bin}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        "HOME": str(sess_real),
        "TMPDIR": str(tmp_dir),
        "LANG": "en_US.UTF-8",
        "LC_ALL": "en_US.UTF-8",
        "ONTOLOGY_DATA_DIR": str(data_dir.resolve()),
        "PYTHONPATH": str(repo_root.resolve() / "backend"),
        "FREEHAND_SESSION": str(sess_real),
    }
    scopes_env = format_allowed_scopes_env(allowed_scopes)
    if scopes_env:
        env["WORKBENCH_ALLOWED_SCOPES"] = scopes_env
    return env


def build_strict_seatbelt_profile(
    data_dir: Path,
    repo_root: Path,
    session_dir: Path,
    *,
    trace_dir: Path | None = None,
    allowed_scopes: list[dict[str, str]] | None = None,
) -> str:
    """Build hardened Seatbelt profile denying .workbench/, trace_dir, and unselected graph scopes."""
    import sys

    data_real = data_dir.resolve()
    repo_real = repo_root.resolve()
    sess_real = session_dir.resolve()
    workbench_real = data_real / ".workbench"

    py_dirs: list[Path] = []
    venv_py = repo_real / "backend" / ".venv" / "bin" / "python"
    if venv_py.exists():
        py_dirs.append(venv_py.resolve().parents[1])
    sys_py = Path(sys.executable).resolve().parents[1]
    if sys_py not in py_dirs:
        py_dirs.append(sys_py)

    py_rules = "\n".join(f'  (subpath "{p}")' for p in py_dirs)

    deny_read_paths: list[Path] = [workbench_real]
    if trace_dir is not None:
        t_real = trace_dir.resolve()
        if t_real not in deny_read_paths:
            deny_read_paths.append(t_real)
    for denied_scope in _collect_denied_scope_paths(data_real, allowed_scopes):
        if denied_scope not in deny_read_paths:
            deny_read_paths.append(denied_scope)
    deny_read_rules = "\n".join(f'  (subpath "{_sbpl_path(p)}")' for p in deny_read_paths)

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
  (subpath "{repo_real}")
  (subpath "{data_real}")
)
(deny file-read*
{deny_read_rules}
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


def build_strict_docker_argv(
    argv: list[str],
    *,
    data_real: Path,
    repo_real: Path,
    sess_real: Path,
    allowed_scopes: list[dict[str, str]] | None = None,
) -> list[str]:
    """Build hardened Docker invocation masking /data/.workbench and unselected graph scopes."""
    if len(argv) >= 3 and argv[1] in ("-lc", "-c"):
        inner = ["/bin/bash", "-c", argv[2]]
    else:
        inner = list(argv)

    extra_mounts, extra_envs = _build_docker_scope_args(data_real, allowed_scopes)

    return [
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        "--read-only",
        "--cpus=1",
        "--memory=512m",
        "--pids-limit=64",
        "-v",
        f"{data_real}:/data:ro",
        "--mount",
        "type=tmpfs,destination=/data/.workbench,tmpfs-mode=000",
        *extra_mounts,
        "-v",
        f"{repo_real}:/app:ro",
        "-v",
        f"{sess_real}:/session:rw",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=64m",
        "-e",
        "ONTOLOGY_DATA_DIR=/data",
        "-e",
        "PYTHONPATH=/app/backend",
        "-e",
        "HOME=/session",
        "-e",
        "FREEHAND_SESSION=/session",
        "-e",
        "LANG=en_US.UTF-8",
        "-e",
        "LC_ALL=en_US.UTF-8",
        *extra_envs,
        "-w",
        "/session",
        os.environ.get("WORKBENCH_SANDBOX_IMAGE", "python:3.12-slim"),
        *inner,
    ]


def make_freehand_bash_wrapper(
    *,
    data_dir: Path,
    repo_root: Path,
    session_dir: Path,
    trace_dir: Path | None = None,
    allowed_scopes: list[dict[str, str]] | None = None,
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
            data_real, repo_real, sess_real, allowed_scopes=allowed_scopes
        )

        if status.backend == "seatbelt":
            profile = build_strict_seatbelt_profile(
                data_real,
                repo_real,
                sess_real,
                trace_dir=trace_dir,
                allowed_scopes=allowed_scopes,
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

        docker_argv = build_strict_docker_argv(
            argv,
            data_real=data_real,
            repo_real=repo_real,
            sess_real=sess_real,
            allowed_scopes=allowed_scopes,
        )
        return (
            docker_argv,
            str(sess_real),
            {"PATH": strict_env["PATH"], "LANG": "en_US.UTF-8"},
        )

    return _wrap
