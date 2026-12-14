"""Phase-3 unit & integration tests: vendored skills, academic search, literature upload,
Seatbelt loopback sandbox, G11 review bridge, global single-job lock, and selective release."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import platform
import shutil
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from test_governance_and_qa import _setup_temp_data_repo
from workbench.actor import ActorContext
from workbench.config import WorkbenchSettings
from workbench.extraction.academic_search import (
    RestrictedSourceStoppedError,
    _annotate_manifest_status,
    fetch_academic_fulltext,
    is_whitelisted_academic_url,
    run_verify_file,
    unwrap_oai_pmh_article_if_present,
    whitelisted_get_bytes,
)
from workbench.extraction.job_manager import (
    SANDBOX_CLI_SRC,
    _prepare_freehand_extraction_agent,
    build_extraction_request_extra,
)
from workbench.extraction.review_bridge import ExtractionLoopbackBridge
from workbench.extraction.sandbox import run_extraction_sandboxed_command
from workbench.extraction.skills_registry import (
    DOMAIN_ONTOLOGY_DESIGN_DIR,
    DOMAIN_ONTOLOGY_STUDIO_DIR,
    MATERIALS_KG_METHOD_DIR,
    VENDORED_SKILLS_ROOT,
    assert_freehand_prompt_untouched,
    get_vendored_skill_doc_paths,
)
from workbench.governance.store import read_draft_artifacts, read_release_bundle
from workbench.main import create_app
from workbench.meta_schema.converter import export_kg_ontology_1
from workbench.meta_schema.diff_engine import compute_patch
from workbench.meta_schema.models import (
    LiteratureAlignmentManifest,
    LiteratureManifestEntry,
    ParameterDef,
    TopicDraftBundle,
    is_valid_units,
)
from workbench.meta_schema.structural_gate import evaluate_structural_gate
from workbench.plugin_host.bundle_importer import (
    build_empty_baseline_bundle,
    ensure_cold_start_domain_baseline,
    import_draft_from_path,
)
from workbench.plugin_host.contract import DraftImportOptions
from workbench.qa_engine.graph_tool import GRAPH_TOOL_NAME
from workbench.qa_engine.llm_config import RuntimeLlmConfig


SAMPLE_JATS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<article>
  <front>
    <article-meta>
      <article-id pub-id-type="doi">10.1000/unit-test-spray-2026</article-id>
      <title-group>
        <article-title>Controlled Spray Drying and Moisture Characterization of Cathode Powders</article-title>
      </title-group>
    </article-meta>
  </front>
  <body>
    <sec>
      <title>2.1 Experimental Preparation</title>
      <p>Centrifugal atomization disperses homogenized precursor slurry into fine droplets inside the drying chamber before thermal calcination.</p>
      <p>Residual trace moisture of the dried powder batch is measured by Karl Fischer titration at 150 C under dry argon purge.</p>
    </sec>
  </body>
</article>
"""


def test_vendored_three_skills_integrity_and_zero_domain_rules() -> None:
    """Verify 3 original ontology skills are vendored verbatim, VENDORED.md exists,
    kg-project-adapter & domain-rules.txt are absent from code repo, and freehand prompt is untouched."""
    assert_freehand_prompt_untouched()
    docs = get_vendored_skill_doc_paths()
    assert MATERIALS_KG_METHOD_DIR.is_dir()
    assert DOMAIN_ONTOLOGY_DESIGN_DIR.is_dir()
    assert DOMAIN_ONTOLOGY_STUDIO_DIR.is_dir()
    assert not (VENDORED_SKILLS_ROOT / "kg-project-adapter").exists()
    for p in docs.values():
        assert p.is_file(), f"Missing vendored skill file: {p}"

    vendored_md = (VENDORED_SKILLS_ROOT / "VENDORED.md").read_text(encoding="utf-8")
    assert "45c019e792b67fa5517310411729e353055e81be590201117d90c65c8fd1d312" in vendored_md
    assert "draft_for_audit" in vendored_md

    m_files = [
        p
        for p in MATERIALS_KG_METHOD_DIR.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    ]
    d_files = [
        p
        for p in DOMAIN_ONTOLOGY_DESIGN_DIR.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    ]
    s_files = [
        p
        for p in DOMAIN_ONTOLOGY_STUDIO_DIR.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    ]
    assert len(m_files) == 63
    assert len(d_files) == 2
    assert len(s_files) == 18

    repo_root = VENDORED_SKILLS_ROOT.parents[3]
    leaked_rules = list((repo_root / "backend").rglob("domain-rules.txt"))
    assert leaked_rules == []


def test_g07_units_rejects_enum_prefix(tmp_path: Path) -> None:
    """G07 must explicitly reject enum:... mixed into parameter units while allowing real units."""
    assert is_valid_units(["℃"]) is True
    assert is_valid_units(["dimensionless"]) is True
    assert is_valid_units(["1"]) is True
    assert is_valid_units(["enum:N2|Ar|Air"]) is False
    assert is_valid_units(["ENUM:pass|fail"]) is False
    assert is_valid_units(["%", "enum:bad"]) is False

    data_dir, _ = _setup_temp_data_repo(tmp_path)
    baseline = read_release_bundle(data_dir, "lfp", "1.0.0+import.13")
    bad_param = ParameterDef(
        code="gasAtmosphereParam",
        name="保护气氛枚举误填单位",
        definition="测试 enum: 混入 parameter units 被 G07 阻断",
        units=["enum:N2|Ar"],
        iri="urn:test:gasAtmosphereParam",
        module="指标",
        audit_status="正式采用；测试门禁",
    )
    draft = TopicDraftBundle(
        draft_id="bad-enum-unit",
        domain_id="lfp",
        baseline_version=baseline.version,
        title="G07 enum 单位阻断测试",
        upserts={"parameter_catalog": [bad_param.model_dump(mode="json")]},
    )
    patch, merged = compute_patch(baseline, draft)
    report = evaluate_structural_gate(baseline, patch, merged)
    assert report.passed is False
    assert any(
        err.rule_id == "G07" and err.code == "gasAtmosphereParam"
        for err in report.errors
    )


