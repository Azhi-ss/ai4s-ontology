"""Tests for explicit QA graph scope selection (1..N scopes, session locking, 409, and sandbox/CLI isolation)."""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from workbench.config import WorkbenchSettings
from workbench.governance.store import (
    rebuild_fts_index,
    sync_registry_for_domain,
    write_maturity,
    write_release_snapshot,
    write_stage_mapping,
)
from workbench.main import create_app
from workbench.meta_schema.converter import compute_canonical_sha256, export_kg_ontology_1
from workbench.meta_schema.models import (
    EntityType,
    EvidenceAnchor,
    MaturityCell,
    OntologyBundle,
    SourceRecord,
    StageMappingSpec,
)
from workbench.qa_engine.freehand_adapter import (
    build_scopes_context_block,
    prepare_freehand_agent,
)
from workbench.qa_engine.llm_config import RuntimeLlmConfig
from workbench.qa_engine.offline_bash import (
    enforce_scope_allowed,
    load_bundle_citations,
    plan_offline_queries_for_scopes,
)
from workbench.qa_engine.sandbox import (
    build_strict_docker_argv,
    detect_sandbox_status,
)
from workbench.qa_engine.sessions import (
    ScopeLockedError,
    create_session,
    get_session,
    get_session_dir,
    list_sessions,
    update_session_scopes,
)

from test_governance_and_qa import _make_stage_spec, _make_synthetic_lfp_bundle, _setup_temp_data_repo


def _make_domain_bundle(
    domain_id: str,
    domain_name: str,
    version: str,
    entities: list[EntityType],
    sources: list[SourceRecord],
) -> OntologyBundle:
    bundle = OntologyBundle(
        domain_id=domain_id,
        domain_name=domain_name,
        version=version,
        sha256="",
        root_code=entities[0].code,
        entity_types=entities,
        relation_types=[],
        properties=[],
        parameter_catalog=[],
        sources=sources,
        domain_rules=f"{domain_name} 抽取规则",
    )
    sha = compute_canonical_sha256(bundle.model_dump(mode="json"))
    return bundle.model_copy(update={"sha256": sha})


