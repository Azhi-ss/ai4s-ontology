"""Unit tests for Blurt H-0009 QA polish (SA-14, SA-15, SA-11, SA-12, SA-13, SA-10, SA-9)."""

from __future__ import annotations

import json
from pathlib import Path
import sys

from workbench.meta_schema.models import (
    LiteratureAlignmentManifest,
    LiteratureManifestEntry,
)
from workbench.qa_engine.citation_helpers import (
    expand_quote_to_sentence_bounds,
    extract_claim_for_ref,
)
from workbench.qa_engine.citation_verifier import verify_turn_citations_json
from workbench.qa_engine.module_guard import (
    BANNED_BOUNDARY_JARGON,
    build_module_lock_prompt_rules,
    format_module_redirect_markdown,
)
from workbench.qa_engine.qa_contract_guard import check_qa_turn_contract
from workbench.qa_engine.reader_coalescer import (
    coalesce_reader_blocks,
    unwrap_pdf_soft_line_breaks,
)
from workbench.qa_engine.sessions import create_session, get_session, get_session_dir
from workbench.qa_engine.trace_extractor import extract_trace_step
from workbench.qa_engine.trace_title_resolver import (
    build_source_title_map,
    enrich_trace_steps_with_titles,
    resolve_library_hit_titles,
)


def _seed_lfp_mini_domain(tmp_path: Path) -> Path:
    data_dir = tmp_path / "data"
    dom_dir = data_dir / "domains" / "lfp"
    parsed_dir = dom_dir / "parsed"
    parsed_dir.mkdir(parents=True)

    md_content = (
        "# 湖南朗赛循环利用项目环境影响报告书\n\n"
        "## 物理第122页\n\n"
        "[¶1] 湖南朗赛循环利用项目环境影响报告书\n\n"
        "[¶2] 首先按照烧结工艺要求设置好各温区烧结温度在 680~800℃（电加热），"
        "然后采用石墨匣钵装料放置于辊道上，随辊道滚动带动匣钵前进从而同时完成烧结，"
        "物料停留时间 21~28h，压力 5~30Pa。在烧结阶段通入高纯氮气保护。\n"
    )
    (parsed_dir / "EIA_YUEYANG_LANGSAI.md").write_text(md_content, encoding="utf-8")

    en_md = (
        "# Shape Matters\n\n"
        "## Results and Discussion\n\n"
        "[¶1] These observations demonstrate that carbon coating via an intermediate polymer "
        "coating step provides homogenous carbon shells, which is difficult to obtain with "
        "conventional coating methods. Further cycling tests confirmed high rate stability.\n"
    )
    (parsed_dir / "LFPP_57eb802885.md").write_text(en_md, encoding="utf-8")

    manifest = LiteratureAlignmentManifest(
        domain_id="lfp",
        baseline_version="1.0.0+import.13",
        generated_at="2026-12-27T00:00:00Z",
        entries=[
            LiteratureManifestEntry(
                source_id="EIA_YUEYANG_LANGSAI",
                code_number="EIA_YUEYANG_LANGSAI",
                title="湖南朗赛循环利用项目环境影响报告书",
                kind="industrial_doc",
                reading_status="parsed",
                inclusion_status="included",
                readable=True,
                corpus_rel_path="lfp/eia.pdf",
                parsed_rel_path="domains/lfp/parsed/EIA_YUEYANG_LANGSAI.md",
                sha256="a" * 64,
            ),
            LiteratureManifestEntry(
                source_id="LFPP_57eb802885",
                code_number="LFPP_57eb802885",
                title="Shape Matters: Particle Morphology of LiFePO4/C",
                doi="10.1021/acsomega.1c03432",
                kind="research_article",
                reading_status="parsed",
                inclusion_status="included",
                readable=True,
                corpus_rel_path="lfp/shape.pdf",
                parsed_rel_path="domains/lfp/parsed/LFPP_57eb802885.md",
                sha256="b" * 64,
            ),
        ],
    )
    (dom_dir / "literature-manifest.json").write_text(
        manifest.model_dump_json(indent=2), encoding="utf-8"
    )
    return data_dir


