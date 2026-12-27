"""Linux bubblewrap (`bwrap`), Docker sandbox builders, and shared scope-denial path resolvers."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from workbench.config import DEFAULT_CORPUS_DIR

AI4S_CORPUS_SYMLINK = Path(__file__).resolve().parents[3].parent / "ai4s-ontology-corpus"
LEGACY_CORPUS_SYMLINK = Path(__file__).resolve().parents[3].parent / "ontology-workbench-corpus"
BWRAP_QA_BRIDGE_SOCKET = "/run/wb-qa-bridge.sock"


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


def _resolve_corpus_deny_paths(
    data_real: Path,
    repo_real: Path,
    sess_real: Path,
    corpus_dir: Path | None = None,
) -> list[Path]:
    """Return raw corpus root paths to explicitly deny inside QA bash sandbox (protects excluded_pending_review)."""
    candidates: list[Path] = [DEFAULT_CORPUS_DIR, AI4S_CORPUS_SYMLINK, LEGACY_CORPUS_SYMLINK]
    if corpus_dir is not None:
        candidates.append(corpus_dir)
    for env_key in ("ONTOLOGY_CORPUS_DIR", "WORKBENCH_CORPUS_DIR"):
        raw_val = (os.environ.get(env_key) or "").strip()
        if raw_val:
            candidates.append(Path(raw_val))
    out: list[Path] = []
    protected_roots = (data_real, repo_real, sess_real)
    for cand in candidates:
        real_c = cand.resolve()
        if any(root == real_c or root.is_relative_to(real_c) for root in protected_roots):
            continue
        if real_c not in out:
            out.append(real_c)
    return out


def _read_head_version_fallback(domain_entry: Path) -> str:
    djson = domain_entry / "domain.json"
    if not djson.is_file():
        return ""
    try:
        return str(json.loads(djson.read_text(encoding="utf-8")).get("head_version") or "").strip()
    except Exception:
        return ""


def _collect_denied_scope_paths(
    data_real: Path, allowed_scopes: list[dict[str, str]] | None
) -> list[Path]:
    """Compute unselected domain directories, drafts, and unselected release/annotation paths to deny (fail-closed on [])."""
    if allowed_scopes is None:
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

    domains_root = data_real / "domains"
    if not allowed_domains:
        # Fail-closed: allowed_scopes=[] blocks all domain assets and registry
        denied_all: list[Path] = [
            domains_root.resolve() if domains_root.exists() else domains_root,
        ]
        reg_file = data_real / "registry.json"
        denied_all.append(reg_file.resolve() if reg_file.exists() else reg_file)
        return denied_all

    if not domains_root.is_dir():
        return []

    denied: list[Path] = []
    for entry in sorted(domains_root.iterdir()):
        if not entry.is_dir():
            continue
        if entry.name not in allowed_domains:
            denied.append(entry.resolve())
            continue
        # Block unapproved drafts directory inside QA sandbox
        drafts_sub = entry / "drafts"
        if drafts_sub.exists():
            denied.append(drafts_sub.resolve())
        allowed_vers = set(allowed_versions_by_domain.get(entry.name) or set())
        if not allowed_vers:
            head_ver = _read_head_version_fallback(entry)
            if head_ver:
                allowed_vers.add(head_ver)
        if allowed_vers:
            rel_root = entry / "releases"
            if rel_root.is_dir():
                for rel_entry in sorted(rel_root.iterdir()):
                    if rel_entry.is_dir() and rel_entry.name not in allowed_vers:
                        denied.append(rel_entry.resolve())
            ann_root = entry / "evidence-annotations"
            if ann_root.is_dir():
                for ann_entry in sorted(ann_root.iterdir()):
                    if (
                        ann_entry.is_file()
                        and ann_entry.suffix == ".json"
                        and ann_entry.stem not in allowed_vers
                    ):
                        denied.append(ann_entry.resolve())
    return denied


def _build_docker_scope_args(
    data_real: Path, allowed_scopes: list[dict[str, str]] | None
) -> tuple[list[str], list[str]]:
    """Build tmpfs/file mask mounts and WORKBENCH_ALLOWED_SCOPES env args for Docker sandboxes."""
    extra_mounts: list[str] = []
    extra_envs: list[str] = []
    if allowed_scopes is not None:
        scopes_env = format_allowed_scopes_env(allowed_scopes)
        extra_envs.extend(["-e", f"WORKBENCH_ALLOWED_SCOPES={scopes_env}"])
    for denied in _collect_denied_scope_paths(data_real, allowed_scopes):
        try:
            rel = denied.relative_to(data_real)
            if denied.is_file() or denied.suffix == ".json":
                extra_mounts.extend(["-v", f"/dev/null:/data/{rel.as_posix()}:ro"])
            else:
                extra_mounts.extend(
                    ["--mount", f"type=tmpfs,destination=/data/{rel.as_posix()},tmpfs-mode=000"]
                )
        except ValueError:
            continue
    return extra_mounts, extra_envs


def probe_bwrap_available() -> tuple[bool, str]:
    """Verify `bwrap` binary exists and can create an unshared network/mount namespace."""
    bwrap_bin = shutil.which("bwrap")
    if not bwrap_bin:
        return False, "bwrap binary not found"
    try:
        proc = subprocess.run(
            [
                bwrap_bin,
                "--ro-bind",
                "/",
                "/",
                "--dev",
                "/dev",
                "--proc",
                "/proc",
                "--unshare-net",
                "--die-with-parent",
                "--",
                "/bin/true",
            ],
            capture_output=True,
            text=True,
            timeout=3.0,
            check=False,
        )
    except Exception as exc:  # noqa: BLE001
        return False, f"bwrap probe failed: {exc}"
    if proc.returncode == 0:
        return True, "ok"
    err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
    return False, f"bwrap probe failed: {err[:160]}"


def bwrap_os_ro_args(*, extra_ro_dirs: list[Path] | None = None) -> list[str]:
    """Return read-only OS/runtime mount arguments for Linux bubblewrap (`bwrap`)."""
    args: list[str] = [
        shutil.which("bwrap") or "bwrap",
        "--die-with-parent",
        "--new-session",
        "--unshare-net",
    ]
    for sys_path in (
        "/usr",
        "/bin",
        "/sbin",
        "/lib",
        "/lib64",
        "/etc/alternatives",
        "/etc/ld.so.cache",
        "/etc/ld.so.conf",
        "/etc/ld.so.conf.d",
        "/etc/ssl",
        "/etc/ca-certificates",
        "/etc/localtime",
        "/etc/passwd",
        "/etc/group",
    ):
        if os.path.islink(sys_path):
            args.extend(["--symlink", os.readlink(sys_path), sys_path])
        elif os.path.exists(sys_path):
            args.extend(["--ro-bind", sys_path, sys_path])
    args.extend(["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/run"])
    seen: set[str] = {"/usr", "/bin", "/sbin", "/lib", "/lib64"}
    for extra in extra_ro_dirs or []:
        resolved = extra.resolve()
        s = str(resolved)
        if not resolved.exists() or s in seen or s.startswith("/usr/"):
            continue
        seen.add(s)
        args.extend(["--ro-bind", s, s])
    return args


def build_bwrap_argv(
    cmd_argv: list[str],
    *,
    data_real: Path,
    repo_real: Path,
    sess_real: Path,
    trace_dir: Path | None = None,
    allowed_scopes: list[dict[str, str]] | None = None,
    corpus_dir: Path | None = None,
    bridge_socket_path: Path | None = None,
) -> list[str]:
    """Build hardened Linux `bwrap` argv denying .workbench/, .git/, trace_dir, internet, and out-of-scope graphs."""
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
        args.extend(["--perms", "000", "--tmpfs", str(agents_dir)])
    elif agents_dir.exists() or agents_dir.is_symlink():
        args.extend(["--ro-bind", "/dev/null", str(agents_dir)])

    args.extend(["--ro-bind", str(data_real), str(data_real)])
    # Mask governance state DB, secrets, and other users' sessions before re-mounting this session rw.
    # `--perms 0111` keeps `.workbench` traversable but not listable (Seatbelt parity), while the session rw bind below stays reachable.
    workbench_dir = data_real / ".workbench"
    if workbench_dir.exists():
        args.extend(["--perms", "0111", "--tmpfs", str(workbench_dir)])
    git_dir = data_real / ".git"
    if git_dir.exists():
        # `--perms 000` makes the empty mount unreadable/unwritable, matching macOS Seatbelt deny of .git reads and writes.
        args.extend(["--perms", "000", "--tmpfs", str(git_dir)])

    for denied in _collect_denied_scope_paths(data_real, allowed_scopes):
        if denied.is_dir():
            args.extend(["--tmpfs", str(denied)])
        elif denied.exists():
            args.extend(["--ro-bind", "/dev/null", str(denied)])

    # Do NOT bind corpus_dir into bwrap: unmounted host paths are inaccessible.
    # Mask any corpus paths that live inside mounted data_real / repo_real / sess_real.
    mounted_roots = (data_real, repo_real, sess_real)
    for denied in _resolve_corpus_deny_paths(data_real, repo_real, sess_real, corpus_dir=corpus_dir):
        if not any(denied.is_relative_to(root) for root in mounted_roots):
            continue
        if denied.is_dir():
            args.extend(["--tmpfs", str(denied)])
        elif denied.exists():
            args.extend(["--ro-bind", "/dev/null", str(denied)])

    args.extend(["--bind", str(sess_real), str(sess_real)])
    uploads_dir = sess_real / "uploads"
    if uploads_dir.is_dir():
        args.extend(["--ro-bind", str(uploads_dir), str(uploads_dir)])
    for ro_name in ("CATALOG.md", "qa_search.py", "qa_cite.py"):
        ro_file = sess_real / ro_name
        if ro_file.exists():
            args.extend(["--ro-bind", str(ro_file), str(ro_file)])

    if trace_dir is not None:
        t_real = trace_dir.resolve()
        if t_real.exists():
            args.extend(["--tmpfs", str(t_real)])

    if bridge_socket_path is not None and bridge_socket_path.exists():
        args.extend(["--bind", str(bridge_socket_path.resolve()), BWRAP_QA_BRIDGE_SOCKET])

    args.extend(["--chdir", str(sess_real), "--"])
    args.extend(cmd_argv)
    return args


def _build_docker_dotenv_args(repo_real: Path) -> list[str]:
    """Mask repository .env secret file and .agents/ eval truth directory inside Docker sandboxes."""
    mounts: list[str] = []
    dotenv_path = repo_real / ".env"
    if dotenv_path.exists() or dotenv_path.is_symlink():
        mounts.extend(["-v", "/dev/null:/app/.env:ro"])
    agents_dir = repo_real / ".agents"
    if agents_dir.is_dir():
        mounts.extend(["--mount", "type=tmpfs,destination=/app/.agents,tmpfs-mode=000"])
    elif agents_dir.exists() or agents_dir.is_symlink():
        mounts.extend(["-v", "/dev/null:/app/.agents:ro"])
    return mounts


def build_docker_argv(
    command: str,
    *,
    data_real: Path,
    repo_real: Path,
    sess_real: Path,
    allowed_scopes: list[dict[str, str]] | None = None,
) -> list[str]:
    """Build hardened Docker invocation isolating .workbench secrets, .env, and network."""
    extra_mounts, extra_envs = _build_docker_scope_args(data_real, allowed_scopes)
    dotenv_mounts = _build_docker_dotenv_args(repo_real)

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
        "type=tmpfs,destination=/data/.git,tmpfs-mode=000",
        "--mount",
        "type=tmpfs,destination=/data/.workbench,tmpfs-mode=000",
        *extra_mounts,
        "-v",
        f"{repo_real}:/app:ro",
        *dotenv_mounts,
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
        *extra_envs,
        "-w",
        "/session",
        os.environ.get("WORKBENCH_SANDBOX_IMAGE", "python:3.12-slim"),
        "/bin/bash",
        "-c",
        command,
    ]


def build_strict_docker_argv(
    argv: list[str],
    *,
    data_real: Path,
    repo_real: Path,
    sess_real: Path,
    allowed_scopes: list[dict[str, str]] | None = None,
    bridge_port: int | None = None,
    bridge_token: str | None = None,
) -> list[str]:
    """Build hardened Docker invocation masking /data/.workbench, /app/.env, and unselected graph scopes."""
    if len(argv) >= 3 and argv[1] in ("-lc", "-c"):
        inner = ["/bin/bash", "-c", argv[2]]
    else:
        inner = list(argv)

    extra_mounts, extra_envs = _build_docker_scope_args(data_real, allowed_scopes)
    dotenv_mounts = _build_docker_dotenv_args(repo_real)
    ro_session_mounts: list[str] = []
    uploads_dir = sess_real / "uploads"
    if uploads_dir.is_dir() and not uploads_dir.is_symlink():
        ro_session_mounts.extend(["-v", f"{uploads_dir}:/session/uploads:ro"])
    for ro_name in ("CATALOG.md", "qa_search.py", "qa_cite.py"):
        ro_file = sess_real / ro_name
        if ro_file.is_file() and not ro_file.is_symlink():
            ro_session_mounts.extend(["-v", f"{ro_file}:/session/{ro_name}:ro"])
    net_args = ["--network", "none"]
    if bridge_port and 1024 <= int(bridge_port) <= 65535 and bridge_token:
        net_args = ["--add-host=host.docker.internal:host-gateway"]
        extra_envs.extend(
            [
                "-e",
                f"QA_SEARCH_BRIDGE_URL=http://host.docker.internal:{int(bridge_port)}",
                "-e",
                f"QA_SEARCH_BRIDGE_TOKEN={bridge_token}",
            ]
        )

    return [
        "docker",
        "run",
        "--rm",
        *net_args,
        "--read-only",
        "--cpus=1",
        "--memory=512m",
        "--pids-limit=64",
        "-v",
        f"{data_real}:/data:ro",
        "--mount",
        "type=tmpfs,destination=/data/.git,tmpfs-mode=000",
        "--mount",
        "type=tmpfs,destination=/data/.workbench,tmpfs-mode=000",
        *extra_mounts,
        "-v",
        f"{repo_real}:/app:ro",
        *dotenv_mounts,
        "-v",
        f"{sess_real}:/session:rw",
        *ro_session_mounts,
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
        "TMPDIR=/session/.tmp",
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
