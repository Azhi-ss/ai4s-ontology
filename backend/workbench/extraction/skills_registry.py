"""Registry and path resolvers for the three vendored ontology construction skills (ADR 0013)."""

from __future__ import annotations

import hashlib
from pathlib import Path

VENDORED_SKILLS_ROOT = (
    Path(__file__).resolve().parents[1] / "plugin_host" / "skills"
)

MATERIALS_KG_METHOD_DIR = VENDORED_SKILLS_ROOT / "materials-kg-method"
DOMAIN_ONTOLOGY_DESIGN_DIR = VENDORED_SKILLS_ROOT / "domain-ontology-design"
DOMAIN_ONTOLOGY_STUDIO_DIR = VENDORED_SKILLS_ROOT / "domain-ontology-studio"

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
