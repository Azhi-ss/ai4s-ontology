"""Unit & integration tests for the refactored single-loop FreeHand Builder Harness (`/api/v1/extraction/sessions`)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import platform
import threading
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

from test_governance_and_qa import _setup_temp_data_repo
from workbench.config import WorkbenchSettings
from workbench.extraction.builder_commands import (
    BUILDER_SLASH_COMMANDS,
    build_builder_workspace_context,
    expand_builder_command,
    file_sha256_no_symlink,
    parse_builder_slash_command,
)
from workbench.extraction.sandbox import run_extraction_sandboxed_command
from workbench.extraction.session_store import (
    append_extraction_session_message,
    create_extraction_session_record,
    get_extraction_session_dirs,
    update_extraction_session_record,
)
from workbench.extraction.skills_registry import (
    FREEHAND_PROMPT_MD_PATH,
    VENDORED_SKILLS_ROOT,
    WORKBENCH_OPS_SKILL_DIR,
    assert_freehand_prompt_untouched,
    assert_vendored_skills_untouched,
    mount_readonly_skills_into_workspace,
)
from workbench.main import create_app


SAMPLE_SESSION_XML = """<?xml version="1.0" encoding="UTF-8"?>
<article>
  <front>
    <article-meta>
      <article-id pub-id-type="doi">10.1000/session-conditioning-2026</article-id>
      <title-group>
        <article-title>Atmosphere Conditioning and Microstructural Layer Inspection in Cathode Synthesis</article-title>
      </title-group>
    </article-meta>
  </front>
  <body>
    <sec>
      <title>2.1 Conditioning Stage</title>
      <p>Controlled thermal conditioning stage stabilizes intermediate precursor particles under flowing nitrogen prior to final calcination.</p>
      <p>Cross-sectional microscopy inspection evaluates interfacial layer uniformity and surface stability across conditioned powder batches.</p>
    </sec>
  </body>
