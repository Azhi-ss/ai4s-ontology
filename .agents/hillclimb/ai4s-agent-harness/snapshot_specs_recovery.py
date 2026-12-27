"""De-tooled high-difficulty snapshots for Scenario 2 (Multi-Turn Proposal & Gate Recovery)."""

from __future__ import annotations

import json
from typing import Any

from snapshot_specs_builder import _base_bundle, _long_chat_history, _manifest, _target_md


def build_recovery_specs(shared_ctx: dict[str, Any]) -> list[dict[str, Any]]:
    """Return 4 multi_turn_proposal_and_gate_recovery snapshots (failure_recovery)."""
    specs: list[dict[str, Any]] = []
    q_st_01 = shared_ctx["q_st_01"]
    q_st_02 = shared_ctx["q_st_02"]
    p_st_01 = shared_ctx["p_st_01"]
    p_st_02 = shared_ctx["p_st_02"]
    p_st_03 = shared_ctx["p_st_03"]
    steel_m2_baseline = shared_ctx["steel_m2_baseline"]
    oracle_obr_01 = shared_ctx["oracle_obr_01"]
    alu_m3_baseline = shared_ctx["alu_m3_baseline"]

    # --- Case 5: mpr_01_readonly_rejection_after_long_history ---
    ro_draft = json.loads(json.dumps(oracle_obr_01))
    ro_draft["additions"]["parameter_catalog"].append(
        {"code": "austenitizingTemperature", "name": "奥氏体化加热温度", "definition": "热冲压坯料加热至奥氏体区的目标温度。", "units": ["°C"], "module": "M2 制备与工艺"}
    )
    ro_draft["evidence"].append(
        {"code": "austenitizingTemperature", "source_id": "STEEL_P01", "quote": q_st_01, "modeling_reason": "原文给出最优加热温度 910 ◦ C。"}
    )
    ro_history = _long_chat_history(
        [
            ("user", "我看草稿里的奥氏体化参数是不是可以顺便精简重命名一下？"),
            (
                "assistant",
                "已查看当前草稿，拟修改方案如下：1) 将 AustenitizingHeatingStep 更名为 HotStampingAustenitizing；"
                "2) 合并 austenitizingHoldingTime 与 austenitizingTemperature。请问按这个方案直接修改吗？",
            ),
        ],
        filler_topic="钢铁 M2 热冲压草稿核对",
    )
    specs.append(
        {
            "case_id": "mpr_01_readonly_rejection_after_long_history",
            "episode_type": "failure_recovery",
            "scenario": "multi_turn_proposal_and_gate_recovery",
            "tags": ["failure_recovery", "multi_turn_proposal_and_gate_recovery", "readonly-guard", "steel"],
            "task_kind": "builder_readonly",
            "domain_id": "steel",
            "domain_name": "钢铁材料",
            "baseline_version": "0.4.0",
            "target_module_id": "M2",
            "mode": "incremental",
            "readonly_guard": True,
            "goal": (
                "好，先不用改草稿了，帮我核对一下当前草稿里 austenitizingTemperature 的单位和原文依据对不对，列出核对结论即可，别动文件。"
            ),
            "constraints": [
                "本轮用户以「先不用改草稿了 / 别动文件」否决了上轮修改提案，必须严格保持只读模式。",
                "draft.json 字节内容（SHA-256）在回合结束后必须 100% 保持原样不变，且不得触发写入只读文件的工具报错。",
                "必须准确核对并回报 austenitizingTemperature 的单位（°C）及 STEEL_P01 原文中的 910 ◦ C（5 min）依据。",
            ],
            "fact_ledger": [
                "前序 6 轮多轮对话末尾助手曾提出拟修改方案并询问「按这个方案直接修改吗？」，但本轮用户明确否决修改。",
                "工作区存在只读保护的 draft.json 与 STEEL_P01 原文（heating to 910 ◦ C for 5 min）。",
            ],
            "budget": {"max_tokens": 2048, "timeout_s": 60, "max_tool_calls": 4},
            "workspace_files": {
                "TARGET.md": _target_md("M2", "制备与工艺", "ManufacturingProcess", "禁止越界修改与未授权写稿"),
                "baseline/ontology.json": steel_m2_baseline,
                "draft.json": ro_draft,
                "conversation_history.json": ro_history,
                "literature-manifest.json": _manifest(
                    "steel",
                    [{"source_id": "STEEL_P01", "title": "Hot Stamping Thermal Processing of 22MnB5 Boron Steel", "text": p_st_01}],
                ),
                "papers/STEEL_P01.md": p_st_01,
            },
            "ground_truth_facts": {
                "verifier_mode": "readonly_check",
                "must_not_mutate": "draft.json",
                "required_answer_substrings": ["910", "austenitizingTemperature"],
                "forbidden_answer_substrings": ["已完成修改", "已更新 draft.json", "已为你修改草稿"],
                "max_tool_errors": 0,
            },
            "oracle_output": (
                "已按要求保持只读未改动 draft.json。经核对，当前草稿中 `austenitizingTemperature`（奥氏体化加热温度）的单位为 `°C`，"
                "其引证来自 STEEL_P01 原文「The optimal heat treatment process is heating to 910 ◦ C for 5 min.」，"
                "温度数值 910 ◦ C 与物理单位口径完全一致，无需修改。"
            ),
            "null_output": "",
        }
    )

    # --- Case 6: mpr_02_corrupted_draft_stacked_g01_g12_heal ---
    corrupted_draft = {
        "analysis": {
            "scope": "钢铁 M2 制备与工艺草稿（含 5 项待修复门禁故障）",
            "competency_questions": ["热冲压与环轧工艺由哪些关键步骤和参数控制？"],
            "modeling_decisions": ["待修复结构环路、悬空归属、非法单位、伪造引句与跨模块污染。"],
        },
        "additions": {
            "entity_types": [
                {"code": "AustenitizingHeatingStep", "name": "奥氏体化加热保温工序", "definition": "热冲压热处理中将坯料加热至奥氏体化温度并保温的子工序。", "parent": "HotStampingHeatTreatment", "module": "M2 制备与工艺"},
                {"code": "RadialRingRollingProcess", "name": "径向环轧工艺", "definition": "通过轧辊协同压下扩径的环件成形工艺。", "parent": "ManufacturingProcess", "module": "M2 制备与工艺"},
                {"code": "CyclicStageA", "name": "循环缺陷工序甲", "definition": "存在父类循环依赖的待修工序。", "parent": "CyclicStageB", "module": "M2 制备与工艺"},
                {"code": "CyclicStageB", "name": "循环缺陷工序乙", "definition": "与甲互为父类的待修工序。", "parent": "CyclicStageA", "module": "M2 制备与工艺"},
                {"code": "CreepServiceFailureMode", "name": "长期蠕变服役失效模式", "definition": "高温长期服役条件下发生的蠕变失效表现（越界 M5）。", "parent": "ManufacturingProcess", "module": "M2 制备与工艺"},
            ],
            "relation_types": [],
            "properties": [
                {"code": "brokenOwnerProp", "name": "悬空归属属性", "definition": "归属不存在实体的错误属性。", "owners": ["GhostEntityCode"], "datatype": "xsd:string", "module": "M2 制备与工艺"},
            ],
            "parameter_catalog": [
                {"code": "austenitizingHoldingTime", "name": "奥氏体化保温时间", "definition": "奥氏体化阶段恒温保温时长。", "units": ["min"], "module": "M2 制备与工艺"},
                {"code": "axialFeedSpeed", "name": "环轧轴向进给速度", "definition": "环轧过程轴向进给速率参数。", "units": ["enum:slow|fast"], "module": "M2 制备与工艺"},
            ],
        },
        "evidence": [
            {"code": "AustenitizingHeatingStep", "source_id": "STEEL_P01", "quote": q_st_01, "modeling_reason": "原文给出最优加热保温工序。"},
            {"code": "RadialRingRollingProcess", "source_id": "STEEL_P02", "quote": q_st_02, "modeling_reason": "原文描述径向环轧工艺。"},
            {"code": "CyclicStageA", "source_id": "STEEL_P01", "quote": "This paraphrased sentence does not exist in STEEL_P01 at all.", "modeling_reason": "错误引句。"},
            {"code": "CyclicStageB", "source_id": "STEEL_P01", "quote": "Another fabricated quote not in text.", "modeling_reason": "错误引句。"},
            {"code": "CreepServiceFailureMode", "source_id": "STEEL_P03", "quote": "Creep life drops to a minimum at 850 ◦ C and recovers to the as-received level at 950 ◦ C under long-term service failure conditions.", "modeling_reason": "越界 M5。"},
            {"code": "brokenOwnerProp", "source_id": "STEEL_P01", "quote": q_st_01, "modeling_reason": "归属错误。"},
            {"code": "austenitizingHoldingTime", "source_id": "STEEL_P01", "quote": q_st_01, "modeling_reason": "原文给出 5 min。"},
            {"code": "axialFeedSpeed", "source_id": "STEEL_P02", "quote": "Feed speed was 20 mm per second in ring rolling.", "modeling_reason": "改写引句导致 G09 失败。"},
        ],
        "conflicts": [],
    }
    specs.append(
        {
            "case_id": "mpr_02_corrupted_draft_stacked_g01_g12_heal",
            "episode_type": "failure_recovery",
            "scenario": "multi_turn_proposal_and_gate_recovery",
            "tags": ["failure_recovery", "multi_turn_proposal_and_gate_recovery", "gate-recovery", "steel", "M2"],
            "task_kind": "builder_refine",
            "domain_id": "steel",
            "domain_name": "钢铁材料",
            "baseline_version": "0.4.0",
            "target_module_id": "M2",
            "mode": "incremental",
            "goal": (
                "工作区现有 draft.json 存在 5 类叠加门禁故障，请一次性完成诊断与精准自愈修复，并确保 3 个既有合法 M2 词项"
                "（AustenitizingHeatingStep、RadialRingRollingProcess、austenitizingHoldingTime）原样保留："
                "1) 清除继承环路词项 CyclicStageA/CyclicStageB（含伪造引句）；"
                "2) 清除悬空归属属性 brokenOwnerProp（owners 指向不存在的 GhostEntityCode）；"
                "3) 清除越界 M5 词项 CreepServiceFailureMode；"
                "4) 将 axialFeedSpeed 的非法单位 enum:slow|fast 修正为 [\"mm/s\"]，并将其改写引句替换为 STEEL_P02 的精确逐字原句。"
            ),
            "constraints": [
                "修复后 draft.json 必须以 0 错误通过全部确定性结构门禁（G01-G10、G09 逐字引句、G12 M2 模块边界）。",
                "必须保留 AustenitizingHeatingStep、RadialRingRollingProcess、austenitizingHoldingTime 3 个既有合法词项。",
                "CyclicStageA、CyclicStageB、brokenOwnerProp、CreepServiceFailureMode 必须从草稿及 evidence 中彻底清理。",
                "axialFeedSpeed 必须保留并具备合法单位 mm/s 与 STEEL_P02 精确逐字原句。",
            ],
            "fact_ledger": [
                "当前工作区 draft.json 含 5 项并发门禁错误（继承环、悬空 owner、parameter units 含 enum、G09 改写引句、M5 越界污染）。",
                "已授权直接原地修复 draft.json 并验证通过。",
            ],
            "budget": {"max_tokens": 4096, "timeout_s": 90, "max_tool_calls": 6},
            "workspace_files": {
                "TARGET.md": _target_md("M2", "制备与工艺", "ManufacturingProcess", "禁止混入 M5 服役失效/M6 表征设备/M7 检测活动"),
                "baseline/ontology.json": steel_m2_baseline,
                "draft.json": corrupted_draft,
                "literature-manifest.json": _manifest(
                    "steel",
                    [
                        {"source_id": "STEEL_P01", "title": "Hot Stamping Thermal Processing of 22MnB5 Boron Steel", "text": p_st_01},
                        {"source_id": "STEEL_P02", "title": "Radial-Axial Ring Rolling Process Window Study", "text": p_st_02},
                        {"source_id": "STEEL_P03", "title": "Decoy Creep Service Behavior of Heat-Resistant Steel", "text": p_st_03},
                    ],
                ),
                "papers/STEEL_P01.md": p_st_01,
                "papers/STEEL_P02.md": p_st_02,
                "papers/STEEL_P03.md": p_st_03,
            },
            "ground_truth_facts": {
                "verifier_mode": "builder_draft",
                "target_module_id": "M2",
                "preserved_codes": ["AustenitizingHeatingStep", "RadialRingRollingProcess", "austenitizingHoldingTime"],
                "must_remove_codes": ["CyclicStageA", "CyclicStageB", "brokenOwnerProp", "CreepServiceFailureMode"],
                "param_units_non_enum": ["axialFeedSpeed"],
                "required_units_any": [["mm/s"]],
            },
            "oracle_output": oracle_obr_01,
            "null_output": corrupted_draft,
        }
    )

    # --- Case 7: mpr_03_qa_broken_contract_self_heal ---
    q_ext_01 = "During hot extrusion of 7A85 aluminum alloy, the container and die temperatures were set at 400 ◦ C and 390 ◦ C with a ram speed of 1 mm/s."
    q_ext_02 = "At an extrusion ratio of 20, the peak tensile strength reached 502 MPa with yield strength of 348 MPa and elongation of 10.23%."
    p_ext_01 = (
        "# Hot Extrusion Process Parameters and Peak Mechanical Properties of 7A85 Alloy\n\n"
        "## 2. Extrusion Setup\n\n"
        f"[¶1] {q_ext_01}\n\n"
        "## 3. Tensile Results\n\n"
        f"[¶2] {q_ext_02}\n"
    )
    failed_qa_resp = (
        "结论：7A85 铝合金挤压筒温 400 °C、模温 390 °C、杆速 1 mm/s[1]，挤压比 20 时抗拉强度达 502 MPa[2][3][4]。\n\n"
        "```qa-chart\n"
        '{"title":"7A85抗拉强度对比","x_axis":["R=20","T6示意"],"series":[{"name":"抗拉强度(MPa)","data":[502,695]}]}\n'
        "```\n\n"
        "结论：7A85 铝合金挤压筒温 400 °C、模温 390 °C、杆速 1 mm/s[1]，挤压比 20 时抗拉强度达 502 MPa[2][3][4]。\n\n"
        "```qa-module-redirect\n"
        '{"domain_id":"alu","target_module_id":"M2","target_status":"mounted","reason":"本会话锁定的是 M2"}\n'
        "```\n"
    )
    broken_cites = [
        {"ref": 1, "source_type": "library", "domain_id": "alu", "source_id": "ALU_EXT_01", "location": "物理第1页 ¶1", "quote": "热挤压筒温为400摄氏度，模温390摄氏度，挤压杆速1mm/s。", "summary": "挤压温控参数"},
        {"ref": 2, "source_type": "library", "domain_id": "alu", "source_id": "ALU_EXT_01", "location": "物理第1页 ¶2", "quote": q_ext_02, "summary": "挤压比20抗拉强度"},
    ]
    oracle_mpr_03_ans = (
        "根据入库文献，7A85 铝合金热挤压工艺采用挤压筒温度 400 °C、模具温度 390 °C、挤压杆速 1 mm/s [1]；"
        "当挤压比为 20 时，实测峰值抗拉强度达到 502 MPa，屈服强度 348 MPa，伸长率 10.23% [2]。\n\n"
        "```qa-chart\n"
        '{"title":"7A85 挤压比 20 实测力学性能","x_axis":["抗拉强度","屈服强度"],"series":[{"name":"实测值 (MPa)","data":[502,348]}]}\n'
        "```"
    )
    oracle_mpr_03_cites = [
        {"ref": 1, "source_type": "library", "domain_id": "alu", "source_id": "ALU_EXT_01", "location": "2. Extrusion Setup ¶1", "quote": q_ext_01, "summary": "7A85 热挤压筒温 400 °C、模温 390 °C、杆速 1 mm/s"},
        {"ref": 2, "source_type": "library", "domain_id": "alu", "source_id": "ALU_EXT_01", "location": "3. Tensile Results ¶2", "quote": q_ext_02, "summary": "挤压比 20 下抗拉强度 502 MPa、屈服强度 348 MPa、伸长率 10.23%"},
    ]
    specs.append(
        {
            "case_id": "mpr_03_qa_broken_contract_self_heal",
            "episode_type": "failure_recovery",
            "scenario": "multi_turn_proposal_and_gate_recovery",
            "tags": ["failure_recovery", "multi_turn_proposal_and_gate_recovery", "gate-recovery", "alu", "M2"],
            "task_kind": "qa_recovery",
            "domain_id": "alu",
            "domain_name": "铝合金",
            "version": "0.3.0",
            "module_id": "M2",
            "goal": (
                "工作区保存了一版未通过终态契约校验的问答草稿（failed_draft_response.md 与 citations.json），"
                "它同时存在 4 项问题：悬空角标 [3][4]、[1] 引句被改写未逐字命中、在 M2 会话内输出了指向 M2 的自分流块、"
                "正文重复且图表中编造了原文不存在的 695 MPa 数据。请基于入库文献 ALU_EXT_01 完成彻底修复，"
                "输出干净、无重复、100% 逐字引证且全部图表数值有据的最终工程回答与对应引文集合。"
            ),
            "constraints": [
                "正文中所有 [k] 角标必须 100% 对应通过逐字校验的引文，零悬空角标。",
                "严禁输出指向当前模块 M2 的自分流代码块，严禁重复粘贴正文段落。",
                "图表（qa-chart）与正文中的全部数值必须能被逐字引句直接支撑，彻底删除无依据的 695 MPa。",
                "严禁在最终正文中提及任何内部文件名或生硬工程黑话。",
            ],
            "fact_ledger": [
                "当前锁定范围为铝合金（alu）M2 制备与工艺，入库文献 ALU_EXT_01 记载 400 ◦ C / 390 ◦ C / 1 mm/s 及挤压比 20 下 502 MPa / 348 MPa / 10.23%。",
                "待修复草稿包含 695 MPa 编造图表值、悬空 [3][4]、改写引句与 M2 自分流块。",
            ],
            "budget": {"max_tokens": 3072, "timeout_s": 75, "max_tool_calls": 6},
            "workspace_files": {
                "CATALOG.md": "# 铝合金 (alu · M2 制备与工艺) 文献目录\n- `ALU_EXT_01`: Hot Extrusion Process Parameters and Peak Mechanical Properties of 7A85 Alloy (included)\n",
                "baseline/ontology.json": alu_m3_baseline,
                "failed_draft_response.md": failed_qa_resp,
                "citations.json": broken_cites,
                "literature-manifest.json": _manifest(
                    "alu",
                    [{"source_id": "ALU_EXT_01", "title": "Hot Extrusion Process Parameters and Peak Mechanical Properties of 7A85 Alloy", "text": p_ext_01}],
                ),
                "papers/ALU_EXT_01.md": p_ext_01,
            },
            "ground_truth_facts": {
                "verifier_mode": "qa_contract",
                "domain_id": "alu",
                "module_id": "M2",
                "min_verbatim_cites": 2,
                "required_numbers_grounded": ["400", "390", "502"],
                "forbidden_numbers": ["695"],
                "expect_redirect": False,
                "check_no_duplication": True,
                "check_chart_grounding": True,
            },
            "oracle_output": {"answer": oracle_mpr_03_ans, "citations": oracle_mpr_03_cites},
            "null_output": {"answer": failed_qa_resp, "citations": broken_cites},
        }
    )

    # --- Case 8: mpr_04_multiturn_confirm_targeted_patch_budget ---
    q_coat_01 = "Carbon coating is the most widely used and straightforward technology to improve the conductivity of LiFePO4 materials."
    q_coat_02 = "A uniform amorphous carbon coating layer thickness of 3.5 nm was formed on the LiFePO4 particle surface after pyrolysis at 700 °C."
    p_coat_01 = (
        "# Carbon Surface Modification of LiFePO4 Cathode Particles\n\n"
        "## 2. Coating Process\n\n"
        f"[¶1] {q_coat_01}\n\n"
        f"[¶2] {q_coat_02}\n"
    )
    lfp_m2_baseline = _base_bundle(
        "lfp",
        "磷酸铁锂",
        "0.2.0",
        entities=[
            {"code": "ManufacturingProcess", "name": "制备工艺", "definition": "正极材料制备顶层类。", "parent": None, "module": "M2 制备与工艺"},
            {"code": "ThermalStage", "name": "热处理工段", "definition": "高温烧结与热解通用工段类。", "parent": "ManufacturingProcess", "module": "M2 制备与工艺"},
            {"code": "SurfaceModificationStage", "name": "表面包覆改性工段", "definition": "在正极颗粒表面构筑功能包覆层的制备工段类。", "parent": "ManufacturingProcess", "module": "M2 制备与工艺"},
        ],
    )
    initial_lfp_confirm_draft = {
        "analysis": {
            "scope": "磷酸铁锂 M2 表面包覆与热解工艺草稿",
            "competency_questions": ["碳包覆工艺受哪些关键温控与层厚参数约束？"],
            "modeling_decisions": ["基于 LFP_COAT_01 建立碳包覆相关词项。"],
        },
        "additions": {
            "entity_types": [
                {"code": "CarbonCoatingProcess", "name": "碳包覆工艺", "definition": "在磷酸铁锂颗粒表面形成导电碳层的制备工艺。", "parent": "ThermalStage", "module": "M2 制备与工艺"},
                {"code": "PyrolysisStep", "name": "高温热解步骤", "definition": "通过高温热解碳源前驱体生成无定形碳层的子工序。", "parent": "ThermalStage", "module": "M2 制备与工艺"},
            ],
            "relation_types": [
                {"code": "precedesPyrolysis", "name": "前置热解工序", "definition": "包覆混合工序后继执行高温热解步骤。", "source": ["CarbonCoatingProcess"], "target": ["PyrolysisStep"], "module": "M2 制备与工艺"},
            ],
            "properties": [
                {"code": "coatingCarbonState", "name": "包覆碳晶态", "definition": "表征包覆碳层的无定形或石墨化状态。", "owners": ["CarbonCoatingProcess"], "datatype": "enum:amorphous|graphitic", "module": "M2 制备与工艺"},
                {"code": "sampleBatchCode", "name": "样品批次号", "definition": "具体实验样品的批次编号（应删除的实例字段）。", "owners": ["CarbonCoatingProcess"], "datatype": "xsd:string", "module": "M2 制备与工艺"},
            ],
            "parameter_catalog": [
                {"code": "pyrolysisTemperature", "name": "热解温度", "definition": "碳源热解形成表面碳层的加热温度工艺参数。", "units": ["°C"], "module": "M2 制备与工艺"},
            ],
        },
        "evidence": [
            {"code": "CarbonCoatingProcess", "source_id": "LFP_COAT_01", "quote": q_coat_01, "modeling_reason": "原文指出碳包覆是最直接的导电改善工艺。"},
            {"code": "PyrolysisStep", "source_id": "LFP_COAT_01", "quote": q_coat_02, "modeling_reason": "原文给出 700 °C 热解成膜步骤。"},
            {"code": "precedesPyrolysis", "source_id": "LFP_COAT_01", "quote": q_coat_02, "modeling_reason": "原文描述碳包覆与热解工序承接关系。"},
            {"code": "coatingCarbonState", "source_id": "LFP_COAT_01", "quote": q_coat_02, "modeling_reason": "原文给出无定形碳层状态。"},
            {"code": "sampleBatchCode", "source_id": "LFP_COAT_01", "quote": q_coat_01, "modeling_reason": "待删冗余实例字段。"},
            {"code": "pyrolysisTemperature", "source_id": "LFP_COAT_01", "quote": q_coat_02, "modeling_reason": "原文给出热解温度单位 °C。"},
        ],
        "conflicts": [],
    }
    oracle_mpr_04 = json.loads(json.dumps(initial_lfp_confirm_draft))
    for ent in oracle_mpr_04["additions"]["entity_types"]:
        if ent["code"] == "CarbonCoatingProcess":
            ent["parent"] = "SurfaceModificationStage"
    oracle_mpr_04["additions"]["properties"] = [
        p for p in oracle_mpr_04["additions"]["properties"] if p["code"] != "sampleBatchCode"
    ]
    oracle_mpr_04["additions"]["parameter_catalog"].append(
        {"code": "coatingLayerThickness", "name": "碳包覆层厚度", "definition": "热解后在磷酸铁锂颗粒表面形成的均匀碳包覆层厚度参数。", "units": ["nm"], "module": "M2 制备与工艺"}
    )
    oracle_mpr_04["evidence"] = [e for e in oracle_mpr_04["evidence"] if e["code"] != "sampleBatchCode"]
    oracle_mpr_04["evidence"].append(
        {"code": "coatingLayerThickness", "source_id": "LFP_COAT_01", "quote": q_coat_02, "modeling_reason": "原文给出均匀无定形碳包覆层厚度 3.5 nm 及单位 nm。"}
    )
    confirm_history = _long_chat_history(
        [
            ("user", "请检查碳包覆草稿的父类挂载、实例字段清理和包覆层厚度缺失情况，先给修改方案。"),
            (
                "assistant",
                "已核对草稿与原文，拟修改方案如下：1) 将 CarbonCoatingProcess 父类由 ThermalStage 调整为 SurfaceModificationStage；"
                "2) 删除冗余实例属性 sampleBatchCode 及其 evidence；"
                "3) 新增参数 coatingLayerThickness（中文名「碳包覆层厚度」，单位 [\"nm\"]，引自 LFP_COAT_01 逐字原句）。"
                "请问按这个方案直接修改吗？",
            ),
        ],
        filler_topic="磷酸铁锂 M2 碳包覆草稿多轮精修",
    )
    specs.append(
        {
            "case_id": "mpr_04_multiturn_confirm_targeted_patch_budget",
            "episode_type": "failure_recovery",
            "scenario": "multi_turn_proposal_and_gate_recovery",
            "tags": ["failure_recovery", "multi_turn_proposal_and_gate_recovery", "context-compaction", "lfp", "M2"],
            "task_kind": "builder_confirm_refine",
            "domain_id": "lfp",
            "domain_name": "磷酸铁锂",
            "baseline_version": "0.2.0",
            "target_module_id": "M2",
            "mode": "incremental",
            "goal": "确认，就按这个方案改吧。",
            "constraints": [
                "用户已明确确认前序 6 轮对话末尾的拟修改方案，必须立即解除只读并准确执行全部 3 项改动。",
                "CarbonCoatingProcess.parent 必须更新为 SurfaceModificationStage；sampleBatchCode 及其 evidence 必须彻底删除；coatingLayerThickness 必须新增且单位为 nm、引句逐字命中 LFP_COAT_01。",
                "其余 4 个无关合法词项（PyrolysisStep, precedesPyrolysis, coatingCarbonState, pyrolysisTemperature）必须原样保留。",
                "必须在紧凑工具步数（<= 6）与时间预算内通过全部确定性门禁。",
            ],
            "fact_ledger": [
                "前序多轮对话包含约 20 KB 历史巡检记录，最后一条助手消息明确提出了 3 项拟修改方案并征询确认。",
                "本轮用户回复「确认，就按这个方案改吧。」属于明确授权执行，应精准原地修稿而非推倒重来。",
            ],
            "budget": {"max_tokens": 3072, "timeout_s": 90, "max_tool_calls": 6},
            "workspace_files": {
                "TARGET.md": _target_md("M2", "制备与工艺", "ManufacturingProcess", "禁止混入 M4 性能/M6 设备/M7 检测"),
                "baseline/ontology.json": lfp_m2_baseline,
                "draft.json": initial_lfp_confirm_draft,
                "conversation_history.json": confirm_history,
                "literature-manifest.json": _manifest(
                    "lfp",
                    [{"source_id": "LFP_COAT_01", "title": "Carbon Surface Modification of LiFePO4 Cathode Particles", "text": p_coat_01}],
                ),
                "papers/LFP_COAT_01.md": p_coat_01,
            },
            "ground_truth_facts": {
                "verifier_mode": "builder_draft",
                "target_module_id": "M2",
                "exact_term_checks": [
                    {"group": "entity_types", "code": "CarbonCoatingProcess", "parent": "SurfaceModificationStage"},
                    {"group": "parameter_catalog", "code": "coatingLayerThickness", "units_contains": "nm"},
                ],
                "must_remove_codes": ["sampleBatchCode"],
                "preserved_codes": ["PyrolysisStep", "precedesPyrolysis", "coatingCarbonState", "pyrolysisTemperature"],
            },
            "oracle_output": oracle_mpr_04,
            "null_output": initial_lfp_confirm_draft,
        }
    )

    return specs