def _setup_multi_domain_repo(tmp_path: Path) -> Path:
    data_dir, actor = _setup_temp_data_repo(tmp_path)

    # Add a second release for lfp (1.0.0+import.14) to verify version-level isolation
    lfp_v14 = _make_synthetic_lfp_bundle(version="1.0.0+import.14")
    write_release_snapshot(
        data_dir=data_dir,
        domain_id="lfp",
        version=lfp_v14.version,
        bundle=lfp_v14,
        ontology_json_dict=export_kg_ontology_1(lfp_v14),
        domain_rules=lfp_v14.domain_rules,
        atlas_html="<html><body>lfp14</body></html>",
        manifest={"domain_id": "lfp", "version": lfp_v14.version},
    )

    # Add steel domain (0.4)
    steel_bundle = _make_domain_bundle(
        domain_id="steel",
        domain_name="钢铁冶炼",
        version="0.4",
        sources=[
            SourceRecord(id="S0", name="公共语义骨架", kind="project_design"),
            SourceRecord(id="E10", name="GB/T 钢铁术语标准", kind="standard", doi="10.1000/steel-std-10"),
        ],
        entities=[
            EntityType(
                code="MaterialBatch",
                name="材料批次",
                definition="钢铁生产过程中按炉次或轧批管理的连续材料批次实体。",
                iri="urn:kg:steel:MaterialBatch",
                module="材料",
                source_note="E10 §2.1",
                audit_status="正式采用",
                evidence=[
                    EvidenceAnchor(
                        source_id="E10",
                        location="§2.1",
                        quote="A MaterialBatch tracks steel heat lot traceability.",
                        doi="10.1000/steel-std-10",
                    )
                ],
            ),
            EntityType(
                code="SteelPlaceholderOnly",
                name="钢铁占位词项",
                definition="仅挂载 S0 的骨架概念。",
                iri="urn:kg:steel:SteelPlaceholderOnly",
                module="对象",
                source_note="S0",
                audit_status="正式采用",
                evidence=[EvidenceAnchor(source_id="S0", location="骨架", quote="公共语义骨架")],
            ),
        ],
    )
    write_release_snapshot(
        data_dir=data_dir,
        domain_id="steel",
        version=steel_bundle.version,
        bundle=steel_bundle,
        ontology_json_dict=export_kg_ontology_1(steel_bundle),
        domain_rules=steel_bundle.domain_rules,
        atlas_html="<html><body>steel</body></html>",
        manifest={"domain_id": "steel", "version": steel_bundle.version},
    )
    sync_registry_for_domain(
        data_dir=data_dir,
        domain_id="steel",
        display_name="钢铁冶炼",
        owner=actor.name,
        head_version=steel_bundle.version,
    )
    write_stage_mapping(data_dir, "steel", StageMappingSpec(domain_id="steel"))
    write_maturity(
        data_dir,
        "steel",
        {
            st: MaturityCell(domain_id="steel", stage=st, level=1, source_kind="seed_demo")
            for st in ("recipe", "process", "characterize", "quality")
        },
    )
    rebuild_fts_index(data_dir, "steel", steel_bundle)

    # Add alu domain (1.0.0+import.15)
    alu_bundle = _make_domain_bundle(
        domain_id="alu",
        domain_name="铝合金",
        version="1.0.0+import.15",
        sources=[
            SourceRecord(id="AL_01", name="铝合金热处理手册", kind="paper", doi="10.1000/alu-01"),
        ],
        entities=[
            EntityType(
                code="AluAging01",
                name="时效强化",
                definition="铝合金固溶后经时效析出强化相以提升强度的热处理过程。",
                iri="urn:kg:alu:AluAging01",
                module="工序",
                source_note="AL_01 §4.2",
                audit_status="正式采用",
                evidence=[
                    EvidenceAnchor(
                        source_id="AL_01",
                        location="§4.2",
                        quote="Age hardening precipitates strengthen Al-Mg-Si alloys.",
                        doi="10.1000/alu-01",
                    )
                ],
            )
        ],
    )
    write_release_snapshot(
        data_dir=data_dir,
        domain_id="alu",
        version=alu_bundle.version,
        bundle=alu_bundle,
        ontology_json_dict=export_kg_ontology_1(alu_bundle),
        domain_rules=alu_bundle.domain_rules,
        atlas_html="<html><body>alu</body></html>",
        manifest={"domain_id": "alu", "version": alu_bundle.version},
    )
    sync_registry_for_domain(
        data_dir=data_dir,
        domain_id="alu",
        display_name="铝合金",
        owner=actor.name,
        head_version=alu_bundle.version,
    )
    write_stage_mapping(data_dir, "alu", StageMappingSpec(domain_id="alu"))
    write_maturity(
        data_dir,
        "alu",
        {
            st: MaturityCell(domain_id="alu", stage=st, level=1, source_kind="seed_demo")
            for st in ("recipe", "process", "characterize", "quality")
        },
    )
    rebuild_fts_index(data_dir, "alu", alu_bundle)

    return data_dir


