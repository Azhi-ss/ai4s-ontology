"""Tests for Pure-Knowledge QA Harness: CATALOG.md, citations.json <100ms verify, bare page match, <150KB windowed reader, and controlled Web Search bridge + SSRF defense."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import platform
import time

from fastapi.testclient import TestClient
import pytest

from workbench.config import WorkbenchSettings
from workbench.governance.store import write_literature_manifest
from workbench.main import create_app
from workbench.meta_schema.models import (
    EntityType,
    EvidenceAnchor,
    LiteratureAlignmentManifest,
    LiteratureManifestEntry,
)
from workbench.meta_schema.verbatim_matcher import (
    locate_quote_in_document,
    parse_structured_markdown,
)
from workbench.qa_engine.catalog_builder import build_session_catalog_markdown
from workbench.qa_engine.citation_verifier import (
    reset_session_citations_file,
    verify_turn_citations_json,
)
from workbench.qa_engine.freehand_adapter import prepare_freehand_agent, stream_freehand_agent_chat
from workbench.qa_engine.literature_reader import (
    _build_structured_blocks_and_toc,
    _match_location_to_block_index,
    extract_pdf_page_from_location,
)
from workbench.qa_engine.llm_config import RuntimeLlmConfig
from workbench.qa_engine.sandbox import detect_sandbox_status
from workbench.qa_engine.sessions import create_session, get_session_dir
from workbench.qa_engine.web_search_bridge import (
    QaSearchLoopbackBridge,
    SSRFBlockedError,
    validate_public_http_url_and_dns,
)

from test_fulltext_qa import _MINIMAL_PDF_BYTES, _seed_corpus_and_manifests
from test_qa_graph_scope import _parse_sse


def test_bare_and_range_page_matching_zero_sciencedirect_header_bug() -> None:
    """Verify bare page '2', multi-page '4; 5', '27; 28; 29', '9-12', and '[p. 53]' never hit Page 1 ¶2."""
    md = (
        "# Industrial Steelmaking Paper\n\n"
        "## 物理第1页\n\n"
        "[¶1] Journal of Materials Processing\n\n"
        "[¶2] Contents lists available at ScienceDirect\n\n"
        "## 物理第2页\n\n"
        "[¶1] 2\n\n"
        "[¶2] Hot metal desulfurization and BOF decarburization kinetics govern phosphorus partition.\n\n"
        "## 物理第4页\n\n"
        "[¶1] Secondary refining in LF and RH vacuum degasser removes dissolved hydrogen below 1.5 ppm.\n\n"
        "## 物理第5页\n\n"
        "[¶1] Continuous casting slab surface temperature profile.\n"
    )
    doc = parse_structured_markdown(md, source_id="E01")
    blocks, _toc, max_page = _build_structured_blocks_and_toc(doc)
    assert max_page == 5

    assert extract_pdf_page_from_location("2") == 2
    assert extract_pdf_page_from_location("4; 5") == 4
    assert extract_pdf_page_from_location("27; 28; 29") == 27
    assert extract_pdf_page_from_location("9-12") == 9
    assert extract_pdf_page_from_location("[p. 53]") == 53
    assert extract_pdf_page_from_location("物理77—78页") == 77
    assert extract_pdf_page_from_location("2.1 LFP preparation ¶2") is None

    idx_p2 = _match_location_to_block_index(blocks, "2")
    assert idx_p2 is not None
    assert blocks[idx_p2]["pdf_page"] == 2
    assert "Contents lists available at ScienceDirect" not in blocks[idx_p2]["text"]
    assert "BOF decarburization" in blocks[idx_p2]["text"]

    idx_p45 = _match_location_to_block_index(blocks, "4; 5")
    assert idx_p45 is not None
    assert blocks[idx_p45]["pdf_page"] == 4
    assert "LF and RH vacuum degasser" in blocks[idx_p45]["text"]

    # Unfound bare page 99 must return None, NEVER fall back to Page 1!
    assert _match_location_to_block_index(blocks, "99") is None


def test_pdf_white_bullet_celsius_and_chemical_subscript_verbatim_matching() -> None:
    """Verify `<1200 ◦ C` (U+25E6) and `Na2 O` match standard `<1200 °C` / `<1200 ◦C` / `Na2O` quotes."""
    md = (
        "# Mold Flux Study\n\n"
        "## 物理第1页\n\n"
        "[¶9] The results demonstrate that mold fluxes possess a narrow melting temperature range, "
        "low melting point (<1200 ◦ C), and low viscosity (<0.1 Pa·s), while boosting Na2 O content "
        "achieves high critical cooling rate (>50 ◦ C/s).\n"
    )
    doc = parse_structured_markdown(md, source_id="A14")
    for q in (
        "narrow melting temperature range, low melting point (<1200 ◦C), and low viscosity (<0.1 Pa·s)",
        "narrow melting temperature range, low melting point (<1200 °C), and low viscosity (<0.1 Pa·s)",
        "boosting Na2O content achieves high critical cooling rate (>50 °C/s)",
    ):
        vm = locate_quote_in_document(doc, q)
        assert vm is not None, f"Expected verbatim match for: {q}"
        assert vm.location == "物理第1页 ¶9"


def test_catalog_md_excludes_meta_modeling_terms_and_camel_case_codes(tmp_path: Path) -> None:
    """Verify `CATALOG.md` strips `EvidenceFragment`, `Document`, `QuantityRecord`, `domain-rules.txt`, and CamelCase codes."""
    data_dir, _ = _seed_corpus_and_manifests(tmp_path)
    # Inject EvidenceFragment & Document into steel bundle to verify filtering
    bpath = data_dir / "domains" / "steel" / "releases" / "0.4" / "bundle.json"
    raw_b = json.loads(bpath.read_text(encoding="utf-8"))
    raw_b["entity_types"].extend(
        [
            EntityType(
                code="EvidenceFragment",
                name="证据片段",
                definition="用于本体溯源建模的证据片段节点。",
                iri="urn:kg:steel:EvidenceFragment",
                module="来源与知识",
                source_note="E10",
                evidence=[EvidenceAnchor(source_id="E10", location="2", quote="summary")],
            ).model_dump(mode="json"),
            EntityType(
                code="Document",
                name="来源文档",
                definition="承载证据片段的文档元模型类。",
                iri="urn:kg:steel:Document",
                module="来源与知识",
                source_note="E10",
                evidence=[EvidenceAnchor(source_id="E10", location="2", quote="summary")],
            ).model_dump(mode="json"),
        ]
    )
    bpath.write_text(json.dumps(raw_b, ensure_ascii=False, indent=2), encoding="utf-8")

    catalog = build_session_catalog_markdown(
        data_dir,
        [{"domain_id": "steel", "version": "0.4", "display_name": "钢铁"}],
    )
    assert "E10" in catalog
    assert "材料批次" in catalog
    assert "EvidenceFragment" not in catalog
    assert "证据片段" not in catalog
    assert "来源文档" not in catalog
    assert "MaterialBatch" not in catalog
    assert "domain-rules.txt" not in catalog


def test_citations_json_sub100ms_verification_honesty_and_fake_url_rejection(
    tmp_path: Path,
) -> None:
    """Verify `<100ms` deterministic verification of `citations.json`, honest `source_summary`, turn reset, and fake URL rejection."""
    data_dir, corpus_dir = _seed_corpus_and_manifests(tmp_path)
    # Add Page 1 ScienceDirect header + Page 2 real metallurgy content to E10.md
    (data_dir / "domains" / "steel" / "parsed" / "E10.md").write_text(
        "# 钢铁工艺研究\n\n"
        "## 物理第1页\n\n"
        "[¶1] Journal Header\n\n"
        "[¶2] Contents lists available at ScienceDirect\n\n"
        "## 物理第2页\n\n"
        "[¶1] Hot metal pretreatment removes sulfur prior to BOF refining (<1200 ◦ C).\n\n"
        "## 物理第4页\n\n"
        "[¶2] A MaterialBatch tracks steel heat lot traceability across BOF, LF refining, and continuous casting.\n",
        encoding="utf-8",
    )

    scopes = [{"domain_id": "steel", "version": "0.4"}]
    sess = create_session(data_dir, scopes=scopes)
    sdir = get_session_dir(data_dir, sess["session_id"])

    recorded_web = {
        "https://doi.org/10.1007/s11665-018-3259-0": {
            "url": "https://doi.org/10.1007/s11665-018-3259-0",
            "title": "Effect of Al-Si Coating on 22MnB5 Hot Stamping",
            "snippet": "Al-10wt%Si coating prevents oxidation during austenitization at 920 °C.",
            "source_label": "Journal of Materials Engineering and Performance · 2018",
            "doi": "10.1007/s11665-018-3259-0",
        }
    }

    (sdir / "citations.json").write_text(
        json.dumps(
            [
                # 1. Exact/projected verbatim quote with `<1200 °C` matching `<1200 ◦ C`
                {
                    "ref": 1,
                    "source_type": "library",
                    "domain_id": "steel",
                    "source_id": "E10",
                    "location": "2",
                    "quote": "Hot metal pretreatment removes sulfur prior to BOF refining (<1200 °C).",
                },
                # 2. Bare page "2" summary without verbatim quote -> MUST be source_summary on page 2, NEVER ScienceDirect!
                {
                    "ref": 2,
                    "source_type": "library",
                    "domain_id": "steel",
                    "source_id": "E10",
                    "location": "2",
                    "quote": "",
                    "summary": "铁水预处理在入转炉前完成脱硫控制。",
                },
                # 3. Unselected domain `alu` -> MUST be rejected!
                {
                    "ref": 3,
                    "source_type": "library",
                    "domain_id": "alu",
                    "source_id": "AL_01",
                    "location": "4.2",
                },
                # 4. Bridge-verified real external URL -> accepted as `source_type="web"`
                {
                    "ref": 4,
                    "source_type": "web",
                    "title": "Effect of Al-Si Coating on 22MnB5 Hot Stamping",
                    "url": "https://doi.org/10.1007/s11665-018-3259-0",
                    "snippet": "Al-10wt%Si coating prevents oxidation.",
                },
                # 5. Hallucinated fake URL never returned by bridge -> MUST be rejected!
                {
                    "ref": 5,
                    "source_type": "web",
                    "title": "Hallucinated Paper",
                    "url": "https://fake-journal.example.com/10.9999/never-searched",
                    "snippet": "Fake snippet",
                },
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    t0 = time.monotonic()
    verified = verify_turn_citations_json(
        data_dir=data_dir,
        session_dir=sdir,
        answer_text="铁水预处理脱硫 [1][2]，热冲压镀层见 [4]。",
        scopes=scopes,
        corpus_dir=corpus_dir,
        web_search_enabled=True,
        recorded_web_urls=recorded_web,
    )
    elapsed_ms = (time.monotonic() - t0) * 1000.0
    assert elapsed_ms < 100.0, f"Expected <100ms verification, took {elapsed_ms:.2f}ms"

    assert [c["ref"] for c in verified] == [1, 2, 4]
    assert verified[0]["quote_kind"] == "verbatim_quote"
    assert verified[0]["pdf_page"] == 2
    assert "<1200 ◦ C" in verified[0]["quote"]

    assert verified[1]["quote_kind"] == "source_summary"
    assert verified[1]["pdf_page"] == 2
    assert "ScienceDirect" not in (verified[1]["quote"] or "")
    assert verified[1]["quote"] == "铁水预处理在入转炉前完成脱硫控制。"

    assert verified[2]["source_type"] == "web"
    assert verified[2]["url"] == "https://doi.org/10.1007/s11665-018-3259-0"

    # When web_search_enabled=False, web citations are strictly rejected
    verified_offline = verify_turn_citations_json(
        data_dir=data_dir,
        session_dir=sdir,
        answer_text="仅馆藏 [1][2]。",
        scopes=scopes,
        corpus_dir=corpus_dir,
        web_search_enabled=False,
        recorded_web_urls=recorded_web,
    )
    assert all(c["source_type"] == "library" for c in verified_offline)

    # Reset clears previous turn's citations.json so next turn cannot bleed stale cards
    reset_session_citations_file(sdir)
    assert not (sdir / "citations.json").exists()


def test_windowed_literature_reader_api_under_150kb_on_10000_block_handbook(
    tmp_path: Path,
) -> None:
    """Verify `GET /api/v1/domains/{domain}/literature/{source_id}` stays < 150 KB even on a 10,000-block BREF handbook."""
    data_dir, corpus_dir = _seed_corpus_and_manifests(tmp_path)
    big_pdf = corpus_dir / "raw" / "steel" / "BIG_BREF.pdf"
    big_pdf.write_bytes(_MINIMAL_PDF_BYTES)

    # Generate an 850-page, 10,200-paragraph synthetic BREF handbook (~3.8 MB raw markdown)
    chunks = ["# Best Available Techniques Reference Document for Iron and Steel Production\n"]
    para_counter = 0
    for page_no in range(1, 851):
        chunks.append(f"\n## 物理第{page_no}页\n")
        for local_p in range(1, 13):
            para_counter += 1
            chunks.append(
                f"\n[¶{local_p}] Page {page_no} paragraph {local_p} (global #{para_counter}): "
                "Continuous reheating furnace slab temperature homogenization, descaling water pressure, "
                "and roughing mill reduction schedule parameters for hot strip rolling.\n"
            )
    big_md_path = data_dir / "domains" / "steel" / "parsed" / "BIG_BREF.md"
    big_md_path.write_text("".join(chunks), encoding="utf-8")

    mf_path = data_dir / "domains" / "steel" / "literature-manifest.json"
    mf = LiteratureAlignmentManifest.model_validate_json(mf_path.read_text(encoding="utf-8"))
    mf.entries.append(
        LiteratureManifestEntry(
            source_id="BIG_BREF",
            code_number="BREF-2012",
            doi=None,
            inclusion_status="included",
            sha256=hashlib.sha256(big_pdf.read_bytes()).hexdigest(),
            corpus_rel_path="raw/steel/BIG_BREF.pdf",
            pdf_rel_path=None,
            parsed_rel_path="domains/steel/parsed/BIG_BREF.md",
            title="Iron and Steel Production BREF Handbook (850 Pages)",
            kind="handbook",
            reading_status="已入库",
            readable=True,
        )
    )
    write_literature_manifest(data_dir, "steel", mf)

    client = TestClient(create_app(WorkbenchSettings(data_dir=data_dir, corpus_dir=corpus_dir)))

    # Request page 53 ¶4 (same pattern that previously downloaded 4.26 MB!)
    resp = client.get(
        "/api/v1/domains/steel/literature/BIG_BREF",
        params={"location": "物理第53页 ¶4"},
    )
    assert resp.status_code == 200
    payload_bytes = len(resp.content)
    assert payload_bytes < 150 * 1024, f"Expected < 150 KB response, got {payload_bytes} B"

    body = resp.json()
    assert body["total_blocks"] == 10200
    assert body["target_pdf_page"] == 53
    assert body["matched_location"] == "物理第53页 ¶4"
    assert body["returned_blocks"] == 81
    assert body["has_prev"] is True
    assert body["has_next"] is True
    assert len(body["toc"]) <= 100
    assert "sections" not in body
    target_blocks = [b for b in body["blocks"] if b.get("is_target")]
    assert len(target_blocks) == 1
    assert target_blocks[0]["pdf_page"] == 53
    assert target_blocks[0]["para_no"] == 4

    # Test offset/limit pagination for loading next blocks
    next_resp = client.get(
        "/api/v1/domains/steel/literature/BIG_BREF",
        params={"offset": body["window_end"], "limit": 40},
    )
    assert next_resp.status_code == 200
    next_body = next_resp.json()
    assert next_body["window_start"] == body["window_end"]
    assert next_body["returned_blocks"] == 40


def test_ssrf_defense_and_controlled_web_search_loopback_bridge(tmp_path: Path) -> None:
    """Verify SSRF DNS/IP blocking + Seatbelt `$TMPDIR` writable + loopback bridge ON vs OFF."""
    for forbidden_url in (
        "http://127.0.0.1:8765/api/v1/context",
        "http://localhost:8765/api/v1/context",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/internal",
        "http://192.168.1.1/admin",
        "http://100.64.0.1/tailnet",
        "http://[::1]/secret",
        "file:///etc/passwd",
        "https://example.com:8765/non-standard-port",
    ):
        with pytest.raises(SSRFBlockedError):
            validate_public_http_url_and_dns(forbidden_url)

    data_dir, _ = _seed_corpus_and_manifests(tmp_path)
    repo_root = Path(__file__).resolve().parents[2]
    status = detect_sandbox_status()
    if platform.system().lower() == "darwin":
        assert status.available and status.backend == "seatbelt"
    if not status.available:
        pytest.skip("Seatbelt unavailable")

    scopes = [{"domain_id": "steel", "version": "0.4", "display_name": "钢铁"}]
    runtime_llm = RuntimeLlmConfig(online=False, mode="offline", source="test", model="offline")

    # 1. With bridge ON (stub_mode=True): `$TMPDIR` works, CATALOG.md is read-only, qa_search.py works via loopback, direct public net is blocked
    bridge = QaSearchLoopbackBridge(enabled=True, stub_mode=True)
    port = bridge.start()
    try:
        sess_on = create_session(data_dir, scopes=[{"domain_id": "steel", "version": "0.4"}])
        sdir_on = get_session_dir(data_dir, sess_on["session_id"])
        agent_on = prepare_freehand_agent(
            data_dir=data_dir,
            repo_root=repo_root,
            session_dir=sdir_on,
            runtime_llm=runtime_llm,
            allowed_scopes=scopes,
            bridge_port=port,
            bridge_token=bridge.token,
            bridge_socket_path=bridge.socket_path,
        )
        ok_tmp = agent_on.tool_bash(
            {"command": 'echo "tmp-ok" > "$TMPDIR/probe.txt" && cat "$TMPDIR/probe.txt"'}, 1
        )
        assert "[exit 0," in ok_tmp and "tmp-ok" in ok_tmp

        ro_cat = agent_on.tool_bash({"command": "echo tamper >> CATALOG.md"}, 2)
        assert "[exit 0," not in ro_cat

        ok_search = agent_on.tool_bash(
            {"command": 'python3 qa_search.py search "22MnB5 Al-Si coating" --limit 3'}, 3
        )
        assert "[exit 0," in ok_search
        assert "academic_results" in ok_search
        assert len(bridge.recorded_urls) >= 2

        ssrf_fetch = agent_on.tool_bash(
            {"command": 'python3 qa_search.py fetch "http://127.0.0.1:8765/api/v1/context"'}, 4
        )
        assert "[exit 0," not in ssrf_fetch
        assert "SSRF" in ssrf_fetch or "HTTP 403" in ssrf_fetch
    finally:
        bridge.stop()

    # 2. With web_search_enabled=False (no bridge): qa_search.py exits non-zero immediately
    sess_off = create_session(
        data_dir,
        scopes=[{"domain_id": "steel", "version": "0.4"}],
        web_search_enabled=False,
    )
    sdir_off = get_session_dir(data_dir, sess_off["session_id"])
    agent_off = prepare_freehand_agent(
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=sdir_off,
        runtime_llm=runtime_llm,
        allowed_scopes=scopes,
    )
    off_search = agent_off.tool_bash(
        {"command": 'python3 qa_search.py search "22MnB5 Al-Si coating"'}, 1
    )
    assert "[exit 0," not in off_search
    assert "未开启联网补充" in off_search

    # 3. End-to-end stream_freehand_agent_chat offline comparison: web_search_enabled=False vs True on unindexed topic
    frames_off = list(
        stream_freehand_agent_chat(
            data_dir=data_dir,
            repo_root=repo_root,
            scopes=scopes,
            messages=[{"role": "user", "content": "22MnB5 热冲压铝硅镀层厚度标准是多少？"}],
            runtime_llm=runtime_llm,
            web_search_enabled=False,
        )
    )
    ev_off = _parse_sse("".join(frames_off))
    cites_off = next(p for k, p in ev_off if k == "citations")["citations"]
    done_off = next(p for k, p in ev_off if k == "done")
    assert cites_off == []
    assert done_off["refused"] is True
    assert done_off["web_search_enabled"] is False

    frames_on = list(
        stream_freehand_agent_chat(
            data_dir=data_dir,
            repo_root=repo_root,
            scopes=scopes,
            messages=[{"role": "user", "content": "22MnB5 热冲压铝硅镀层厚度标准是多少？"}],
            runtime_llm=runtime_llm,
            web_search_enabled=True,
        )
    )
    ev_on = _parse_sse("".join(frames_on))
    cites_on = next(p for k, p in ev_on if k == "citations")["citations"]
    done_on = next(p for k, p in ev_on if k == "done")
    assert len(cites_on) >= 1
    assert all(c["source_type"] == "web" for c in cites_on)
    assert done_on["refused"] is False
    assert done_on["web_search_enabled"] is True


def test_review_regressions_cjk_sanitize_multipage_and_stub_ssrf() -> None:
    """Regression coverage for CJK-adjacent CamelCase stripping, figure-page range fallback, and stub SSRF."""
    from workbench.qa_engine.catalog_builder import _clean_business_definition
    from workbench.qa_engine.freehand_adapter import build_domain_context_block
    from workbench.qa_engine.web_search_bridge import fetch_public_url_text

    # 1. CJK-adjacent CamelCase/meta tokens are stripped cleanly
    cleaned = _clean_business_definition("追踪MaterialBatch的EvidenceFragment（TBox规范）与热轧板形控制")
    assert "MaterialBatch" not in cleaned
    assert "EvidenceFragment" not in cleaned
    assert "TBox" not in cleaned
    assert "热轧板形控制" in cleaned

    # 2. First-turn <context> block stays concise (~30-45 non-empty lines) and documents qa_search.py & rich media conventions
    ctx_off = build_domain_context_block("steel", "钢铁", "0.4", web_search_enabled=False)
    ctx_lines = [ln for ln in ctx_off.strip().splitlines() if ln.strip()]
    assert 28 <= len(ctx_lines) <= 45
    assert "qa_search.py search" in ctx_off
    assert "qa-flow" in ctx_off
    assert "qa-chart" in ctx_off

    # 3. Multi-page "4; 5" falls back to page 5 when page 4 is figure-only; "Page 4" never matches "Page 40"
    doc = parse_structured_markdown(
        "## 物理第1页\nContents lists available at ScienceDirect\n\n"
        "## 物理第5页\nActual slab reheating furnace thermal balance equation.\n\n"
        "## 物理第40页\nPage 40 rolling mill cooling table.\n",
        source_id="TEST_DOC",
    )
    blocks, _, _ = _build_structured_blocks_and_toc(doc)
    idx_45 = _match_location_to_block_index(blocks, "4; 5")
    assert idx_45 is not None and blocks[idx_45]["pdf_page"] == 5
    assert _match_location_to_block_index(blocks, "Page 4") is None

    # 4. stub_mode=True enforces full non-DNS SSRF checks (RFC1918 172.16/12, CGNAT, 0.0.0.0, non-80/443 port)
    for bad_stub_url in (
        "http://172.16.0.1/admin",
        "http://100.64.0.1/internal",
        "http://0.0.0.0/",
        "https://[::ffff:127.0.0.1]/",
        "http://service.local/api",
        "http://example.com:8080/secret",
    ):
        with pytest.raises(SSRFBlockedError):
            fetch_public_url_text(bad_stub_url, stub_mode=True)
