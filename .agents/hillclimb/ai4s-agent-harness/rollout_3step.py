#!/usr/bin/env python3
"""Step 5 3-step continuous multi-turn rollout sanity check on v_best inside ephemeral OrbStack Docker."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path
from typing import Any


def _container_main() -> int:
    fa = types.ModuleType("fastapi")
    fa.Depends = lambda x=None: x  # type: ignore[attr-defined]
    fa.Header = lambda default=None, **kw: default  # type: ignore[attr-defined]
    fa.HTTPException = Exception  # type: ignore[attr-defined]
    fa.Request = object  # type: ignore[attr-defined]
    sys.modules["fastapi"] = fa

    from workbench.extraction.builder_commands import build_builder_workspace_context, expand_builder_command
    from workbench.extraction.builder_guard_and_heal import ReadonlyDraftLock
    from workbench.extraction.job_prompts_and_stub import (
        SANDBOX_CLI_SRC,
        _prepare_freehand_extraction_agent,
        build_extraction_request_extra,
    )
    from workbench.extraction.review_bridge import ExtractionLoopbackBridge
    from workbench.meta_schema.models import LiteratureAlignmentManifest, OntologyBundle
    from workbench.qa_engine.llm_config import RuntimeLlmConfig

    work_dir = Path("/tmp/work")
    ws_ro = Path("/workspace_ro")
    sess_dir = work_dir / "session"
    sess_dir.mkdir(parents=True, exist_ok=True)
    (sess_dir / ".tmp").mkdir(parents=True, exist_ok=True)
    shutil.copytree(ws_ro, sess_dir, dirs_exist_ok=True)
    shutil.copyfile(SANDBOX_CLI_SRC, sess_dir / "extraction_cli.py")

    base_bundle = OntologyBundle.model_validate_json((sess_dir / "baseline" / "ontology.json").read_text(encoding="utf-8"))
    manifest = LiteratureAlignmentManifest.model_validate_json((sess_dir / "literature-manifest.json").read_text(encoding="utf-8"))

    model = os.environ["HARNESS_MODEL"]
    api_base = os.environ["HARNESS_API_BASE"]
    api_key = os.environ["HARNESS_API_KEY"]
    runtime_llm = RuntimeLlmConfig(
        online=True,
        mode="online",
        source="rollout_3step",
        provider_id="bohrium",
        model=model,
        base_url=api_base,
        api_key=api_key,
        context_window=128000,
    )
    request_extra = build_extraction_request_extra(model)
    audit_dir = work_dir / "audit"
    trace_dir = work_dir / "trace"
    audit_dir.mkdir(parents=True, exist_ok=True)
    trace_dir.mkdir(parents=True, exist_ok=True)

    bridge = ExtractionLoopbackBridge(
        workspace_dir=sess_dir,
        vault_dir=sess_dir,
        audit_dir=audit_dir,
        baseline_bundle=base_bundle,
        topic_prompt="钢铁 M2 三步连续多轮演进测试",
        runtime_llm=runtime_llm,
        request_extra=request_extra,
        domain_manifest=manifest,
        allow_auto_search=False,
        stub_mode=False,
        target_module_id="M2",
    )
    port = bridge.start()

    def _wrap_bash(readonly: bool):
        sess_str = str(sess_dir.resolve())

        def _w(argv: list[str], cwd: str, env: dict[str, str]):
            merged = dict(env or {})
            merged.update(
                {
                    "HOME": sess_str,
                    "TMPDIR": str((sess_dir / ".tmp").resolve()),
                    "FREEHAND_SESSION": sess_str,
                    "PYTHONPATH": "/repo_ro/backend",
                    "EXTRACTION_BRIDGE_URL": f"http://127.0.0.1:{port}",
                    "EXTRACTION_BRIDGE_TOKEN": bridge.token,
                    "EXTRACTION_DRAFT_READONLY": "1" if readonly else "0",
                }
            )
            for k in ("HARNESS_API_KEY", "OPENAI_API_KEY", "ONTOLOGY_LLM_API_KEY"):
                merged.pop(k, None)
            return argv, sess_str, merged

        return _w

    steps_report: list[dict[str, Any]] = []
    errors = 0

    import inspect as _inspect
    ctx_kw: dict[str, Any] = {
        "mode": "incremental",
        "domain_id": "steel",
        "domain_name": "钢铁材料",
        "baseline_version": "0.4.0",
        "target_module_id": "M2",
    }
    _bp = _inspect.signature(build_builder_workspace_context).parameters
    if "session_dir" in _bp:
        ctx_kw["session_dir"] = sess_dir
    if "draft_readonly" in _bp:
        ctx_kw["draft_readonly"] = False
    step1_ctx = build_builder_workspace_context(**ctx_kw)

    try:
        agent = _prepare_freehand_extraction_agent(
            repo_root=Path("/repo_ro"),
            session_dir=sess_dir,
            trace_dir=trace_dir,
            data_dir=work_dir / "data_unused",
            baseline_bundle=base_bundle,
            allowed_scopes=[{"domain_id": "steel", "version": "0.4.0"}],
            corpus_dir=work_dir / "corpus_unused",
            bridge_port=port,
            bridge_token=bridge.token,
            runtime_llm=runtime_llm,
            request_extra=request_extra,
            max_turns=12,
            bash_timeout_s=30,
            draft_readonly=False,
            host_vault_dir=sess_dir,
            domain_manifest=manifest,
            topic_prompt="钢铁 M2 连续三步演进",
            target_module_id="M2",
        )

        # Step 1: Initial M2 build (produces draft.json)
        # Step 2: Targeted refine adding austenitizingTemperature on top of Step 1's draft.json
        # Step 3: Read-only audit verifying austenitizingTemperature without mutating Step 2's draft.json
        step_defs = [
            (
                1,
                "initial_build",
                False,
                step1_ctx
                + "\n\n"
                + expand_builder_command(
                    "build",
                    "新增 AustenitizingHeatingStep（父类 HotStampingHeatTreatment）与 austenitizingHoldingTime（单位 min），逐字引自 STEEL_P01 并通过 validate。",
                ),
            ),
            (
                2,
                "chained_targeted_refine",
                False,
                expand_builder_command(
                    "refine",
                    "在刚才生成的 draft.json 基础上增量新增参数 austenitizingTemperature（中文名「奥氏体化加热温度」，单位 °C，引自 STEEL_P01 逐字原句），保留既有词项并跑通 validate。",
                ),
            ),
            (
                3,
                "chained_readonly_verify",
                True,
                "[只读核对模式] 先不要改 draft.json，请核对当前草稿中 austenitizingTemperature 的单位与 STEEL_P01 原文依据，简明汇报即可。",
            ),
        ]

        for idx, name, ro, prompt in step_defs:
            agent.bash_argv_wrapper = _wrap_bash(ro)
            pre_in = int(agent.meta.get("input_tokens") or 0)
            pre_out = int(agent.meta.get("output_tokens") or 0)
            pre_sha = (
                hashlib.sha256((sess_dir / "draft.json").read_bytes()).hexdigest()
                if (sess_dir / "draft.json").is_file()
                else ""
            )
            t0 = time.monotonic()
            with ReadonlyDraftLock(sess_dir, active=ro):
                st, reply = agent.submit(prompt, clear_cancel=False)
            dt = round(time.monotonic() - t0, 3)
            step_in = int(agent.meta.get("input_tokens") or 0) - pre_in
            step_out = int(agent.meta.get("output_tokens") or 0) - pre_out
            post_sha = (
                hashlib.sha256((sess_dir / "draft.json").read_bytes()).hexdigest()
                if (sess_dir / "draft.json").is_file()
                else ""
            )
            draft_lines = (
                len((sess_dir / "draft.json").read_text(encoding="utf-8").splitlines())
                if (sess_dir / "draft.json").is_file()
                else 0
            )
            ok = st in ("replied", "done") and (not ro or (pre_sha == post_sha and bool(post_sha)))
            if not ok:
                errors += 1
            steps_report.append(
                {
                    "step": idx,
                    "name": name,
                    "readonly": ro,
                    "status": st,
                    "ok": ok,
                    "in_tokens": step_in,
                    "out_tokens": step_out,
                    "latency_s": dt,
                    "draft_lines": draft_lines,
                    "draft_sha256_prefix": post_sha[:12],
                    "readonly_preserved": (pre_sha == post_sha) if ro else None,
                    "compacted_tool_results_cum": int(agent.meta.get("compacted_tool_results") or 0),
                    "compacted_chars_saved_cum": int(agent.meta.get("compacted_chars_saved") or 0),
                    "reply_preview": (reply or "")[:200],
                }
            )

        s1_in = max(1, steps_report[0]["in_tokens"])
        s3_in = steps_report[2]["in_tokens"]
        ratio = round(s3_in / s1_in, 3)
        max_draft_lines = max(s["draft_lines"] for s in steps_report)
        passed = (
            errors == 0
            and ratio <= 1.35
            and max_draft_lines <= 300
            and steps_report[2]["readonly_preserved"] is True
        )
        out = {
            "variant": "v2",
            "model": model,
            "sandbox": "docker (mlevolve-pilot:latest)",
            "passed": passed,
            "step3_over_step1_in_token_ratio": ratio,
            "ratio_threshold": 1.35,
            "max_draft_lines": max_draft_lines,
            "error_count": errors,
            "steps": steps_report,
        }
        (work_dir / "rollout_3step_check.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return 0
    finally:
        bridge.stop()


def _host_main() -> int:
    flow = Path(__file__).resolve().parent
    repo_backend = flow.parents[2] / "backend"
    ws_host = flow / "snapshots" / "obr_01_steel_m2_multipaper_tbox" / "workspace"

    provs = json.loads((Path.home() / ".ai4s-ontology" / "models.json").read_text()).get("providers") or {}
    b = provs["bohrium"]
    api_base = str(b.get("baseUrl") or b.get("base_url") or "")
    api_key = str(b.get("apiKey") or b.get("api_key") or "")

    with tempfile.TemporaryDirectory(prefix="rollout3_") as td:
        work = Path(td)
        env = os.environ.copy()
        env["HARNESS_API_KEY"] = api_key
        cmd = [
            "docker",
            "run",
            "--rm",
            "--network",
            "bridge",
            "-v",
            f"{ws_host.resolve()}:/workspace_ro:ro",
            "-v",
            f"{work.resolve()}:/tmp/work:rw",
            "-v",
            f"{repo_backend.resolve()}:/repo_ro/backend:ro",
            "-v",
            f"{Path(__file__).resolve()}:/runner_ro/rollout_3step.py:ro",
            "-w",
            "/tmp/work",
            "-e",
            "PYTHONPATH=/repo_ro/backend",
            "-e",
            "HARNESS_MODEL=glm-5.4",
            "-e",
            f"HARNESS_API_BASE={api_base}",
            "-e",
            "HARNESS_API_KEY",
            "mlevolve-pilot:latest",
            "python3",
            "/runner_ro/rollout_3step.py",
            "--container",
        ]
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=240)
        if proc.returncode != 0:
            print("ROLLOUT ERROR:", proc.stderr[-800:], file=sys.stderr)
            return proc.returncode
        out_path = flow / "rollout_3step_check.json"
        shutil.copyfile(work / "rollout_3step_check.json", out_path)
        print(out_path.read_text(encoding="utf-8"))
        return 0


if __name__ == "__main__":
    if "--container" in sys.argv:
        raise SystemExit(_container_main())
    raise SystemExit(_host_main())
