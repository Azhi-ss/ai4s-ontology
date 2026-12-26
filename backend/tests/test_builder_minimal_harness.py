"""Offline unit tests for Ontology Builder minimal harness (v1 atomic CLI, v2 native tools, dual-state readonly guard, self-heal, /stop, and telemetry)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

import pytest

from workbench.actor import ActorContext
from workbench.extraction.builder_commands import compute_draft_state_sha256, file_sha256_no_symlink
from workbench.extraction.builder_eval_telemetry import (
    count_journal_lines,
    extract_builder_turn_telemetry,
)
from workbench.extraction.builder_guard_and_heal import (
    ReadonlyDraftLock,
    assistant_text_has_pending_proposal,
    has_pending_assistant_proposal,
    run_single_deterministic_self_heal_if_needed,
    should_enforce_readonly_draft_guard,
    update_pending_proposal_marker,
    user_text_confirms_proposal,
)
from workbench.extraction.builder_native_tools import (
    DRAFT_EDIT_TOOL_NAME,
    VALIDATE_DRAFT_TOOL_NAME,
    draft_edit_tool_spec,
    make_freehand_draft_edit_handler,
    make_freehand_validate_draft_handler,
    validate_draft_tool_spec,
)
from workbench.extraction.draft_ops import (
    draft_patch_fields,
    draft_remove,
    draft_show,
    draft_upsert,
)
from workbench.extraction.job_manager import extraction_job_manager
from workbench.extraction.session_service import process_session_message
from workbench.extraction.session_store import (
    append_extraction_session_message,
    create_extraction_session_record,
    get_extraction_session_dirs,
    update_extraction_session_record,
)
from workbench.meta_schema.models import LiteratureAlignmentManifest, LiteratureManifestEntry
from workbench.plugin_host.bundle_importer import build_empty_baseline_bundle

REPO_ROOT = Path(__file__).resolve().parents[2]
SANDBOX_CLI = REPO_ROOT / "backend" / "workbench" / "extraction" / "sandbox_cli.py"
SAMPLE_QUOTE = "Controlled thermal conditioning stage refines the precursor microstructure at 650 °C for 4 h under inert atmosphere."


def _make_workspace_with_paper(tmp_path: Path) -> tuple[Path, LiteratureAlignmentManifest]:
    ws = tmp_path / "ws"
    (ws / "papers").mkdir(parents=True, exist_ok=True)
    (ws / "sources").mkdir(parents=True, exist_ok=True)
    md = (
        "# Thermal Processing Stage\n\n"
        "## 2. Experimental\n\n"
        f"[¶1] {SAMPLE_QUOTE}\n"
    )
    (ws / "papers" / "SRC_DEMO01.md").write_text(md, encoding="utf-8")
    (ws / "sources" / "SRC_DEMO01.md").write_text(md, encoding="utf-8")
    manifest = LiteratureAlignmentManifest(
        domain_id="demo_dom",
        baseline_version="0.0.0",
        generated_at="2026-12-26T00:00:00Z",
        summary={"included": 1, "excluded_pending_review": 0, "unaligned": 0, "unreadable_scan": 0},
        entries=[
            LiteratureManifestEntry(
                source_id="SRC_DEMO01",
                code_number="DEMO_01",
                doi=None,
                inclusion_status="included",
                sha256="0" * 64,
                corpus_rel_path="raw_fetched/SRC_DEMO01.xml",
                parsed_rel_path="papers/SRC_DEMO01.md",
                title="Thermal Processing Stage",
                kind="research_article",
                reading_status="parsed",
                readable=True,
            )
        ],
    )
    (ws / "literature-manifest.json").write_text(
        json.dumps(manifest.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return ws, manifest


def _valid_cold_start_draft() -> dict[str, Any]:
    return {
        "analysis": {
            "scope": "M2 热调质工艺范围，排除单次试样与表征仪器。",
            "competency_questions": ["热调质工艺包含哪些核心阶段？"],
            "modeling_decisions": ["建立顶层工艺抽象根节点并挂接实证热调质子类。"],
        },
        "extraction_rules_addition": "演示领域补充抽取规则：区分工艺类别与单次试样编号。",
        "additions": {
            "entity_types": [
                {
                    "code": "DemoProcessRoot",
                    "name": "演示工艺活动",
                    "definition": "顶层制造工艺活动抽象父类。",
                    "parent": None,
                    "module": "M2 制备与工艺",
                },
                {
                    "code": "ThermalConditioningStage",
                    "name": "受控热调质工序",
                    "definition": "在惰性气氛与受控温度下调控前驱体组织的工艺类别。",
                    "parent": "DemoProcessRoot",
                    "module": "M2 制备与工艺",
                },
            ],
            "relation_types": [],
            "properties": [],
            "parameter_catalog": [
                {
                    "code": "conditioningTemperature",
                    "name": "热调质温度",
                    "definition": "受控热调质工序设定的恒温加热温度工艺参数。",
                    "units": ["°C"],
                    "module": "M2 制备与工艺",
                }
            ],
        },
        "evidence": [
            {
                "code": "DemoProcessRoot",
                "source_id": "S0",
                "quote": "依据 Ontology Atlas V1.0 M2 建立顶层工艺抽象父类。",
                "modeling_reason": "顶层抽象骨架节点",
            },
            {
                "code": "ThermalConditioningStage",
                "source_id": "SRC_DEMO01",
                "quote": SAMPLE_QUOTE,
                "modeling_reason": "原文明确描述受控热调质工序。",
            },
            {
                "code": "conditioningTemperature",
                "source_id": "SRC_DEMO01",
                "quote": SAMPLE_QUOTE,
                "modeling_reason": "原文明确给出 650 °C 及物理单位 °C。",
            },
        ],
        "conflicts": [],
    }


def test_atomic_draft_ops_and_cli_roundtrip(tmp_path: Path) -> None:
    ws, _manifest = _make_workspace_with_paper(tmp_path)
    (ws / "domain-rules.txt").write_text("既有领域基线规则：禁止改动旧码。\n", encoding="utf-8")

    # 1. Batch upsert via draft_ops preserves existing domain-rules.txt by appending
    res_up = draft_upsert(ws, _valid_cold_start_draft())
    assert res_up["ok"] is True
    assert res_up["g09_check"]["ThermalConditioningStage"]["matched"] is True
    assert res_up["g09_check"]["conditioningTemperature"]["matched"] is True
    rules_after = (ws / "domain-rules.txt").read_text(encoding="utf-8")
    assert "既有领域基线规则" in rules_after
    assert "演示领域补充抽取规则" in rules_after

    # 2. Patch fields preserves untouched terms & definitions
    res_patch = draft_patch_fields(
        ws,
        code="conditioningTemperature",
        fields={"name": "热调质保温温度", "units": ["°C", "K"]},
    )
    assert res_patch["ok"] is True
    assert res_patch["updated_item"]["name"] == "热调质保温温度"
    shown = draft_show(ws, codes=["ThermalConditioningStage", "conditioningTemperature"])
    assert len(shown["terms"]) == 2
    assert shown["terms"][0]["definition"] == "在惰性气氛与受控温度下调控前驱体组织的工艺类别。"

    # 3. CLI subprocess `draft show`, `draft remove`, and readonly env guard
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT / "backend")}
    proc_show = subprocess.run(
        [sys.executable, str(SANDBOX_CLI), "draft", "show", "--summary"],
        cwd=str(ws),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_show.returncode == 0
    assert json.loads(proc_show.stdout)["total_terms"] == 3

    # Readonly env blocks CLI mutation without changing file SHA
    pre_sha = file_sha256_no_symlink(ws, "draft.json")
    ro_env = {**env, "EXTRACTION_DRAFT_READONLY": "1"}
    proc_ro = subprocess.run(
        [sys.executable, str(SANDBOX_CLI), "draft", "remove", "--code", "conditioningTemperature"],
        cwd=str(ws),
        env=ro_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_ro.returncode == 0
    assert json.loads(proc_ro.stdout)["readonly_guarded"] is True
    assert file_sha256_no_symlink(ws, "draft.json") == pre_sha

    # Writable remove cleans item and evidence
    res_rm = draft_remove(ws, codes=["conditioningTemperature"])
    assert res_rm["ok"] is True
    assert "conditioningTemperature" in res_rm["removed_codes"]
    assert res_rm["evidence_removed_count"] == 1


def test_native_tools_draft_edit_and_validate_draft(tmp_path: Path) -> None:
    ws, manifest = _make_workspace_with_paper(tmp_path)
    baseline = build_empty_baseline_bundle("demo_dom", "演示领域", "0.0.0")
    out_dir = ws / "log" / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    journal_events: list[tuple[str, dict[str, Any]]] = []

    class _FakeAgent:
        cfg = {"tool_output_max_chars": 40000}

        def out_path(self, k: int) -> Path:
            return out_dir / f"t001_c{k}.txt"

        def journal(self, kind: str, **fields: Any) -> None:
            journal_events.append((kind, fields))

    fake_agent = _FakeAgent()
    assert draft_edit_tool_spec()["name"] == DRAFT_EDIT_TOOL_NAME
    assert validate_draft_tool_spec()["name"] == VALIDATE_DRAFT_TOOL_NAME

    # Readonly native tool blocks write cleanly
    ro_handler = make_freehand_draft_edit_handler(agent=fake_agent, session_dir=ws, readonly_guarded=True)
    ro_out = ro_handler({"description": "attempt edit", "action": "upsert", "additions": {}}, 1)
    assert "readonly_guarded" in ro_out
    assert not (ws / "draft.json").exists()

    # Writable native tool upserts & validates cleanly in host memory
    rw_handler = make_freehand_draft_edit_handler(agent=fake_agent, session_dir=ws, readonly_guarded=False)
    up_out = rw_handler({"description": "upsert valid draft", "action": "upsert", **_valid_cold_start_draft()}, 2)
    assert "[exit 0," in up_out
    assert (ws / "draft.json").is_file()

    val_handler = make_freehand_validate_draft_handler(
        agent=fake_agent,
        session_dir=ws,
        host_vault_dir=ws,
        baseline_bundle=baseline,
        domain_manifest=manifest,
        topic_prompt="热调质工艺建模",
        target_module_id="M2",
    )
    val_out = val_handler({"description": "validate draft"}, 3)
    assert "[exit 0," in val_out
    assert (ws / "last_validate_result.json").is_file()
    assert any(ev[0] == "tool_result" and ev[1]["tool"] == VALIDATE_DRAFT_TOOL_NAME and ev[1]["exit_code"] == 0 for ev in journal_events)


def test_dual_state_readonly_guard_blocks_plain_chat_and_allows_confirmation(tmp_path: Path) -> None:
    ws = tmp_path / "sess"
    ws.mkdir(parents=True, exist_ok=True)
    draft_path = ws / "draft.json"
    orig_bytes = b'{"additions": {"entity_types": []}}\n'
    draft_path.write_bytes(orig_bytes)
    pre_sha = file_sha256_no_symlink(ws, "draft.json")

    # 1. Plain chat with NO prior assistant proposal -> MUST lock!
    sess_no_prop: dict[str, Any] = {"messages": []}
    assert should_enforce_readonly_draft_guard(
        session=sess_no_prop,
        session_dir=ws,
        effective_cmd=None,
        user_text="我觉得这个实体定义感觉需要修改一下，你怎么看？",
        pre_draft_sha=pre_sha,
    ) is True

    # Physical ReadonlyDraftLock blocks direct open('w') AND rolls back sneaky rename overwrite!
    with ReadonlyDraftLock(ws, active=True) as lock:
        with pytest.raises(PermissionError):
            draft_path.write_text('{"mutated": true}', encoding="utf-8")
        # Even if a script bypasses chmod via tmp + os.replace, finalize restores original bytes!
        sneaky_tmp = ws / "sneaky.tmp"
        sneaky_tmp.write_text('{"sneaky": true}\n', encoding="utf-8")
        sneaky_tmp.replace(draft_path)
    assert lock.intercepted_mutation is True
    assert draft_path.read_bytes() == orig_bytes

    # 2. Explicit /refine or /build -> MUST unlock!
    assert should_enforce_readonly_draft_guard(
        session=sess_no_prop,
        session_dir=ws,
        effective_cmd="refine",
        user_text="/refine 删除越界词项",
        pre_draft_sha=pre_sha,
    ) is False

    # 3. Prior assistant message asked for confirmation + user confirms -> MUST unlock!
    proposal_reply = "拟修改方案如下（当前尚未改动 draft.json）：1. 新增子类。\n请问按这个方案直接修改草稿吗？"
    assert assistant_text_has_pending_proposal(proposal_reply) is True
    assert user_text_confirms_proposal("好，就按你刚才列的方案改吧。") is True
    assert user_text_confirms_proposal("确认，就按这个方案改。") is True
    assert user_text_confirms_proposal("把这两个概念合并怎么样？") is False

    sess_with_prop = {
        "messages": [
            {"role": "user", "turn_kind": "user", "content": "帮我提个方案"},
            {"role": "assistant", "turn_kind": "discussion", "content": proposal_reply},
        ]
    }
    assert has_pending_assistant_proposal(sess_with_prop, ws) is True
    assert should_enforce_readonly_draft_guard(
        session=sess_with_prop,
        session_dir=ws,
        effective_cmd=None,
        user_text="确认，就按这个方案改。",
        pre_draft_sha=pre_sha,
    ) is False

    # Workspace marker also works independently of messages list
    update_pending_proposal_marker(ws, pending=True)
    assert has_pending_assistant_proposal({"messages": []}, ws) is True
    update_pending_proposal_marker(ws, pending=False)
    assert has_pending_assistant_proposal({"messages": []}, ws) is False


def test_single_shot_self_heal_and_cancel_compatibility(tmp_path: Path) -> None:
    ws, manifest = _make_workspace_with_paper(tmp_path)
    baseline = build_empty_baseline_bundle("demo_dom", "演示领域", "0.0.0")

    # Write a broken draft (G12 drift: M7 inspection class inside M2!)
    bad_draft = _valid_cold_start_draft()
    bad_draft["additions"]["entity_types"].append(
        {
            "code": "XrdDiffractometerDevice",
            "name": "XRD衍射仪设备",
            "definition": "用于晶体结构测试的衍射仪仪器。",
            "parent": "DemoProcessRoot",
            "module": "M6 工具与手段",
        }
    )
    bad_draft["evidence"].append(
        {
            "code": "XrdDiffractometerDevice",
            "source_id": "SRC_DEMO01",
            "quote": SAMPLE_QUOTE,
            "modeling_reason": "测试越界词项",
        }
    )
    (ws / "draft.json").write_text(json.dumps(bad_draft, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    notes: list[str] = []
    submits: list[tuple[str, bool]] = []

    class _HealingAgent:
        def append_note(self, text: str) -> None:
            notes.append(text)

        def submit(self, text: str, clear_cancel: bool = True) -> tuple[str, str]:
            submits.append((text, clear_cancel))
            # Fix by writing clean draft
            (ws / "draft.json").write_text(
                json.dumps(_valid_cold_start_draft(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            return "replied", "已修复 G12 越界错误并通过校验。"

    status, reply, did_heal = run_single_deterministic_self_heal_if_needed(
        agent=_HealingAgent(),
        session_dir=ws,
        host_vault_dir=ws,
        baseline_bundle=baseline,
        domain_manifest=manifest,
        topic_summary="热调质",
        target_module_id="M2",
        synced_draft_sha=None,
        readonly_guarded=False,
        fh_status="replied",
        final_reply="initial",
        is_cancelled=lambda: False,
        set_stage=lambda _s, _l: None,
    )
    assert did_heal is True
    assert status == "replied"
    assert "修复" in reply
    assert len(notes) == 1 and "G12_MODULE_BOUNDARY" in notes[0]
    assert len(submits) == 1 and submits[0][1] is False  # clear_cancel=False preserves /stop!

    # If already cancelled before self-heal, must NOT call submit
    submits.clear()
    (ws / "draft.json").write_text(json.dumps(bad_draft, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    status_c, _r_c, did_heal_c = run_single_deterministic_self_heal_if_needed(
        agent=_HealingAgent(),
        session_dir=ws,
        host_vault_dir=ws,
        baseline_bundle=baseline,
        domain_manifest=manifest,
        topic_summary="热调质",
        target_module_id="M2",
        synced_draft_sha=None,
        readonly_guarded=False,
        fh_status="replied",
        final_reply="initial",
        is_cancelled=lambda: True,
        set_stage=lambda _s, _l: None,
    )
    assert did_heal_c is False
    assert status_c == "replied"
    assert len(submits) == 0


def test_stop_cancellation_during_session_turn(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    corpus_dir = tmp_path / "corpus"
    data_dir.mkdir()
    corpus_dir.mkdir()
    actor = ActorContext(name="tester", email="tester@local", role="domain_owner")

    sess = create_extraction_session_record(
        data_dir,
        mode="cold_start",
        domain_id="cancel_demo",
        domain_name="取消测试",
        baseline_version="0.0.0",
        target_locked=True,
        target_module_id="M2",
    )
    sid = sess["session_id"]
    turn_id = f"{sid}-turn-prestop"
    extraction_job_manager.preregister_session_turn(data_dir, sid, turn_id, {"session_id": sid, "job_id": turn_id})
    extraction_job_manager.cancel_session_turn(data_dir, sid)

    out = process_session_message(
        data_dir=data_dir,
        corpus_dir=corpus_dir,
        repo_root=REPO_ROOT,
        actor=actor,
        session_id=sid,
        content="/build 构建草稿",
        stub_mode=True,
        turn_id=turn_id,
    )
    assert out["turn_kind"] == "system_notice"
    assert "停止生成" in out["assistant_message"]["content"]
    assert out["session"]["has_private_draft"] is False


def test_builder_eval_telemetry_extractor(tmp_path: Path) -> None:
    sdir = tmp_path / "session"
    (sdir / "log" / "outputs").mkdir(parents=True, exist_ok=True)
    (sdir / ".state").mkdir(parents=True, exist_ok=True)
    (sdir / ".state" / "meta.json").write_text(
        json.dumps({"status": "idle", "throttle_waits": 2, "throttle_wait_s": 3.5, "elapsed_s": 12.4}),
        encoding="utf-8",
    )
    (sdir / "transcript.json").write_text(
        json.dumps(
            {
                "items": [
                    {"role": "user", "content": "请检查草稿"},
                    {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {"id": "c1", "function": {"name": "draft_edit", "arguments": '{"action":"show"}'}}
                        ],
                    },
                    {"role": "tool", "tool_call_id": "c1", "content": '{"ok":true}'},
                    {"role": "assistant", "content": "核查完毕，未修改草稿。"},
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    journal_lines = [
        {"ts": 100.0, "turn": 0, "kind": "user", "text": "请检查草稿"},
        {
            "ts": 102.0,
            "turn": 1,
            "kind": "model_call",
            "model": "GLM-5.4",
            "request_model": "glm-5.4",
            "status": "completed",
            "input_tokens": 1200,
            "cached_tokens": 300,
            "cache_write_tokens": 50,
            "output_tokens": 180,
            "reasoning_tokens": 40,
            "latency_s": 2.0,
            "incomplete": None,
        },
        {"ts": 102.1, "turn": 1, "kind": "tool_call", "tool": "draft_edit", "args": '{"action":"show"}'},
        {"ts": 102.2, "turn": 1, "kind": "tool_result", "tool": "draft_edit", "exit_code": 0, "duration_s": 0.01},
        {
            "ts": 105.0,
            "turn": 2,
            "kind": "model_call",
            "model": "GLM-5.4",
            "request_model": "glm-5.4",
            "status": "incomplete",
            "input_tokens": 1500,
            "cached_tokens": 1000,
            "cache_write_tokens": 0,
            "output_tokens": 220,
            "reasoning_tokens": 60,
            "latency_s": 2.8,
            "incomplete": {"reason": "length"},
        },
    ]
    (sdir / "log" / "journal.jsonl").write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in journal_lines) + "\n",
        encoding="utf-8",
    )

    assert count_journal_lines(sdir) == 5
    tel = extract_builder_turn_telemetry(sdir, pre_meta_snapshot={"throttle_waits": 1, "throttle_wait_s": 1.0})
    assert tel["served_models"] == ["GLM-5.4"]
    assert tel["served_model"] == "GLM-5.4"
    assert tel["usage"] == {
        "input_tokens": 2700,
        "output_tokens": 400,
        "cache_read_input_tokens": 1300,
        "cache_creation_input_tokens": 50,
        "reasoning_output_tokens": 100,
    }
    assert tel["model_latency_s"] == 4.8
    assert tel["throttle_waits"] == 1
    assert tel["throttle_wait_s"] == 2.5
    assert tel["turns"] == 2
    assert tel["tool_calls"] == 1
    assert tel["tool_error_count"] == 0
    assert tel["had_incomplete"] is True
    assert [t["role"] for t in tel["transcript"]] == ["user", "tool_call", "tool_result", "assistant"]


def test_draft_path_traversal_and_symlink_escape_blocked(tmp_path: Path) -> None:
    ws, manifest = _make_workspace_with_paper(tmp_path)
    outside = tmp_path / "outside.json"
    outside.write_text('{"sentinel": "untouched"}\n', encoding="utf-8")
    symlink_draft = ws / "sym_draft.json"
    symlink_draft.symlink_to(outside)

    # 1. draft_ops rejects .., absolute paths, and symlinks on every operation
    for bad_rel in ("../outside.json", str(outside), "sym_draft.json", "sub/../../outside.json"):
        with pytest.raises(ValueError):
            draft_show(ws, draft_rel=bad_rel)
        with pytest.raises(ValueError):
            draft_upsert(ws, _valid_cold_start_draft(), draft_rel=bad_rel)
        with pytest.raises(ValueError):
            draft_patch_fields(ws, code="X", fields={"name": "Y"}, draft_rel=bad_rel)
        with pytest.raises(ValueError):
            draft_remove(ws, codes=["X"], draft_rel=bad_rel)

    assert outside.read_text(encoding="utf-8") == '{"sentinel": "untouched"}\n'

    # 2. sandbox_cli.py rejects traversal and symlink --draft and --file with exit code 1
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT / "backend")}
    for bad_arg in ("../outside.json", str(outside), "sym_draft.json"):
        proc = subprocess.run(
            [sys.executable, str(SANDBOX_CLI), "draft", "upsert", "--draft", bad_arg, "--json", '{"additions":{}}'],
            cwd=str(ws),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 1
        assert json.loads(proc.stdout)["ok"] is False

    assert outside.read_text(encoding="utf-8") == '{"sentinel": "untouched"}\n'

    # 3. native validate_draft tool rejects traversal and symlink draft paths
    baseline = build_empty_baseline_bundle("demo_dom", "演示领域", "0.0.0")
    out_dir = ws / "log" / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)

    class _FakeAgent:
        cfg = {"tool_output_max_chars": 40000}

        def out_path(self, k: int) -> Path:
            return out_dir / f"sec_{k}.txt"

        def journal(self, kind: str, **fields: Any) -> None:
            return None

    val_handler = make_freehand_validate_draft_handler(
        agent=_FakeAgent(),
        session_dir=ws,
        host_vault_dir=ws,
        baseline_bundle=baseline,
        domain_manifest=manifest,
        topic_prompt="sec test",
        target_module_id="M2",
    )
    for idx, bad_rel in enumerate(("../outside.json", str(outside), "sym_draft.json"), 1):
        out = val_handler({"description": "bad path", "draft": bad_rel}, idx)
        assert "unsafe_path" in out
        assert "[exit 2," in out


def test_sandbox_blocks_reading_repo_agents_ground_truth(tmp_path: Path) -> None:
    import platform
    from workbench.extraction.sandbox import (
        build_extraction_bwrap_argv,
        build_extraction_seatbelt_profile,
        run_extraction_sandboxed_command,
    )

    ws = tmp_path / "sb_sess"
    ws.mkdir(parents=True, exist_ok=True)
    agents_target = REPO_ROOT / ".agents" / "hillclimb" / "builder-incremental" / "cases.json"
    assert agents_target.is_file()

    # Verify both Seatbelt profile and Linux bwrap argv structurally mask <repo_root>/.agents
    sbpl = build_extraction_seatbelt_profile(repo_root=REPO_ROOT, session_dir=ws, bridge_port=19999)
    assert f'(subpath "{(REPO_ROOT / ".agents").resolve()}")' in sbpl

    bwrap_argv = build_extraction_bwrap_argv(["/bin/true"], repo_root=REPO_ROOT, session_dir=ws)
    agents_str = str((REPO_ROOT / ".agents").resolve())
    assert any(
        bwrap_argv[i] == "--tmpfs" and bwrap_argv[i + 1] == agents_str
        for i in range(len(bwrap_argv) - 1)
    )

    # Real macOS Seatbelt enforcement test: reading cases.json inside sandbox MUST fail!
    if platform.system().lower() == "darwin":
        res = run_extraction_sandboxed_command(
            f'cat "{agents_target}"',
            repo_root=REPO_ROOT,
            session_dir=ws,
            bridge_port=19999,
            bridge_token="dummy-token",
        )
        assert res.exit_code != 0
        assert "ib_01_steel_m2_ring_rolling" not in res.output


def test_readonly_guard_rejection_and_bounded_self_heal(tmp_path: Path) -> None:
    import time

    ws, manifest = _make_workspace_with_paper(tmp_path)
    baseline = build_empty_baseline_bundle("demo_dom", "演示领域", "0.0.0")
    draft_path = ws / "draft.json"
    draft_path.write_text('{"additions":{"entity_types":[]}}\n', encoding="utf-8")
    pre_sha = file_sha256_no_symlink(ws, "draft.json")

    proposal_reply = "拟修改方案如下（尚未改动 draft.json）：1. 新增子类。\n请问按这个方案直接修改草稿吗？"
    sess_with_prop = {
        "messages": [
            {"role": "assistant", "turn_kind": "discussion", "content": proposal_reply},
        ]
    }
    # User declining after proposal MUST keep readonly lock active!
    assert user_text_confirms_proposal("好，那先不用改了。") is False
    assert user_text_confirms_proposal("算了，先不改，我再想想。") is False
    assert should_enforce_readonly_draft_guard(
        session=sess_with_prop,
        session_dir=ws,
        effective_cmd=None,
        user_text="好，那先不用改了，帮我看看别的。",
        pre_draft_sha=pre_sha,
    ) is True

    # Self-heal respects deadline_monotonic and caps/restores agent.cfg['max_turns']
    bad_draft = _valid_cold_start_draft()
    bad_draft["additions"]["entity_types"].append(
        {
            "code": "XrdDiffractometerDevice",
            "name": "XRD衍射仪设备",
            "definition": "衍射仪",
            "parent": "DemoProcessRoot",
            "module": "M6 工具与手段",
        }
    )
    bad_draft["evidence"].append(
        {"code": "XrdDiffractometerDevice", "source_id": "SRC_DEMO01", "quote": SAMPLE_QUOTE, "modeling_reason": "x"}
    )
    draft_path.write_text(json.dumps(bad_draft, ensure_ascii=False) + "\n", encoding="utf-8")

    observed_caps: list[int] = []

    class _CapAgent:
        def __init__(self) -> None:
            self.cfg: dict[str, Any] = {"max_turns": 25}

        def append_note(self, text: str) -> None:
            return None

        def submit(self, text: str, clear_cancel: bool = True) -> tuple[str, str]:
            observed_caps.append(int(self.cfg["max_turns"]))
            return "replied", "healed"

    agent = _CapAgent()
    # Too close to deadline -> skips self-heal cleanly
    _st, _rep, did_near = run_single_deterministic_self_heal_if_needed(
        agent=agent, session_dir=ws, host_vault_dir=ws, baseline_bundle=baseline, domain_manifest=manifest,
        topic_summary="t", target_module_id="M2", synced_draft_sha=None, readonly_guarded=False,
        fh_status="replied", final_reply="init", is_cancelled=lambda: False, set_stage=lambda _s, _l: None,
        max_heal_turns=5, deadline_monotonic=time.monotonic() + 5.0,
    )
    assert did_near is False
    assert observed_caps == []

    # Enough time -> caps max_turns to 5 during heal and restores 25 afterward
    _st2, _rep2, did_ok = run_single_deterministic_self_heal_if_needed(
        agent=agent, session_dir=ws, host_vault_dir=ws, baseline_bundle=baseline, domain_manifest=manifest,
        topic_summary="t", target_module_id="M2", synced_draft_sha=None, readonly_guarded=False,
        fh_status="replied", final_reply="init", is_cancelled=lambda: False, set_stage=lambda _s, _l: None,
        max_heal_turns=5, deadline_monotonic=time.monotonic() + 120.0,
    )
    assert did_ok is True
    assert observed_caps == [5]
    assert agent.cfg["max_turns"] == 25

