"""Unit & integration tests for multi-turn conversational ontology-building sessions (`/api/v1/extraction/sessions`)."""

from __future__ import annotations

import json
from pathlib import Path
import threading
import time
from typing import Any

from fastapi.testclient import TestClient

from test_governance_and_qa import _setup_temp_data_repo
from workbench.config import WorkbenchSettings
from workbench.extraction.session_store import get_extraction_session_dirs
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


def test_two_stage_selection_to_refinement_to_gated_submit(tmp_path: Path) -> None:
    """Verify full multi-turn lifecycle:
    1. Turn 1 -> 4-source search -> `awaiting_selection` + target locked (409 on target PATCH);
    2. Turn 2 -> confirm selection -> `draft_ready` private draft (does NOT pollute public `/drafts` queue);
    3. Turn 3 -> oral refinement -> continues same `transcript.json` & mutates `draft.json` in place;
    4. Submit -> blocks dangling parent exclusion with 422, then succeeds with valid leaf exclusion & links `source_session_id`.
    """
    client, data_dir, _corpus_dir = _make_client(tmp_path)

    initial_drafts_resp = client.get("/api/v1/domains/lfp/drafts")
    assert initial_drafts_resp.status_code == 200
    initial_draft_ids = {d["draft_id"] for d in initial_drafts_resp.json()["drafts"]}

    # Create incremental session on lfp
    create_resp = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "incremental", "domain_id": "lfp"},
    )
    assert create_resp.status_code == 201
    sess = create_resp.json()["session"]
    sid = sess["session_id"]
    assert sid.startswith("bld_")
    assert sess["target_locked"] is False
    assert sess["status"] == "idle"

    # Turn 1: Ask topic -> stops at `awaiting_selection` with structured candidate paper cards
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
    assert any(c["selected"] for c in sess_t1["candidate_papers"])
    assert sess_t1["has_private_draft"] is False

    # Attempting to change target domain/mode after 1st message must return 409 Conflict
    locked_patch = client.patch(
        f"/api/v1/extraction/sessions/{sid}",
        json={"domain_id": "steel"},
    )
    assert locked_patch.status_code == 409
    assert locked_patch.json()["detail"]["code"] == "target_locked"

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

    # Turn 2: Confirm paper selection -> builds initial private draft (`draft_ready`)
    selected_t1_ids = [c["candidate_id"] for c in sess_t1["candidate_papers"]]
    t2_resp = client.post(
        f"/api/v1/extraction/sessions/{sid}/messages",
        json={
            "content": "确认选文并开始建本体",
            "action": "start_extraction",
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
    added_t2 = sess_t2["added_terms_count"]
    assert added_t2 == 4
    assert sess_t2["private_draft"]["tree_summary"]["root_count"] >= 1
    assert sess_t2["private_draft"]["gate_report"]["passed"] is True

    # Crucial guarantee: private draft MUST NOT appear in public `/domains/lfp/drafts` before submit!
    mid_drafts_resp = client.get("/api/v1/domains/lfp/drafts")
    assert {d["draft_id"] for d in mid_drafts_resp.json()["drafts"]} == initial_draft_ids

    # Check underlying `transcript.json` after Turn 2
    dirs = get_extraction_session_dirs(data_dir, sid)
    transcript_t2 = json.loads((dirs["session_dir"] / "transcript.json").read_text(encoding="utf-8"))
    t2_item_count = len(transcript_t2["items"])
    assert t2_item_count == 2
    t2_turns = sess_t2["metrics"]["turns"]
    assert t2_turns >= 2

    # Verify workspace paper can be read via LiteratureReaderDrawer API BEFORE submission (and cross-domain is 403)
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

    # Turn 3: Multi-turn oral refinement -> continues SAME `transcript.json` & updates private draft in place
    t3_resp = client.post(
        f"/api/v1/extraction/sessions/{sid}/messages",
        json={
            "content": "请补充一个表征受控热调质气氛控制制度的数据属性",
            "stub_mode": True,
        },
    )
    assert t3_resp.status_code == 200
    t3_data = t3_resp.json()
    assert t3_data["turn_kind"] == "draft_refine"
    sess_t3 = t3_data["session"]
    assert sess_t3["status"] == "draft_ready"
    assert sess_t3["added_terms_count"] == added_t2 + 1
    assert sess_t3["metrics"]["turns"] > t2_turns

    transcript_t3 = json.loads((dirs["session_dir"] / "transcript.json").read_text(encoding="utf-8"))
    assert len(transcript_t3["items"]) == t2_item_count + 2

    # Still zero pollution in public `/domains/lfp/drafts`!
    assert {d["draft_id"] for d in client.get("/api/v1/domains/lfp/drafts").json()["drafts"]} == initial_draft_ids

    # Identify parent stage code vs leaf child step code in private draft patch
    patch_entries = sess_t3["private_draft"]["patch"]["entries"]
    stage_code = next(
        e["code"] for e in patch_entries if e["code"].startswith("ThermalConditioningStage")
    )
    leaf_step_code = next(
        e["code"] for e in patch_entries if e["code"].startswith("ControlledAtmosphereStep")
    )

    # Submit attempt 1: uncheck depended-on parent `stage_code` -> must block with 422 dangling dependency!
    bad_submit = client.post(
        f"/api/v1/extraction/sessions/{sid}/submit",
        json={"excluded_codes": [stage_code]},
    )
    assert bad_submit.status_code == 422
    bad_detail = bad_submit.json()["detail"]
    assert bad_detail["code"] == "gate_blocked"
    assert leaf_step_code in bad_detail["affected_codes"]
    # Still not written to public `/domains/lfp/drafts` after 422 block!
    assert {d["draft_id"] for d in client.get("/api/v1/domains/lfp/drafts").json()["drafts"]} == initial_draft_ids

    # Submit attempt 2: exclude only leaf `leaf_step_code` -> 201 `draft_for_audit` with bidirectional link!
    ok_submit = client.post(
        f"/api/v1/extraction/sessions/{sid}/submit",
        json={"excluded_codes": [leaf_step_code]},
    )
    assert ok_submit.status_code == 201
    sub_payload = ok_submit.json()
    submitted_draft = sub_payload["draft"]
    submitted_draft_id = submitted_draft["draft_id"]
    assert submitted_draft["status"] == "draft_for_audit"
    assert submitted_draft["source_session_id"] == sid
    assert sub_payload["session"]["status"] == "submitted"
    assert sub_payload["session"]["submitted_draft_id"] == submitted_draft_id

    # Public `/domains/lfp/drafts` now lists the submitted draft with `source_session_id`
    final_drafts = client.get("/api/v1/domains/lfp/drafts").json()["drafts"]
    matching = [d for d in final_drafts if d["draft_id"] == submitted_draft_id]
    assert len(matching) == 1
    assert matching[0]["source_session_id"] == sid


def test_cold_start_auto_induction_upload_and_direct_bypass_sse(tmp_path: Path) -> None:
    """Verify cold-start blank domain name auto-induction, local XML upload into material box,
    first-sentence direct bypass (`直通旁路`) via SSE stream, and oral reparenting/deletion refinement."""
    client, data_dir, _corpus_dir = _make_client(tmp_path)

    # Create cold-start session leaving domain_name & domain_id blank
    c_resp = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "cold_start", "domain_name": ""},
    )
    assert c_resp.status_code == 201
    sid = c_resp.json()["session"]["session_id"]

    # Upload a local JATS XML paper directly into the session (must NOT invent domain_id from filename)
    up_resp = client.post(
        f"/api/v1/extraction/sessions/{sid}/upload",
        files={"file": ("conditioning.xml", SAMPLE_SESSION_XML.encode("utf-8"), "application/xml")},
    )
    assert up_resp.status_code == 201
    up_data = up_resp.json()
    assert up_data["readable"] is True
    assert len(up_data["session"]["materials"]) == 1
    assert up_data["session"]["domain_id"] == ""
    assert (data_dir / "domains" / "conditioning").exists() is False

    # Verify uploaded paper in unlocked cold-start session is readable via `pending_cold_start`
    up_sid = up_data["session"]["materials"][0]["source_id"]
    lit_pending = client.get(
        f"/api/v1/domains/pending_cold_start/literature/{up_sid}",
        params={"session_id": sid},
    )
    assert lit_pending.status_code == 200
    assert lit_pending.json()["total_blocks"] >= 1

    # First-sentence direct bypass via SSE `/messages/stream`: skips `awaiting_selection` straight to `draft_ready`!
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
                payload = json.loads(line.split(":", 1)[1].strip())
                events.append((cur_ev, payload))

    event_types = [e[0] for e in events]
    assert "done" in event_types
    done_payload = next(p for ev, p in events if ev == "done")
    assert done_payload["turn_kind"] == "draft_build"
    sess_after = done_payload["session"]
    assert sess_after["status"] == "draft_ready"
    assert sess_after["has_private_draft"] is True
    assert sess_after["target_locked"] is True
    assert sess_after["domain_name"] == "固态电解质"
    assert sess_after["domain_id"] == "solid_electrolyte"
    # Still unsubmitted: must NOT have created `domains/solid_electrolyte` yet!
    assert (data_dir / "domains" / "solid_electrolyte").exists() is False

    # Oral deletion refinement on cold-start private draft
    prev_count = sess_after["added_terms_count"]
    leaf_code = next(
        e["code"]
        for e in sess_after["private_draft"]["patch"]["entries"]
        if e["code"].startswith("ControlledAtmosphereStep")
    )
    del_resp = client.post(
        f"/api/v1/extraction/sessions/{sid}/messages",
        json={
            "content": f"删掉过细的子阶段类 {leaf_code}",
            "stub_mode": True,
        },
    )
    assert del_resp.status_code == 200
    assert del_resp.json()["session"]["added_terms_count"] == prev_count - 1