</article>
"""


def _make_client(tmp_path: Path) -> tuple[TestClient, Path, Path]:
    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    corpus_dir = tmp_path / "isolated_corpus"
    corpus_dir.mkdir(parents=True, exist_ok=True)
    repo_root = Path(__file__).resolve().parents[2]
    settings = WorkbenchSettings(
        data_dir=data_dir,
        corpus_dir=corpus_dir,
        repo_root=repo_root,
        owner_name="咏欣",
        owner_email="yongxin@example.com",
    )
    return TestClient(create_app(settings)), data_dir, corpus_dir


def test_immutable_boundaries_skills_commands_and_readonly_sandbox_mount(tmp_path: Path) -> None:
    """Verify:
    1. `freehand_runtime/prompt.md` and all 46 vendored skill files have 100% unchanged SHA-256;
    2. `workbench-ops/SKILL.md` lives outside `plugin_host/skills/` and mounts read-only alongside the 3 vendor skills;
    3. Workspace context stays within 30–45 lines;
    4. `/search`, `/build`, `/refine` expand cleanly (12–20 lines) and `/review` does NOT exist.
    """
    prompt_sha = assert_freehand_prompt_untouched()
    assert len(prompt_sha) == 64
    assert assert_vendored_skills_untouched() == 46
    assert WORKBENCH_OPS_SKILL_DIR.is_dir()
    assert not WORKBENCH_OPS_SKILL_DIR.resolve().is_relative_to(VENDORED_SKILLS_ROOT.resolve())
    assert (WORKBENCH_OPS_SKILL_DIR / "SKILL.md").is_file()

    # Check context block line budget (30..45 lines)
    ctx = build_builder_workspace_context(
        mode="incremental",
        domain_id="lfp",
        domain_name="磷酸铁锂",
        baseline_version="1.0.0+import.13",
    )
    ctx_lines = ctx.splitlines()
    assert 30 <= len(ctx_lines) <= 45
    assert "/review" not in ctx
    assert "baseline/ontology.json" in ctx
    assert "candidates.json" in ctx
    assert "draft.json" in ctx
    assert "skills/workbench-ops/SKILL.md" in ctx
    assert "ontology_graph" in ctx
    assert "lfp@1.0.0+import.13" in ctx

    # Check 3 slash commands & absence of /review
    assert BUILDER_SLASH_COMMANDS == ("/search", "/build", "/refine")
    assert parse_builder_slash_command("/review 检查草稿") == (None, "/review 检查草稿")
    for cmd_token in ("search", "build", "refine"):
        parsed_cmd, parsed_arg = parse_builder_slash_command(f"/{cmd_token} 测试参数")
        assert parsed_cmd == cmd_token
        assert parsed_arg == "测试参数"
        expanded = expand_builder_command(parsed_cmd, parsed_arg)  # type: ignore[arg-type]
        exp_lines = expanded.splitlines()
        assert 12 <= len(exp_lines) <= 20
        assert "/review" not in expanded
        assert "review-draft" not in expanded

    # Verify Seatbelt allows reading all 4 mounted skills under `skills/` and denies writing to `skills/`
    if platform.system() == "Darwin":
        repo_root = Path(__file__).resolve().parents[2]
        ws = tmp_path / "sb_skills_ws"
        ws.mkdir(parents=True)
        mount_readonly_skills_into_workspace(ws)
        read_res = run_extraction_sandboxed_command(
            "head -n 3 skills/workbench-ops/SKILL.md skills/materials-kg-method/SKILL.md "
            "skills/domain-ontology-design/SKILL.md skills/domain-ontology-studio/references/workbench-contract.md",
            repo_root=repo_root,
            session_dir=ws,
            bridge_port=39999,
            bridge_token="tok",
        )
        assert read_res.exit_code == 0, read_res.output
        assert "workbench-ops" in read_res.output

        write_res = run_extraction_sandboxed_command(
            "echo 'tamper' > skills/workbench-ops/HACK.md",
            repo_root=repo_root,
            session_dir=ws,
            bridge_port=39999,
            bridge_token="tok",
        )
        assert write_res.exit_code != 0
        assert not (WORKBENCH_OPS_SKILL_DIR / "HACK.md").exists()


def test_single_freehand_loop_hash_sync_readonly_chat_and_deferred_g11_submit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify full 4-turn + supplementary search + deferred G11 submit lifecycle:
    1. Turn 1 -> runs FreeHand `bash` (`extraction_cli.py search`) -> writes `candidates.json` -> `awaiting_selection`;
    2. Turn 2 -> confirm selection (`/build`) on SAME `transcript.json` -> fast gate updates `private_draft` WITHOUT calling G11;
    3. Turn 3 -> plain conversational question/proposal without `/` -> read-only discussion, `draft.json` SHA-256 unchanged, `private_draft` untouched;
    4. Turn 4 -> confirm `"好，按你刚说的改"` (and Turn 5 `/refine`) -> `draft.json` SHA-256 changes, `private_draft` updates WITHOUT G11;
    5. Supplementary `/search` while `draft_ready` -> renders new `paper_selection` card WITHOUT losing `private_draft`;
    6. `submit` -> blocks dangling parent exclusion with 422 BEFORE G11, then runs deferred G11 review on valid submit!
    """
    client, data_dir, _corpus_dir = _make_client(tmp_path)

    g11_calls: list[dict[str, Any]] = []
    orig_g11 = __import__(
        "workbench.extraction.session_service", fromlist=["run_g11_review_for_pruned_draft"]
    ).run_g11_review_for_pruned_draft

    def _spy_g11(**kwargs: Any) -> dict[str, Any]:
        res = orig_g11(**kwargs)
        g11_calls.append(res)
        return res

    monkeypatch.setattr(
        "workbench.extraction.session_service.run_g11_review_for_pruned_draft",
        _spy_g11,
    )

    initial_drafts_resp = client.get("/api/v1/domains/lfp/drafts")
    assert initial_drafts_resp.status_code == 200
    initial_draft_ids = {d["draft_id"] for d in initial_drafts_resp.json()["drafts"]}

    create_resp = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "incremental", "domain_id": "lfp", "target_module_id": "M2"},
    )
    assert create_resp.status_code == 201
    sid = create_resp.json()["session"]["session_id"]
    dirs = get_extraction_session_dirs(data_dir, sid)
    sdir = dirs["session_dir"]

    # Turn 1: Ask topic -> enters FreeHand from Turn 1, writes `candidates.json`, does NOT write `draft.json`
    t1_resp = client.post(
        f"/api/v1/extraction/sessions/{sid}/messages",
        json={
            "content": "补充磷酸铁锂前驱体受控热调质工序与界面层表征相关概念",
            "stub_mode": True,
        },
    )
    assert t1_resp.status_code == 200
    t1_data = t1_resp.json()
    assert t1_data["turn_kind"] == "paper_selection"
    sess_t1 = t1_data["session"]
    assert sess_t1["status"] == "awaiting_selection"
    assert sess_t1["target_locked"] is True
    assert len(sess_t1["candidate_papers"]) >= 1
    assert (sdir / "candidates.json").is_file()
    assert not (sdir / "draft.json").exists()
    assert (sdir / "transcript.json").is_file()
    t1_items = len(json.loads((sdir / "transcript.json").read_text(encoding="utf-8"))["items"])
    assert t1_items >= 4

    # Verify canonical `candidates.json` fields
    cand_disk = json.loads((sdir / "candidates.json").read_text(encoding="utf-8"))
    for req_field in (
        "candidate_id",
        "title",
        "authors",
        "year",
        "venue",
        "doi",
        "pmcid",
        "arxiv_id",
        "oa_url",
        "is_oa_fulltext",
        "source",
        "abstract",
        "selected",
        "relevance_reason",
    ):
        assert req_field in cand_disk[0], f"Missing field {req_field} in candidates.json"

    # Attempting to change target domain after 1st message must return 409 Conflict
    locked_patch = client.patch(
        f"/api/v1/extraction/sessions/{sid}",
        json={"domain_id": "steel"},
    )
    assert locked_patch.status_code == 409

    # Confirming with 0 selected papers must return HTTP 422
    empty_sel_resp = client.post(
        f"/api/v1/extraction/sessions/{sid}/messages",
        json={
            "content": "确认选文并开始建本体",
            "action": "start_extraction",
            "selected_candidate_ids": [],
            "stub_mode": True,
        },
    )
    assert empty_sel_resp.status_code == 422

    # Turn 2: Confirm paper selection via `selected_candidate_ids` (even with default `action="auto"`) -> drives `/build`
    selected_t1_ids = [c["candidate_id"] for c in sess_t1["candidate_papers"]]
    t2_resp = client.post(
        f"/api/v1/extraction/sessions/{sid}/messages",
        json={
            "content": "确认选文并开始建本体",
            "selected_candidate_ids": selected_t1_ids,
            "stub_mode": True,
        },
    )
    assert t2_resp.status_code == 200
    t2_data = t2_resp.json()
    assert t2_data["turn_kind"] == "draft_build"
    sess_t2 = t2_data["session"]
    assert sess_t2["status"] == "draft_ready"
    assert sess_t2["has_private_draft"] is True
    assert sess_t2["added_terms_count"] == 4
    assert sess_t2["private_draft"]["gate_report"]["passed"] is True
    # Fast/slow gate split: G11 MUST NOT have been called during Turn 2!
    assert sess_t2["private_draft"]["auto_review"] is None
    assert len(g11_calls) == 0

    t2_items = len(json.loads((sdir / "transcript.json").read_text(encoding="utf-8"))["items"])
    assert t2_items > t1_items
    draft_sha_t2 = file_sha256_no_symlink(sdir, "draft.json")
    assert draft_sha_t2 is not None
    draft_updated_at_t2 = sess_t2["private_draft"]["updated_at"]

    # Verify workspace paper in `papers/` is readable via LiteratureReaderDrawer API (and cross-domain is 403)
    first_mat_sid = sess_t2["materials"][0]["source_id"]
    lit_ok = client.get(
        f"/api/v1/domains/lfp/literature/{first_mat_sid}",
        params={"session_id": sid},
    )
    assert lit_ok.status_code == 200
    assert lit_ok.json()["total_blocks"] >= 1
    lit_forbidden = client.get(
        f"/api/v1/domains/steel/literature/{first_mat_sid}",
        params={"session_id": sid},
    )
    assert lit_forbidden.status_code == 403

    # Turn 3: Plain conversational question/fuzzy suggestion WITHOUT `/refine` -> read-only discussion, `draft.json` SHA-256 unchanged!
    t3_resp = client.post(
        f"/api/v1/extraction/sessions/{sid}/messages",
        json={
            "content": "我想补充一个表征受控热调质气氛控制制度的数据属性，你觉得怎么加合适？",
            "stub_mode": True,
        },
    )
    assert t3_resp.status_code == 200
    t3_data = t3_resp.json()
    assert t3_data["turn_kind"] == "discussion"
    sess_t3 = t3_data["session"]
    assert sess_t3["status"] == "draft_ready"
    assert file_sha256_no_symlink(sdir, "draft.json") == draft_sha_t2
    assert sess_t3["added_terms_count"] == 4
    assert sess_t3["private_draft"]["updated_at"] == draft_updated_at_t2

    # Turn 4: Explicit confirmation `"好，按你刚说的改"` -> modifies `draft.json` in place, updates `private_draft`!
    t4_resp = client.post(
        f"/api/v1/extraction/sessions/{sid}/messages",
        json={
            "content": "好，按你刚说的改",
            "stub_mode": True,
        },
    )
    assert t4_resp.status_code == 200
    t4_data = t4_resp.json()
    assert t4_data["turn_kind"] == "draft_refine"
    sess_t4 = t4_data["session"]
    assert sess_t4["status"] == "draft_ready"
    draft_sha_t4 = file_sha256_no_symlink(sdir, "draft.json")
    assert draft_sha_t4 != draft_sha_t2
    assert sess_t4["added_terms_count"] == 5
    assert len(g11_calls) == 0

    # Turn 5: Supplementary `/search` while `draft_ready` -> renders candidate card WITHOUT losing `private_draft`!
    t5_resp = client.post(
        f"/api/v1/extraction/sessions/{sid}/messages",
        json={
            "content": "/search cathode sintering atmosphere control",
            "stub_mode": True,
        },
    )
    assert t5_resp.status_code == 200
    t5_data = t5_resp.json()
    assert t5_data["turn_kind"] == "paper_selection"
    assert t5_data["session"]["status"] == "draft_ready"
    assert t5_data["session"]["has_private_draft"] is True
    assert t5_data["session"]["added_terms_count"] == 5
    assert len(t5_data["assistant_message"]["candidate_papers"]) >= 1

    # Public `/domains/lfp/drafts` still has zero pollution before submit!
    assert {d["draft_id"] for d in client.get("/api/v1/domains/lfp/drafts").json()["drafts"]} == initial_draft_ids

    # Submit attempt 1: uncheck depended-on parent `stage_code` -> 422 dangling block BEFORE G11 runs!
    patch_entries = sess_t4["private_draft"]["patch"]["entries"]
    stage_code = next(
        e["code"] for e in patch_entries if e["code"].startswith("ThermalConditioningStage")
    )
    leaf_step_code = next(
        e["code"] for e in patch_entries if e["code"].startswith("ControlledAtmosphereStep")
    )
    monkeypatch.setenv("ONTOLOGY_LLM_OFFLINE", "1")
    bad_submit = client.post(
        f"/api/v1/extraction/sessions/{sid}/submit",
        json={"excluded_codes": [stage_code]},
    )
    assert bad_submit.status_code == 422
    assert leaf_step_code in bad_submit.json()["detail"]["affected_codes"]
    assert len(g11_calls) == 0

    # Submit attempt 2: exclude only leaf `leaf_step_code` -> runs deferred G11 (`g11_calls == 1`) & publishes `draft_for_audit`!
    ok_submit = client.post(
        f"/api/v1/extraction/sessions/{sid}/submit",
        json={"excluded_codes": [leaf_step_code]},
    )
    assert ok_submit.status_code == 201
    assert len(g11_calls) == 1
    sub_payload = ok_submit.json()
    submitted_draft = sub_payload["draft"]
    assert submitted_draft["status"] == "draft_for_audit"
    assert submitted_draft["source_session_id"] == sid
    assert submitted_draft["auto_review"] is not None
    assert submitted_draft["auto_review"]["reviewer_id"] == "ontology-auto-review-v1"
    assert sub_payload["session"]["status"] == "submitted"