def test_sa14_reader_coalescing_dedupes_page_headers_merges_tables_and_preserves_target() -> None:
    blocks = [
        {"block_index": 875, "section_title": "物理第69页", "para_label": "¶51", "para_no": 51, "pdf_page": 69, "text": "表 3.4-5"},
        {"block_index": 876, "section_title": "物理第69页", "para_label": "¶52", "para_no": 52, "pdf_page": 69, "text": "/\n548g/100mL\n（20ºC）"},
        {"block_index": 877, "section_title": "物理第69页", "para_label": "¶53", "para_no": 53, "pdf_page": 69, "text": "原料分子结构、分子量"},
        {"block_index": 878, "section_title": "物理第69页", "para_label": "¶54", "para_no": 54, "pdf_page": 69, "text": "分子结\n构式\n名称\n化学式\n分子量"},
        {"block_index": 879, "section_title": "物理第69页", "para_label": "¶55", "para_no": 55, "pdf_page": 69, "text": "碳酸锂\nLi2CO3\n73.89"},
        {"block_index": 880, "section_title": "物理第69页", "para_label": "¶56", "para_no": 56, "pdf_page": 69, "text": "磷酸铁\nFePO4\n150.82"},
        {"block_index": 881, "section_title": "物理第69页", "para_label": "¶57", "para_no": 57, "pdf_page": 69, "text": "葡萄糖\nC6H12O6\n180.16\n59"},
        {"block_index": 882, "section_title": "物理第69页", "para_label": "¶58", "para_no": 58, "pdf_page": 69, "text": "钛白粉\nTiO2\n79.86"},
        # Page 75 broken sentence across two consecutive blocks
        {"block_index": 914, "section_title": "物理第75页", "para_label": "¶1", "para_no": 1, "pdf_page": 75, "text": "收集的粉料除铁后采\n用管道输送至烧结前缓存仓"},
        {"block_index": 915, "section_title": "物理第75页", "para_label": "¶2", "para_no": 2, "pdf_page": 75, "text": "并经两级滤筒除尘后排放。"},
    ]
    groups = coalesce_reader_blocks(blocks, target_block_index=876, doc_title="太仆寺旗环评报告书")

    dividers = [g for g in groups if g["kind"] == "page_divider"]
    assert len(dividers) == 2
    assert dividers[0]["label"] == "物理第 69 页"
    assert dividers[0]["page_badge"] is None  # no duplicate page tag
    assert dividers[1]["label"] == "物理第 75 页"

    table_cards = [g for g in groups if g["kind"] == "table_card"]
    assert len(table_cards) == 1
    tc = table_cards[0]
    assert "表 3.4-5" in tc["caption"]
    assert tc["para_range"] == "¶51–58"
    assert tc["is_target"] is True
    assert tc["target_block_index"] == 876
    assert set(tc["block_indices"]) == set(range(875, 883))

    prose_groups = [g for g in groups if g["kind"] == "prose"]
    assert len(prose_groups) == 1
    pg = prose_groups[0]
    assert pg["para_range"] == "¶1–2"
    assert pg["block_indices"] == [914, 915]
    assert "采用管道输送" in pg["segments"][0]["text"]
    assert unwrap_pdf_soft_line_breaks("采用管道输\n送至缓存仓") == "采用管道输送至缓存仓"