def test_session_extraction_turn_shares_global_409_mutex_lock(tmp_path: Path) -> None:
    """Verify two concurrent extraction turns (or a session turn while a job holds the lock) return HTTP 409."""
    client, _data_dir, _corpus_dir = _make_client(tmp_path)

    s1 = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "incremental", "domain_id": "lfp"},
    ).json()["session"]["session_id"]
    s2 = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "incremental", "domain_id": "lfp"},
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
        # Wait briefly until s1 holds the global extraction lock
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            jobs_state = client.get("/api/v1/extraction/jobs").json()
            if jobs_state.get("active_job") is not None:
                break
            time.sleep(0.03)

        r2 = client.post(
            f"/api/v1/extraction/sessions/{s2}/messages",
            json={
                "content": "全自动直接抽完铝合金挤压增量初稿",
                "direct_bypass": True,
                "stub_mode": True,
            },
        )
        assert r2.status_code == 409
        detail = r2.json()["detail"]
        assert detail["code"] == "extraction_lock_busy"
        assert detail["running_job"]["session_id"] == s1
    finally:
        t.join(timeout=5.0)

    assert results.get("s1") == 200
    # s2 should have zero orphan user messages after 409 rejection
    s2_detail = client.get(f"/api/v1/extraction/sessions/{s2}").json()["session"]
    assert s2_detail["message_count"] == 0
