"""Registry and path resolvers for the three vendored ontology construction skills (ADR 0013)."""

from __future__ import annotations

import hashlib
from pathlib import Path
import re

from workbench.extraction.path_safety import (
    resolve_contained_no_symlink,
    safe_mirror_directory_to_workspace,
)

VENDORED_SKILLS_ROOT = (
    Path(__file__).resolve().parents[1] / "plugin_host" / "skills"
)

MATERIALS_KG_METHOD_DIR = VENDORED_SKILLS_ROOT / "materials-kg-method"
DOMAIN_ONTOLOGY_DESIGN_DIR = VENDORED_SKILLS_ROOT / "domain-ontology-design"
DOMAIN_ONTOLOGY_STUDIO_DIR = VENDORED_SKILLS_ROOT / "domain-ontology-studio"
WORKBENCH_OPS_SKILL_DIR = Path(__file__).resolve().parent / "skills" / "workbench-ops"

SANDBOX_SKILL_MOUNTS: tuple[tuple[str, Path], ...] = (
    ("materials-kg-method", MATERIALS_KG_METHOD_DIR),
    ("domain-ontology-design", DOMAIN_ONTOLOGY_DESIGN_DIR),
    ("domain-ontology-studio", DOMAIN_ONTOLOGY_STUDIO_DIR),
    ("workbench-ops", WORKBENCH_OPS_SKILL_DIR),
)

RESEARCH_FILES_SCRIPT = MATERIALS_KG_METHOD_DIR / "scripts" / "research_files.py"
STUDIO_BUILD_BUNDLE_SCRIPT = DOMAIN_ONTOLOGY_STUDIO_DIR / "scripts" / "build_bundle.py"

FREEHAND_PROMPT_MD_PATH = (
    Path(__file__).resolve().parents[1]
    / "qa_engine"
    / "freehand_runtime"
    / "prompt.md"
)
# Expected exact prefix & line count of unmodified `freehand_runtime/prompt.md`
_EXPECTED_FREEHAND_PROMPT_PREFIX = (
    "You are a coding agent. You run inside a minimal framework: one loop that sends this conversation to you, "
    "executes the tools you call, and appends their results."
)


def get_vendored_skill_doc_paths() -> dict[str, Path]:
    """Return canonical paths to vendored Skill markdown guides and contracts."""
    return {
        "materials_kg_method": MATERIALS_KG_METHOD_DIR / "SKILL.md",
        "materials_lit_search": MATERIALS_KG_METHOD_DIR / "references" / "literature-search.md",
        "materials_fulltext": MATERIALS_KG_METHOD_DIR / "references" / "fulltext-acquisition.md",
        "materials_ont_design": MATERIALS_KG_METHOD_DIR / "references" / "ontology-design.md",
        "domain_ontology_design": DOMAIN_ONTOLOGY_DESIGN_DIR / "SKILL.md",
        "steel_method_origin": DOMAIN_ONTOLOGY_DESIGN_DIR / "references" / "steel-method-origin.md",
        "domain_ontology_studio": DOMAIN_ONTOLOGY_STUDIO_DIR / "SKILL.md",
        "workbench_contract": DOMAIN_ONTOLOGY_STUDIO_DIR / "references" / "workbench-contract.md",
        "studio_modeling_method": DOMAIN_ONTOLOGY_STUDIO_DIR / "references" / "modeling-method.md",
        "studio_atlas_design": DOMAIN_ONTOLOGY_STUDIO_DIR / "references" / "atlas-design.md",
    }


def load_design_skill_review_prompt() -> str:
    """Load untouched `domain-ontology-design/SKILL.md` + `references/steel-method-origin.md`."""
    parts = [
        (DOMAIN_ONTOLOGY_DESIGN_DIR / "SKILL.md").read_text(encoding="utf-8-sig"),
        (DOMAIN_ONTOLOGY_DESIGN_DIR / "references" / "steel-method-origin.md").read_text(
            encoding="utf-8-sig"
        ),
    ]
    return "\n\n".join(parts)


def assert_freehand_prompt_untouched() -> str:
    """Verify `freehand_runtime/prompt.md` has zero modifications and return its SHA-256."""
    raw = FREEHAND_PROMPT_MD_PATH.read_bytes()
    txt = raw.decode("utf-8")
    if not txt.startswith(_EXPECTED_FREEHAND_PROMPT_PREFIX) or len(txt.splitlines()) != 7:
        raise RuntimeError(
            "Red-line violation: freehand_runtime/prompt.md appears modified!"
        )
    return hashlib.sha256(raw).hexdigest()


def assert_vendored_skills_untouched() -> int:
    """Verify all 46 files across the 3 vendored skills match `VENDORED.md` SHA-256 digests."""
    vendored_md_path = VENDORED_SKILLS_ROOT / "VENDORED.md"
    text = vendored_md_path.read_text(encoding="utf-8")
    section_dirs = {
        "materials-kg-method/": MATERIALS_KG_METHOD_DIR,
        "domain-ontology-design/": DOMAIN_ONTOLOGY_DESIGN_DIR,
        "domain-ontology-studio/": DOMAIN_ONTOLOGY_STUDIO_DIR,
    }
    current_dir: Path | None = None
    expected_by_dir: dict[Path, dict[str, str]] = {d: {} for d in section_dirs.values()}

    for line in text.splitlines():
        sec_m = re.match(r"^### `([^`]+)`", line.strip())
        if sec_m:
            current_dir = section_dirs.get(sec_m.group(1))
            continue
        if current_dir is not None and line.startswith("| `"):
            row_m = re.match(r"^\|\s*`([^`]+)`\s*\|\s*(\d+)\s*\|\s*`([0-9a-f]{64})`\s*\|", line)
            if row_m:
                expected_by_dir[current_dir][row_m.group(1)] = row_m.group(3)

    total_verified = 0
    for skill_dir, expected_map in expected_by_dir.items():
        actual_files = {
            p.relative_to(skill_dir).as_posix(): p
            for p in skill_dir.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts
        }
        if set(actual_files.keys()) != set(expected_map.keys()):
            diff = set(actual_files.keys()) ^ set(expected_map.keys())
            raise RuntimeError(
                f"Red-line violation: vendored skill {skill_dir.name} file set changed: {sorted(diff)}"
            )
        for rel_path, expected_sha in expected_map.items():
            actual_sha = hashlib.sha256(actual_files[rel_path].read_bytes()).hexdigest()
            if actual_sha != expected_sha:
                raise RuntimeError(
                    f"Red-line violation: vendored file {skill_dir.name}/{rel_path} SHA-256 mismatch!"
                )
            total_verified += 1

    if total_verified != 46:
        raise RuntimeError(f"Expected 46 vendored skill files, verified {total_verified}.")
    return total_verified


def mount_readonly_skills_into_workspace(session_dir: Path) -> Path:
    """Expose the 4 read-only skill directories under `<session_dir>/skills/` without symlinks."""
    skills_root = resolve_contained_no_symlink(session_dir, "skills", must_exist=False)
    skills_root.mkdir(parents=True, exist_ok=True)
    for mount_name, target_dir in SANDBOX_SKILL_MOUNTS:
        dest_sub = resolve_contained_no_symlink(
            session_dir, f"skills/{mount_name}", must_exist=False
        )
        skill_md = dest_sub / "SKILL.md"
        if dest_sub.is_dir() and not skill_md.is_symlink() and skill_md.is_file():
            continue
        safe_mirror_directory_to_workspace(target_dir, session_dir, f"skills/{mount_name}")
    return skills_root