def test_bundle_importer_full_closure_incremental_diff_and_cold_start(tmp_path: Path) -> None:
    """Importing a full-closure Studio bundle computes true incremental diff (0 false modifies)
    and supports 0.0.0 empty baseline cold start."""
    data_dir, actor = _setup_temp_data_repo(tmp_path)
    baseline = read_release_bundle(data_dir, "lfp", "1.0.0+import.13")
    kg = export_kg_ontology_1(baseline)

    # Add 1 genuinely new entity to full-closure kg-ontology/1 JSON
    kg["entity_types"].append(
        {
            "code": "EcentrifugalAtom01",
            "name": "离心雾化分散",
            "definition": "通过高速旋转雾化盘将前驱体浆料分散为均匀微液滴的工艺步骤。",
            "parent": "E2e42e7b835",
            "iri": "urn:test:EcentrifugalAtom01",
            "module": "工序",
            "audit_status": "正式采用；原始研究方法与结果直接支持",
            "evidence": [
                {
                    "source_id": "LFPP_1",
                    "location": "§2.1",
                    "quote": "Sand milling precedes spray drying.",
                }
            ],
        }
    )
    studio_dir = tmp_path / "studio_full_closure"
    studio_dir.mkdir(parents=True)
    (studio_dir / "ontology.json").write_text(
        json.dumps(kg, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (studio_dir / "modeling-notes.json").write_text(
        json.dumps(
            {
                "format": "ontology-modeling-notes/1",
                "terms": {
                    "EcentrifugalAtom01": {
                        "why_needed": "细分喷雾干燥前的雾化分散子步骤",
                    }
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    res = import_draft_from_path(
        data_dir=data_dir,
        domain_id="lfp",
        source_path=studio_dir,
        actor=actor,
        import_mode="subgraph_upsert",
        draft_id="test-true-diff",
        title="全量闭合包真实增量测试",
    )
    assert [e["code"] for e in res.draft.upserts.get("entity_types", [])] == [
        "EcentrifugalAtom01"
    ]
    assert res.draft.upserts.get("relation_types", []) == []
    assert res.draft.upserts.get("properties", []) == []
    assert res.draft.upserts.get("parameter_catalog", []) == []
    assert [p.op for p in res.patch.entries] == ["add"]
    assert res.merged_counts["entity_types"] == len(baseline.entity_types) + 1

    # Cold-start 0.0.0 empty baseline import
    empty_base = build_empty_baseline_bundle("sodium_ion", "钠离子正极")
    assert empty_base.version == "0.0.0"
    ensure_cold_start_domain_baseline(data_dir, "sodium_ion", "钠离子正极", actor)

    cold_kg = {
        "format": "kg-ontology-1",
        "domain": "钠离子正极",
        "version": "0.1.0",
        "sources": [
            {
                "id": "S0",
                "name": "项目语义建模方法",
                "kind": "project_design",
                "reading_status": "共性骨架",
            },
            {
                "id": "NA_P01",
                "name": "Layered Oxide Cathode Synthesis",
                "kind": "research_article",
                "doi": "10.1000/na-cathode-01",
                "reading_status": "已核对全文",
            },
        ],
        "entity_types": [
            {
                "code": "ENaObjectRoot",
                "name": "钠电材料对象",
                "definition": "钠离子电池正极体系中的物质与批次对象顶层类。",
                "parent": None,
                "module": "对象",
                "audit_status": "项目公共语义骨架",
                "evidence": [
                    {
                        "source_id": "S0",
                        "location": "skeleton",
                        "quote": "顶层对象骨架",
                    }
                ],
            },
            {
                "code": "ELayeredNaOxide",
                "name": "层状过渡金属氧化物正极",
                "definition": "具有 O3 或 P2 堆垛构型的钠离子层状氧化物活性正极材料。",
                "parent": "ENaObjectRoot",
                "module": "材料",
                "audit_status": "候选；待专家审定",
                "evidence": [
                    {
                        "source_id": "NA_P01",
                        "location": "2.1 [¶1]",
                        "quote": "O3-type layered sodium transition-metal oxide cathode powders were synthesized by solid-state calcination.",
                    }
                ],
            },
        ],
        "relation_types": [],
        "properties": [],
        "parameter_catalog": [],
    }
    cold_dir = tmp_path / "studio_cold_start"
    cold_dir.mkdir(parents=True)
    (cold_dir / "ontology.json").write_text(
        json.dumps(cold_kg, ensure_ascii=False), encoding="utf-8"
    )
    (cold_dir / "domain-rules.txt").write_text(
        "# 钠离子正极领域规则\n- 区分 O3 与 P2 相变边界。\n", encoding="utf-8"
    )
    cold_res = import_draft_from_path(
        data_dir=data_dir,
        domain_id="sodium_ion",
        source_path=cold_dir,
        actor=actor,
        options=DraftImportOptions(
            import_mode="subgraph_upsert",
            baseline_version="0.0.0",
            draft_id="cold-na-v01",
            title="钠离子正极 V0.1 冷启动",
            generation_mode="online_extraction",
        ),
    )
    assert cold_res.gate_report.passed is True
    assert cold_res.merged_counts["entity_types"] == 2
    assert "区分 O3 与 P2" in (cold_res.draft.domain_rules or "")


def test_academic_search_whitelist_oai_unwrap_antibot_stop_and_manifest_annotation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify whitelist enforcement on redirects, OAI-PMH <article> unwrapping, immediate anti-bot/CAPTCHA stop,
    verify-file header check, and manifest already_in_manifest annotation."""
    assert (
        is_whitelisted_academic_url(
            "https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/?verb=GetRecord"
        )
        is True
    )
    assert is_whitelisted_academic_url("https://api.openalex.org/works?search=lfp") is True
    assert is_whitelisted_academic_url("https://evil.attacker.example.com/paper.pdf") is False
    assert is_whitelisted_academic_url("ftp://pmc.ncbi.nlm.nih.gov/file") is False

    # Unlisted host immediately raises RestrictedSourceStoppedError
    with pytest.raises(RestrictedSourceStoppedError) as exc_unlisted:
        whitelisted_get_bytes("https://evil.attacker.example.com/paper.pdf")
    assert exc_unlisted.value.stop_reason == "whitelist_blocked"

    # Redirect from whitelisted host to unlisted host must be blocked on redirect hop
    def _mock_evil_redirect(self: Any, url: str, **kwargs: Any) -> httpx.Response:
        return httpx.Response(
            302,
            headers={"Location": "https://evil.attacker.example.com/steal.pdf"},
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(httpx.Client, "get", _mock_evil_redirect)
    with pytest.raises(RestrictedSourceStoppedError) as exc_redir:
        whitelisted_get_bytes("https://doi.org/10.1000/redirect-test")
    assert exc_redir.value.stop_reason == "whitelist_blocked"

    # Anti-bot 403 -> immediate stop without bypass
    def _mock_403(self: Any, url: str, **kwargs: Any) -> httpx.Response:
        return httpx.Response(
            403,
            text="Verify you are human - Cloudflare Turnstile",
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(httpx.Client, "get", _mock_403)
    with pytest.raises(RestrictedSourceStoppedError) as exc_403:
        whitelisted_get_bytes("https://www.mdpi.com/2075-4701/12/3/456/pdf")
    assert exc_403.value.stop_reason == "http_403_stopped"

    # HTTP 200 HTML CAPTCHA disguise page -> immediate stop
    def _mock_200_captcha(self: Any, url: str, **kwargs: Any) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Content-Type": "text/html"},
            content=b"<html><body>Please complete Cloudflare Turnstile to continue</body></html>",
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(httpx.Client, "get", _mock_200_captcha)
    with pytest.raises(RestrictedSourceStoppedError) as exc_cap:
        whitelisted_get_bytes("https://www.mdpi.com/2075-4701/12/3/456/pdf")
    assert exc_cap.value.stop_reason == "captcha_or_paywall_stopped"

    # OAI-PMH wrapper -> clean <article> extraction & verify-file pass
    oai_wrapped = f"""<?xml version="1.0" encoding="UTF-8"?>
    <OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/">
      <GetRecord>
        <record>
          <metadata>{SAMPLE_JATS_XML.split('?>', 1)[1]}</metadata>
        </record>
      </GetRecord>
    </OAI-PMH>""".encode("utf-8")
    unwrapped = unwrap_oai_pmh_article_if_present(oai_wrapped)
    assert unwrapped.lstrip().startswith(b"<article")

    xml_path = tmp_path / "good.xml"
    xml_path.write_bytes(unwrapped)
    ver_xml = run_verify_file(xml_path, "xml")
    assert ver_xml.get("format_matches") is True

    fake_pdf = tmp_path / "login_wall.pdf"
    fake_pdf.write_text("<html><body>Sign in via your institution</body></html>", encoding="utf-8")
    ver_fake = run_verify_file(fake_pdf, "pdf")
    assert ver_fake.get("format_matches") is False

    # End-to-end fetch_academic_fulltext with mocked OAI-PMH response -> parsed [¶n] markdown & manifest registration
    def _mock_oai_ok(self: Any, url: str, **kwargs: Any) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Content-Type": "application/xml; charset=utf-8"},
            content=oai_wrapped,
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(httpx.Client, "get", _mock_oai_ok)
    ws = tmp_path / "fetch_ws"
    ws.mkdir()
    fetched = fetch_academic_fulltext(
        workspace_dir=ws,
        domain_id="lfp",
        baseline_version="1.0.0+import.13",
        pmcid="PMC1234567",
        doi="10.1000/unit-test-spray-2026",
    )
    assert fetched["ok"] is True
    assert fetched["block_count"] >= 2
    parsed_md = (ws / fetched["parsed_path"]).read_text(encoding="utf-8")
    assert "[¶1]" in parsed_md

    # Manifest DOI annotation
    manifest = LiteratureAlignmentManifest(
        domain_id="lfp",
        baseline_version="1.0.0+import.13",
        generated_at=datetime.now(timezone.utc).isoformat(),
        entries=[
            LiteratureManifestEntry(
                source_id="LFPP_EXIST_01",
                code_number="10.1000/unit-test-spray-2026",
                sha256="a" * 64,
                corpus_rel_path="raw/08/spray.xml",
                kind="research_article",
                reading_status="已解析",
                title="Existing Spray Paper",
                doi="10.1000/unit-test-spray-2026",
                inclusion_status="included",
            )
        ],
    )
    cand = {"title": "Existing Spray Paper", "doi": "https://doi.org/10.1000/UNIT-TEST-SPRAY-2026"}
    _annotate_manifest_status([cand], manifest, existing_dois=None)
    assert cand["already_in_manifest"] is True
    assert cand["manifest_source_id"] == "LFPP_EXIST_01"


def test_literature_upload_and_list_api_security_and_scan_pdf(tmp_path: Path) -> None:
    """Verify web literature upload for existing & cold-start domains, corpus_dir/uploaded isolation
    (raw/ untouched), scan PDF graceful marking, path traversal rejection, and fake header rejection."""
    data_dir, _ = _setup_temp_data_repo(tmp_path)
    corpus_dir = tmp_path / "corpus"
    raw_dir = corpus_dir / "raw"
    raw_dir.mkdir(parents=True)
    sentinel = raw_dir / "DO_NOT_TOUCH.txt"
    sentinel.write_text("immutable", encoding="utf-8")

    settings = WorkbenchSettings(
        data_dir=data_dir,
        corpus_dir=corpus_dir,
        materials_dir=tmp_path / "materials",
    )
    client = TestClient(create_app(settings))

    # 1. Valid JATS XML upload into existing domain lfp
    up_resp = client.post(
        "/api/v1/domains/lfp/literature/upload",
        files={"file": ("spray_study.xml", SAMPLE_JATS_XML.encode("utf-8"), "application/xml")},
        data={"title": "Controlled Spray Drying Study", "doi": "10.1000/unit-test-spray-2026"},
    )
    assert up_resp.status_code == 201, up_resp.text
    up_json = up_resp.json()
    paper = up_json["entry"]
    assert paper["inclusion_status"] == "included"
    assert up_json["block_count"] >= 2
    raw_rel = paper["corpus_rel_path"]
    assert raw_rel.startswith("uploaded/lfp/")
    assert (corpus_dir / raw_rel).is_file()
    assert list(raw_dir.iterdir()) == [sentinel]

    # Duplicate upload returns deduplicated=True cleanly
    dup_resp = client.post(
        "/api/v1/domains/lfp/literature/upload",
        files={"file": ("spray_study.xml", SAMPLE_JATS_XML.encode("utf-8"), "application/xml")},
    )
    assert dup_resp.status_code == 201
    assert dup_resp.json()["deduplicated"] is True

    # Verify list API and fulltext reader API work on newly uploaded paper
    list_resp = client.get("/api/v1/domains/lfp/literature")
    assert list_resp.status_code == 200
    items = list_resp.json()["entries"]
    assert any(p["source_id"] == paper["source_id"] for p in items)

    ft_resp = client.get(f"/api/v1/domains/lfp/literature/{paper['source_id']}?location=¶1")
    assert ft_resp.status_code == 200
    assert "Centrifugal atomization" in json.dumps(ft_resp.json(), ensure_ascii=False)

    # 2. Cold-start new domain upload (domain does not exist yet in registry)
    cold_resp = client.post(
        "/api/v1/domains/solid_electrolyte/literature/upload",
        files={"file": ("llzo.xml", SAMPLE_JATS_XML.encode("utf-8"), "application/xml")},
    )
    assert cold_resp.status_code == 201
    assert cold_resp.json()["entry"]["corpus_rel_path"].startswith("uploaded/solid_electrolyte/")

    # 3. Minimal valid empty-text PDF -> marked unreadable_scan with friendly warning (not 500)
    blank_pdf_bytes = (
        b"%PDF-1.4\n"
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >> endobj\n"
        b"xref\n0 4\n"
        b"0000000000 65535 f \n"
        b"0000000009 00000 n \n"
        b"0000000058 00000 n \n"
        b"0000000115 00000 n \n"
        b"trailer << /Size 4 /Root 1 0 R >>\n"
        b"startxref\n188\n%%EOF\n"
    )

    scan_resp = client.post(
        "/api/v1/domains/lfp/literature/upload",
        files={"file": ("scanned_blank.pdf", blank_pdf_bytes, "application/pdf")},
    )
    assert scan_resp.status_code == 201
    scan_json = scan_resp.json()
    assert scan_json["upload_status"] == "unreadable_scan"
    assert scan_json["entry"]["upload_status"] == "unreadable_scan"
    assert scan_json["entry"]["readable"] is False
    assert scan_json.get("warning")

    # 4. Security boundaries: HTML disguised as PDF -> 422; invalid extension -> 400; invalid domain_id -> 400/404
    fake_resp = client.post(
        "/api/v1/domains/lfp/literature/upload",
        files={"file": ("paywall.pdf", b"<html><body>Sign in to read</body></html>", "application/pdf")},
    )
    assert fake_resp.status_code == 422

    ext_resp = client.post(
        "/api/v1/domains/lfp/literature/upload",
        files={"file": ("../../evil.exe", b"MZ\x90\x00", "application/octet-stream")},
    )
    assert ext_resp.status_code == 400

    bad_dom_resp = client.post(
        "/api/v1/domains/bad..slug/literature/upload",
        files={"file": ("a.xml", SAMPLE_JATS_XML.encode("utf-8"), "application/xml")},
    )
    assert bad_dom_resp.status_code == 400

    escaped_dom_resp = client.post(
        "/api/v1/domains/..%2Fhaha/literature/upload",
        files={"file": ("a.xml", SAMPLE_JATS_XML.encode("utf-8"), "application/xml")},
    )
    assert escaped_dom_resp.status_code in (400, 404, 405)


@pytest.mark.skipif(platform.system() != "Darwin", reason="macOS Seatbelt specific test")
def test_seatbelt_extraction_sandbox_and_loopback_review_bridge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify Seatbelt blocks public internet & unauthorized host directories while allowing
    Bearer-authenticated loopback bridge, SHA-256 review caching, and G11 round cap convergence."""
    data_dir, _ = _setup_temp_data_repo(tmp_path)
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir(parents=True)
    secret_file = data_dir / "secret_probe.txt"
    secret_file.write_text("TOP_SECRET_DATA_REPO", encoding="utf-8")

    workspace = tmp_path / "job_ws"
    (workspace / "sources").mkdir(parents=True)
    audit_dir = tmp_path / "audit_logs"
    repo_root = VENDORED_SKILLS_ROOT.parents[3]

    baseline = read_release_bundle(data_dir, "lfp", "1.0.0+import.13")

    # Mock G11 LLM reviewer to return approved=False so we test SHA-256 cache on repeat + max-round convergence!
    call_counter = {"count": 0}

    def _fake_g11(**kwargs: Any) -> dict[str, Any]:
        call_counter["count"] += 1
        return {
            "reviewer_id": "ontology-auto-review-v1",
            "approved": False,
            "state": "needs_revision",
            "issues": ["EatomizerDisc01: 建议人工评审确认是否与上层设备总类细分粒度一致"],
            "reviewed_codes": ["EatomizerDisc01"],
            "reason": f"第 {call_counter['count']} 轮细粒度粒度建议",
            "latency_s": 0.05,
            "usage": {"prompt_tokens": 100, "completion_tokens": 40},
        }

    monkeypatch.setattr(
        "workbench.extraction.review_bridge.call_independent_auto_review_v1", _fake_g11
    )

    bridge = ExtractionLoopbackBridge(
        workspace_dir=workspace,
        audit_dir=audit_dir,
        baseline_bundle=baseline,
        topic_prompt="喷雾干燥离心雾化部件抽取",
        runtime_llm=RuntimeLlmConfig(
            online=True,
            mode="custom",
            source="test",
            provider_id="test-provider",
            model="test-reviewer",
            base_url="http://127.0.0.1:9",
            api_key="dummy-key",
        ),
        max_llm_review_rounds=2,
    )
    port = bridge.start()
    try:
        assert port not in {8765, 8766, 18765, 18769}
        cli_dst = workspace / "extraction_cli.py"
        shutil.copyfile(SANDBOX_CLI_SRC, cli_dst)

        # 1. Public network outbound must be denied by Seatbelt
        net_res = run_extraction_sandboxed_command(
            "python3 -c \"import urllib.request; urllib.request.urlopen('https://example.com', timeout=3)\"",
            repo_root=repo_root,
            session_dir=workspace,
            bridge_port=port,
            bridge_token=bridge.token,
            data_dir=data_dir,
            corpus_dir=corpus_dir,
            timeout_sec=10.0,
        )
        assert net_res.exit_code != 0

        # 2. Reading data_dir secret must be denied by Seatbelt
        fs_res = run_extraction_sandboxed_command(
            f"cat {secret_file}",
            repo_root=repo_root,
            session_dir=workspace,
            bridge_port=port,
            bridge_token=bridge.token,
            data_dir=data_dir,
            corpus_dir=corpus_dir,
            timeout_sec=10.0,
        )
        assert fs_res.exit_code != 0
        assert "TOP_SECRET_DATA_REPO" not in fs_res.output

        # 3. Unauthenticated loopback call without Bearer token must be rejected with 401
        unauth_res = run_extraction_sandboxed_command(
            f"python3 -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:{port}/review-draft', data=b'{{}}')\"",
            repo_root=repo_root,
            session_dir=workspace,
            bridge_port=port,
            bridge_token=bridge.token,
            data_dir=data_dir,
            corpus_dir=corpus_dir,
            timeout_sec=10.0,
        )
        assert unauth_res.exit_code != 0
        assert "401" in unauth_res.output

        # 4. Prepare parsed source + literature-manifest.json + proposal.json inside workspace
        (workspace / "sources" / "P01.md").write_text(
            "# Spray Paper\n\n## 2.1 Atomization\n\n[¶1] Centrifugal atomizer disc rotates at 18000 rpm to disperse homogenized cathode slurry.\n",
            encoding="utf-8",
        )
        ws_manifest = LiteratureAlignmentManifest(
            domain_id="lfp",
            baseline_version=baseline.version,
            generated_at=datetime.now(timezone.utc).isoformat(),
            summary={"included": 1, "excluded_pending_review": 0, "unaligned": 0, "unreadable_scan": 0},
            entries=[
                LiteratureManifestEntry(
                    source_id="P01",
                    code_number="10.1000/p01",
                    sha256="b" * 64,
                    corpus_rel_path="raw_fetched/P01.xml",
                    kind="research_article",
                    reading_status="已核对全文",
                    title="Spray Paper",
                    doi="10.1000/p01",
                    parsed_rel_path="sources/P01.md",
                    inclusion_status="included",
                )
            ],
        )
        (workspace / "literature-manifest.json").write_text(
            ws_manifest.model_dump_json(indent=2), encoding="utf-8"
        )

        proposal_obj: dict[str, Any] = {
            "analysis": {
                "scope": "喷雾干燥离心雾化核心部件概念补充",
                "competency_questions": ["喷雾干燥工序中由何种部件将浆料分散为微液滴？"],
                "modeling_decisions": ["将离心雾化盘建为制造对象子类，具体转速 18000 rpm 仅作实证原句依据而不建实例类"],
            },
            "additions": {
                "entity_types": [
                    {
                        "code": "EatomizerDisc01",
                        "name": "离心雾化盘",
                        "definition": "喷雾干燥设备中通过高速旋转将均质浆料分散为微米级液滴的雾化执行部件。",
                        "parent": "E167b10abc6",
                        "module": "对象",
                    }
                ],
                "relation_types": [],
                "properties": [],
                "parameter_catalog": [],
            },
            "evidence": [
                {
                    "code": "EatomizerDisc01",
                    "source_id": "P01",
                    "quote": "Centrifugal atomizer disc rotates at 18000 rpm to disperse homogenized cathode slurry.",
                    "modeling_reason": "原文明确给出离心雾化盘分散正极浆料的部件功能定位",
                }
            ],
        }
        (workspace / "proposal.json").write_text(
            json.dumps(proposal_obj, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        # Round 1 -> StructuralGate + G09 + build_bundle pass, G11 returns approved=False -> exit_code 2
        r1 = run_extraction_sandboxed_command(
            "python3 extraction_cli.py review-draft --draft proposal.json",
            repo_root=repo_root,
            session_dir=workspace,
            bridge_port=port,
            bridge_token=bridge.token,
            data_dir=data_dir,
            corpus_dir=corpus_dir,
            timeout_sec=30.0,
        )
        assert r1.exit_code == 2, r1.output
        r1_json = json.loads(r1.output)
        assert r1_json["deterministic_gate"]["passed"] is True
        assert r1_json["overall_approved"] is False
        assert call_counter["count"] == 1

        # Re-run without modifying proposal.json -> hits SHA-256 cache without invoking G11 again
        r1_cached = run_extraction_sandboxed_command(
            "python3 extraction_cli.py review-draft --draft proposal.json",
            repo_root=repo_root,
            session_dir=workspace,
            bridge_port=port,
            bridge_token=bridge.token,
            data_dir=data_dir,
            corpus_dir=corpus_dir,
            timeout_sec=30.0,
        )
        assert r1_cached.exit_code == 2
        assert json.loads(r1_cached.output)["cache_hit"] is True
        assert call_counter["count"] == 1

        # Modify definition -> Round 2 reaches max_llm_review_rounds=2 -> converges advisory items into open_questions!
        proposal_obj["additions"]["entity_types"][0]["definition"] += "（不含具体商用型号）"
        (workspace / "proposal.json").write_text(
            json.dumps(proposal_obj, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        r2 = run_extraction_sandboxed_command(
            "python3 extraction_cli.py review-draft --draft proposal.json",
            repo_root=repo_root,
            session_dir=workspace,
            bridge_port=port,
            bridge_token=bridge.token,
            data_dir=data_dir,
            corpus_dir=corpus_dir,
            timeout_sec=30.0,
        )
        assert r2.exit_code == 0, r2.output
        r2_json = json.loads(r2.output)
        assert r2_json["overall_approved"] is True
        assert r2_json["convergence_mode"] == "advisory_after_max_llm_rounds"
        notes_after = json.loads(
            (workspace / "studio_bundle" / "modeling-notes.json").read_text(encoding="utf-8")
        )
        assert any("G11 独立复核器" in q for q in notes_after["open_questions"])
    finally:
        bridge.stop()


def test_deepseek_gateway_request_extra_configuration(tmp_path: Path) -> None:
    """Gateway-prefixed DeepSeek models must disable thinking mode and configure 16384 max_output_tokens."""
    repo_root = VENDORED_SKILLS_ROOT.parents[3]
    for model_name in ("dp-deepseek-v4.1-flash", "DeepSeek-V4.1-Flash-1017", "deepseek-chat"):
        extra = build_extraction_request_extra(model_name)
        assert extra["thinking"] == {"type": "disabled"}
        agent = _prepare_freehand_extraction_agent(
            repo_root=repo_root,
            session_dir=tmp_path / f"sess_{model_name}",
            trace_dir=tmp_path / f"trace_{model_name}",
            data_dir=tmp_path / "data",
            baseline_bundle=build_empty_baseline_bundle(
                "lfp", "磷酸铁锂", "1.0.0+import.13"
            ),
            allowed_scopes=[{"domain_id": "lfp", "version": "1.0.0+import.13"}],
            corpus_dir=tmp_path / "corpus",
            bridge_port=29999,
            bridge_token="tok",
            runtime_llm=RuntimeLlmConfig(
                online=True,
                mode="custom",
                source="test",
                provider_id="bohrium-dp",
                model=model_name,
                base_url="https://example.invalid/v1",
                api_key="k",
            ),
            request_extra=extra,
        )
        assert agent.cfg["max_output_tokens"] == 16384
        assert agent.cfg["request_extra"]["thinking"] == {"type": "disabled"}
        assert [tool["name"] for tool in agent.tools] == ["bash", GRAPH_TOOL_NAME]
        result = agent.tool_handlers[GRAPH_TOOL_NAME](
            {"description": "检查越权图谱是否被拒绝", "action": "overview", "domain": "steel"},
            1,
        )
        assert "越权查询被拒绝" in result
        assert "[exit 1," in result


def test_background_builder_prompts_include_locked_graph_tool() -> None:
    from workbench.extraction.job_prompts_and_stub import (
        build_cold_start_first_message,
        build_incremental_first_message,
    )

    kwargs = {
        "domain_name": "新合金",
        "baseline_version": "1.0.0",
        "topic": "受控热处理",
        "scope_boundary": "只看通用工艺概念",
        "has_mounted_papers": True,
        "allow_auto_search": False,
    }
    incremental = build_incremental_first_message(**kwargs)
    cold = build_cold_start_first_message(**{**kwargs, "baseline_version": "0.0.0"})
    for prompt in (incremental, cold):
        assert "只读 `ontology_graph`" in prompt
        assert "禁止改查其他领域" in prompt
    assert "空基线 `0.0.0`" in cold
    assert "空数组是正常结果" in cold


def test_builder_graph_tool_reads_only_locked_baseline(tmp_path: Path) -> None:
    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    agent = _prepare_freehand_extraction_agent(
        repo_root=Path(__file__).resolve().parents[2],
        session_dir=tmp_path / "builder_session",
        trace_dir=tmp_path / "builder_trace",
        data_dir=data_dir,
        baseline_bundle=read_release_bundle(data_dir, "lfp", "1.0.0+import.13"),
        allowed_scopes=[{"domain_id": "lfp", "version": "1.0.0+import.13"}],
        corpus_dir=tmp_path / "corpus",
        bridge_port=29999,
        bridge_token="test-token",
        runtime_llm=RuntimeLlmConfig(online=False, mode="offline", source="test"),
        request_extra={},
    )
    result = agent.tool_handlers[GRAPH_TOOL_NAME](
        {"description": "读取当前建模基线概览", "action": "overview"}, 1
    )
    payload = json.loads(result.rsplit("\n[exit ", 1)[0])
    assert [(g["domain_id"], g["version"]) for g in payload["graphs"]] == [
        ("lfp", "1.0.0+import.13")
    ]
    denied = agent.tool_handlers[GRAPH_TOOL_NAME](
        {
            "description": "尝试读取其他发布版本",
            "action": "overview",
            "version": "1.0.0+import.14",
        },
        2,
    )
    assert "越权查询被拒绝" in denied


def test_global_mutex_lock_409_cancel_archival_and_selective_release(tmp_path: Path) -> None:
    """Verify single-instance 409 lock conflict, cancellation lock release, stub incremental &
    cold-start jobs, post-job OA paper archival, and selective release excluded_codes with 422 dangling guard."""
    data_dir, _ = _setup_temp_data_repo(tmp_path)
    corpus_dir = tmp_path / "corpus"
    (corpus_dir / "raw").mkdir(parents=True)

    settings = WorkbenchSettings(
        data_dir=data_dir,
        corpus_dir=corpus_dir,
        materials_dir=tmp_path / "materials",
    )
    app = create_app(settings)
    client = TestClient(app)

    # 1. Online search endpoint works in stub mode
    s_resp = client.post(
        "/api/v1/extraction/search-papers",
        json={"query": "spray drying LFP", "domain_id": "lfp", "limit": 4, "stub_mode": True},
    )
    assert s_resp.status_code == 200, s_resp.text
    cands = s_resp.json()["results"]
    assert len(cands) >= 1

    # 2. Start a delayed stub job -> verify second concurrent start immediately returns 409 Conflict
    start1 = client.post(
        "/api/v1/extraction/jobs",
        json={
            "mode": "incremental",
            "domain_id": "lfp",
            "baseline_version": "1.0.0+import.13",
            "topic": "喷雾干燥雾化与水分检测增量抽取",
            "stub_mode": True,
            "stub_delay_ms": 1400,
            "selected_search_candidates": [cands[0]],
        },
    )
    assert start1.status_code == 201, start1.text
    job1_id = start1.json()["job_id"]

    conflict = client.post(
        "/api/v1/extraction/jobs",
        json={
            "mode": "incremental",
            "domain_id": "lfp",
            "topic": "并发冲突测试任务",
            "stub_mode": True,
        },
    )
    assert conflict.status_code == 409
    conflict_detail = conflict.json()["detail"]
    assert conflict_detail["code"] == "extraction_lock_busy"
    assert conflict_detail["running_job"]["job_id"] == job1_id

    # Cancel job1 -> lock must release cleanly
    cancel_resp = client.post(f"/api/v1/extraction/jobs/{job1_id}/cancel")
    assert cancel_resp.status_code == 200
    j_state: dict[str, Any] = {}
    for _ in range(40):
        j_state = client.get(f"/api/v1/extraction/jobs/{job1_id}").json()
        if j_state["status"] in ("cancelled", "succeeded", "failed"):
            break
        time.sleep(0.05)
    assert j_state["status"] == "cancelled"

    # 3. After cancellation released lock, start fast stub job to completion
    start2 = client.post(
        "/api/v1/extraction/jobs",
        json={
            "mode": "incremental",
            "domain_id": "lfp",
            "baseline_version": "1.0.0+import.13",
            "topic": "喷雾干燥离心雾化与水分检测细分",
            "scope_boundary": "仅抽取通用工艺步骤与检测关联，不含实验具体批次实例",
            "stub_mode": True,
            "stub_delay_ms": 80,
            "selected_search_candidates": [cands[0]],
        },
    )
    assert start2.status_code == 201, start2.text
    job2_id = start2.json()["job_id"]

    job2: dict[str, Any] = {}
    for _ in range(60):
        job2 = client.get(f"/api/v1/extraction/jobs/{job2_id}").json()
        if job2["status"] in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(0.05)
    assert job2["status"] == "succeeded", job2
    draft_id = job2["draft_id"]
    assert draft_id
    assert job2["added_terms_count"] == 4  # 3 entity_types + 1 relation_type in stub

    # Verify post-job OA paper archival: newly cited paper is registered in domain manifest & readable via fulltext API!
    lit_items = client.get("/api/v1/domains/lfp/literature").json()["entries"]
    archived_ids = [
        p["source_id"]
        for p in lit_items
        if p.get("inclusion_status") == "included" and p["source_id"] != "LFPP_1"
    ]
    assert len(archived_ids) >= 1
    ft_arch = client.get(f"/api/v1/domains/lfp/literature/{archived_ids[0]}").json()
    assert ft_arch["blocks"]

    # Verify draft stayed draft_for_audit (HEAD version unchanged until human approves)
    doms = client.get("/api/v1/domains").json()["domains"]
    lfp_dom = next(d for d in doms if (d.get("id") or d.get("domain_id")) == "lfp")
    assert lfp_dom["head_version"] == "1.0.0+import.13"

    # 4. Selective release (`excluded_codes`) dependency guard:
    # Stub draft has ThermalConditioningStage (parent), ControlledAtmosphereStep (child of stage),
    # InterfacialLayerInspection (characterization), and relation evaluatesConditionedStage (source=char, target=stage).
    draft_detail = client.get(f"/api/v1/domains/lfp/drafts/{draft_id}").json()
    assert draft_detail["draft"]["auto_review"] is not None
    added_entities = draft_detail["draft"]["upserts"]["entity_types"]
    added_rels = draft_detail["draft"]["upserts"]["relation_types"]
    assert len(added_entities) == 3
    assert len(added_rels) == 1

    stage_code = next(e["code"] for e in added_entities if e["code"].startswith("ThermalConditioningStage"))
    step_code = next(e["code"] for e in added_entities if e["code"].startswith("ControlledAtmosphereStep"))
    rel_code = added_rels[0]["code"]

    # Excluding stage_code while keeping step_code & rel_code selected MUST fail with 422 listing affected_codes!
    dangling_resp = client.post(
        f"/api/v1/domains/lfp/drafts/{draft_id}/release",
        json={
            "new_version": "1.0.0+import.14",
            "release_notes": "测试剔除父类导致悬空引用拦截",
            "excluded_codes": [stage_code],
        },
    )
    assert dangling_resp.status_code == 422, dangling_resp.text
    dangling_detail = dangling_resp.json()["detail"]
    assert dangling_detail["code"] == "excluded_terms_dependency_conflict"
    assert step_code in dangling_detail["affected_codes"]
    assert rel_code in dangling_detail["affected_codes"]

    # Draft on disk must still be intact (`draft_for_audit`) after rejected 422 attempt
    intact_draft, _, _ = read_draft_artifacts(data_dir, "lfp", draft_id)
    assert intact_draft.status == "draft_for_audit"
    assert len(intact_draft.upserts["entity_types"]) == 3

    # Excluding only leaf step_code succeeds cleanly: stage_code & rel_code are published, step_code is omitted!
    ok_rel = client.post(
        f"/api/v1/domains/lfp/drafts/{draft_id}/release",
        json={
            "new_version": "1.0.0+import.14",
            "release_notes": "核对通过，暂缓子项发布",
            "excluded_codes": [step_code],
        },
    )
    assert ok_rel.status_code == 200, ok_rel.text
    published = read_release_bundle(data_dir, "lfp", "1.0.0+import.14")
    pub_entity_codes = {e.code for e in published.entity_types}
    pub_rel_codes = {r.code for r in published.relation_types}
    assert stage_code in pub_entity_codes
    assert rel_code in pub_rel_codes
    assert step_code not in pub_entity_codes

    # 5. Cold-start new domain end-to-end stub job + release V0.1 -> domain registered with head_version 0.1.0
    cold_start = client.post(
        "/api/v1/extraction/jobs",
        json={
            "mode": "cold_start",
            "domain_id": "sodium_cathode",
            "domain_name": "钠离子正极材料",
            "topic": "层状氧化物正极固相合成与残碱表征 V0.1",
            "stub_mode": True,
            "stub_delay_ms": 60,
        },
    )
    assert cold_start.status_code == 201, cold_start.text
    cold_job_id = cold_start.json()["job_id"]
    cold_job: dict[str, Any] = {}
    for _ in range(60):
        cold_job = client.get(f"/api/v1/extraction/jobs/{cold_job_id}").json()
        if cold_job["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.05)
    assert cold_job["status"] == "succeeded", cold_job

    # Before owner approval: cold-start domain MUST NOT leak into public /domains or releases/0.0.0,
    # and incremental extraction against 0.0.0 MUST be rejected!
    doms_before = client.get("/api/v1/domains").json()["domains"]
    assert all((d.get("id") or d.get("domain_id")) != "sodium_cathode" for d in doms_before)
    assert not (data_dir / "domains" / "sodium_cathode" / "releases" / "0.0.0").exists()
    premature_inc = client.post(
        "/api/v1/extraction/jobs",
        json={
            "mode": "incremental",
            "domain_id": "sodium_cathode",
            "topic": "未上架冷启动域误发增量抽取",
            "stub_mode": True,
        },
    )
    assert premature_inc.status_code == 422

    cold_rel = client.post(
        f"/api/v1/domains/sodium_cathode/drafts/{cold_job['draft_id']}/release",
        json={
            "new_version": "0.1.0",
            "release_notes": "钠离子正极 V0.1 首发上架",
            "excluded_codes": [],
        },
    )
    assert cold_rel.status_code == 200, cold_rel.text
    doms_after = client.get("/api/v1/domains").json()["domains"]
    na_dom = next(d for d in doms_after if (d.get("id") or d.get("domain_id")) == "sodium_cathode")
    assert na_dom["head_version"] == "0.1.0"
    assert na_dom["versions"] == ["0.1.0"]


def test_review_security_and_spec_regressions(tmp_path: Path) -> None:
    """Regression tests for Standards B-1/I-1/I-3/N-2 and Spec F1/F7:
    symlink escape blocked across session_dir, JATS XML excluded-DOI blocked without form doi,
    invalid arXiv ID rejected, and stale extraction.lock cleaned up."""
    from workbench.extraction.job_manager import extraction_job_manager
    from workbench.extraction.review_bridge import evaluate_and_review_draft
    from workbench.governance.store import write_literature_manifest

    data_dir, _ = _setup_temp_data_repo(tmp_path)
    corpus_dir = tmp_path / "corpus"
    (corpus_dir / "raw").mkdir(parents=True)

    # Register an excluded_pending_review paper in lfp literature-manifest.json
    excl_manifest = LiteratureAlignmentManifest(
        domain_id="lfp",
        baseline_version="1.0.0+import.13",
        generated_at=datetime.now(timezone.utc).isoformat(),
        summary={"included": 0, "excluded_pending_review": 1, "unaligned": 0, "unreadable_scan": 0},
        entries=[
            LiteratureManifestEntry(
                source_id="LFPP_EXCL_99",
                code_number="10.1000/excluded-secret-doi",
                doi="10.1000/excluded-secret-doi",
                sha256="f" * 64,
                corpus_rel_path="raw/08/excluded.pdf",
                kind="research_article",
                reading_status="候选排除待复核",
                title="Excluded Paper",
                inclusion_status="excluded_pending_review",
                exclusion_reason="历史候选排除待复核",
            )
        ],
    )
    write_literature_manifest(data_dir, "lfp", excl_manifest)

    settings = WorkbenchSettings(
        data_dir=data_dir,
        corpus_dir=corpus_dir,
        materials_dir=tmp_path / "materials",
    )
    client = TestClient(create_app(settings))

    # 1. Uploading JATS XML with excluded DOI embedded in XML (no form `doi`) MUST be rejected (422) & unlinked
    excl_xml = SAMPLE_JATS_XML.replace(
        "10.1000/unit-test-spray-2026", "10.1000/excluded-secret-doi"
    ).encode("utf-8")
    excl_up = client.post(
        "/api/v1/domains/lfp/literature/upload",
        files={"file": ("sneaky_excluded.xml", excl_xml, "application/xml")},
    )
    assert excl_up.status_code == 422
    uploaded_files = list((corpus_dir / "uploaded").rglob("*")) if (corpus_dir / "uploaded").exists() else []
    assert [p for p in uploaded_files if p.is_file()] == []

    # 2. Online fetch_academic_fulltext must immediately refuse excluded DOI without network call
    ws_excl = tmp_path / "ws_excl"
    ws_excl.mkdir()
    fetch_excl = fetch_academic_fulltext(
        workspace_dir=ws_excl,
        domain_id="lfp",
        baseline_version="1.0.0+import.13",
        doi="10.1000/excluded-secret-doi",
        domain_manifest=excl_manifest,
    )
    assert fetch_excl["ok"] is False
    assert fetch_excl["stop_reason"] == "excluded_in_domain_manifest"

    # 3. Invalid arXiv ID traversal rejected with ValueError
    with pytest.raises(ValueError):
        fetch_academic_fulltext(
            workspace_dir=ws_excl,
            domain_id="lfp",
            baseline_version="1.0.0+import.13",
            arxiv_id="../../etc/passwd",
        )

    # 4. Symlink inside sandbox workspace (`domain-rules.txt` -> host secret) MUST be rejected & never read!
    host_secret = tmp_path / "host_api_keys.json"
    host_secret.write_text('{"api_key": "sk-SUPER-SECRET-DO-NOT-LEAK"}', encoding="utf-8")
    ws_sym = tmp_path / "ws_symlink"
    vault_sym = tmp_path / "vault_symlink"
    (vault_sym / "sources").mkdir(parents=True)
    ws_sym.mkdir(parents=True)
    (vault_sym / "sources" / "P01.md").write_text(
        "# Test\n\n[¶1] Centrifugal atomization disperses homogenized precursor slurry.\n",
        encoding="utf-8",
    )
    (vault_sym / "literature-manifest.json").write_text(
        LiteratureAlignmentManifest(
            domain_id="lfp",
            baseline_version="1.0.0+import.13",
            generated_at=datetime.now(timezone.utc).isoformat(),
            summary={"included": 1, "excluded_pending_review": 0, "unaligned": 0, "unreadable_scan": 0},
            entries=[
                LiteratureManifestEntry(
                    source_id="P01",
                    code_number="P01",
                    sha256="c" * 64,
                    corpus_rel_path="raw_fetched/P01.xml",
                    parsed_rel_path="sources/P01.md",
                    kind="research_article",
                    reading_status="ok",
                    title="Test",
                    inclusion_status="included",
                )
            ],
        ).model_dump_json(indent=2),
        encoding="utf-8",
    )
    (ws_sym / "proposal.json").write_text(
        json.dumps(
            {
                "analysis": {
                    "scope": "test",
                    "competency_questions": ["CQ1"],
                    "modeling_decisions": ["D1"],
                },
                "additions": {
                    "entity_types": [
                        {
                            "code": "EtestSym01",
                            "name": "雾化测试步骤",
                            "definition": "测试符号链接防护。",
                            "parent": "E167b10abc6",
                            "module": "对象",
                        }
                    ]
                },
                "evidence": [
                    {
                        "code": "EtestSym01",
                        "source_id": "P01",
                        "quote": "Centrifugal atomization disperses homogenized precursor slurry.",
                        "modeling_reason": "test",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    # Plant symlink domain-rules.txt -> host_secret
    (ws_sym / "domain-rules.txt").symlink_to(host_secret)
    baseline = read_release_bundle(data_dir, "lfp", "1.0.0+import.13")
    sym_res = evaluate_and_review_draft(
        workspace_dir=ws_sym,
        vault_dir=vault_sym,
        draft_rel_path="proposal.json",
        baseline_bundle=baseline,
        topic_prompt="test",
        runtime_llm=RuntimeLlmConfig(online=False, mode="offline", source="test"),
        run_llm_review=False,
    )
    assert sym_res["ok"] is False
    assert "sk-SUPER-SECRET-DO-NOT-LEAK" not in json.dumps(sym_res, ensure_ascii=False)
    assert not (ws_sym / "studio_bundle").exists()

    # 5. Stale `.workbench/extraction.lock` without active OS flock is cleaned up automatically
    stale_lock = data_dir / ".workbench" / "extraction.lock"
    stale_lock.parent.mkdir(parents=True, exist_ok=True)
    stale_lock.write_text('{"job_id": "ext-dead-proc", "domain_id": "lfp"}', encoding="utf-8")
    assert extraction_job_manager.get_active_job_summary(data_dir) is None
    assert not stale_lock.exists()

