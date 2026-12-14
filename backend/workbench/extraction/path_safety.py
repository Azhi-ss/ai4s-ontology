"""Zero-symlink path containment helpers for crossing the untrusted sandbox session_dir boundary."""

from __future__ import annotations

from pathlib import Path
import re
import shutil

_SOURCE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")


class UnsafeWorkspacePathError(PermissionError):
    """Raised when a path escapes its container root or traverses any symbolic link."""


def validate_safe_source_id(source_id: str) -> str:
    """Validate `source_id` against path traversal characters before building filenames."""
    sid = (source_id or "").strip()
    if not sid or ".." in sid or "/" in sid or "\\" in sid or not _SOURCE_ID_RE.fullmatch(sid):
        raise UnsafeWorkspacePathError(f"非法文献 source_id（拒绝路径穿越字符）：{source_id!r}")
    return sid


def resolve_contained_no_symlink(
    root: Path,
    rel_or_path: str | Path,
    *,
    must_exist: bool = False,
) -> Path:
    """Resolve `rel_or_path` strictly inside `root`, rejecting any symlink along every path segment."""
    if root.is_symlink():
        raise UnsafeWorkspacePathError(f"工作区根目录本身不允许为符号链接：{root}")
    root_real = root.resolve()

    candidate = Path(rel_or_path)
    if candidate.is_absolute():
        try:
            rel_parts = candidate.relative_to(root_real).parts
        except ValueError:
            try:
                rel_parts = candidate.relative_to(root).parts
            except ValueError as exc:
                raise UnsafeWorkspacePathError(
                    f"路径越出受控工作区根目录：{rel_or_path}"
                ) from exc
    else:
        rel_parts = candidate.parts

    if any(p in ("..", "") for p in rel_parts):
        raise UnsafeWorkspacePathError(f"路径包含非法上跳段 '..'：{rel_or_path}")

    cur = root_real
    for part in rel_parts:
        if part == ".":
            continue
        cur = cur / part
        if cur.is_symlink():
            raise UnsafeWorkspacePathError(
                f"检测到受控工作区内存在符号链接，已拒绝访问：{cur}"
            )

    resolved = cur.resolve()
    if resolved != root_real and not resolved.is_relative_to(root_real):
        raise UnsafeWorkspacePathError(f"解析后路径越出受控工作区根目录：{rel_or_path}")

    if must_exist and not resolved.exists():
        raise FileNotFoundError(f"文件不存在：{rel_or_path}")

    return resolved


def safe_read_bytes_no_symlink(root: Path, rel_or_path: str | Path) -> bytes:
    """Read a regular file inside `root` after verifying zero symlinks on every segment."""
    target = resolve_contained_no_symlink(root, rel_or_path, must_exist=True)
    if target.is_symlink() or not target.is_file():
        raise UnsafeWorkspacePathError(f"目标不是受控工作区内的普通文件：{rel_or_path}")
    return target.read_bytes()


def safe_write_bytes_no_symlink(root: Path, rel_or_path: str | Path, data: bytes) -> Path:
    """Write `data` to a regular file inside `root`, refusing any symlink parent or leaf."""
    target = resolve_contained_no_symlink(root, rel_or_path, must_exist=False)
    if target == root.resolve():
        raise UnsafeWorkspacePathError("不能将工作区根目录本身作为文件写入。")
    target.parent.mkdir(parents=True, exist_ok=True)
    # Re-verify after mkdir in case an existing intermediate component was tampered with
    target = resolve_contained_no_symlink(root, rel_or_path, must_exist=False)
    if target.exists() and (target.is_symlink() or target.is_dir()):
        raise UnsafeWorkspacePathError(
            f"拒绝覆盖符号链接或目录：{rel_or_path}"
        )
    tmp = resolve_contained_no_symlink(
        root,
        target.relative_to(root.resolve()).with_name(f".{target.name}.hosttmp"),
        must_exist=False,
    )
    if tmp.is_symlink():
        raise UnsafeWorkspacePathError(f"检测到临时文件符号链接篡改：{tmp}")
    tmp.write_bytes(data)
    tmp.replace(target)
    return target


def safe_mirror_directory_to_workspace(src_dir: Path, workspace_root: Path, rel_dest: str) -> Path:
    """Mirror regular files from host-owned `src_dir` into `workspace_root / rel_dest` rejecting symlinks."""
    dest_dir = resolve_contained_no_symlink(workspace_root, rel_dest, must_exist=False)
    if dest_dir.exists():
        if dest_dir.is_symlink() or not dest_dir.is_dir():
            raise UnsafeWorkspacePathError(f"工作区目标目录被篡改为非目录或符号链接：{rel_dest}")
        # Check for any symlinks planted inside dest_dir before cleaning
        for sub in dest_dir.rglob("*"):
            if sub.is_symlink():
                sub.unlink()
        shutil.rmtree(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    for item in sorted(src_dir.rglob("*")):
        if item.is_symlink():
            continue
        rel = item.relative_to(src_dir)
        if item.is_dir():
            resolve_contained_no_symlink(dest_dir, rel, must_exist=False).mkdir(
                parents=True, exist_ok=True
            )
        elif item.is_file():
            safe_write_bytes_no_symlink(dest_dir, rel, item.read_bytes())
    return dest_dir


def write_parsed_paper_markdown(
    roots: tuple[Path, ...] | list[Path],
    source_id: str,
    markdown_data: str | bytes,
) -> str:
    """Write `<source_id>.md` into both `papers/` and legacy `sources/` across all given roots safely."""
    safe_sid = validate_safe_source_id(source_id)
    payload = markdown_data.encode("utf-8") if isinstance(markdown_data, str) else markdown_data
    canonical_rel = f"papers/{safe_sid}.md"
    legacy_rel = f"sources/{safe_sid}.md"
    for root in roots:
        safe_write_bytes_no_symlink(root, canonical_rel, payload)
        safe_write_bytes_no_symlink(root, legacy_rel, payload)
    return canonical_rel


def read_parsed_paper_markdown_bytes(
    root: Path,
    source_id: str,
    parsed_rel_path: str | None = None,
) -> bytes | None:
    """Read `<source_id>.md` from `parsed_rel_path`, `papers/<sid>.md`, or legacy `sources/<sid>.md` safely."""
    safe_sid = validate_safe_source_id(source_id)
    for rel_cand in (parsed_rel_path, f"papers/{safe_sid}.md", f"sources/{safe_sid}.md"):
        if not rel_cand:
            continue
        try:
            return safe_read_bytes_no_symlink(root, rel_cand)
        except (UnsafeWorkspacePathError, FileNotFoundError):
            continue
    return None