def test_cold_start_upload_sse_slash_refine_and_legacy_session_compatibility(tmp_path: Path) -> None:
    """Verify cold-start upload, SSE `/messages/stream` with live bash logs, `/refine` direct deletion,
    and historical pre-refactor session (`sources/*.md` + `baseline_ontology.json`) seamless continuation."""
    client, data_dir, _corpus_dir = _make_client(tmp_path)

    c_resp = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "cold_start", "domain_name": "", "target_module_id": "M2"},
    )
    assert c_resp.status_code == 201
    sid = c_resp.json()["session"]["session_id"]

    up_resp = client.post(
        f"/api/v1/extraction/sessions/{sid}/upload",
        files={"file": ("conditioning.xml", SAMPLE_SESSION_XML.encode("utf-8"), "application/xml")},
    )
    assert up_resp.status_code == 201
    up_data = up_resp.json()
    assert up_data["readable"] is True
    up_sid = up_data["session"]["materials"][0]["source_id"]

    lit_pending = client.get(
        f"/api/v1/domains/pending_cold_start/literature/{up_sid}",
        params={"session_id": sid},
    )
    assert lit_pending.status_code == 200
    assert lit_pending.json()["total_blocks"] >= 1

    # Stream `/build` on uploaded XML via SSE
    events: list[tuple[str, dict[str, Any]]] = []
    with client.stream(
        "POST",
        f"/api/v1/extraction/sessions/{sid}/messages/stream",
        json={
            "content": "帮我构建固态电解质本体，直接按上传的论文全自动抽完初稿给我看",
            "stub_mode": True,
        },
    ) as stream_resp:
        assert stream_resp.status_code == 200
        cur_ev = ""
        for raw_line in stream_resp.iter_lines():
            line = raw_line.strip()
            if line.startswith("event:"):
                cur_ev = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                events.append((cur_ev, json.loads(line.split(":", 1)[1].strip())))

    event_types = [e[0] for e in events]
    assert "log" in event_types
    assert "metrics" in event_types
    assert "done" in event_types
    done_payload = next(p for ev, p in events if ev == "done")
    assert done_payload["turn_kind"] == "draft_build"
    sess_after = done_payload["session"]
    assert sess_after["status"] == "draft_ready"
    assert sess_after["domain_name"] == "固态电解质"
    assert sess_after["domain_id"] == "solid_electrolyte"
    assert (data_dir / "domains" / "solid_electrolyte").exists() is False

    # Explicit `/refine` command deletes leaf entity directly without asking confirmation
    prev_count = sess_after["added_terms_count"]
    leaf_code = next(
        e["code"]
        for e in sess_after["private_draft"]["patch"]["entries"]
        if e["code"].startswith("ControlledAtmosphereStep")
    )
    del_resp = client.post(
        f"/api/v1/extraction/sessions/{sid}/messages",
        json={
            "content": f"/refine 删掉过细的子阶段类 {leaf_code}",
            "stub_mode": True,
        },
    )
    assert del_resp.status_code == 200
    assert del_resp.json()["turn_kind"] == "draft_refine"
    assert del_resp.json()["session"]["added_terms_count"] == prev_count - 1

    # Simulate a legacy pre-refactor historical session (like `bld_1555f86641d6`: only `sources/*.md` & `baseline_ontology.json`, no `.state/harness_v2`)
    legacy_rec = create_extraction_session_record(
        data_dir,
        mode="cold_start",
        domain_id="leather_demo",
        domain_name="天然皮革制造",
        baseline_version="0.0.0",
        title="天然皮革制造历史会话",
        session_id="bld_legacy123456",
        target_locked=True,
    )
    leg_sid = legacy_rec["session_id"]
    leg_dirs = get_extraction_session_dirs(data_dir, leg_sid)
    # Remove new dirs (`papers`, `baseline`) to mimic old layout strictly
    for p_rm in (leg_dirs["session_dir"] / "papers", leg_dirs["session_dir"] / "baseline"):
        if p_rm.exists():
            p_rm.rmdir()
    legacy_md = "# Leather Tanning\n\n## 2. Tanning\n\n[¶1] Vegetable tanning stabilizes collagen fibers at controlled pH.\n"
    (leg_dirs["host_vault_dir"] / "sources" / "SRC_leg01.md").write_text(legacy_md, encoding="utf-8")
    (leg_dirs["session_dir"] / "sources" / "SRC_leg01.md").write_text(legacy_md, encoding="utf-8")
    leg_manifest = {
        "domain_id": "leather_demo",
        "baseline_version": "0.0.0",
        "generated_at": "2026-12-14T00:00:00Z",
        "summary": {"included": 1, "excluded_pending_review": 0, "unaligned": 0, "unreadable_scan": 0},
        "entries": [
            {
                "source_id": "SRC_leg01",
                "code_number": "SRC_leg01",
                "sha256": hashlib.sha256(legacy_md.encode("utf-8")).hexdigest(),
                "corpus_rel_path": "raw_fetched/SRC_leg01.xml",
                "parsed_rel_path": "sources/SRC_leg01.md",
                "title": "Leather Tanning Study",
                "kind": "research_article",
                "reading_status": "已解析",
                "inclusion_status": "included",
                "readable": True,
            }
        ],
    }
    for root_d in (leg_dirs["host_vault_dir"], leg_dirs["session_dir"]):
        (root_d / "literature-manifest.json").write_text(
            json.dumps(leg_manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    # Seed legacy `draft.json` and `transcript.json` without `.state/harness_v2`
    (leg_dirs["session_dir"] / "draft.json").write_text(
        (dirs := get_extraction_session_dirs(data_dir, sid))["session_dir"]
        .joinpath("draft.json")
        .read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (leg_dirs["session_dir"] / "transcript.json").write_text(
        json.dumps(
            {
                "items": [
                    {"role": "user", "content": "旧版首轮消息"},
                    {"role": "assistant", "content": "旧版草稿已生成"},
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    update_extraction_session_record(
        data_dir,
        leg_sid,
        {
            "status": "draft_ready",
            "stage": "draft_ready",
            "private_draft": del_resp.json()["session"]["private_draft"],
        },
    )
    append_extraction_session_message(
        data_dir, leg_sid, role="user", turn_kind="user", content="旧版首轮消息"
    )
    append_extraction_session_message(
        data_dir, leg_sid, role="assistant", turn_kind="draft_build", content="旧版草稿已生成"
    )

    # Verify GET detail & read-only natural chat continuation on legacy session both succeed cleanly!
    get_leg = client.get(f"/api/v1/extraction/sessions/{leg_sid}")
    assert get_leg.status_code == 200
    assert get_leg.json()["session"]["has_private_draft"] is True

    leg_chat = client.post(
        f"/api/v1/extraction/sessions/{leg_sid}/messages",
        json={"content": "请解释当前草稿的层级划分依据", "stub_mode": True},
    )
    assert leg_chat.status_code == 200
    assert leg_chat.json()["turn_kind"] == "discussion"
    assert leg_chat.json()["session"]["status"] == "draft_ready"
    assert (leg_dirs["session_dir"] / "papers" / "SRC_leg01.md").is_file()
    assert (leg_dirs["session_dir"] / "baseline" / "ontology.json").is_file()
    assert (leg_dirs["session_dir"] / "skills" / "workbench-ops" / "SKILL.md").is_file()


def test_cold_start_builder_executes_graph_tool_against_empty_baseline(tmp_path: Path) -> None:
    """A real offline Builder turn queries its in-memory 0.0.0 graph and persists the tool output."""
    from test_freehand_graph_tool import _graph_tool_call
    from test_freehand_vendor import _ScriptedChatProvider, _chat_resp
    from workbench.actor import ActorContext
    from workbench.extraction.session_extraction_turn import _run_single_freehand_session_turn
    from workbench.extraction.session_store import get_extraction_session_record

    client, data_dir, corpus_dir = _make_client(tmp_path)
    created = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "cold_start", "domain_id": "new_alloy", "domain_name": "新合金", "target_module_id": "M2"},
    )
    assert created.status_code == 201
    sid = created.json()["session"]["session_id"]
    provider = _ScriptedChatProvider(
        [
            _chat_resp(
                tool_calls=[
                    _graph_tool_call(
                        "builder_graph_call",
                        {"description": "核查冷启动空基线", "action": "overview"},
                    )
                ],
                input_tokens=60,
                output_tokens=15,
            ),
            _chat_resp(content="已确认当前 0.0.0 基线为空，未查询任何已发布版本。"),
        ]
    )
    events: list[tuple[str, dict[str, Any]]] = []
    result = _run_single_freehand_session_turn(
        data_dir=data_dir,
        corpus_dir=corpus_dir,
        repo_root=Path(__file__).resolve().parents[2],
        actor=ActorContext(name="咏欣", email="yongxin@example.com"),
        session=get_extraction_session_record(data_dir, sid),
        user_text="请先检查当前冷启动基线，不要修改草稿。",
        action="auto",
        selected_candidate_ids=None,
        direct_bypass=False,
        use_stub=False,
        stub_delay_ms=0,
        emit=lambda kind, payload: events.append((kind, payload)),
        provider_override=provider,
    )

    assert result["turn_kind"] == "discussion"
    sent = json.dumps(provider.sent_bodies[0], ensure_ascii=False)
    assert "ontology_graph" in sent
    assert "new_alloy@0.0.0" in sent
    assert any(
        kind == "log" and str(payload.get("log") or "").startswith("ontology_graph:")
        for kind, payload in events
    ), events[-12:]
    session_dir = get_extraction_session_dirs(data_dir, sid)["session_dir"]
    saved = json.loads((session_dir / "log" / "outputs" / "t001_c1.txt").read_text())
    assert saved["ok"] is True
    assert [(g["domain_id"], g["version"]) for g in saved["graphs"]] == [
        ("new_alloy", "0.0.0")
    ]
    assert saved["graphs"][0]["display_name"] == "新合金"
    assert all(value == 0 for value in saved["graphs"][0]["counts"].values())


def test_session_extraction_turn_per_session_409_and_cross_session_concurrency(
    tmp_path: Path,
) -> None:
    """Verify same-session concurrent turn returns HTTP 409 while distinct sessions run concurrently (200)."""
    client, data_dir, _corpus_dir = _make_client(tmp_path)

    s1 = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "incremental", "domain_id": "lfp", "target_module_id": "M2"},
    ).json()["session"]["session_id"]
    s2 = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "incremental", "domain_id": "lfp", "target_module_id": "M2"},
    ).json()["session"]["session_id"]

    results: dict[str, int] = {}

    def _run_slow_turn() -> None:
        r = client.post(
            f"/api/v1/extraction/sessions/{s1}/messages",
            json={
                "content": "全自动直接抽完磷酸铁锂热调质增量初稿",
                "direct_bypass": True,
                "stub_mode": True,
                "stub_delay_ms": 900,
            },
        )
        results["s1"] = r.status_code

    t = threading.Thread(target=_run_slow_turn)
    t.start()
    try:
        from workbench.extraction.job_manager import extraction_job_manager

        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if extraction_job_manager.get_active_session_turn(data_dir, s1) is not None:
                break
            time.sleep(0.03)

        # Same-session concurrent request must return 409 Conflict
        r_same = client.post(
            f"/api/v1/extraction/sessions/{s1}/messages",
            json={
                "content": "同会话并发冲突请求",
                "stub_mode": True,
            },
        )
        assert r_same.status_code == 409

        # Distinct session s2 must run concurrently and succeed (200 OK)
        r_other = client.post(
            f"/api/v1/extraction/sessions/{s2}/messages",
            json={
                "content": "检索铝合金挤压文献",
                "stub_mode": True,
            },
        )
        assert r_other.status_code == 200
    finally:
        t.join(timeout=5.0)

    assert results.get("s1") == 200
    s2_detail = client.get(f"/api/v1/extraction/sessions/{s2}").json()["session"]
    assert s2_detail["message_count"] >= 2


def test_locked_cold_start_post_release_continuation_and_failed_gate_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify:
    1. A locked `cold_start` session continues multi-turn dialogue even after its V0.1 release is published;
    2. If Turn N writes `draft.json` with empty `domain-rules.txt` (failing cold-start gate), fixing `domain-rules.txt`
       on Turn N+1 without modifying `draft.json` still detects unsynced draft state and compiles `private_draft`.
    """
    from workbench.actor import ActorContext
    from workbench.extraction.session_extraction_turn import _run_single_freehand_session_turn
    from workbench.extraction.session_store import get_extraction_session_record
    from workbench.extraction.path_safety import safe_write_bytes_no_symlink
    from workbench.qa_engine.freehand_runtime import providers as fh_providers

    monkeypatch.setenv("ONTOLOGY_LLM_OFFLINE", "1")
    client, data_dir, corpus_dir = _make_client(tmp_path)

    c_resp = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "cold_start", "domain_id": "magnesium", "domain_name": "镁合金挤压", "target_module_id": "M2"},
    )
    assert c_resp.status_code == 201
    sid = c_resp.json()["session"]["session_id"]
    up_resp = client.post(
        f"/api/v1/extraction/sessions/{sid}/upload",
        files={"file": ("mg.xml", SAMPLE_SESSION_XML.encode("utf-8"), "application/xml")},
    )
    assert up_resp.status_code == 201
    up_sid = up_resp.json()["material"]["source_id"]

    # Build draft, submit, and approve V0.1 release so `magnesium` now has published version `0.1.0`
    b_resp = client.post(
        f"/api/v1/extraction/sessions/{sid}/messages",
        json={"content": "/build 基于已上传文献构建初稿", "stub_mode": True},
    )
    assert b_resp.status_code == 200
    sub_resp = client.post(f"/api/v1/extraction/sessions/{sid}/submit", json={})
    assert sub_resp.status_code == 201
    draft_id = sub_resp.json()["draft"]["draft_id"]

    rel_resp = client.post(
        f"/api/v1/domains/magnesium/drafts/{draft_id}/release",
        json={"new_version": "0.1.0", "release_notes": "首次发布镁合金 V0.1"},
    )
    assert rel_resp.status_code == 200

    # Locked cold_start session MUST still accept follow-up read-only discussion after V0.1 is published!
    follow_resp = client.post(
        f"/api/v1/extraction/sessions/{sid}/messages",
        json={"content": "请解释当前草稿里热调质工序的划分依据", "stub_mode": True},
    )
    assert follow_resp.status_code == 200
    assert follow_resp.json()["turn_kind"] == "discussion"

    # Part 2: Failed-gate recovery when Turn N writes `draft.json` with empty `domain-rules.txt`, and Turn N+1 fixes only `domain-rules.txt`
    c2 = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "cold_start", "domain_id": "zircalloy", "domain_name": "锆合金包壳", "target_module_id": "M2"},
    ).json()["session"]["session_id"]
    up2 = client.post(
        f"/api/v1/extraction/sessions/{c2}/upload",
        files={"file": ("zr.xml", SAMPLE_SESSION_XML.encode("utf-8"), "application/xml")},
    ).json()["material"]["source_id"]
    sdir2 = get_extraction_session_dirs(data_dir, c2)["session_dir"]

    bad_cold_draft = {
        "analysis": {
            "scope": "锆合金热调质",
            "competency_questions": ["CQ1: 热调质如何影响微观结构？"],
            "modeling_decisions": ["仅提取通用工序类"],
        },
        "additions": {
            "entity_types": [
                {
                    "code": "ZrConditioningStage",
                    "name": "锆合金热调质工序",
                    "definition": "在流动氮气保护下稳定中间态前驱体颗粒形态的受控热调质工序。",
                    "parent": None,
                    "module": "工艺活动",
                }
            ],
            "relation_types": [],
            "properties": [],
            "parameter_catalog": [],
        },
        "evidence": [
            {
                "code": "ZrConditioningStage",
                "source_id": up2,
                "quote": "Controlled thermal conditioning stage stabilizes intermediate precursor particles under flowing nitrogen prior to final calcination.",
                "modeling_reason": "建立受控热调质通用工序类",
            }
        ],
        "conflicts": [],
        "extraction_rules_addition": "",
    }

    class _WriteDraftOnlyProvider(fh_providers.Chat):
        def __init__(self, cmd: str) -> None:
            self.cmd = cmd
            self.step = 0

        def send(self, agent: Any, token: str | None, kind: str) -> dict[str, Any]:
            agent.sending(self.body(agent), "messages")
            self.step += 1
            if self.step == 1:
                tc = {
                    "id": f"tc_{self.step}",
                    "type": "function",
                    "function": {
                        "name": "bash",
                        "arguments": json.dumps({"command": self.cmd, "description": "test step"}),
                    },
                }
                return {"output": {"role": "assistant", "content": "", "tool_calls": [tc]}, "usage": {}, "status": "completed"}
            return {"output": {"role": "assistant", "content": "ok"}, "usage": {}, "status": "completed"}

    safe_write_bytes_no_symlink(
        sdir2,
        ".state/bad_draft.json",
        json.dumps(bad_cold_draft, ensure_ascii=False).encode("utf-8"),
    )
    actor = ActorContext(name="咏欣", email="yongxin@example.com")
    with pytest.raises(RuntimeError, match="确定性结构门禁"):
        _run_single_freehand_session_turn(
            data_dir=data_dir,
            corpus_dir=corpus_dir,
            repo_root=Path(__file__).resolve().parents[2],
            actor=actor,
            session=get_extraction_session_record(data_dir, c2),
            user_text="/build",
            action="auto",
            selected_candidate_ids=None,
            direct_bypass=False,
            use_stub=False,
            stub_delay_ms=0,
            emit=lambda _e, _p: None,
            provider_override=_WriteDraftOnlyProvider("cp .state/bad_draft.json draft.json"),
        )
    assert get_extraction_session_record(data_dir, c2)["has_private_draft"] is False

    # Turn N+1 fixes ONLY `domain-rules.txt` without touching `draft.json` -> recovers & syncs `private_draft`!
    res_recover = _run_single_freehand_session_turn(
        data_dir=data_dir,
        corpus_dir=corpus_dir,
        repo_root=Path(__file__).resolve().parents[2],
        actor=actor,
        session=get_extraction_session_record(data_dir, c2),
        user_text="/build",
        action="auto",
        selected_candidate_ids=None,
        direct_bypass=False,
        use_stub=False,
        stub_delay_ms=0,
        emit=lambda _e, _p: None,
        provider_override=_WriteDraftOnlyProvider(
            "printf '1. 仅抽取锆合金通用TBox工序与结构表征概念，禁止将批号与单次实验数值建类。\\n' > domain-rules.txt && python3 extraction_cli.py validate"
        ),
    )
    assert res_recover["turn_kind"] == "draft_build"
    assert res_recover["session"]["has_private_draft"] is True
    assert res_recover["session"]["added_terms_count"] == 1