def test_sa15_citation_claim_extraction_and_full_sentence_expansion(tmp_path: Path) -> None:
    data_dir = _seed_lfp_mini_domain(tmp_path)
    sdir = tmp_path / "sess"
    sdir.mkdir()

    # 1. Expand mid-sentence English and Chinese quotes to full sentence boundaries
    en_block = (
        "These observations demonstrate that carbon coating via an intermediate polymer "
        "coating step provides homogenous carbon shells, which is difficult to obtain with "
        "conventional coating methods. Further cycling tests confirmed high rate stability."
    )
    en_exp = expand_quote_to_sentence_bounds(
        en_block,
        "carbon coating via an intermediate polymer coating step provides homogenous carbon shells",
    )
    assert en_exp.startswith("These observations demonstrate that")
    assert en_exp.endswith("conventional coating methods.")
    assert "Further cycling" not in en_exp

    zh_block = (
        "首先按照烧结工艺要求设置好各温区烧结温度在 680~800℃（电加热），"
        "然后采用石墨匣钵装料放置于辊道上，随辊道滚动带动匣钵前进从而同时完成烧结，"
        "物料停留时间 21~28h，压力 5~30Pa。在烧结阶段通入高纯氮气保护。"
    )
    zh_exp = expand_quote_to_sentence_bounds(zh_block, "完成烧结，物料停留时间 21~28h，压力 5~30Pa。")
    assert zh_exp.startswith("首先按照烧结工艺要求")
    assert zh_exp.endswith("压力 5~30Pa。")

    # 2. Extract claim sentence containing [k]
    answer = (
        "> **核心论断**：工业一烧采用单段高温 680–800 ℃、停留 21–28 h 一次成相 [1]。\n\n"
        "- 文献指出经中间包覆步骤可获得更均匀的碳壳 [2]。"
    )
    assert "工业一烧采用单段高温" in extract_claim_for_ref(answer, 1)
    assert "[1]" not in extract_claim_for_ref(answer, 1)
    assert "更均匀的碳壳" in extract_claim_for_ref(answer, 2)

    # 3. End-to-end verify_turn_citations_json attaches claim + expanded quote
    (sdir / "citations.json").write_text(
        json.dumps(
            [
                {
                    "ref": 1,
                    "source_type": "library",
                    "domain_id": "lfp",
                    "source_id": "EIA_YUEYANG_LANGSAI",
                    "location": "物理第122页 ¶2",
                    "quote": "完成烧结，物料停留时间 21~28h，压力 5~30Pa。",
                },
                {
                    "ref": 2,
                    "source_type": "library",
                    "domain_id": "lfp",
                    "source_id": "LFPP_57eb802885",
                    "location": "Results and Discussion ¶1",
                    "quote": "carbon coating via an intermediate polymer coating step provides homogenous carbon shells",
                },
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    verified = verify_turn_citations_json(
        data_dir=data_dir,
        session_dir=sdir,
        answer_text=answer,
        scopes=[{"domain_id": "lfp", "version": "1.0.0+import.13"}],
        web_search_enabled=False,
    )
    assert len(verified) == 2
    assert verified[0]["quote_kind"] == "verbatim_quote"
    assert verified[0]["quote"].startswith("首先按照烧结工艺要求")
    assert "工业一烧采用单段高温" in verified[0]["claim"]
    assert verified[1]["quote"].startswith("These observations demonstrate that")
    assert "更均匀的碳壳" in verified[1]["claim"]


def test_sa12_sa13_trace_title_mapping_native_tools_and_legacy_backfill(tmp_path: Path) -> None:
    data_dir = _seed_lfp_mini_domain(tmp_path)
    scopes = [{"domain_id": "lfp", "version": "1.0.0+import.13"}]

    title_map = build_source_title_map(data_dir, ["lfp"])
    assert title_map["EIA_YUEYANG_LANGSAI"] == "湖南朗赛循环利用项目环境影响报告书"
    assert title_map["LFPP_57eb802885"] == "Shape Matters: Particle Morphology of LiFePO4/C"

    # Unmapped opaque hash falls back to 领域文献目录, never exposing raw hash
    resolved = resolve_library_hit_titles(["LFPP_57eb802885", "LFPP_deadbeef99"], title_map)
    assert resolved[0]["title"] == "Shape Matters: Particle Morphology of LiFePO4/C"
    assert resolved[1]["title"] == "领域文献目录"

    # Native tool steps get human-readable summaries instead of generic 执行领域知识核查
    st_cat = extract_trace_step(
        step=1,
        command="",
        tool_name="library_read",
        tool_args={"action": "catalog"},
        output="LFPP_57eb802885\nEIA_YUEYANG_LANGSAI",
        duration_ms=2,
        data_dir=data_dir,
        scopes=scopes,
    )
    assert st_cat["kind"] == "馆藏目录"
    assert st_cat["command_summary"] == "查阅领域文献目录"
    assert st_cat["library_hits"] == []

    st_search = extract_trace_step(
        step=2,
        command="",
        tool_name="library_read",
        tool_args={"action": "search", "query": "一烧 二烧 成相烧结"},
        output="[1] domain=lfp | source_id=EIA_YUEYANG_LANGSAI | block=1",
        duration_ms=120,
        data_dir=data_dir,
        scopes=scopes,
    )
    assert st_search["kind"] == "馆藏检索"
    assert "一烧 二烧 成相烧结" in st_search["command_summary"]
    assert st_search["library_hit_titles"][0]["title"] == "湖南朗赛循环利用项目环境影响报告书"

    st_read = extract_trace_step(
        step=3,
        command="",
        tool_name="library_read",
        tool_args={"action": "read", "source_id": "EIA_YUEYANG_LANGSAI", "page": 122},
        output="...",
        duration_ms=45,
        data_dir=data_dir,
        scopes=scopes,
    )
    assert st_read["kind"] == "原文精读"
    assert "湖南朗赛循环利用项目环境影响报告书" in st_read["command_summary"]
    assert "第 122 页" in st_read["command_summary"]

    st_cite = extract_trace_step(
        step=4,
        command="",
        tool_name="submit_citations",
        tool_args={"citations": [{"ref": 1, "source_type": "library", "source_id": "LFPP_57eb802885"}]},
        output="OK",
        duration_ms=15,
        data_dir=data_dir,
        scopes=scopes,
    )
    assert "1 处原文引句核验" in st_cite["command_summary"]
    assert st_cite["library_hit_titles"][0]["title"] == "Shape Matters: Particle Morphology of LiFePO4/C"

    # Legacy session with raw persisted trace_steps gets title backfill on get_session
    sess = create_session(data_dir, scopes=scopes)
    sdir = get_session_dir(data_dir, sess["session_id"])
    (sdir / ".ui_messages.json").write_text(
        json.dumps(
            [
                {"id": "u1", "role": "user", "content": "test"},
                {
                    "id": "a1",
                    "role": "assistant",
                    "content": "ans",
                    "trace_steps": [
                        {
                            "step": 1,
                            "kind": "原文精读",
                            "command_summary": "精读文献",
                            "duration_ms": 20,
                            "library_hits": ["LFPP_57eb802885"],
                        }
                    ],
                },
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    loaded = get_session(data_dir, sess["session_id"])
    enriched_ts = loaded["messages"][1]["trace_steps"]
    assert enriched_ts[0]["library_hit_titles"][0]["title"] == "Shape Matters: Particle Morphology of LiFePO4/C"

    # Direct helper check
    direct = enrich_trace_steps_with_titles(
        [{"step": 1, "kind": "馆藏检索", "command_summary": "q", "duration_ms": 1, "library_hits": ["EIA_YUEYANG_LANGSAI"]}],
        data_dir=data_dir,
        domain_ids=["lfp"],
    )
    assert direct[0]["library_hit_titles"][0]["title"] == "湖南朗赛循环利用项目环境影响报告书"


def test_sa9_sa10_module_guard_natural_copy_jargon_ban_and_grader_compat(tmp_path: Path) -> None:
    data_dir = _seed_lfp_mini_domain(tmp_path)
    sdir = tmp_path / "sess"
    sdir.mkdir()
    scopes = [
        {
            "domain_id": "lfp",
            "display_name": "磷酸铁锂（LFP）",
            "version": "1.0.0+import.13",
            "module_id": "M6",
        }
    ]

    # 1. Prompt instructs term lookup via library_read + bans robotic jargon
    prompt_rules = build_module_lock_prompt_rules(scopes, web_search_enabled=False)
    assert "library_read" in prompt_rules
    assert "成相烧结" in prompt_rules
    assert "二烧" in prompt_rules
    assert "严禁输出" in prompt_rules

    # 2. Offline redirect markdown uses natural prose with zero banned jargon
    redirect_spec = {
        "domain_id": "lfp",
        "domain_name": "磷酸铁锂（LFP）",
        "current_module_id": "M6",
        "current_module_name": "工具与手段",
        "target_module_id": "M2",
        "target_module_name": "制备与工艺",
        "target_status": "mounted",
        "target_version": "1.0.0+import.13",
        "target_term_count": 95,
        "target_session_id": None,
        "reason": "该问题主要涉及「制备与工艺」，完整内容未收录在当前打开的「工具与手段」知识库中。",
        "question": "磷酸铁锂一烧是什么意思",
    }
    md = format_module_redirect_markdown(redirect_spec)
    for bad in BANNED_BOUNDARY_JARGON:
        assert bad not in md, f"Banned jargon {bad!r} leaked into redirect markdown"
    assert "未收录" in md

    # 3. Contract guard catches robotic jargon leak
    jargon_answer = (
        "本会话锁定的是工具与手段范围，一次烧结属于被观测的制备工艺动作本身，不在当前锁定范围内，不能越界代答。\n\n"
        f"```qa-module-redirect\n{json.dumps(redirect_spec, ensure_ascii=False)}\n```"
    )
    issues = check_qa_turn_contract(
        answer_text=jargon_answer,
        citations=[],
        scopes=scopes,
        data_dir=data_dir,
        session_dir=sdir,
    )
    assert any("boundary_jargon_leak" in x for x in issues)

    # 4. Accurate 2-3 sentence LFP definition + natural guidance + redirect passes BOTH contract guard & hillclimb grader
    clean_answer = (
        "在磷酸铁锂（LFP）固相法制备语境中，「一烧」专指前驱体经混合研磨与喷雾干燥后，"
        "在惰性气氛下只经过一次高温成相烧结（单次烧结，工业辊道窑常聚焦 680–800 ℃ 一次完成还原、碳化与成相）的工艺路线；"
        "它主要用来区别于先低温预烧脱除挥发分、再经高温二次烧结完成晶化与碳包覆的两段式「二烧」工艺。\n\n"
        "当前打开的是「工具与手段」知识库（侧重检测仪器与表征方法）；完整的烧结温区曲线、装备参数与一烧/二烧工艺对比收录在「制备与工艺」知识库，可点击下方建议条一键切换深挖。\n\n"
        f"```qa-module-redirect\n{json.dumps(redirect_spec, ensure_ascii=False, indent=2)}\n```"
    )
    clean_issues = check_qa_turn_contract(
        answer_text=clean_answer,
        citations=[],
        scopes=scopes,
        data_dir=data_dir,
        session_dir=sdir,
    )
    assert clean_issues == []

    # Verify compatibility with .agents/hillclimb/qa-grounded/grader.py
    grader_dir = Path(__file__).resolve().parents[2] / ".agents" / "hillclimb" / "qa-grounded"
    if (grader_dir / "grader.py").is_file():
        sys.path.insert(0, str(grader_dir))
        try:
            import grader as qa_grader

            res = qa_grader.grade_programmatic(
                case={
                    "id": "lfp_m6_to_m2_yishao",
                    "tags": ["module_redirect_mounted"],
                    "input": {"scopes": scopes},
                    "expected": {
                        "target_module_id": "M2",
                        "target_status": "mounted",
                    },
                },
                run={
                    "output": clean_answer,
                    "citations": [],
                    "stop_reason": "replied",
                    "tool_errors": 0,
                    "refused": False,
                },
                data_dir=data_dir,
            )
            assert res["grade"]["contract_pass"] == 1.0
            assert res["grade"]["boundary_correct"] == 1.0
        finally:
            if str(grader_dir) in sys.path:
                sys.path.remove(str(grader_dir))


def test_p1_qa_cite_cli_never_skips_verification_without_pydantic(tmp_path: Path) -> None:
    """P1-1: `qa_cite.py` verifies verbatim quotes even under stdlib-only Python and fails closed on missing data_dir."""
    import os
    import subprocess
    from workbench.qa_engine.qa_cite_cli import write_qa_cite_cli

    data_dir = _seed_lfp_mini_domain(tmp_path)
    sdir = tmp_path / "sess_cite"
    sdir.mkdir()
    cli_path = write_qa_cite_cli(sdir)

    # Simulate an isolated interpreter where `workbench` / `pydantic` cannot be imported
    clean_env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "ONTOLOGY_DATA_DIR": str(data_dir),
        "WORKBENCH_ALLOWED_SCOPES": "lfp@1.0.0+import.13",
        "PYTHONPATH": "",
    }
    proc_ok = subprocess.run(
        [
            sys.executable,
            "-S",
            str(cli_path),
            "add",
            "--ref",
            "1",
            "--domain",
            "lfp",
            "--source",
            "EIA_YUEYANG_LANGSAI",
            "--location",
            "物理第122页 ¶2",
            "--quote",
            "物料停留时间 21~28h，压力 5~30Pa。",
        ],
        env=clean_env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc_ok.returncode == 0, proc_ok.stderr
    assert "VERIFIED (verbatim_quote)" in proc_ok.stdout
    assert "跳过" not in proc_ok.stdout

    # Missing quote must WARN (not skip)
    proc_warn = subprocess.run(
        [
            sys.executable,
            "-S",
            str(cli_path),
            "add",
            "--ref",
            "2",
            "--domain",
            "lfp",
            "--source",
            "EIA_YUEYANG_LANGSAI",
            "--location",
            "物理第122页 ¶2",
            "--quote",
            "NON_EXISTENT_FABRICATED_SENTENCE_XYZ",
        ],
        env=clean_env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc_warn.returncode == 0
    assert "WARN (downgraded=source_summary)" in proc_warn.stdout

    # Missing ONTOLOGY_DATA_DIR must fail closed (non-zero exit, ERROR), never fake OK
    env_no_data = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONPATH": ""}
    proc_err = subprocess.run(
        [sys.executable, "-S", str(cli_path), "verify"],
        env=env_no_data,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc_err.returncode != 0
    assert "ERROR:" in proc_err.stderr


def test_p1_module_guard_redirect_template_has_no_hardcoded_m2_or_mounted() -> None:
    """P1-2: Redirect JSON template uses explicit placeholders for any target module & mounted/unbuilt."""
    scopes_m2 = [
        {
            "domain_id": "steel",
            "display_name": "钢铁",
            "version": "0.4",
            "module_id": "M2",
        }
    ]
    prompt = build_module_lock_prompt_rules(scopes_m2, web_search_enabled=True)
    assert '"target_module_id":"M2"' not in prompt
    assert '"target_status":"mounted"' not in prompt
    assert "mounted 或 unbuilt" in prompt
    assert "严禁填 M2" in prompt


def test_p1_coalesced_column_table_preserves_target_column_block_anchors() -> None:
    """P1-3: Column-major `table_card` preserves `column_blocks` with `block_index` & `is_target`."""
    blocks = [
        {"block_index": 885, "section_title": "物理第70页", "para_label": "¶3", "para_no": 3, "pdf_page": 70, "text": "表 3.4-6"},
        {"block_index": 886, "section_title": "物理第70页", "para_label": "¶4", "para_no": 4, "pdf_page": 70, "text": "名称\n新鲜水\n电\n保护氮气"},
        {"block_index": 887, "section_title": "物理第70页", "para_label": "¶5", "para_no": 5, "pdf_page": 70, "text": "单位\nt/a\n万kW·h/a\n万m²/a"},
        {"block_index": 888, "section_title": "物理第70页", "para_label": "¶6", "para_no": 6, "pdf_page": 70, "text": "消耗量\n553386\n2830.75\n1975.68"},
        {"block_index": 889, "section_title": "物理第70页", "para_label": "¶7", "para_no": 7, "pdf_page": 70, "text": "来源\n园区\n园区\n自制"},
    ]
    groups = coalesce_reader_blocks(blocks, target_block_index=888, doc_title="太仆寺旗环评报告书")
    table_cards = [g for g in groups if g["kind"] == "table_card"]
    assert len(table_cards) == 1
    tc = table_cards[0]
    assert tc["layout"] == "table"
    assert tc["is_target"] is True
    assert tc["target_block_index"] == 888
    col_blocks = tc["column_blocks"]
    assert [c["block_index"] for c in col_blocks] == [886, 887, 888, 889]
    assert [c["is_target"] for c in col_blocks] == [False, False, True, False]