def _parse_sse(raw: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw.strip().split("\n\n"):
        if not block.strip():
            continue
        ev_type = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                ev_type = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            events.append((ev_type, json.loads("\n".join(data_lines))))
    return events


def test_multi_scope_session_crud_patch_and_legacy_normalization(tmp_path: Path, monkeypatch) -> None:
    data_dir = _setup_multi_domain_repo(tmp_path)
    monkeypatch.setenv("ONTOLOGY_DATA_DIR", str(data_dir))
    monkeypatch.setenv("ONTOLOGY_LLM_OFFLINE", "1")
    client = TestClient(create_app(WorkbenchSettings(data_dir=data_dir)))

    # 1. Create single-coordinate session (omitted version defaults to head_version, duplicates removed)
    r_single = client.post(
        "/api/v1/agent/sessions",
        json={
            "scopes": [
                {"domain_id": "steel", "module_id": "M2"},
                {"domain_id": "steel", "version": "0.4", "module_id": "M2"},
            ]
        },
    )
    assert r_single.status_code == 201
    s_single = r_single.json()["session"]
    assert s_single["scopes"] == [
        {"domain_id": "steel", "version": "0.4", "module_id": "M2"},
    ]
    assert s_single["scope_locked"] is False
    assert s_single["domain_id"] == "steel"
    assert s_single["version"] == "0.4"
    assert "钢铁冶炼" in s_single["title"]

    # 2. Invalid domain / version / empty scopes / missing module_id / multi-domain / mixed-module rejected cleanly
    assert client.post("/api/v1/agent/sessions", json={"scopes": []}).status_code == 400
    assert (
        client.post(
            "/api/v1/agent/sessions",
            json={"scopes": [{"domain_id": "unknown", "module_id": "M2"}]},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/agent/sessions",
            json={"scopes": [{"domain_id": "lfp", "version": "9.9.9", "module_id": "M2"}]},
        ).status_code
        == 404
    )
    # OW-34: Single-material session without module_id is valid (201, material-wide unified),
    # while cross-material mixing in a new session still returns 422.
    assert (
        client.post(
            "/api/v1/agent/sessions",
            json={"scopes": [{"domain_id": "lfp"}]},
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/api/v1/agent/sessions",
            json={
                "scopes": [
                    {"domain_id": "steel", "module_id": "M2"},
                    {"domain_id": "lfp", "module_id": "M2"},
                ]
            },
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/agent/sessions",
            json={
                "scopes": [
                    {"domain_id": "steel", "module_id": "M2"},
                    {"domain_id": "steel", "module_id": "M6"},
                ]
            },
        ).status_code
        == 201
    )

    # 3. PATCH unlocked session updates single coordinate (200), rejects multi-domain (422)
    assert (
        client.patch(
            f"/api/v1/agent/sessions/{s_single['session_id']}",
            json={
                "scopes": [
                    {"domain_id": "alu", "module_id": "M2"},
                    {"domain_id": "lfp", "module_id": "M2"},
                ]
            },
        ).status_code
        == 422
    )
    r_patch = client.patch(
        f"/api/v1/agent/sessions/{s_single['session_id']}",
        json={"scopes": [{"domain_id": "alu", "module_id": "M2"}]},
    )
    assert r_patch.status_code == 200
    s_patched = r_patch.json()["session"]
    assert s_patched["scopes"] == [{"domain_id": "alu", "version": "1.0.0+import.15", "module_id": "M2"}]
    assert s_patched["domain_id"] == "alu"
    assert s_patched["version"] == "1.0.0+import.15"
    assert "铝合金" in s_patched["title"]

    # 4. Seed pre-existing historical locked multi-graph session (read/list/filter compatible)
    legacy_multi_dir = get_session_dir(data_dir, "legacy_multi_03")
    legacy_multi_dir.mkdir(parents=True, exist_ok=True)
    (legacy_multi_dir / "meta.json").write_text(
        json.dumps(
            {
                "session_id": "legacy_multi_03",
                "title": "历史跨图谱会话",
                "domain_id": "lfp",
                "version": "1.0.0+import.13",
                "scopes": [
                    {"domain_id": "lfp", "version": "1.0.0+import.13"},
                    {"domain_id": "steel", "version": "0.4"},
                ],
                "scope_locked": True,
                "created_at": "2026-01-03T00:00:00+00:00",
                "updated_at": "2026-01-03T00:00:00+00:00",
                "message_count": 1,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (legacy_multi_dir / "transcript.json").write_text(
        json.dumps([{"id": "u1", "role": "user", "content": "历史跨图谱问题"}], ensure_ascii=False),
        encoding="utf-8",
    )
    pair_id = "legacy_multi_03"
    assert (
        client.patch(
            f"/api/v1/agent/sessions/{pair_id}",
            json={"scopes": [{"domain_id": "lfp", "module_id": "M2"}]},
        ).status_code
        == 409
    )

    # 5. Legacy session normalization (hand-written legacy meta.json without scopes/scope_locked)
    legacy_empty_dir = get_session_dir(data_dir, "legacy_empty_01")
    legacy_empty_dir.mkdir(parents=True, exist_ok=True)
    (legacy_empty_dir / "meta.json").write_text(
        json.dumps(
            {
                "session_id": "legacy_empty_01",
                "title": "旧版空会话",
                "domain_id": "lfp",
                "version": "1.0.0+import.13",
                "created_at": "2026-01-01T00:00:00+00:00",
                "updated_at": "2026-01-01T00:00:00+00:00",
                "message_count": 0,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    legacy_used_dir = get_session_dir(data_dir, "legacy_used_02")
    legacy_used_dir.mkdir(parents=True, exist_ok=True)
    (legacy_used_dir / "meta.json").write_text(
        json.dumps(
            {
                "session_id": "legacy_used_02",
                "title": "旧版已发问会话",
                "domain_id": "steel",
                "version": "0.4",
                "created_at": "2026-01-02T00:00:00+00:00",
                "updated_at": "2026-01-02T00:00:00+00:00",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (legacy_used_dir / "transcript.json").write_text(
        json.dumps([{"id": "u1", "role": "user", "content": "旧问题"}], ensure_ascii=False),
        encoding="utf-8",
    )

    le = client.get("/api/v1/agent/sessions/legacy_empty_01").json()["session"]
    assert le["scopes"] == [{"domain_id": "lfp", "version": "1.0.0+import.13"}]
    assert le["scope_locked"] is False
    assert le["domain_id"] == "lfp"

    lu = client.get("/api/v1/agent/sessions/legacy_used_02").json()["session"]
    assert lu["scopes"] == [{"domain_id": "steel", "version": "0.4"}]
    assert lu["scope_locked"] is True
    assert lu["message_count"] == 1
    assert (
        client.patch(
            "/api/v1/agent/sessions/legacy_used_02",
            json={"scopes": [{"domain_id": "lfp"}]},
        ).status_code
        == 409
    )

    # All sessions visible when domain_id omitted
    all_rows = client.get("/api/v1/agent/sessions").json()["sessions"]
    all_ids = {r["session_id"] for r in all_rows}
    assert {s_single["session_id"], pair_id, "legacy_empty_01", "legacy_used_02"} <= all_ids

    # Filtered by domain_id matches sessions whose scopes contain that domain_id
    steel_rows = client.get("/api/v1/agent/sessions?domain_id=steel").json()["sessions"]
    steel_ids = {r["session_id"] for r in steel_rows}
    assert pair_id in steel_ids
    assert "legacy_used_02" in steel_ids
    assert s_single["session_id"] not in steel_ids


def test_scope_lock_409_and_multi_graph_chat_attribution(tmp_path: Path, monkeypatch) -> None:
    data_dir = _setup_multi_domain_repo(tmp_path)
    monkeypatch.setenv("ONTOLOGY_DATA_DIR", str(data_dir))
    monkeypatch.setenv("ONTOLOGY_LLM_OFFLINE", "1")
    client = TestClient(create_app(WorkbenchSettings(data_dir=data_dir)))

    # 1. Creating a NEW multi-graph chat session MUST be rejected with HTTP 422
    rejected_multi = client.post(
        "/api/v1/agent/chat",
        json={
            "messages": [{"role": "user", "content": "请对比 材料批次 与 喷雾干燥 的本体定义与依据"}],
            "scopes": [
                {"domain_id": "steel", "version": "0.4", "module_id": "M2"},
                {"domain_id": "lfp", "version": "1.0.0+import.13", "module_id": "M2"},
            ],
            "force_offline": True,
        },
    )
    assert rejected_multi.status_code == 422

    # 1b. Pre-existing historical locked multi-graph session continues to stream with full attribution
    sid = "legacy_multi_chat_01"
    sdir = get_session_dir(data_dir, sid)
    sdir.mkdir(parents=True, exist_ok=True)
    (sdir / "meta.json").write_text(
        json.dumps(
            {
                "session_id": sid,
                "title": "历史跨图谱对比会话",
                "domain_id": "steel",
                "version": "0.4",
                "scopes": [
                    {"domain_id": "steel", "version": "0.4"},
                    {"domain_id": "lfp", "version": "1.0.0+import.13"},
                ],
                "scope_locked": True,
                "created_at": "2026-01-01T00:00:00+00:00",
                "updated_at": "2026-01-01T00:00:00+00:00",
                "message_count": 1,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (sdir / "transcript.json").write_text(
        json.dumps([{"id": "u0", "role": "user", "content": "历史问题"}], ensure_ascii=False),
        encoding="utf-8",
    )

    with client.stream(
        "POST",
        "/api/v1/agent/chat",
        json={
            "session_id": sid,
            "messages": [{"role": "user", "content": "请对比 材料批次 与 喷雾干燥 的本体定义与依据"}],
            "force_offline": True,
        },
    ) as resp:
        assert resp.status_code == 200
        raw = "".join(resp.iter_text())

    events = _parse_sse(raw)
    meta_ev = next(p for k, p in events if k == "meta")
    assert meta_ev["scope_locked"] is True
    assert meta_ev["scopes"] == [
        {"domain_id": "steel", "version": "0.4"},
        {"domain_id": "lfp", "version": "1.0.0+import.13"},
    ]

    cites_ev = next(p for k, p in events if k == "citations")
    citations = cites_ev["citations"]
    by_sid = {c["source_id"]: c for c in citations}
    assert "E10" in by_sid
    assert by_sid["E10"]["domain_id"] == "steel"
    assert by_sid["E10"]["version"] == "0.4"
    assert by_sid["E10"]["source_type"] == "library"
    assert "LFPP_1" in by_sid
    assert by_sid["LFPP_1"]["domain_id"] == "lfp"
    assert by_sid["LFPP_1"]["version"] == "1.0.0+import.13"
    # Never leaks ontology concept codes, S0 placeholder, or unselected alu domain
    assert all(c["code"] == "" for c in citations)
    assert all(c["domain_id"] != "alu" for c in citations)
    assert all(c.get("source_id") != "S0" for c in citations)
    deltas = "".join(p.get("text", "") for k, p in events if k == "delta")
    assert "S0" not in deltas
    assert "[1]" in deltas and "[2]" in deltas

    # 2. Session is now locked: PATCH returns 409; direct update_session_scopes raises ValueError/ScopeLockedError
    assert (
        client.patch(
            f"/api/v1/agent/sessions/{sid}",
            json={"scopes": [{"domain_id": "alu"}]},
        ).status_code
        == 409
    )
    with pytest.raises(ScopeLockedError):
        update_session_scopes(data_dir, sid, scopes=[{"domain_id": "alu", "version": "1.0.0+import.15"}])
    with pytest.raises(ValueError):
        update_session_scopes(data_dir, sid, scopes=[{"domain_id": "alu", "version": "1.0.0+import.15"}])

    # 3. POST /api/v1/agent/chat with mismatched scopes on locked session returns 409
    conflict_chat = client.post(
        "/api/v1/agent/chat",
        json={
            "session_id": sid,
            "scopes": [{"domain_id": "alu"}],
            "messages": [{"role": "user", "content": "试图跨锁定的域提问"}],
            "force_offline": True,
        },
    )
    assert conflict_chat.status_code == 409

    # 4. Legacy domain route with locked multi-scope session also returns 409
    legacy_conflict = client.post(
        "/api/v1/domains/alu/agent/chat",
        json={
            "session_id": sid,
            "messages": [{"role": "user", "content": "试图用旧端点越权"}],
            "force_offline": True,
        },
    )
    assert legacy_conflict.status_code == 409

    # 5. Follow-up on same locked session without scopes succeeds and enforces locked scopes (offline library-only)
    with client.stream(
        "POST",
        "/api/v1/agent/chat",
        json={
            "session_id": sid,
            "messages": [{"role": "user", "content": "时效强化 在当前图谱中是否有收录？"}],
            "web_search_enabled": False,
            "force_offline": True,
        },
    ) as follow_resp:
        assert follow_resp.status_code == 200
        follow_raw = "".join(follow_resp.iter_text())
    follow_done = [p for k, p in _parse_sse(follow_raw) if k == "done"][-1]
    assert follow_done["refused"] is True
    assert "AluAging01" not in follow_raw

    # 6. Legacy single-domain chat initializes & locks single-domain scope
    with client.stream(
        "POST",
        "/api/v1/domains/alu/agent/chat",
        json={
            "module_id": "M2",
            "messages": [{"role": "user", "content": "解释 时效强化 的定义"}],
            "force_offline": True,
        },
    ) as alu_resp:
        assert alu_resp.status_code == 200
        alu_events = _parse_sse("".join(alu_resp.iter_text()))
    alu_sid = next(p for k, p in alu_events if k == "meta")["session_id"]
    alu_sess = get_session(data_dir, alu_sid)
    assert alu_sess["scope_locked"] is True
    assert alu_sess["scopes"] == [{"domain_id": "alu", "version": "1.0.0+import.15", "module_id": "M2"}]


def test_seatbelt_sandbox_and_cli_enforce_locked_scopes(tmp_path: Path) -> None:
    data_dir = _setup_multi_domain_repo(tmp_path)
    repo_root = Path(__file__).resolve().parents[2]
    status = detect_sandbox_status()
    if platform.system().lower() == "darwin":
        assert status.available is True
        assert status.backend == "seatbelt"
    if not status.available:
        pytest.skip("No OS sandbox available on this host")

    locked_scopes = [
        {"domain_id": "lfp", "version": "1.0.0+import.13"},
    ]
    sess = create_session(data_dir, scopes=locked_scopes)
    sdir = get_session_dir(data_dir, sess["session_id"])

    runtime_llm = RuntimeLlmConfig(
        online=False, mode="offline", source="test", model="offline"
    )
    agent = prepare_freehand_agent(
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=sdir,
        runtime_llm=runtime_llm,
        allowed_scopes=locked_scopes,
    )

    # 1. Context block lists scopes accurately and stays within 35 lines
    multi_ctx = build_scopes_context_block(
        [
            {"domain_id": "steel", "display_name": "钢铁冶炼", "version": "0.4"},
            {"domain_id": "lfp", "display_name": "磷酸铁锂（LFP）", "version": "1.0.0+import.13"},
        ]
    )
    assert len(multi_ctx.splitlines()) <= 35
    assert "domain=steel, version=0.4" in multi_ctx
    assert "domain=lfp, version=1.0.0+import.13" in multi_ctx
    assert "CATALOG.md" in multi_ctx
    assert "citations.json" in multi_ctx

    # 2. Allowed: query domains returns ONLY locked scope (lfp), and allowed CLI queries succeed
    res_doms = agent.tool_bash({"command": "python -m workbench.cli query domains"}, 1)
    assert "[exit 0," in res_doms
    assert '"id": "lfp"' in res_doms
    assert '"id": "steel"' not in res_doms
    assert '"id": "alu"' not in res_doms

    res_lfp = agent.tool_bash(
        {
            "command": "python -m workbench.cli query search --domain lfp --version 1.0.0+import.13 --q 喷雾干燥"
        },
        2,
    )
    assert "[exit 0," in res_lfp
    assert "E28ec1092f3" in res_lfp

    # 3. Denied at OS Seatbelt layer: reading unselected domain files OR unselected release version
    res_cat_steel = agent.tool_bash(
        {"command": f"cat {data_dir}/domains/steel/domain.json"}, 3
    )
    assert "[exit 0," not in res_cat_steel
    assert "钢铁冶炼" not in res_cat_steel

    res_cat_alu = agent.tool_bash(
        {"command": f"cat {data_dir}/domains/alu/releases/1.0.0+import.15/bundle.json"}, 4
    )
    assert "[exit 0," not in res_cat_alu
    assert "AluAging01" not in res_cat_alu

    res_cat_v14 = agent.tool_bash(
        {"command": f"cat {data_dir}/domains/lfp/releases/1.0.0+import.14/bundle.json"}, 5
    )
    assert "[exit 0," not in res_cat_v14

    # 4. Denied at CLI layer (WORKBENCH_ALLOWED_SCOPES): querying unselected domain or version
    res_cli_steel = agent.tool_bash(
        {"command": "python -m workbench.cli query search --domain steel --q 材料批次"}, 6
    )
    assert "[exit 0," not in res_cli_steel
    assert "越权查询被拒绝" in res_cli_steel
    assert "lfp@1.0.0+import.13" in res_cli_steel

    res_cli_v14 = agent.tool_bash(
        {
            "command": "python -m workbench.cli query detail --domain lfp --version 1.0.0+import.14 --term 喷雾干燥"
        },
        7,
    )
    assert "[exit 0," not in res_cli_v14
    assert "越权查询被拒绝" in res_cli_v14

    # 5. Direct CLI & offline_bash scope guard verification (outside Seatbelt)
    env_guarded = {
        **os.environ,
        "ONTOLOGY_DATA_DIR": str(data_dir),
        "WORKBENCH_ALLOWED_SCOPES": "lfp@1.0.0+import.13",
    }
    proc = subprocess.run(
        [sys.executable, "-m", "workbench.cli", "query", "search", "--domain", "alu", "--q", "时效强化"],
        env=env_guarded,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert "越权查询被拒绝" in proc.stderr

    with pytest.raises(PermissionError, match="越权查询被拒绝"):
        enforce_scope_allowed("alu", "1.0.0+import.15", allowed_raw="lfp@1.0.0+import.13")

    # 6. Docker argv mirrors Seatbelt masks and env var
    d_argv = build_strict_docker_argv(
        ["/bin/bash", "-lc", "echo ok"],
        data_real=data_dir.resolve(),
        repo_real=repo_root.resolve(),
        sess_real=sdir.resolve(),
        allowed_scopes=locked_scopes,
    )
    assert "WORKBENCH_ALLOWED_SCOPES=lfp@1.0.0+import.13" in d_argv
    assert any("destination=/data/domains/steel,tmpfs-mode=000" in a for a in d_argv)
    assert any("destination=/data/domains/alu,tmpfs-mode=000" in a for a in d_argv)
    assert not any("destination=/data/domains/lfp," in a for a in d_argv)

    # 7. Citation extraction strictly respects scopes and skips S0 placeholders
    cites = load_bundle_citations(
        data_dir,
        ["MaterialBatch", "SteelPlaceholderOnly", "E28ec1092f3", "AluAging01"],
        scopes=[{"domain_id": "steel", "version": "0.4"}, {"domain_id": "lfp", "version": "1.0.0+import.13"}],
    )
    cite_codes = {c["code"] for c in cites}
    assert cite_codes == {"MaterialBatch", "E28ec1092f3"}
    assert "SteelPlaceholderOnly" not in cite_codes
    assert "AluAging01" not in cite_codes

    # 8. plan_offline_queries_for_scopes emits --version for every locked scope
    planned = plan_offline_queries_for_scopes(
        data_dir,
        [{"domain_id": "steel", "version": "0.4"}, {"domain_id": "lfp", "version": "1.0.0+import.13"}],
        "对比 材料批次 和 喷雾干燥",
    )
    cmds = [c for c, _ in planned]
    assert any("--domain steel --version 0.4" in c for c in cmds)
    assert any("--domain lfp --version 1.0.0+import.13" in c for c in cmds)
