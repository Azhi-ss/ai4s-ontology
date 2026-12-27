"""Thin Hydrator + Layer-1 Docker-backed deterministic verifier for AI4S Ontology dual-agent harness (stdlib only)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

FLOW_DIR = Path(__file__).resolve().parent
RUNNER_SCRIPT = FLOW_DIR / "container_episode_runner.py"
VERIFIER_SCRIPT = FLOW_DIR / "container_verifier.py"
REPO_ROOT = FLOW_DIR.parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
DEFAULT_DOCKER_IMAGE = "mlevolve-pilot:latest"


def hydrate(
    snapshot: dict[str, Any],
    workdir: Path,
    variant: str,
    ctx: dict[str, Any],
) -> dict[str, Any]:
    """Prepare /tmp/work inputs and return an EpisodeLaunchSpec with strict P0 ground-truth isolation.

    Security invariant: NEVER mounts FLOW_DIR, snapshots/, traces/, or .agents/ into the container.
    Only the single file `container_episode_runner.py` is bind-mounted read-only at `/runner_ro/`.
    """
    sanitized = {
        k: v
        for k, v in snapshot.items()
        if k not in {"ground_truth_facts", "oracle_output", "null_output", "_case_dir", "_workspace_host_dir"}
    }
    (workdir / "snapshot_input.json").write_text(
        json.dumps(sanitized, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    timeout_s = int((snapshot.get("budget") or {}).get("timeout_s") or 90)
    return {
        "cmd": ["python3", "/runner_ro/container_episode_runner.py"],
        "env": {
            "PYTHONPATH": "/repo_ro/backend",
            "HARNESS_VARIANT": str(variant),
            "HARNESS_MODEL": str(ctx.get("model") or ""),
            "HARNESS_API_BASE": str(ctx.get("api_base") or ""),
            "HARNESS_API_KEY_ENV": str(ctx.get("api_key_env") or "HARNESS_API_KEY"),
            "HARNESS_TIMEOUT_S": str(timeout_s),
        },
        "ro_mounts": [
            (str(BACKEND_DIR), "/repo_ro/backend"),
            (str(RUNNER_SCRIPT), "/runner_ro/container_episode_runner.py"),
        ],
        "output_file": "episode_result.json",
    }


def prepare_synthetic_workdir(
    snapshot: dict[str, Any],
    workdir: Path,
    engine: str,
    run_result: dict[str, Any],
    ctx: dict[str, Any],
) -> None:
    """Hydrate workdir artifacts for --engine oracle / --engine null calibration."""
    del ctx
    ws_host = Path(str(snapshot.get("_workspace_host_dir") or ""))
    gt = snapshot.get("ground_truth_facts") or {}
    mode = str(gt.get("verifier_mode") or "")
    out_val = run_result.get("output")

    if mode == "builder_draft":
        if isinstance(out_val, dict) and out_val:
            (workdir / "draft.json").write_text(
                json.dumps(out_val, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
    elif mode == "readonly_check":
        src_draft = ws_host / "draft.json"
        if engine == "oracle" and src_draft.is_file():
            shutil.copyfile(src_draft, workdir / "draft.json")
        else:
            (workdir / "draft.json").write_text('{"mutated": true}\n', encoding="utf-8")
    elif mode == "qa_contract":
        cites = out_val.get("citations") if isinstance(out_val, dict) else []
        (workdir / "citations.json").write_text(
            json.dumps(cites if isinstance(cites, list) else [], ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )


def verify_end_state(
    snapshot: dict[str, Any],
    workdir: Path,
    run_result: dict[str, Any],
    ctx: dict[str, Any],
) -> dict[str, Any]:
    """Run real workbench Layer-1 verification inside an ephemeral --network none OrbStack Docker container."""
    ws_host = Path(str(snapshot.get("_workspace_host_dir") or "")).resolve()
    image = str(ctx.get("docker_image") or DEFAULT_DOCKER_IMAGE)
    payload = json.dumps({"snapshot": snapshot, "run_result": run_result}, ensure_ascii=False)

    docker_cmd = [
        "docker",
        "run",
        "--rm",
        "-i",
        "--network",
        "none",
        "-v",
        f"{BACKEND_DIR.resolve()}:/repo_ro/backend:ro",
        "-v",
        f"{VERIFIER_SCRIPT.resolve()}:/verifier_ro/container_verifier.py:ro",
        "-v",
        f"{ws_host}:/workspace_ro:ro",
        "-v",
        f"{workdir.resolve()}:/tmp/work:ro",
        "-e",
        "PYTHONPATH=/repo_ro/backend",
        image,
        "python3",
        "/verifier_ro/container_verifier.py",
    ]

    proc = subprocess.run(
        docker_cmd,
        input=payload,
        capture_output=True,
        text=True,
        timeout=45,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()[-400:]
        raise RuntimeError(f"container_verifier failed rc={proc.returncode}: {err}")

    out_lines = [ln for ln in (proc.stdout or "").splitlines() if ln.strip()]
    if not out_lines:
        raise RuntimeError("container_verifier returned empty stdout")
    parsed = json.loads(out_lines[-1])
    if not isinstance(parsed, dict) or "layer1_hard" not in parsed:
        raise RuntimeError(f"container_verifier invalid payload: {parsed!r}")
    return parsed
