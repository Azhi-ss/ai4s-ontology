"""Git repository lifecycle, commit attribution, and release tagging for the data repo."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

from workbench.actor import ActorContext

GITIGNORE_LINES = [
    ".workbench/",
    "*.sqlite3*",
    ".DS_Store",
]


def _run_git(
    data_dir: Path,
    args: list[str],
    actor: ActorContext | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    if actor is not None:
        env["GIT_AUTHOR_NAME"] = actor.name
        env["GIT_AUTHOR_EMAIL"] = actor.email
        env["GIT_COMMITTER_NAME"] = actor.name
        env["GIT_COMMITTER_EMAIL"] = actor.email
    return subprocess.run(
        ["git", *args],
        cwd=str(data_dir),
        env=env,
        check=check,
        capture_output=True,
        text=True,
    )


def _ensure_gitignore(data_dir: Path) -> None:
    gitignore_path = data_dir / ".gitignore"
    existing_lines: list[str] = []
    if gitignore_path.exists():
        existing_lines = gitignore_path.read_text(encoding="utf-8").splitlines()
    existing_set = set(existing_lines)
    updated = list(existing_lines)
    changed = False
    for line in GITIGNORE_LINES:
        if line not in existing_set:
            updated.append(line)
            changed = True
    if changed or not gitignore_path.exists():
        gitignore_path.write_text("\n".join(updated).rstrip() + "\n", encoding="utf-8")


def ensure_data_git_repo(data_dir: Path, actor: ActorContext) -> None:
    """Initialize the ontology data repository on branch 'main' with .gitignore and actor config."""
    data_dir.mkdir(parents=True, exist_ok=True)
    if not (data_dir / ".git").exists():
        _run_git(data_dir, ["init", "-b", "main"], actor=actor)
    _ensure_gitignore(data_dir)
    _run_git(data_dir, ["config", "user.name", actor.name], actor=actor)
    _run_git(data_dir, ["config", "user.email", actor.email], actor=actor)


def commit_paths_if_dirty(
    data_dir: Path,
    rel_paths: list[str],
    message: str,
    actor: ActorContext,
) -> str | None:
    """Stage and commit ONLY the specified relative paths if they have modifications; return commit SHA."""
    ensure_data_git_repo(data_dir, actor)
    existing = [p for p in rel_paths if (data_dir / p).exists()]
    if not existing:
        return None
    _run_git(data_dir, ["add", "--", *existing], actor=actor)
    diff_check = _run_git(data_dir, ["diff", "--cached", "--quiet"], actor=actor, check=False)
    if diff_check.returncode == 0:
        return None
    _run_git(data_dir, ["commit", "-m", message], actor=actor)
    rev = _run_git(data_dir, ["rev-parse", "HEAD"], actor=actor)
    return rev.stdout.strip()


def commit_all_if_dirty(
    data_dir: Path,
    message: str,
    actor: ActorContext,
) -> str | None:
    """Stage and commit all changes if the working tree has modifications; return commit SHA."""
    ensure_data_git_repo(data_dir, actor)
    status = _run_git(data_dir, ["status", "--porcelain"], actor=actor)
    if not status.stdout.strip():
        return None
    _run_git(data_dir, ["add", "-A"], actor=actor)
    # Re-check staged diff in case only ignored files were touched
    diff_check = _run_git(data_dir, ["diff", "--cached", "--quiet"], actor=actor, check=False)
    if diff_check.returncode == 0:
        return None
    _run_git(data_dir, ["commit", "-m", message], actor=actor)
    rev = _run_git(data_dir, ["rev-parse", "HEAD"], actor=actor)
    return rev.stdout.strip()


def tag_exists(data_dir: Path, tag_name: str) -> bool:
    """Return True if the given Git tag exists in the data repository."""
    if not (data_dir / ".git").exists():
        return False
    res = _run_git(data_dir, ["tag", "-l", tag_name], check=False)
    return tag_name in res.stdout.splitlines()


def create_release_tag(
    data_dir: Path,
    domain_id: str,
    version: str,
    actor: ActorContext,
    message: str | None = None,
    exist_ok: bool = False,
) -> str:
    """Create an annotated release tag '<domain_id>/<version>' pointing at HEAD."""
    tag_name = f"{domain_id}/{version}"
    if tag_exists(data_dir, tag_name):
        if exist_ok:
            return tag_name
        raise ValueError(f"Release tag '{tag_name}' already exists in {data_dir}")
    tag_msg = message or f"Release {domain_id} {version} by {actor.name}"
    _run_git(data_dir, ["tag", "-a", tag_name, "-m", tag_msg], actor=actor)
    return tag_name


def list_domain_git_history(data_dir: Path, domain_id: str) -> list[dict[str, Any]]:
    """Return release tags for a domain ordered newest-first with commit SHA, author, date, and message."""
    if not (data_dir / ".git").exists():
        return []
    # Check if HEAD exists (repo has at least one commit)
    head_check = _run_git(data_dir, ["rev-parse", "--verify", "HEAD"], check=False)
    if head_check.returncode != 0:
        return []

    sep = "\x1f"
    fmt = sep.join(
        [
            "%(refname:short)",
            "%(*objectname)",
            "%(objectname)",
            "%(taggername)",
            "%(taggeremail)",
            "%(creatordate:iso-strict)",
            "%(subject)",
        ]
    )
    res = _run_git(
        data_dir,
        [
            "for-each-ref",
            "--sort=-creatordate",
            f"--format={fmt}",
            f"refs/tags/{domain_id}/*",
        ],
        check=False,
    )
    if res.returncode != 0:
        return []

    history: list[dict[str, Any]] = []
    prefix = f"{domain_id}/"
    for line in res.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split(sep)
        if len(parts) < 7:
            continue
        tag, deref_sha, obj_sha, tagger_name, tagger_email, date_str, subject = parts[:7]
        commit_sha = deref_sha or obj_sha
        author = tagger_name
        email = tagger_email.strip("<>")
        if not author and commit_sha:
            cinfo = _run_git(
                data_dir,
                ["show", "-s", "--format=%an%x1f%ae%x1f%s", commit_sha],
                check=False,
            )
            cparts = cinfo.stdout.strip().split("\x1f")
            if len(cparts) >= 3:
                author = cparts[0]
                email = cparts[1]
                if not subject:
                    subject = cparts[2]
        version = tag[len(prefix) :] if tag.startswith(prefix) else tag
        history.append(
            {
                "tag": tag,
                "domain_id": domain_id,
                "version": version,
                "commit_sha": commit_sha,
                "author": author,
                "email": email,
                "date": date_str,
                "message": subject,
            }
        )
    return history
