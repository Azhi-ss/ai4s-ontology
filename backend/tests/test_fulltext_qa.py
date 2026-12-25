"""Comprehensive tests for Phase-2 Fulltext Paper QA: sandbox/CLI isolation, TOC/paragraph reading, quote honesty, and PDF preview security."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from workbench.config import WorkbenchSettings
from workbench.governance.store import write_evidence_annotations, write_literature_manifest
from workbench.main import create_app
from workbench.meta_schema.models import (
    LiteratureAlignmentManifest,
    LiteratureManifestEntry,
    UnalignedSourceEntry,
)
from workbench.qa_engine.freehand_adapter import (
    VENDORED_PROMPT_PATH,
    prepare_freehand_agent,
    stream_freehand_agent_chat,
)
from workbench.qa_engine.graph_tool import OntologyGraphExecutor
from workbench.qa_engine.llm_config import RuntimeLlmConfig
from workbench.qa_engine.offline_bash import enforce_scope_allowed, extract_turn_citations
from workbench.qa_engine.sandbox import detect_sandbox_status
from workbench.qa_engine.sessions import create_session, get_session_dir, lock_session_scope

from test_qa_graph_scope import _parse_sse, _setup_multi_domain_repo

_MINIMAL_PDF_BYTES = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _seed_corpus_and_manifests(tmp_path: Path) -> tuple[Path, Path]:
    """Create a multi-domain data repo paired with a realistic synthetic corpus_dir."""
    data_dir = _setup_multi_domain_repo(tmp_path)
    corpus_dir = tmp_path / "paper_corpus"
    corpus_dir.mkdir(parents=True, exist_ok=True)

    # 1. LFP corpus files: XML+PDF, XML-only, unreadable scan PDF, and excluded_pending_review XML/PDF
    lfp_xml_1 = corpus_dir / "raw" / "lfp" / "LFPP_1.xml"
    lfp_pdf_1 = corpus_dir / "raw" / "lfp" / "LFPP_1.pdf"
    lfp_xml_only = corpus_dir / "raw" / "lfp" / "LFPP_XML_ONLY.xml"
    lfp_scan_pdf = corpus_dir / "raw" / "lfp" / "LFPP_SCAN.pdf"
    lfp_excl_pdf = corpus_dir / "raw" / "lfp" / "LFPP_EXCL_99.pdf"
    for p in (lfp_xml_1, lfp_pdf_1, lfp_xml_only, lfp_scan_pdf, lfp_excl_pdf):
        p.parent.mkdir(parents=True, exist_ok=True)

    lfp_xml_1.write_text("<article>LFPP_1</article>", encoding="utf-8")
    lfp_pdf_1.write_bytes(_MINIMAL_PDF_BYTES)
    lfp_xml_only.write_text("<article>XML_ONLY</article>", encoding="utf-8")
    lfp_scan_pdf.write_bytes(_MINIMAL_PDF_BYTES)
    lfp_excl_pdf.write_bytes(b"%PDF-1.4\n%EXCLUDED_SECRET_CORPUS_PDF\n%%EOF\n")

    lfp_parsed_dir = data_dir / "domains" / "lfp" / "parsed"
    lfp_parsed_dir.mkdir(parents=True, exist_ok=True)
    (lfp_parsed_dir / "LFPP_1.md").write_text(
        "# Spray Drying Synthesis of LiFePO4/C\n\n"
        "## Abstract\n\n"
        "[¶1] Carbothermal reduction combined with spray drying produces uniform spherical LiFePO4/C granules.\n\n"
        "## 2.1 LFP preparation\n\n"
        "[¶1] The mixed precursor slurry was pumped at 24 rpm and spray dried at an inlet temperature of 200 °C to obtain spherical precursor granules.\n\n"
        "[¶2] Subsequently, the spray-dried precursor was calcined at 750 °C for 8 h under flowing Ar atmosphere.\n\n"
        "[Table 1] Process parameters | Inlet 200 °C | Outlet 95 °C | Calcination 750 °C\n",
        encoding="utf-8",
    )
    (lfp_parsed_dir / "LFPP_XML_ONLY.md").write_text(
        "# Pure JATS XML Study on LFP Moisture Control\n\n"
        "## Methods\n\n"
        "[¶1] Residual moisture of cathode powder was determined by Karl Fischer coulometric titration at 150 °C.\n",
        encoding="utf-8",
    )

    lfp_manifest = LiteratureAlignmentManifest(
        domain_id="lfp",
        baseline_version="1.0.0+import.13",
        generated_at="2026-12-10T00:00:00+00:00",
        summary={"included": 3, "excluded_pending_review": 1, "unaligned": 1, "unreadable_scan": 1},
        entries=[
            LiteratureManifestEntry(
                source_id="LFPP_1",
                code_number="PMC100001",
                doi="10.3390/esa3030014",
                inclusion_status="included",
                sha256=_sha256_bytes(lfp_xml_1.read_bytes()),
                corpus_rel_path="raw/lfp/LFPP_1.xml",
                pdf_rel_path="raw/lfp/LFPP_1.pdf",
                parsed_rel_path="domains/lfp/parsed/LFPP_1.md",
                title="Spray Drying Synthesis of LiFePO4/C",
                kind="research_article",
                reading_status="Methods & Results 已逐段核对",
                readable=True,
                alias_source_ids=["L1_ALIAS"],
            ),
            LiteratureManifestEntry(
                source_id="LFPP_XML_ONLY",
                code_number="PMC100002",
                doi="10.1000/lfp-xml-only",
                inclusion_status="included",
                sha256=_sha256_bytes(lfp_xml_only.read_bytes()),
                corpus_rel_path="raw/lfp/LFPP_XML_ONLY.xml",
                pdf_rel_path=None,
                parsed_rel_path="domains/lfp/parsed/LFPP_XML_ONLY.md",
                title="Pure JATS XML Study on LFP Moisture Control",
                kind="research_article",
                reading_status="Methods 已核对",
                readable=True,
            ),
            LiteratureManifestEntry(
                source_id="LFPP_SCAN",
                code_number="YS/T 1027-2024",
                doi=None,
                inclusion_status="included",
                sha256=_sha256_bytes(lfp_scan_pdf.read_bytes()),
                corpus_rel_path="raw/lfp/LFPP_SCAN.pdf",
                pdf_rel_path=None,
                parsed_rel_path=None,
                title="YS/T 1027-2024 磷酸铁锂扫描版标准",
                kind="standard",
                reading_status="已核对原版扫描件",
                readable=False,
                unreadable_reason="扫描件或无文本层 PDF（共 8 页，提取有效字符 0 字）",
            ),
            LiteratureManifestEntry(
                source_id="LFPP_EXCL_99",
                code_number="EXCL99",
                doi="10.1000/excluded-aging-99",
                inclusion_status="excluded_pending_review",
                exclusion_reason="纯电芯老化机理研究，不含正极材料制备工艺，候选排除待复核",
                sha256=_sha256_bytes(lfp_excl_pdf.read_bytes()),
                corpus_rel_path="raw/lfp/LFPP_EXCL_99.pdf",
                pdf_rel_path=None,
                parsed_rel_path=None,
                title="Excluded Aging Study on Commercial Cells",
                kind="research_article",
                reading_status="题录初筛排除",
                readable=True,
            ),
        ],
        unaligned_sources=[
            UnalignedSourceEntry(
                source_id="L_UNALIGNED",
                code_number="L_UNALIGNED",
                doi=None,
                title="External URL Reference Without Local File",
                kind="research_article",
                original_local_file=None,
                reason="仅登记外部网页 URL，论文库未随包收录本地原件",
            )
        ],
    )
    write_literature_manifest(data_dir, "lfp", lfp_manifest)
    write_evidence_annotations(
        data_dir,
        "lfp",
        "1.0.0+import.13",
        {"domain_id": "lfp", "version": "1.0.0+import.13", "anchors": {}},
    )
    write_evidence_annotations(
        data_dir,
        "lfp",
        "1.0.0+import.14",
        {"domain_id": "lfp", "version": "1.0.0+import.14", "secret_v14": "UNSELECTED_ANNOTATION"},
    )

    # 2. Steel corpus PDF + parsed Markdown + source_summary annotation (0.4)
    steel_pdf = corpus_dir / "raw" / "steel" / "E10_standard.pdf"
    steel_pdf.parent.mkdir(parents=True, exist_ok=True)
    steel_pdf.write_bytes(_MINIMAL_PDF_BYTES)

    steel_parsed_dir = data_dir / "domains" / "steel" / "parsed"
    steel_parsed_dir.mkdir(parents=True, exist_ok=True)
    (steel_parsed_dir / "E10.md").write_text(
        "# GB/T 钢铁术语标准\n\n"
        "## 物理第1页\n\n"
        "[¶1] 钢铁冶炼基础术语总则。\n\n"
        "## 物理第4页\n\n"
        "[¶1] 炉次与连铸坯标识规范。\n\n"
        "[¶2] A MaterialBatch tracks steel heat lot traceability across BOF, LF refining, and continuous casting.\n",
        encoding="utf-8",
    )
    steel_manifest = LiteratureAlignmentManifest(
        domain_id="steel",
        baseline_version="0.4",
        generated_at="2026-12-10T00:00:00+00:00",
        summary={"included": 1, "excluded_pending_review": 0},
        entries=[
            LiteratureManifestEntry(
                source_id="E10",
                code_number="E10",
                doi="10.1000/steel-std-10",
                inclusion_status="included",
                sha256=_sha256_bytes(steel_pdf.read_bytes()),
                corpus_rel_path="raw/steel/E10_standard.pdf",
                pdf_rel_path=None,
                parsed_rel_path="domains/steel/parsed/E10.md",
                title="GB/T 钢铁术语标准",
                kind="standard",
                reading_status="已核对第 1-4 页",
                readable=True,
            )
        ],
        unaligned_sources=[],
    )
    write_literature_manifest(data_dir, "steel", steel_manifest)
    # Mark MaterialBatch anchor in steel@0.4 as source_summary to mirror real Steel 0.4 release
    write_evidence_annotations(
        data_dir,
        "steel",
        "0.4",
        {
            "domain_id": "steel",
            "version": "0.4",
            "anchors": [
                {
                    "term_code": "MaterialBatch",
                    "source_id": "E10",
                    "quote": "A MaterialBatch tracks steel heat lot traceability.",
                    "quote_kind": "source_summary",
                    "resolved_location": "物理第4页 ¶2",
                }
            ],
        },
    )

    # 3. Aluminum corpus PDF + parsed Markdown
    alu_pdf = corpus_dir / "raw" / "alu" / "AL_01.pdf"
    alu_pdf.parent.mkdir(parents=True, exist_ok=True)
    alu_pdf.write_bytes(_MINIMAL_PDF_BYTES)
    alu_parsed_dir = data_dir / "domains" / "alu" / "parsed"
    alu_parsed_dir.mkdir(parents=True, exist_ok=True)
    (alu_parsed_dir / "AL_01.md").write_text(
        "# 铝合金热处理手册\n\n## 4.2 时效强化\n\n[¶1] Age hardening precipitates strengthen Al-Mg-Si alloys.\n",
        encoding="utf-8",
    )
    write_literature_manifest(
        data_dir,
        "alu",
        LiteratureAlignmentManifest(
            domain_id="alu",
            baseline_version="1.0.0+import.15",
            generated_at="2026-12-10T00:00:00+00:00",
            summary={"included": 1, "excluded_pending_review": 0},
            entries=[
                LiteratureManifestEntry(
                    source_id="AL_01",
                    code_number="AL01",
                    doi="10.1000/alu-01",
                    inclusion_status="included",
                    sha256=_sha256_bytes(alu_pdf.read_bytes()),
                    corpus_rel_path="raw/alu/AL_01.pdf",
                    pdf_rel_path=None,
                    parsed_rel_path="domains/alu/parsed/AL_01.md",
                    title="铝合金热处理手册",
                    kind="handbook",
                    reading_status="§4.2 已读",
                    readable=True,
                )
            ],
            unaligned_sources=[],
        ),
    )

    return data_dir, corpus_dir


def test_freehand_vendored_prompt_md_strictly_unmodified() -> None:
    """Guard §2 redline: `freehand_runtime/prompt.md` must have zero modifications vs main baseline."""
    repo_root = Path(__file__).resolve().parents[2]
    diff = subprocess.run(
        ["git", "diff", "22ef0af8da23d5aba3426cfbeedb8f4e61b340fb", "--", str(VENDORED_PROMPT_PATH)],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if diff.returncode == 0:
        assert diff.stdout.strip() == "", "freehand_runtime/prompt.md MUST NOT be modified!"


def test_seatbelt_and_cli_fulltext_isolation_fail_closed_and_excluded_rejection(
    tmp_path: Path, monkeypatch
) -> None:
    data_dir, corpus_dir = _seed_corpus_and_manifests(tmp_path)
    monkeypatch.setenv("ONTOLOGY_CORPUS_DIR", str(corpus_dir))
    repo_root = Path(__file__).resolve().parents[2]

    status = detect_sandbox_status()
    if platform.system().lower() == "darwin":
        assert status.available and status.backend == "seatbelt"
    if not status.available:
        pytest.skip("No OS sandbox available on this host")

    locked_lfp = [{"domain_id": "lfp", "version": "1.0.0+import.13"}]
    sess = create_session(data_dir, scopes=locked_lfp)
    sdir = get_session_dir(data_dir, sess["session_id"])
    runtime_llm = RuntimeLlmConfig(online=False, mode="offline", source="test", model="offline")

    agent = prepare_freehand_agent(
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=sdir,
        runtime_llm=runtime_llm,
        allowed_scopes=locked_lfp,
    )

    # 1. Allowed: read locked domain's literature-manifest.json, parsed/*.md, and locked version's evidence-annotations
    ok_parsed = agent.tool_bash({"command": f"cat {data_dir}/domains/lfp/parsed/LFPP_1.md"}, 1)
    assert "[exit 0," in ok_parsed
    assert "inlet temperature of 200 °C" in ok_parsed

    ok_ann = agent.tool_bash(
        {"command": f"cat {data_dir}/domains/lfp/evidence-annotations/1.0.0+import.13.json"}, 2
    )
    assert "[exit 0," in ok_ann

    # 2. Denied at Seatbelt OS level: unselected domain parsed/*.md & literature-manifest.json, unselected version annotations, and raw corpus_dir
    deny_steel_parsed = agent.tool_bash(
        {"command": f"cat {data_dir}/domains/steel/parsed/E10.md"}, 3
    )
    assert "[exit 0," not in deny_steel_parsed
    assert "MaterialBatch" not in deny_steel_parsed

    deny_alu_manifest = agent.tool_bash(
        {"command": f"cat {data_dir}/domains/alu/literature-manifest.json"}, 4
    )
    assert "[exit 0," not in deny_alu_manifest

    deny_v14_ann = agent.tool_bash(
        {"command": f"cat {data_dir}/domains/lfp/evidence-annotations/1.0.0+import.14.json"}, 5
    )
    assert "[exit 0," not in deny_v14_ann
    assert "UNSELECTED_ANNOTATION" not in deny_v14_ann

    deny_excl_corpus = agent.tool_bash(
        {"command": f"cat {corpus_dir}/raw/lfp/LFPP_EXCL_99.pdf"}, 6
    )
    assert "[exit 0," not in deny_excl_corpus
    assert "EXCLUDED_SECRET_CORPUS_PDF" not in deny_excl_corpus

    # 2b. Denied at Seatbelt OS level: reading data_dir/.git object database or unapproved drafts/
    deny_git_dir = agent.tool_bash(
        {"command": f"ls -la {data_dir}/.git"}, 61
    )
    assert "[exit 0," not in deny_git_dir
    deny_git_show = agent.tool_bash(
        {"command": f"git -C {data_dir} log -n 1"}, 62
    )
    assert "[exit 0," not in deny_git_show

    # 3. CLI fulltext search & TOC/read within locked scope succeeds, and never exposes excluded_pending_review
    cli_papers = agent.tool_bash(
        {"command": "python -m workbench.cli query papers --q '200 °C'"}, 7
    )
    assert "[exit 0," in cli_papers
    assert "LFPP_1" in cli_papers
    assert "LFP preparation ¶1" in cli_papers
    assert "LFPP_EXCL_99" not in cli_papers

    cli_all_lfp = agent.tool_bash(
        {"command": "python -m workbench.cli query papers --domain lfp --limit 20"}, 8
    )
    assert "[exit 0," in cli_all_lfp
    assert "LFPP_EXCL_99" not in cli_all_lfp

    cli_excl = agent.tool_bash(
        {"command": "python -m workbench.cli query paper --domain lfp --source-id LFPP_EXCL_99"}, 9
    )
    assert "[exit 0," not in cli_excl
    assert "excluded_pending_review" in cli_excl

    cli_cross = agent.tool_bash(
        {"command": "python -m workbench.cli query paper --domain steel --source-id E10"}, 10
    )
    assert "[exit 0," not in cli_cross
    assert "越权查询被拒绝" in cli_cross

    # 4. Fail-closed when allowed_scopes=[] (both Seatbelt & CLI reject everything!)
    empty_sess = create_session(data_dir, scopes=locked_lfp)
    empty_sdir = get_session_dir(data_dir, empty_sess["session_id"])
    empty_agent = prepare_freehand_agent(
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=empty_sdir,
        runtime_llm=runtime_llm,
        allowed_scopes=[],
    )
    deny_empty_cat = empty_agent.tool_bash(
        {"command": f"cat {data_dir}/domains/lfp/parsed/LFPP_1.md"}, 1
    )
    assert "[exit 0," not in deny_empty_cat

    deny_empty_cli = empty_agent.tool_bash(
        {"command": "python -m workbench.cli query papers --domain lfp"}, 2
    )
    assert "[exit 0," not in deny_empty_cli
    assert "fail-closed" in deny_empty_cli or "未授权任何本体图谱范围" in deny_empty_cli

    with pytest.raises(PermissionError, match="未授权任何本体图谱范围"):
        enforce_scope_allowed("lfp", "1.0.0+import.13", allowed_raw="")


def test_cli_and_graph_tool_paper_toc_paragraph_and_page_reading(tmp_path: Path) -> None:
    data_dir, _corpus_dir = _seed_corpus_and_manifests(tmp_path)
    ex = OntologyGraphExecutor(
        data_dir=data_dir,
        allowed_scopes=[
            {"domain_id": "lfp", "version": "1.0.0+import.13"},
            {"domain_id": "steel", "version": "0.4"},
        ],
    )

    # 1. Search papers by ontology concept (`喷雾干燥` -> `LFPP_1`)
    by_concept, rc1 = ex.execute(
        {"action": "papers", "domain": "lfp", "term": "喷雾干燥", "description": "按概念检索关联论文"}
    )
    assert rc1 == 0 and by_concept["ok"] is True
    assert by_concept["papers"][0]["source_id"] == "LFPP_1"
    assert by_concept["papers"][0]["linked_concepts"][0]["code"] == "E28ec1092f3"

    # 2. Single-paper TOC & paragraph range reading on JATS XML (`LFPP_1` via alias `L1_ALIAS`)
    toc_res, rc_toc = ex.execute(
        {"action": "paper", "domain": "lfp", "source_id": "L1_ALIAS", "toc": True, "description": "查看文献目录"}
    )
    assert rc_toc == 0 and toc_res["ok"] is True
    assert toc_res["source_id"] == "LFPP_1"
    assert toc_res["has_pdf"] is True
    assert toc_res["blocks"] == []
    sec_titles = [s["section_title"] for s in toc_res["toc"]]
    assert "2.1 LFP preparation" in sec_titles

    sec_res, rc_sec = ex.execute(
        {
            "action": "paper",
            "domain": "lfp",
            "source_id": "LFPP_1",
            "section": "LFP preparation",
            "paragraphs": "¶1-¶2",
            "description": "精读制备章节前两段",
        }
    )
    assert rc_sec == 0 and sec_res["ok"] is True
    assert len(sec_res["blocks"]) == 2
    assert "calcined at 750 °C for 8 h" in sec_res["blocks"][1]["text"]

    # 3. Physical PDF page reading on Steel (`E10` page 4)
    page_res, rc_pg = ex.execute(
        {
            "action": "paper",
            "domain": "steel",
            "source_id": "E10",
            "page": "4",
            "description": "精读钢铁标准物理第4页",
        }
    )
    assert rc_pg == 0 and page_res["ok"] is True
    assert page_res["has_pdf"] is True
    assert all(b["pdf_page"] == 4 for b in page_res["blocks"])
    assert any("BOF, LF refining" in b["text"] for b in page_res["blocks"])

    # 4. Excluded paper rejected in ontology_graph as well
    excl_res, rc_excl = ex.execute(
        {"action": "paper", "domain": "lfp", "source_id": "LFPP_EXCL_99", "description": "测试排除文献拦截"}
    )
    assert rc_excl == 1 and excl_res["ok"] is False
    assert "excluded_pending_review" in excl_res["error"]

    # 5. Cross-scope source_id search succeeds even when first scope (steel) lacks LFPP_1
    cross_sid_res, rc_csid = ex.execute(
        {
            "action": "papers",
            "source_id": "LFPP_1",
            "description": "跨已锁定多图谱按 source_id 检索",
        }
    )
    assert rc_csid == 0 and cross_sid_res["ok"] is True
    assert len(cross_sid_res["papers"]) == 1
    assert cross_sid_res["papers"][0]["source_id"] == "LFPP_1"

    # 6. `quote` parameter on `paper` action + malformed `paragraphs`/`page` rejected cleanly
    by_quote_res, rc_bq = ex.execute(
        {
            "action": "paper",
            "domain": "lfp",
            "source_id": "LFPP_1",
            "quote": "calcined at 750 °C for 8 h",
            "window": 0,
            "description": "按逐字引句定位段落",
        }
    )
    assert rc_bq == 0 and by_quote_res["ok"] is True
    assert len(by_quote_res["blocks"]) == 1
    assert by_quote_res["blocks"][0]["location"] == "2.1 LFP preparation ¶2"

    bad_para_res, rc_bp = ex.execute(
        {
            "action": "paper",
            "domain": "lfp",
            "source_id": "LFPP_1",
            "paragraphs": "INVALID_RANGE",
            "description": "测试非法段落范围参数报错",
        }
    )
    assert rc_bp == 1 and bad_para_res["ok"] is False


def test_quote_honesty_source_summary_no_quotes_and_literature_citation_fusion(
    tmp_path: Path, monkeypatch
) -> None:
    data_dir, corpus_dir = _seed_corpus_and_manifests(tmp_path)
    repo_root = Path(__file__).resolve().parents[2]
    monkeypatch.setenv("ONTOLOGY_DATA_DIR", str(data_dir))
    monkeypatch.setenv("ONTOLOGY_CORPUS_DIR", str(corpus_dir))

    # 1. Offline fallback on Steel 0.4 (`source_summary`) MUST NOT wrap summary in double quotes
    runtime_llm = RuntimeLlmConfig(online=False, mode="offline", source="test", model="offline")
    frames = list(
        stream_freehand_agent_chat(
            data_dir=data_dir,
            repo_root=repo_root,
            scopes=[{"domain_id": "steel", "version": "0.4", "display_name": "钢铁冶炼"}],
            messages=[{"role": "user", "content": "请说明 材料批次 的定义与依据"}],
            runtime_llm=runtime_llm,
        )
    )
    events = _parse_sse("".join(frames))
    answer_steel = "".join(p.get("text", "") for k, p in events if k == "delta")
    assert "来源摘要" in answer_steel
    assert "“A MaterialBatch tracks steel heat lot traceability.”" not in answer_steel
    assert '"A MaterialBatch tracks steel heat lot traceability."' not in answer_steel
    cites_steel = next(p for k, p in events if k == "citations")["citations"]
    assert cites_steel[0]["source_id"] == "E10"
    assert cites_steel[0]["source_type"] == "library"
    assert cites_steel[0]["quote_kind"] == "source_summary"
    assert cites_steel[0]["has_pdf"] is True
    assert cites_steel[0]["pdf_page"] == 4

    # 2. Citation fusion: ontology term citation + newly read fulltext verbatim passage + fake quote rejection
    model_answer = (
        "喷雾干燥工序 **[喷雾干燥 · E28ec1092f3]** 详见 [E28ec1092f3 @ 1.0.0+import.13 | LFPP_1/10.3390/esa3030014]。\n"
        "随后前驱体进入高温煅烧，原文记载：“Subsequently, the spray-dried precursor was calcined at 750 °C for 8 h under flowing Ar atmosphere.” "
        "[文献: LFPP_1 @ lfp | 2.1 LFP preparation ¶2]\n"
        "水分控制采用卡尔费休滴定：“Residual moisture of cathode powder was determined by Karl Fischer coulometric titration at 150 °C.” "
        "[文献: LFPP_XML_ONLY @ lfp | Methods ¶1]\n"
        "至于“This fabricated sentence does not exist anywhere in any parsed paper”，不应生成假原文引用卡片。"
    )
    fused = extract_turn_citations(
        data_dir,
        model_answer,
        trace_outputs=[],
        preferred_domain="lfp",
        scopes=[{"domain_id": "lfp", "version": "1.0.0+import.13"}],
    )
    term_cites = [c for c in fused if c.get("citation_type") == "ontology_term"]
    lit_cites = [c for c in fused if c.get("citation_type") == "literature"]

    assert len(term_cites) == 1
    assert term_cites[0]["code"] == "E28ec1092f3"
    assert term_cites[0]["has_pdf"] is True
    assert term_cites[0]["source_title"] == "Spray Drying Synthesis of LiFePO4/C"

    assert len(lit_cites) == 2
    by_sid = {c["source_id"]: c for c in lit_cites}
    assert by_sid["LFPP_1"]["title"] == "Spray Drying Synthesis of LiFePO4/C"
    assert by_sid["LFPP_1"]["location"] == "2.1 LFP preparation ¶2"
    assert by_sid["LFPP_1"]["quote_kind"] == "verbatim_quote"
    assert not by_sid["LFPP_1"]["quote"].endswith("…")
    assert by_sid["LFPP_1"]["has_pdf"] is True
    assert by_sid["LFPP_1"]["linked_code"] == "E28ec1092f3"

    assert by_sid["LFPP_XML_ONLY"]["location"] == "Methods ¶1"
    assert by_sid["LFPP_XML_ONLY"]["has_pdf"] is False
    assert by_sid["LFPP_XML_ONLY"]["source_format"] == "XML"
    assert "XML 全文入库" in (by_sid["LFPP_XML_ONLY"]["pdf_unavailable_reason"] or "")

    assert all("fabricated sentence" not in (c.get("quote") or "") for c in fused)


def test_literature_detail_and_pdf_preview_api_security_boundaries(tmp_path: Path) -> None:
    data_dir, corpus_dir = _seed_corpus_and_manifests(tmp_path)
    outside_secret = tmp_path / "outside_secret.pdf"
    outside_secret.write_bytes(b"%PDF-1.4\n%OUTSIDE_CORPUS_SECRET\n%%EOF\n")

    # Add a symlink inside corpus_dir pointing outside corpus_dir, and tamper a test entry to test Path.resolve() guard
    escape_link = corpus_dir / "raw" / "lfp" / "escape_symlink.pdf"
    escape_link.symlink_to(outside_secret)

    manifest_path = data_dir / "domains" / "lfp" / "literature-manifest.json"
    raw_mf = json.loads(manifest_path.read_text(encoding="utf-8"))
    raw_mf["entries"].append(
        {
            "source_id": "LFPP_TRAVERSAL_DOTDOT",
            "code_number": "TRAV1",
            "doi": None,
            "inclusion_status": "included",
            "exclusion_reason": None,
            "sha256": "a" * 64,
            "corpus_rel_path": "../../outside_secret.pdf",
            "pdf_rel_path": None,
            "parsed_rel_path": None,
            "title": "Dotdot Traversal Attempt",
            "kind": "research_article",
            "reading_status": "test",
            "readable": False,
            "unreadable_reason": "test",
            "alias_source_ids": [],
        }
    )
    raw_mf["entries"].append(
        {
            "source_id": "LFPP_TRAVERSAL_SYMLINK",
            "code_number": "TRAV2",
            "doi": None,
            "inclusion_status": "included",
            "exclusion_reason": None,
            "sha256": "b" * 64,
            "corpus_rel_path": "raw/lfp/escape_symlink.pdf",
            "pdf_rel_path": None,
            "parsed_rel_path": None,
            "title": "Symlink Traversal Attempt",
            "kind": "research_article",
            "reading_status": "test",
            "readable": False,
            "unreadable_reason": "test",
            "alias_source_ids": [],
        }
    )
    manifest_path.write_text(json.dumps(raw_mf, ensure_ascii=False, indent=2), encoding="utf-8")

    client = TestClient(
        create_app(WorkbenchSettings(data_dir=data_dir, corpus_dir=corpus_dir))
    )

    # 1. Valid included paper detail + quote target highlight
    r_ok = client.get(
        "/api/v1/domains/lfp/literature/LFPP_1",
        params={"quote": "calcined at 750 °C for 8 h under flowing Ar atmosphere"},
    )
    assert r_ok.status_code == 200
    d_ok = r_ok.json()
    assert d_ok["source_id"] == "LFPP_1"
    assert d_ok["has_pdf"] is True
    assert d_ok["target_block_index"] == 2
    assert d_ok["matched_location"] == "2.1 LFP preparation ¶2"
    assert d_ok["blocks"][2]["is_target"] is True

    # 2. Valid included PDF inline stream (both XML+companion PDF and direct PDF with page location)
    r_pdf = client.get("/api/v1/domains/lfp/literature/LFPP_1/pdf")
    assert r_pdf.status_code == 200
    assert r_pdf.headers["content-type"].startswith("application/pdf")
    assert r_pdf.headers["content-disposition"].startswith("inline;")
    assert r_pdf.content.startswith(b"%PDF-1.4")

    r_steel = client.get(
        "/api/v1/domains/steel/literature/E10",
        params={"location": "物理第4页 ¶2"},
    )
    assert r_steel.status_code == 200
    assert r_steel.json()["target_pdf_page"] == 4

    # 3. XML-only included paper: detail 200 with has_pdf=False & message; /pdf -> 404
    r_xml = client.get("/api/v1/domains/lfp/literature/LFPP_XML_ONLY")
    assert r_xml.status_code == 200
    assert r_xml.json()["has_pdf"] is False
    assert "XML 全文入库" in r_xml.json()["pdf_unavailable_reason"]
    assert client.get("/api/v1/domains/lfp/literature/LFPP_XML_ONLY/pdf").status_code == 404

    # 4. Unreadable scanned included PDF: detail 200 with friendly empty state & has_pdf=True; /pdf -> 200
    r_scan = client.get("/api/v1/domains/lfp/literature/LFPP_SCAN")
    assert r_scan.status_code == 200
    assert r_scan.json()["has_parsed_text"] is False
    assert r_scan.json()["has_pdf"] is True
    assert "扫描件" in r_scan.json()["availability_note"]
    assert client.get("/api/v1/domains/lfp/literature/LFPP_SCAN/pdf").status_code == 200

    # 5. Unaligned not-bundled paper: 404 with structured unaligned_not_bundled code
    r_unaligned = client.get("/api/v1/domains/lfp/literature/L_UNALIGNED")
    assert r_unaligned.status_code == 404
    assert r_unaligned.json()["detail"]["code"] == "unaligned_not_bundled"

    # 6. Excluded paper (`excluded_pending_review`): strictly 403 on BOTH detail and PDF!
    r_excl_det = client.get("/api/v1/domains/lfp/literature/LFPP_EXCL_99")
    assert r_excl_det.status_code == 403
    r_excl_pdf = client.get("/api/v1/domains/lfp/literature/LFPP_EXCL_99/pdf")
    assert r_excl_pdf.status_code == 403
    assert b"EXCLUDED_SECRET_CORPUS_PDF" not in r_excl_pdf.content

    # 7. Path traversal (`..` and symlink escaping corpus_dir): strictly 403!
    r_trav1 = client.get("/api/v1/domains/lfp/literature/LFPP_TRAVERSAL_DOTDOT/pdf")
    assert r_trav1.status_code == 403
    assert b"OUTSIDE_CORPUS_SECRET" not in r_trav1.content

    r_trav2 = client.get("/api/v1/domains/lfp/literature/LFPP_TRAVERSAL_SYMLINK/pdf")
    assert r_trav2.status_code == 403
    assert b"OUTSIDE_CORPUS_SECRET" not in r_trav2.content

    # 8. Session-scoped cross-domain guard: session locked to lfp rejected from steel literature/PDF with 403
    sess = create_session(data_dir, scopes=[{"domain_id": "lfp", "version": "1.0.0+import.13"}])
    lock_session_scope(
        data_dir, sess["session_id"], scopes=[{"domain_id": "lfp", "version": "1.0.0+import.13"}]
    )
    assert (
        client.get(
            "/api/v1/domains/steel/literature/E10",
            params={"session_id": sess["session_id"]},
        ).status_code
        == 403
    )
    assert (
        client.get(
            "/api/v1/domains/steel/literature/E10/pdf",
            params={"session_id": sess["session_id"]},
        ).status_code
        == 403
    )


def test_default_corpus_dir_and_symlink_alias_resolution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify default corpus_dir points to ~/.orca/bots/ontology-workbench/corpus, honors env overrides, and supports symlink aliases."""
    from workbench.config import DEFAULT_CORPUS_DIR

    assert DEFAULT_CORPUS_DIR == Path.home() / ".orca" / "bots" / "ontology-workbench" / "corpus"

    monkeypatch.delenv("ONTOLOGY_CORPUS_DIR", raising=False)
    monkeypatch.delenv("WORKBENCH_CORPUS_DIR", raising=False)
    assert WorkbenchSettings.from_env().corpus_dir == DEFAULT_CORPUS_DIR

    override_dir = tmp_path / "override_corpus"
    monkeypatch.setenv("ONTOLOGY_CORPUS_DIR", str(override_dir))
    assert WorkbenchSettings.from_env().corpus_dir == override_dir

    data_dir, corpus_dir = _seed_corpus_and_manifests(tmp_path)
    symlink_corpus = tmp_path / "legacy_corpus_symlink"
    symlink_corpus.symlink_to(corpus_dir)

    client = TestClient(
        create_app(WorkbenchSettings(data_dir=data_dir, corpus_dir=symlink_corpus))
    )
    assert client.get("/api/v1/domains/lfp/literature/LFPP_1/pdf").status_code == 200
    assert client.get("/api/v1/domains/lfp/literature/LFPP_EXCL_99/pdf").status_code == 403
