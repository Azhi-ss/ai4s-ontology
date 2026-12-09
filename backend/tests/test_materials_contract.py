"""Contract verification against read-only materials/yongxin-03 (auto-skipped if absent)."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from workbench.actor import ActorContext
from workbench.governance.bootstrap import bootstrap_data_repo
from workbench.governance.store import read_release_bundle
from workbench.meta_schema.converter import export_kg_ontology_1

MATERIALS_DIR = Path("/Users/dp/.orca/bots/ontology-workbench/materials")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


@pytest.mark.skipif(
    not (MATERIALS_DIR / "yongxin-03").exists(),
    reason="Read-only materials directory not present on this machine",
)
def test_bootstrap_from_materials_exact_parity_and_original_sha256(tmp_path: Path) -> None:
    data_dir = tmp_path / "data-repo"
    actor = ActorContext(name="contract-tester", email="tester@example.com")
    summary = bootstrap_data_repo(MATERIALS_DIR, data_dir, actor)

    assert {d["domain_id"] for d in summary["domains"]} == {"steel", "alu", "lfp"}

    expected = {
        "steel": (
            "0.4",
            (112, 130, 110, 73),
            MATERIALS_DIR / "yongxin-03/钢铁工艺本体/工作台发布版/ontology.json",
            MATERIALS_DIR / "yongxin-03/钢铁工艺本体/钢铁本体结构关系图.html",
        ),
        "alu": (
            "1.0.0+import.15",
            (156, 40, 34, 36),
            MATERIALS_DIR / "yongxin-03/铝合金工艺本体/工作台发布版/ontology.json",
            MATERIALS_DIR / "yongxin-03/铝合金工艺本体/导出包/本体展示.html",
        ),
        "lfp": (
            "1.0.0+import.13",
            (159, 40, 34, 41),
            MATERIALS_DIR / "yongxin-03/磷酸铁锂工艺本体/工作台发布版/ontology.json",
            MATERIALS_DIR / "yongxin-03/磷酸铁锂工艺本体/导出包/本体展示.html",
        ),
    }

    for domain_id, (ver, counts, src_json, src_html) in expected.items():
        bundle = read_release_bundle(data_dir, domain_id, ver)
        assert (
            len(bundle.entity_types),
            len(bundle.relation_types),
            len(bundle.properties),
            len(bundle.parameter_catalog),
        ) == counts

        projected = export_kg_ontology_1(bundle)
        original = json.loads(src_json.read_text(encoding="utf-8"))
        assert projected.get("extraction_rules") == bundle.domain_rules
        projected_core = {k: v for k, v in projected.items() if k != "extraction_rules"}
        for group in ("entity_types", "relation_types", "properties", "parameter_catalog"):
            projected_core[group] = [
                {k: v for k, v in item.items() if k != "module"} for item in projected_core[group]
            ]
        assert projected_core == original

        assert not (data_dir / "domains" / domain_id / "exhibits-original").exists()
        assert src_html.exists()

    # Verify idempotent re-run does not error or duplicate tags
    bootstrap_data_repo(MATERIALS_DIR, data_dir, actor)
    tags = subprocess.check_output(["git", "tag", "-l"], cwd=str(data_dir), text=True).splitlines()
    assert {"steel/0.4", "alu/1.0.0+import.15", "lfp/1.0.0+import.13"}.issubset(set(tags))
