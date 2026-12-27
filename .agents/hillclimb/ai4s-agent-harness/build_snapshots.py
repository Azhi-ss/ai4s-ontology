#!/usr/bin/env python3
"""Materialize the 12 de-tooled multi-scenario snapshots under snapshots/."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from snapshot_specs_builder import build_builder_and_recovery_specs
from snapshot_specs_qa import build_qa_synthesis_specs
from snapshot_specs_recovery import build_recovery_specs


def write_snapshots(flow_dir: Path) -> list[str]:
    snaps_root = flow_dir / "snapshots"
    if snaps_root.exists():
        shutil.rmtree(snaps_root)
    snaps_root.mkdir(parents=True, exist_ok=True)

    builder_specs, shared_ctx = build_builder_and_recovery_specs()
    all_specs = builder_specs + build_recovery_specs(shared_ctx) + build_qa_synthesis_specs()
    written: list[str] = []

    for spec in all_specs:
        cid = str(spec["case_id"])
        cdir = snaps_root / cid
        wdir = cdir / "workspace"
        wdir.mkdir(parents=True, exist_ok=True)

        ws_files: dict[str, Any] = spec["workspace_files"]
        for rel_path, content in ws_files.items():
            dest = wdir / rel_path
            dest.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, (dict, list)):
                dest.write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            else:
                dest.write_text(str(content), encoding="utf-8")

        snap_obj = {
            "case_id": cid,
            "episode_type": spec["episode_type"],
            "scenario": spec["scenario"],
            "tags": spec["tags"],
            "task_kind": spec["task_kind"],
            "domain_id": spec["domain_id"],
            "domain_name": spec["domain_name"],
            **({"baseline_version": spec["baseline_version"]} if "baseline_version" in spec else {}),
            **({"version": spec["version"]} if "version" in spec else {}),
            **({"target_module_id": spec["target_module_id"]} if "target_module_id" in spec else {}),
            **({"module_id": spec["module_id"]} if "module_id" in spec else {}),
            **({"mode": spec["mode"]} if "mode" in spec else {}),
            **({"readonly_guard": spec["readonly_guard"]} if "readonly_guard" in spec else {}),
            "goal": spec["goal"],
            "constraints": spec["constraints"],
            "fact_ledger": spec["fact_ledger"],
            "workspace_dir": "workspace",
            "budget": spec["budget"],
            "ground_truth_facts": spec["ground_truth_facts"],
            "oracle_output": spec["oracle_output"],
            "null_output": spec["null_output"],
        }
        (cdir / "snapshot.json").write_text(
            json.dumps(snap_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        written.append(cid)

    return written


def main() -> int:
    flow_dir = Path(__file__).resolve().parent
    cids = write_snapshots(flow_dir)
    print(f"Materialized {len(cids)} de-tooled snapshots under {flow_dir / 'snapshots'}:")
    for cid in cids:
        print(f"  - {cid}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
