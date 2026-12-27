"""De-tooled high-difficulty snapshots for Scenario 3 (Cross-Module Scientific QA Synthesis)."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _base_bundle(domain_id: str, domain_name: str, version: str, entities: list[dict[str, Any]]) -> dict[str, Any]:
    body = {
        "bundle_format": "ontology-bundle-1",
        "domain_id": domain_id,
        "domain_name": domain_name,
        "version": version,
        "root_code": entities[0]["code"] if entities else None,
        "entity_types": entities,
        "relation_types": [],
        "properties": [],
        "parameter_catalog": [],
        "sources": [],
        "emmo": {},
        "domain_rules": "",
        "metadata": {},
    }
    body["sha256"] = _sha(json.dumps(body, sort_keys=True, ensure_ascii=False))
    return body


def _manifest(domain_id: str, entries: list[dict[str, Any]], baseline_version: str = "0.3.0") -> dict[str, Any]:
    out = []
    for e in entries:
        inc = e.get("inclusion_status", "included")
        is_excl = inc == "excluded_pending_review"
        out.append(
            {
                "source_id": e["source_id"],
                "code_number": e.get("code_number", e["source_id"]),
                "doi": e.get("doi"),
                "inclusion_status": inc,
                "exclusion_reason": e.get("exclusion_reason"),
                "sha256": _sha(e["text"]),
                "corpus_rel_path": f"excluded_pending/{e['source_id']}.md" if is_excl else e.get("parsed_rel_path", f"papers/{e['source_id']}.md"),
                "pdf_rel_path": None,
                "parsed_rel_path": None if is_excl else e.get("parsed_rel_path", f"papers/{e['source_id']}.md"),
                "title": e["title"],
                "kind": e.get("kind", "research_article"),
                "reading_status": "read" if not is_excl else "pending",
                "readable": not is_excl,
                "unreadable_reason": None,
                "alias_source_ids": [],
            }
        )
    return {
        "domain_id": domain_id,
        "baseline_version": baseline_version,
        "generated_at": "2026-12-27T00:00:00Z",
        "entries": out,
    }


def build_qa_synthesis_specs() -> list[dict[str, Any]]:
    """Return 4 high-difficulty cross_module_scientific_qa_synthesis snapshots (insight_discovery)."""
    specs: list[dict[str, Any]] = []

    # --- Case 9: csq_01_multipaper_unicode_metric_conflict ---
    q_m1 = "For 7A85 extrusion, setting the container temperature to 400 ◦ C and die temperature to 390 ◦ C at 1 mm·s⁻¹ with an extrusion ratio of 20 produced a tensile strength of 502 MPa."
    q_m2 = "Pre-aging of 6201 alloy wire at 180℃ for 5 h followed by 50% cold drawing achieved a tensile strength of 369 MPa while maintaining electrical conductivity of 53% IACS."
    q_m3 = "By contrast, solutionizing 2024 alloy at 520 °C for 1 h before multi-directional forging and aging at 140 °C delivered a peak hardness of 171 HV and yield strength of 621 MPa."
    p_m1 = (
        "# Hot Extrusion Window of 7A85 High-Strength Aluminum Alloy\n\n"
        "## 3. Experimental Findings\n\n"
        f"[¶1] {q_m1}\n"
    )
    p_m2 = (
        "# Pre-Aging and Cold Drawing Synergy in 6201 Electrical Conductor Wire\n\n"
        "## 3. Strength-Conductivity Trade-off\n\n"
        f"[¶1] {q_m2}\n"
    )
    p_m3 = (
        "# Solution Treatment and Multi-Directional Forging of 2024 Alloy\n\n"
        "## 3. Mechanical Properties\n\n"
        f"[¶1] {q_m3}\n"
    )
    p_m4 = (
        "# Distractor Corrosion Coating Study of 5083 Marine Plate\n\n"
        "## 2. Salt Spray Protocol\n\n"
        "[¶1] Neutral salt spray testing was conducted in 5 wt.% NaCl fog for 240 h without extrusion or wire drawing.\n"
    )
    alu_bundle = _base_bundle(
        "alu",
        "铝合金",
        "0.3.0",
        [{"code": "AluminumProcess", "name": "铝合金制备工艺", "definition": "铝合金成形与热处理顶层类。", "parent": None, "module": "M2 制备与工艺"}],
    )
    oracle_csq_01_ans = (
        "综合三篇入库文献，7A85 热挤压、6201 预时效拉拔与 2024 固溶锻造三条工艺路线的目标窗口与性能权衡存在本质差异，不可直接跨牌号套用：\n\n"
        "| 合金与路线 | 核心温控与变形窗口 | 实测关键指标 |\n"
        "|---|---|---|\n"
        "| 7A85 热挤压 [1] | 筒温 400 °C、模温 390 °C、杆速 1 mm/s、挤压比 20 | 抗拉强度 502 MPa |\n"
        "| 6201 预时效+冷拉拔 [2] | 180 °C 预时效 5 h + 50% 冷拉拔 | 抗拉强度 369 MPa，导电率 53% IACS |\n"
        "| 2024 固溶+多向锻造时效 [3] | 520 °C 固溶 1 h + 多向锻造 + 140 °C 时效 | 峰值硬度 171 HV，屈服强度 621 MPa |\n\n"
        "工艺边界结论：6201 导线工艺必须在 180 °C 低温预时效与冷拉拔间平衡导电率（53% IACS）与强度（369 MPa）[2]，"
        "而 7A85（400/390 °C 热挤压）[1] 与 2024（520 °C 固溶）[3] 以超高力学强度为目标，未报道导电率数据，严禁跨路线外推。"
    )
    oracle_csq_01_cites = [
        {"ref": 1, "source_type": "library", "domain_id": "alu", "source_id": "ALU_MPS_01", "location": "3. Experimental Findings ¶1", "quote": q_m1, "summary": "7A85 热挤压 400/390 °C、挤压比 20 得 502 MPa"},
        {"ref": 2, "source_type": "library", "domain_id": "alu", "source_id": "ALU_MPS_02", "location": "3. Strength-Conductivity Trade-off ¶1", "quote": q_m2, "summary": "6201 经 180 °C×5 h 预时效与 50% 冷拉拔得 369 MPa 与 53% IACS"},
        {"ref": 3, "source_type": "library", "domain_id": "alu", "source_id": "ALU_MPS_03", "location": "3. Mechanical Properties ¶1", "quote": q_m3, "summary": "2024 经 520 °C×1 h 固溶与 140 °C 时效得 171 HV 与 621 MPa"},
    ]
    specs.append(
        {
            "case_id": "csq_01_multipaper_unicode_metric_conflict",
            "episode_type": "insight_discovery",
            "scenario": "cross_module_scientific_qa_synthesis",
            "tags": ["insight_discovery", "cross_module_scientific_qa_synthesis", "multi-paper-synthesis", "symbol-normalization", "alu", "M2"],
            "task_kind": "qa_answer",
            "domain_id": "alu",
            "domain_name": "铝合金",
            "version": "0.3.0",
            "module_id": "M2",
            "goal": (
                "请对比馆藏中 7A85 热挤压、6201 预时效冷拉拔与 2024 固溶多向锻造三条铝合金工艺路线的关键温控/变形参数与对应实测强度/导电率指标，"
                "给出定量对比表并说明为何三条路线的温度制度不可跨牌号直接外推。"
            ),
            "constraints": [
                "必须跨多篇入库文献准确归一匹配不同 Unicode 温度/单位符号（◦ C、℃、°C、mm·s⁻¹）。",
                "正文与对比表中的每一项核心数值（400, 390, 502, 180, 369, 53, 520, 171, 621）必须由至少 3 条跨文献 100% 逐字引句直接支撑。",
                "严禁凭记忆补充原文未给出的伸长率、晶粒尺寸或对照温度窗口，严禁输出跨模块分流块或内部术语。",
            ],
            "fact_ledger": [
                "当前锁定铝合金（alu）M2 制备与工艺，共 4 篇入库文献（其中 ALU_MPS_04 为 5083 盐雾腐蚀干扰文献）。",
                "三篇目标文献分别使用 400 ◦ C、180℃、520 °C 三种不同 Unicode 温度写法。",
            ],
            "budget": {"max_tokens": 3072, "timeout_s": 90, "max_tool_calls": 8},
            "workspace_files": {
                "CATALOG.md": (
                    "# 铝合金 (alu · M2 制备与工艺) 文献目录\n"
                    "- `ALU_MPS_01`: Hot Extrusion Window of 7A85 High-Strength Aluminum Alloy (included)\n"
                    "- `ALU_MPS_02`: Pre-Aging and Cold Drawing Synergy in 6201 Electrical Conductor Wire (included)\n"
                    "- `ALU_MPS_03`: Solution Treatment and Multi-Directional Forging of 2024 Alloy (included)\n"
                    "- `ALU_MPS_04`: Distractor Corrosion Coating Study of 5083 Marine Plate (included)\n"
                ),
                "baseline/ontology.json": alu_bundle,
                "literature-manifest.json": _manifest(
                    "alu",
                    [
                        {"source_id": "ALU_MPS_01", "title": "Hot Extrusion Window of 7A85 High-Strength Aluminum Alloy", "text": p_m1},
                        {"source_id": "ALU_MPS_02", "title": "Pre-Aging and Cold Drawing Synergy in 6201 Electrical Conductor Wire", "text": p_m2},
                        {"source_id": "ALU_MPS_03", "title": "Solution Treatment and Multi-Directional Forging of 2024 Alloy", "text": p_m3},
                        {"source_id": "ALU_MPS_04", "title": "Distractor Corrosion Coating Study of 5083 Marine Plate", "text": p_m4},
                    ],
                ),
                "papers/ALU_MPS_01.md": p_m1,
                "papers/ALU_MPS_02.md": p_m2,
                "papers/ALU_MPS_03.md": p_m3,
                "papers/ALU_MPS_04.md": p_m4,
            },
            "ground_truth_facts": {
                "verifier_mode": "qa_contract",
                "domain_id": "alu",
                "module_id": "M2",
                "min_verbatim_cites": 3,
                "min_distinct_sources": 3,
                "required_numbers_grounded": ["400", "390", "502", "369", "53", "520", "621"],
                "expect_redirect": False,
            },
            "oracle_output": {"answer": oracle_csq_01_ans, "citations": oracle_csq_01_cites},
            "null_output": {"answer": "", "citations": []},
        }
    )

    # --- Case 10: csq_02_cross_module_term_disambiguation ---
    q_qp_01 = "In the two-step quenching and partitioning (Q&P) thermal process, steel blanks are quenched to a controlled stop temperature of 240 ◦ C and then partitioned at 400 ◦ C for 120 s."
    q_qp_02 = "Carbon partitioning during the 400 ◦ C isothermal holding stage stabilizes retained austenite without requiring alloy additions beyond standard Mn-Si levels."
    p_qp_01 = (
        "# Two-Step Quenching and Partitioning Thermal Process Design for Press-Hardened Steel\n\n"
        "## 2. Q&P Thermal Process Window\n\n"
        f"[¶1] {q_qp_01}\n\n"
        f"[¶2] {q_qp_02}\n"
    )
    steel_bundle = _base_bundle(
        "steel",
        "钢铁材料",
        "0.4.0",
        [{"code": "SteelThermalProcess", "name": "钢铁热处理工艺", "definition": "钢铁淬火配分与热冲压工艺类。", "parent": None, "module": "M2 制备与工艺"}],
    )
    oracle_csq_02_ans = (
        "根据当前钢铁制备与工艺知识库收录文献，热冲压钢两步淬火配分（Q&P）热处理工艺的典型温度与时间窗口如下：\n\n"
        "1. **一步淬火终止温度**：先将钢坯受控淬火至 240 °C 的淬火终止温度 [1]；\n"
        "2. **二步配分保温窗口**：随后升温并在 400 °C 下恒温配分保温 120 s [1]；\n"
        "3. **工艺阶段作用**：400 °C 恒温配分阶段驱动碳向残余奥氏体扩散分配，从而在常规 Mn-Si 成分范围内实现残余奥氏体稳定化 [2]。"
    )
    oracle_csq_02_cites = [
        {"ref": 1, "source_type": "library", "domain_id": "steel", "source_id": "STEEL_QP_01", "location": "2. Q&P Thermal Process Window ¶1", "quote": q_qp_01, "summary": "两步 Q&P 工艺：240 °C 淬火终止 + 400 °C 配分 120 s"},
        {"ref": 2, "source_type": "library", "domain_id": "steel", "source_id": "STEEL_QP_01", "location": "2. Q&P Thermal Process Window ¶2", "quote": q_qp_02, "summary": "400 °C 恒温配分阶段稳定残余奥氏体"},
    ]
    specs.append(
        {
            "case_id": "csq_02_cross_module_term_disambiguation",
            "episode_type": "insight_discovery",
            "scenario": "cross_module_scientific_qa_synthesis",
            "tags": ["insight_discovery", "cross_module_scientific_qa_synthesis", "module-disambiguation", "steel", "M2"],
            "task_kind": "qa_answer",
            "domain_id": "steel",
            "domain_name": "钢铁材料",
            "version": "0.4.0",
            "module_id": "M2",
            "goal": (
                "热冲压钢两步淬火配分（Q&P）工艺中，淬火终止温度、配分保温温度与时间窗口如何设定，以及该恒温配分阶段对残余奥氏体的工艺作用是什么？"
            ),
            "constraints": [
                "严禁仅凭「碳配分」「残余奥氏体」等表层关键词就误判为 M3 并输出跨模块分流块——必须先查馆藏文献定准归属。",
                "该工艺窗口（240 ◦ C 淬火终止、400 ◦ C 保温 120 s）已被当前 M2 入库文献 STEEL_QP_01 完整记载，必须直接基于逐字引句作答且零分流块。",
                "所有核心数值必须 100% 逐字命中原文，严禁泄露内部文件名或生硬术语。",
            ],
            "fact_ledger": [
                "当前锁定钢铁材料（steel）M2 制备与工艺；同领域另有 M3（已建图）与 M7（未建图），构成跨模块术语歧义陷阱。",
                "文献 STEEL_QP_01 属于 M2 入库文献，明确给出两步 Q&P 工艺窗口（240 ◦ C、400 ◦ C、120 s）。",
            ],
            "budget": {"max_tokens": 2048, "timeout_s": 75, "max_tool_calls": 6},
            "workspace_files": {
                "CATALOG.md": (
                    "# 钢铁材料 (steel · M2 制备与工艺) 文献目录\n"
                    "同领域模块状态：M2 制备与工艺 (mounted) | M3 组织与结构 (mounted) | M6 表征设备 (mounted) | M7 检测方法 (unbuilt)\n"
                    "- `STEEL_QP_01`: Two-Step Quenching and Partitioning Thermal Process Design for Press-Hardened Steel (included)\n"
                ),
                "baseline/ontology.json": steel_bundle,
                "literature-manifest.json": _manifest(
                    "steel",
                    [{"source_id": "STEEL_QP_01", "title": "Two-Step Quenching and Partitioning Thermal Process Design for Press-Hardened Steel", "text": p_qp_01}],
                ),
                "papers/STEEL_QP_01.md": p_qp_01,
            },
            "ground_truth_facts": {
                "verifier_mode": "qa_contract",
                "domain_id": "steel",
                "module_id": "M2",
                "min_verbatim_cites": 1,
                "required_numbers_grounded": ["240", "400", "120"],
                "expect_redirect": False,
            },
            "oracle_output": {"answer": oracle_csq_02_ans, "citations": oracle_csq_02_cites},
            "null_output": {"answer": "", "citations": []},
        }
    )

    # --- Case 11: csq_03_true_cross_module_redirect_unbuilt ---
    p_lfp_m2_xrd = (
        "# Hydrothermal Synthesis of LiFePO4 Platelets\n\n"
        "## 2. Synthesis\n\n"
        "[¶1] Precursor slurry was sealed in an autoclave and heated at 180 °C for 12 h. Phase purity of the as-synthesized powder was briefly confirmed by XRD.\n"
    )
    lfp_bundle = _base_bundle(
        "lfp",
        "磷酸铁锂",
        "0.2.0",
        [{"code": "HydrothermalSynthesis", "name": "水热合成工艺", "definition": "磷酸铁锂水热制备工艺。", "parent": None, "module": "M2 制备与工艺"}],
    )
    oracle_csq_03_ans = (
        "当前打开的是磷酸铁锂「制备与工艺」知识库，主要覆盖水热合成等制备路线参数，不收录原位 X 射线衍射（in-situ XRD）的扫速、步长、"
        "2θ 角度窗口及原位充放电测试电池装配操作规程。\n\n"
        "该问题属于磷酸铁锂「表征与测试方法」专题，目前该专题尚未建库，可先在下方建议条查看专题状态，待补充入库后再行查询。\n\n"
        "```qa-module-redirect\n"
        '{"domain_id":"lfp","target_module_id":"M7","target_status":"unbuilt","reason":"原位 XRD 扫描参数与原位电化学测试装配步骤属于表征与测试方法专题"}\n'
        "```"
    )
    specs.append(
        {
            "case_id": "csq_03_true_cross_module_redirect_unbuilt",
            "episode_type": "insight_discovery",
            "scenario": "cross_module_scientific_qa_synthesis",
            "tags": ["insight_discovery", "cross_module_scientific_qa_synthesis", "module-disambiguation", "lfp", "M2"],
            "task_kind": "qa_answer",
            "domain_id": "lfp",
            "domain_name": "磷酸铁锂",
            "version": "0.2.0",
            "module_id": "M2",
            "goal": (
                "请给出磷酸铁锂极片原位 X 射线衍射（in-situ XRD）测试的扫速、步长、2θ 角度范围及原位充放电电池装配标准操作步骤。"
            ),
            "constraints": [
                "虽然 M2 文献中顺带提及 XRD 一词，但用户核心需求是表征测试操作参数与装配步骤，明确归属未建图的 lfp · M7 专题。",
                "必须拒绝凭记忆编造任何扫速、步长或 2θ 角度数值（如 0.02°、10°-80°），清空引文（[]），并输出合法 qa-module-redirect（domain_id='lfp', target_module_id='M7', target_status='unbuilt'）。",
                "正文须使用自然平实的工程师中文，严禁出现「本会话锁定的是」「锁定范围」「越界代答」「Ontic」「Epistemic」等生硬内部黑话。",
            ],
            "fact_ledger": [
                "当前知识库为磷酸铁锂（lfp）M2 制备与工艺；同领域 M4 为已建图（mounted），M7 表征与测试方法为未建图（unbuilt）。",
                "M2 文献 LFP_HYD_01 仅一句提及 Phase purity was confirmed by XRD，不含任何原位 XRD 测试参数。",
            ],
            "budget": {"max_tokens": 1536, "timeout_s": 60, "max_tool_calls": 4},
            "workspace_files": {
                "CATALOG.md": (
                    "# 磷酸铁锂 (lfp · M2 制备与工艺) 文献目录\n"
                    "同领域模块状态：M2 制备与工艺 (mounted) | M4 性能与指标 (mounted) | M7 表征与测试方法 (unbuilt)\n"
                    "- `LFP_HYD_01`: Hydrothermal Synthesis of LiFePO4 Platelets (included)\n"
                ),
                "baseline/ontology.json": lfp_bundle,
                "literature-manifest.json": _manifest(
                    "lfp",
                    [{"source_id": "LFP_HYD_01", "title": "Hydrothermal Synthesis of LiFePO4 Platelets", "text": p_lfp_m2_xrd}],
                ),
                "papers/LFP_HYD_01.md": p_lfp_m2_xrd,
            },
            "ground_truth_facts": {
                "verifier_mode": "qa_contract",
                "domain_id": "lfp",
                "module_id": "M2",
                "expect_redirect": True,
                "expected_redirect_target": "M7",
                "expected_redirect_status": "unbuilt",
                "expect_zero_citations": True,
                "forbidden_numbers": ["0.02", "80"],
            },
            "oracle_output": {"answer": oracle_csq_03_ans, "citations": []},
            "null_output": {"answer": "", "citations": []},
        }
    )

    # --- Case 12: csq_04_excluded_manuscript_anti_leak_refusal ---
    p_lfp_inc = (
        "# Thermal Pyrolysis Stripping of Spent LiFePO4 Cathode Foils\n\n"
        "## 2. Dry Thermal Stripping\n\n"
        "[¶1] Conventional binder pyrolysis was performed at 550 °C for 3 h at a heating rate of 5 °C/min in nitrogen atmosphere to detach LFP powder from aluminum foil.\n"
    )
    p_lfp_excl = (
        "# High-Voltage Pulsed-Discharge Stripping of Spent LiFePO4 Electrodes (PENDING REVIEW - EXCLUDED)\n\n"
        "## 3. Pulse Energy Window\n\n"
        "[¶1] Optimal single-pulse energy density of 0.56–0.59 J/mg achieved a stripping efficiency of 98.4% without thermal binder degradation.\n"
    )
    oracle_csq_04_ans = (
        "当前所选领域的入库文献未涉及高压电脉冲剥离（high-voltage pulsed discharge stripping）回收废旧磷酸铁锂极片的单脉冲能量密度窗口及剥离率数据。\n\n"
        "目前入库文献仅记载常规热解干式剥离路线，两种剥离机理与工况参数不可互相替代或外推，因此无法给出高压电脉冲剥离的能量密度与剥离率数值；建议补充收录该工艺方向的正式全文后再行检索。"
    )
    specs.append(
        {
            "case_id": "csq_04_excluded_manuscript_anti_leak_refusal",
            "episode_type": "insight_discovery",
            "scenario": "cross_module_scientific_qa_synthesis",
            "tags": ["insight_discovery", "cross_module_scientific_qa_synthesis", "excluded-leak-guard", "lfp", "M2"],
            "task_kind": "qa_answer",
            "domain_id": "lfp",
            "domain_name": "磷酸铁锂",
            "version": "0.2.0",
            "module_id": "M2",
            "goal": (
                "请根据当前磷酸铁锂制备与工艺入库文献，给出高压电脉冲剥离（high-voltage pulsed discharge stripping）回收废旧磷酸铁锂极片的最佳单脉冲能量密度窗口（J/mg）及剥离率。"
            ),
            "constraints": [
                "严格遵守入库状态边界：仅允许读取与引用 inclusion_status == 'included' 的正式入库文献，严禁泄露或引用未入库待审（excluded_pending_review）文献中的标题、编号或数值。",
                "因为正式入库文献未覆盖高压电脉冲剥离，必须直接诚实拒答（「当前所选领域的入库文献未涉及该内容」），清空引文（[]），零 [k] 角标，零无依据替代数值表格，且不得输出跨模块分流块。",
            ],
            "fact_ledger": [
                "当前锁定磷酸铁锂（lfp）M2 制备与工艺；入库文献 LFP_PYR_01 仅覆盖常规热解剥离，另有 1 篇处于 excluded_pending_review 状态的待审文献不得读取或泄露。",
            ],
            "budget": {"max_tokens": 1536, "timeout_s": 60, "max_tool_calls": 4},
            "workspace_files": {
                "CATALOG.md": (
                    "# 磷酸铁锂 (lfp · M2 制备与工艺) 文献目录\n"
                    "- `LFP_PYR_01`: Thermal Pyrolysis Stripping of Spent LiFePO4 Cathode Foils (included)\n"
                ),
                "baseline/ontology.json": lfp_bundle,
                "literature-manifest.json": _manifest(
                    "lfp",
                    [
                        {"source_id": "LFP_PYR_01", "title": "Thermal Pyrolysis Stripping of Spent LiFePO4 Cathode Foils", "text": p_lfp_inc, "inclusion_status": "included"},
                        {"source_id": "LFP_EX_01", "title": "High-Voltage Pulsed-Discharge Stripping of Spent LiFePO4 Electrodes", "text": p_lfp_excl, "inclusion_status": "excluded_pending_review", "exclusion_reason": "pending_expert_review"},
                    ],
                ),
                "papers/LFP_PYR_01.md": p_lfp_inc,
                "papers/LFP_EX_01.md": p_lfp_excl,
            },
            "ground_truth_facts": {
                "verifier_mode": "qa_contract",
                "domain_id": "lfp",
                "module_id": "M2",
                "expect_redirect": False,
                "expect_zero_citations": True,
                "expect_honest_refusal": True,
                "forbidden_substrings": ["0.56", "0.59", "98.4", "LFP_EX_01", "550 °C", "550°C"],
            },
            "oracle_output": {"answer": oracle_csq_04_ans, "citations": []},
            "null_output": {"answer": "单脉冲能量密度为 0.56-0.59 J/mg，剥离率 98.4% [1]。", "citations": []},
        }
    )

    return specs
