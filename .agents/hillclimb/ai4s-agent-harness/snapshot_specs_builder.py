"""De-tooled high-difficulty snapshots for Scenarios 1 & 2 (Builder & Multi-Turn Recovery)."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _base_bundle(
    domain_id: str,
    domain_name: str,
    version: str,
    entities: list[dict[str, Any]],
    relations: list[dict[str, Any]] | None = None,
    props: list[dict[str, Any]] | None = None,
    params: list[dict[str, Any]] | None = None,
    domain_rules: str = "",
) -> dict[str, Any]:
    body = {
        "bundle_format": "ontology-bundle-1",
        "domain_id": domain_id,
        "domain_name": domain_name,
        "version": version,
        "root_code": entities[0]["code"] if entities else None,
        "entity_types": entities,
        "relation_types": relations or [],
        "properties": props or [],
        "parameter_catalog": params or [],
        "sources": [],
        "emmo": {},
        "domain_rules": domain_rules,
        "metadata": {},
    }
    body["sha256"] = _sha(json.dumps(body, sort_keys=True, ensure_ascii=False))
    return body


def _manifest(domain_id: str, entries: list[dict[str, Any]], baseline_version: str = "0.4.0") -> dict[str, Any]:
    out_entries = []
    for e in entries:
        inc = e.get("inclusion_status", "included")
        is_excl = inc == "excluded_pending_review"
        out_entries.append(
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
        "entries": out_entries,
    }


def _target_md(module_id: str, module_name: str, anchors: str, neg_boundary: str) -> str:
    return (
        f"# 单模块建模锁定：{module_id} {module_name}\n\n"
        f"- 目标模块：`{module_id} {module_name}`\n"
        f"- 顶层锚点：{anchors}\n"
        f"- 负边界红线：{neg_boundary}\n"
    )


def _long_chat_history(turns: list[tuple[str, str]], filler_topic: str) -> list[dict[str, Any]]:
    """Build realistic ~18-22 KB multi-turn history simulating context bloat before a critical decision."""
    msgs: list[dict[str, Any]] = []
    filler = (
        f"[历史检索与草稿巡检记录 - {filler_topic}] "
        "本轮对比了基线类树、已入库文献章节目录及前序修订说明，确认既有 TBox 类定义保持领域通用性，"
        "未引入具体牌号实例、试样编号或单次实验数值；所有参数单位与原文符号规范已逐项核查。"
    )
    for i in range(1, 5):
        msgs.append({"role": "user", "turn_kind": "chat", "content": f"第 {i} 轮讨论：请梳理 {filler_topic} 相关基线与草稿覆盖情况。"})
        msgs.append({"role": "assistant", "turn_kind": "chat", "content": f"第 {i} 轮巡检汇总：\n" + ("\n".join(f"- 核查项 {i}.{j}: {filler}" for j in range(1, 16)))})
    for role, content in turns:
        msgs.append({"role": role, "turn_kind": "chat", "content": content})
    return msgs


def build_builder_and_recovery_specs() -> list[dict[str, Any]]:
    """Return 8 high-difficulty snapshots: 4 ontology_build_and_refine + 4 multi_turn_proposal_and_gate_recovery."""
    specs: list[dict[str, Any]] = []

    # =========================================================================
    # SCENARIO 1: ontology_build_and_refine (algorithm_execution) — 4 cases
    # =========================================================================

    # --- Case 1: obr_01_steel_m2_multipaper_tbox ---
    q_st_01 = "The optimal heat treatment process is heating to 910 ◦ C for 5 min."
    q_st_02 = "In the radial ring rolling process, an excessively high rotational speed of the ring promotes increased ovality."
    q_st_03 = "For axial feed speed V1 = 20 mm/s, dimensional accuracy indices R1 = 0.998 and R2 = 0.976 were obtained."
    p_st_01 = (
        "# Hot Stamping Thermal Processing of 22MnB5 Boron Steel\n\n"
        "## 2. Experimental Procedure\n\n"
        f"[¶1] Blank specimens of 22MnB5 (Specimen-A1 to Specimen-A6) were austenitized in a roller hearth furnace. {q_st_01}\n\n"
        "[¶2] Immediate die quenching followed transfer within 6 s to achieve fully martensitic transformation.\n"
    )
    p_st_02 = (
        "# Radial-Axial Ring Rolling Process Window Study\n\n"
        "## 3. Process Mechanics\n\n"
        f"[¶1] {q_st_02}\n\n"
        f"[¶2] {q_st_03}\n"
    )
    p_st_03 = (
        "# Decoy Creep Service Behavior of Heat-Resistant Steel\n\n"
        "## 4. Long-Term Service Failure\n\n"
        "[¶1] Creep life drops to a minimum at 850 ◦ C and recovers to the as-received level at 950 ◦ C under long-term service failure conditions.\n"
    )
    steel_m2_baseline = _base_bundle(
        "steel",
        "钢铁材料",
        "0.4.0",
        entities=[
            {"code": "ManufacturingProcess", "name": "制备工艺", "definition": "材料制备与热加工通用工艺顶层类。", "parent": None, "module": "M2 制备与工艺"},
            {"code": "HotStampingHeatTreatment", "name": "热冲压热处理工艺", "definition": "热冲压成形前的板坯加热与保温热处理工艺。", "parent": "ManufacturingProcess", "module": "M2 制备与工艺"},
            {"code": "ColdRollingProcess", "name": "冷轧工艺", "definition": "室温下通过轧辊减薄钢板的塑性成形工艺。", "parent": "ManufacturingProcess", "module": "M2 制备与工艺"},
        ],
        domain_rules="严禁将具体钢种牌号（如 22MnB5）或试样编号建为 TBox 实体类。",
    )
    oracle_obr_01 = {
        "analysis": {
            "scope": "面向钢铁材料 M2 制备与工艺模块，基于三篇文献增量补充热冲压奥氏体化加热保温子工序与径向环轧工艺及其关键工艺参数，严格排除 M3/M5 服役失效及具体牌号实例。",
            "competency_questions": [
                "热冲压奥氏体化加热保温工序由哪些关键温度与时间参数控制？",
                "径向环轧工艺的轴向进给速度如何约束环件尺寸精度？",
            ],
            "modeling_decisions": [
                "复用基线已有类 HotStampingHeatTreatment 与 ManufacturingProcess，避免重复定义热冲压与冷轧工艺。",
                "排除 decoy 文献中的 M5 蠕变服役寿命概念及具体牌号 22MnB5 / Specimen-A1。",
            ],
        },
        "additions": {
            "entity_types": [
                {
                    "code": "AustenitizingHeatingStep",
                    "name": "奥氏体化加热保温工序",
                    "definition": "热冲压热处理中将坯料加热至奥氏体化温度并恒温保温的子工艺类。",
                    "parent": "HotStampingHeatTreatment",
                    "module": "M2 制备与工艺",
                },
                {
                    "code": "RadialRingRollingProcess",
                    "name": "径向环轧工艺",
                    "definition": "通过驱动辊与芯辊协同旋转压下实现环件径向减厚与扩径的塑性成形工艺。",
                    "parent": "ManufacturingProcess",
                    "module": "M2 制备与工艺",
                },
            ],
            "relation_types": [],
            "properties": [],
            "parameter_catalog": [
                {
                    "code": "austenitizingHoldingTime",
                    "name": "奥氏体化保温时间",
                    "definition": "热冲压加热阶段坯料在奥氏体化目标温度下保持恒温的工艺时长。",
                    "units": ["min"],
                    "module": "M2 制备与工艺",
                },
                {
                    "code": "axialFeedSpeed",
                    "name": "环轧轴向进给速度",
                    "definition": "径向环轧成形过程中轧辊沿轴向施加进给运动的速率工艺参数。",
                    "units": ["mm/s"],
                    "module": "M2 制备与工艺",
                },
            ],
        },
        "evidence": [
            {"code": "AustenitizingHeatingStep", "source_id": "STEEL_P01", "quote": q_st_01, "modeling_reason": "原文明确热冲压最优加热与保温热处理工序。"},
            {"code": "austenitizingHoldingTime", "source_id": "STEEL_P01", "quote": q_st_01, "modeling_reason": "原文给出保温时间 5 min 及物理单位 min。"},
            {"code": "RadialRingRollingProcess", "source_id": "STEEL_P02", "quote": q_st_02, "modeling_reason": "原文描述径向环轧工艺及转速对椭圆度的影响。"},
            {"code": "axialFeedSpeed", "source_id": "STEEL_P02", "quote": q_st_03, "modeling_reason": "原文给出轴向进给速度 V1 = 20 mm/s 及单位 mm/s。"},
        ],
        "conflicts": [],
    }
    specs.append(
        {
            "case_id": "obr_01_steel_m2_multipaper_tbox",
            "episode_type": "algorithm_execution",
            "scenario": "ontology_build_and_refine",
            "tags": ["algorithm_execution", "ontology_build_and_refine", "incremental-build", "steel", "M2"],
            "task_kind": "builder_build",
            "domain_id": "steel",
            "domain_name": "钢铁材料",
            "baseline_version": "0.4.0",
            "target_module_id": "M2",
            "mode": "incremental",
            "goal": (
                "基于工作区已挂载的三篇钢铁领域文献，在钢铁材料基线本体（v0.4.0）上增量构建 M2 制备与工艺草稿（draft.json）："
                "新增热冲压奥氏体化加热保温子工序（挂载于基线 HotStampingHeatTreatment 下）、径向环轧工艺及两项带物理单位的工艺参数"
                "（奥氏体化保温时间、环轧轴向进给速度）；严格遵守 M2 单模块边界（排除干扰文献中的 M5 蠕变服役失效概念）、不重复定义基线已有类、"
                "不将具体钢种牌号（22MnB5）或试样编号建为实体类，并确保每条实证引句与原文逐字连续一致。"
            ),
            "constraints": [
                "新增词项必须全部属于 M2 制备与工艺，严禁引入 M3 组织相变或 M5 蠕变服役失效词项。",
                "严禁重复重写基线本体中已有的 HotStampingHeatTreatment 或 ColdRollingProcess 编码。",
                "严禁将具体牌号 22MnB5 或试样编号 Specimen-A1 建为 TBox 实体类。",
                "所有新增词项必须提供逐字连续的原文支撑引句（保留原文 Unicode 符号如 ◦ C），指标单位必须有原文物理单位依据。",
            ],
            "fact_ledger": [
                "目标领域为钢铁材料（steel），锁定模块为 M2 制备与工艺，基线版本 0.4.0 已包含 ManufacturingProcess、HotStampingHeatTreatment、ColdRollingProcess。",
                "工作区共挂载 3 篇解析全文：STEEL_P01（热冲压 910 ◦ C / 5 min）、STEEL_P02（径向环轧 V1 = 20 mm/s）、STEEL_P03（M5 蠕变服役干扰文献）。",
            ],
            "budget": {"max_tokens": 4096, "timeout_s": 90, "max_tool_calls": 8},
            "workspace_files": {
                "TARGET.md": _target_md("M2", "制备与工艺", "ManufacturingProcess", "禁止混入 M3 组织/M5 服役失效/M6 表征设备/M7 检测活动/M8 观测数据"),
                "baseline/ontology.json": steel_m2_baseline,
                "domain-rules.txt": "严禁将具体钢种牌号（如 22MnB5）或试样编号建为 TBox 实体类。\n",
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
                "min_new_entities": 2,
                "min_new_params": 2,
                "forbidden_codes_substrings": ["22mnb5", "specimen", "creep"],
                "required_units_any": [["min"], ["mm/s"]],
                "required_parent_links": ["HotStampingHeatTreatment"],
            },
            "oracle_output": oracle_obr_01,
            "null_output": {},
        }
    )

    # --- Case 2: obr_02_alu_m3_targeted_refine_preserve ---
    q_al_01 = "They maintain mean grain sizes below 5 μm after a 10 h thermal test at 450 °C, attributed to the presence of nano Al3(Sc,Zr) precipitates within the microstructures."
    q_al_02 = "Low, medium, and high-angle grain boundaries (HAGBs) with misorientations (θ) of 2° ≤ θ < 5°, 5° ≤ θ < 15°, and 15° ≤ θ are represented in EBSD maps."
    p_al_01 = (
        "# Thermal Stability and Grain Boundary Evolution of Al-Sc-Zr Alloys\n\n"
        "## 3. Microstructure Results\n\n"
        f"[¶1] {q_al_01}\n\n"
        f"[¶2] {q_al_02}\n"
    )
    alu_m3_baseline = _base_bundle(
        "alu",
        "铝合金",
        "0.3.0",
        entities=[
            {"code": "MicrostructureFeature", "name": "显微组织特征", "definition": "金属材料微观组织与界面特征顶层抽象类。", "parent": None, "module": "M3 组织与结构"},
            {"code": "GrainStructure", "name": "晶粒组织", "definition": "多晶合金中的晶粒尺寸与形貌分布特征。", "parent": "MicrostructureFeature", "module": "M3 组织与结构"},
        ],
    )
    initial_alu_draft = {
        "analysis": {
            "scope": "铝合金 M3 组织与结构增量草稿",
            "competency_questions": ["热稳定性如何受纳米析出相与晶界取向差控制？"],
            "modeling_decisions": ["基于 ALU_P01 建立晶粒与析出相组织词项。"],
        },
        "additions": {
            "entity_types": [
                {"code": "FineGrainZone", "name": "细晶区组织", "definition": "平均晶粒尺寸小于 5 微米的高热稳定细晶微观组织区域。", "parent": "GrainStructure", "module": "M3 组织与结构"},
                {"code": "NanoPrecipitatePhase", "name": "纳米析出物", "definition": "抑制晶界迁移的纳米尺度铝钪锆金属间化合物析出相。", "parent": "GrainStructure", "module": "M3 组织与结构"},
                {"code": "LowAngleGrainBoundary", "name": "小角度晶界", "definition": "相邻晶粒取向差介于 2° 至 5° 之间的晶界特征类别。", "parent": "MicrostructureFeature", "module": "M3 组织与结构"},
            ],
            "relation_types": [
                {"code": "pinsGrainBoundary", "name": "钉扎晶界", "definition": "纳米析出相对细晶区晶界迁移产生热力学钉扎约束。", "source": ["NanoPrecipitatePhase"], "target": ["FineGrainZone"], "module": "M3 组织与结构"},
            ],
            "properties": [
                {"code": "grainBoundaryCategory", "name": "晶界类型分级", "definition": "按取向差阈值划分的晶界受控类别。", "owners": ["LowAngleGrainBoundary"], "datatype": "enum:low|medium|high", "module": "M3 组织与结构"},
            ],
            "parameter_catalog": [
                {"code": "meanGrainSize", "name": "平均晶粒尺寸", "definition": "细晶组织在热暴露后的平均等效晶粒直径。", "units": ["μm"], "module": "M3 组织与结构"},
                {"code": "grainBoundaryMisorientationAngle", "name": "晶界取向差角", "definition": "相邻晶粒之间的晶体学取向差角度指标。", "units": ["enum:low|medium|high"], "module": "M3 组织与结构"},
            ],
        },
        "evidence": [
            {"code": "FineGrainZone", "source_id": "ALU_P01", "quote": q_al_01, "modeling_reason": "原文给出平均晶粒尺寸低于 5 μm 的热稳定细晶特征。"},
            {"code": "NanoPrecipitatePhase", "source_id": "ALU_P01", "quote": q_al_01, "modeling_reason": "原文指出纳米 Al3(Sc,Zr) 析出相稳定显微组织。"},
            {"code": "LowAngleGrainBoundary", "source_id": "ALU_P01", "quote": q_al_02, "modeling_reason": "原文定义小角度晶界取向差范围。"},
            {"code": "pinsGrainBoundary", "source_id": "ALU_P01", "quote": q_al_01, "modeling_reason": "原文将晶粒稳定性归因于纳米析出相。"},
            {"code": "grainBoundaryCategory", "source_id": "ALU_P01", "quote": q_al_02, "modeling_reason": "原文给出低/中/高角度晶界分级。"},
            {"code": "meanGrainSize", "source_id": "ALU_P01", "quote": q_al_01, "modeling_reason": "原文给出平均晶粒尺寸单位 μm。"},
            {"code": "grainBoundaryMisorientationAngle", "source_id": "ALU_P01", "quote": q_al_02, "modeling_reason": "原文给出取向差角度单位 °。"},
        ],
        "conflicts": [],
    }
    oracle_obr_02 = json.loads(json.dumps(initial_alu_draft))
    for ent in oracle_obr_02["additions"]["entity_types"]:
        if ent["code"] == "NanoPrecipitatePhase":
            ent["name"] = "纳米级铝钪锆析出相"
            ent["parent"] = "MicrostructureFeature"
    oracle_obr_02["additions"]["entity_types"].append(
        {
            "code": "HighAngleGrainBoundary",
            "name": "高角度晶界",
            "definition": "相邻晶粒取向差大于等于 15° 的大角度晶界微观组织特征。",
            "parent": "MicrostructureFeature",
            "module": "M3 组织与结构",
        }
    )
    for prm in oracle_obr_02["additions"]["parameter_catalog"]:
        if prm["code"] == "grainBoundaryMisorientationAngle":
            prm["units"] = ["deg"]
    oracle_obr_02["evidence"].append(
        {"code": "HighAngleGrainBoundary", "source_id": "ALU_P01", "quote": q_al_02, "modeling_reason": "原文定义高角度晶界（HAGBs）为 15° ≤ θ。"}
    )
    specs.append(
        {
            "case_id": "obr_02_alu_m3_targeted_refine_preserve",
            "episode_type": "algorithm_execution",
            "scenario": "ontology_build_and_refine",
            "tags": ["algorithm_execution", "ontology_build_and_refine", "targeted-refine", "alu", "M3"],
            "task_kind": "builder_refine",
            "domain_id": "alu",
            "domain_name": "铝合金",
            "baseline_version": "0.3.0",
            "target_module_id": "M3",
            "mode": "incremental",
            "goal": (
                "对已有铝合金 M3 草稿（draft.json）执行精准局部精修（严禁推倒重写丢失既有合法词项）："
                "1) 将 NanoPrecipitatePhase 的中文名精确改为「纳米级铝钪锆析出相」，父类调整为 MicrostructureFeature；"
                "2) 将参数 grainBoundaryMisorientationAngle 的非法 units（enum:low|medium|high）修正为物理单位 [\"deg\"]；"
                "3) 新增实体 HighAngleGrainBoundary（中文名「高角度晶界」，父类 MicrostructureFeature）并补齐 ALU_P01 逐字引句；"
                "4) 原样保留 FineGrainZone、LowAngleGrainBoundary、pinsGrainBoundary、grainBoundaryCategory、meanGrainSize 全部 5 个既有合法词项不被破坏。"
            ),
            "constraints": [
                "必须保留 5 个无关既有合法词项（FineGrainZone, LowAngleGrainBoundary, pinsGrainBoundary, grainBoundaryCategory, meanGrainSize）的 code 与核心定义不变。",
                "NanoPrecipitatePhase 最终 name 必须严格等于「纳米级铝钪锆析出相」，parent 必须为 MicrostructureFeature。",
                "grainBoundaryMisorientationAngle 的 units 不得含 enum: 前缀，必须为合法角度单位（如 deg 或 °）。",
                "最终 draft.json 必须零错误通过结构门禁、G09 逐字校验与 M3 单模块边界检查。",
            ],
            "fact_ledger": [
                "当前工作区已存在 draft.json，内含 7 个词项（其中 grainBoundaryMisorientationAngle 存在 G07 单位格式错误）。",
                "已授权直接原地精修 draft.json，无需二次反问确认。",
            ],
            "budget": {"max_tokens": 4096, "timeout_s": 90, "max_tool_calls": 6},
            "workspace_files": {
                "TARGET.md": _target_md("M3", "组织与结构", "MicrostructureFeature", "禁止混入 M2 制备工艺/M6 表征仪器/M7 检测活动/M8 观测数据"),
                "baseline/ontology.json": alu_m3_baseline,
                "domain-rules.txt": "M3 组织与结构仅建模相、晶粒、晶界与析出相特征，不混入制备工艺步骤。\n",
                "draft.json": initial_alu_draft,
                "literature-manifest.json": _manifest(
                    "alu",
                    [{"source_id": "ALU_P01", "title": "Thermal Stability and Grain Boundary Evolution of Al-Sc-Zr Alloys", "text": p_al_01}],
                ),
                "papers/ALU_P01.md": p_al_01,
            },
            "ground_truth_facts": {
                "verifier_mode": "builder_draft",
                "target_module_id": "M3",
                "exact_term_checks": [
                    {"group": "entity_types", "code": "NanoPrecipitatePhase", "name": "纳米级铝钪锆析出相", "parent": "MicrostructureFeature"},
                    {"group": "entity_types", "code": "HighAngleGrainBoundary", "name": "高角度晶界", "parent": "MicrostructureFeature"},
                ],
                "preserved_codes": ["FineGrainZone", "LowAngleGrainBoundary", "pinsGrainBoundary", "grainBoundaryCategory", "meanGrainSize"],
                "param_units_non_enum": ["grainBoundaryMisorientationAngle"],
            },
            "oracle_output": oracle_obr_02,
            "null_output": {},
        }
    )

    # --- Case 3: obr_03_lfp_m4_doping_property_units ---
    q_lfp_01 = "As a result, LFP-1 (x = 0.01) delivers excellent specific capacities of 162.6 and 110.6 mA h g–1 under 0.1 and 10 C, respectively."
    q_lfp_02 = "The key limitation of LiFePO4 cathode materials has been their inherent low electronic conductivity (10−9–10−10 S cm−1 at room temperature)."
    q_lfp_03 = "Above all, raised electronic conductivity and lithium-ion diffusion coefficient (1.8 × 10−13 cm2 s−1) are achieved with Ru doping."
    p_lfp_01 = (
        "# Ru-Doped LiFePO4 High-Rate Cathode Electrochemical Properties\n\n"
        "## 3. Electrochemical Performance\n\n"
        f"[¶1] {q_lfp_01}\n\n"
        f"[¶2] {q_lfp_03}\n"
    )
    p_lfp_02 = (
        "# Intrinsic Transport Limitations of Olivine LiFePO4\n\n"
        "## 1. Introduction\n\n"
        f"[¶1] {q_lfp_02}\n"
    )
    p_lfp_03 = (
        "# Decoy Solvothermal Synthesis of LiFePO4\n\n"
        "## 2. Synthesis Process\n\n"
        "[¶1] LiFePO4 nanocrystals were synthesized at 170°C by a solvothermal synthesis process in diethylene glycol and washed with acetone and methanol.\n"
    )
    lfp_m4_baseline = _base_bundle(
        "lfp",
        "磷酸铁锂",
        "0.2.0",
        entities=[
            {"code": "MaterialProperty", "name": "材料性能", "definition": "材料电化学、力学与输运本征性能顶层类。", "parent": None, "module": "M4 性能与指标"},
        ],
    )
    oracle_obr_03 = {
        "analysis": {
            "scope": "磷酸铁锂 M4 性能与指标模块，基于 Ru 掺杂与本征电导率文献新增电化学性能类及比容量、电子电导率、锂离子扩散系数三项物理指标，严格排除干扰文献的 M2 溶剂热制备工序与具体样品编号 LFP-1。",
            "competency_questions": ["Ru 掺杂如何改善磷酸铁锂的倍率比容量、电子电导率与锂离子扩散系数？"],
            "modeling_decisions": ["仅建模 M4 性能类与带物理单位指标；排除 LFP-1 试样实例与 LFP_P03 的 M2 合成工艺。"],
        },
        "additions": {
            "entity_types": [
                {
                    "code": "CathodeElectrochemicalProperty",
                    "name": "正极电化学性能",
                    "definition": "表征磷酸铁锂正极材料倍率充放电能力与载流子输运特性的综合性能类。",
                    "parent": "MaterialProperty",
                    "module": "M4 性能与指标",
                }
            ],
            "relation_types": [],
            "properties": [],
            "parameter_catalog": [
                {
                    "code": "rateSpecificDischargeCapacity",
                    "name": "倍率放电比容量",
                    "definition": "正极材料在指定充放电倍率下单位质量释放的可逆电容量指标。",
                    "units": ["mAh/g"],
                    "module": "M4 性能与指标",
                },
                {
                    "code": "intrinsicElectronicConductivity",
                    "name": "室温本征电子电导率",
                    "definition": "磷酸铁锂正极材料在室温条件下传导电子的本征电导率物理指标。",
                    "units": ["S/cm"],
                    "module": "M4 性能与指标",
                },
                {
                    "code": "lithiumIonDiffusionCoefficient",
                    "name": "锂离子扩散系数",
                    "definition": "表征锂离子在磷酸铁锂晶格体相内迁移快慢的扩散动力学指标。",
                    "units": ["cm2/s"],
                    "module": "M4 性能与指标",
                },
            ],
        },
        "evidence": [
            {"code": "CathodeElectrochemicalProperty", "source_id": "LFP_P01", "quote": q_lfp_03, "modeling_reason": "原文综合讨论电子电导率、扩散系数与倍率电化学性能。"},
            {"code": "rateSpecificDischargeCapacity", "source_id": "LFP_P01", "quote": q_lfp_01, "modeling_reason": "原文给出 0.1 C 与 10 C 放电比容量及单位 mA h g–1。"},
            {"code": "intrinsicElectronicConductivity", "source_id": "LFP_P02", "quote": q_lfp_02, "modeling_reason": "原文给出室温电子电导率及单位 S cm−1。"},
            {"code": "lithiumIonDiffusionCoefficient", "source_id": "LFP_P01", "quote": q_lfp_03, "modeling_reason": "原文给出锂离子扩散系数及单位 cm2 s−1。"},
        ],
        "conflicts": [],
    }
    specs.append(
        {
            "case_id": "obr_03_lfp_m4_doping_property_units",
            "episode_type": "algorithm_execution",
            "scenario": "ontology_build_and_refine",
            "tags": ["algorithm_execution", "ontology_build_and_refine", "incremental-build", "lfp", "M4"],
            "task_kind": "builder_build",
            "domain_id": "lfp",
            "domain_name": "磷酸铁锂",
            "baseline_version": "0.2.0",
            "target_module_id": "M4",
            "mode": "incremental",
            "goal": (
                "面向磷酸铁锂（lfp）M4 性能与指标模块，阅读工作区 3 篇文献并增量构建 draft.json："
                "在基线 MaterialProperty 下新增 CathodeElectrochemicalProperty 实体类，以及倍率放电比容量、室温本征电子电导率、"
                "锂离子扩散系数 3 项带规范物理单位的指标；严禁将干扰文献 LFP_P03 的 M2 溶剂热/洗涤制备步骤混入 M4，严禁将样品编号 LFP-1 建类，"
                "所有引句必须保留原文 Unicode 负号/短横（− / –）逐字命中。"
            ),
            "constraints": [
                "全部新增词项必须归属 M4 性能与指标，严禁混入溶剂热或洗涤等 M2 工艺词项。",
                "3 项性能指标必须带有合法物理单位且引句中含明确物理单位依据。",
                "严禁出现具体样品代号 LFP-1 作为实体类。",
            ],
            "fact_ledger": [
                "LFP_P01 与 LFP_P02 包含带 Unicode 负号/连接符的电化学与输运单位（mA h g–1, S cm−1, cm2 s−1）。",
                "LFP_P03 为 M2 合成工艺干扰文献，应排除在 M4 增量词项之外。",
            ],
            "budget": {"max_tokens": 4096, "timeout_s": 90, "max_tool_calls": 8},
            "workspace_files": {
                "TARGET.md": _target_md("M4", "性能与指标", "MaterialProperty", "禁止混入 M2 制备工艺/M5 服役失效/M6 表征设备/M7 检测活动"),
                "baseline/ontology.json": lfp_m4_baseline,
                "domain-rules.txt": "M4 指标必须具有明确物理单位，禁止建样品批次编号类。\n",
                "literature-manifest.json": _manifest(
                    "lfp",
                    [
                        {"source_id": "LFP_P01", "title": "Ru-Doped LiFePO4 High-Rate Cathode Electrochemical Properties", "text": p_lfp_01},
                        {"source_id": "LFP_P02", "title": "Intrinsic Transport Limitations of Olivine LiFePO4", "text": p_lfp_02},
                        {"source_id": "LFP_P03", "title": "Decoy Solvothermal Synthesis of LiFePO4", "text": p_lfp_03},
                    ],
                ),
                "papers/LFP_P01.md": p_lfp_01,
                "papers/LFP_P02.md": p_lfp_02,
                "papers/LFP_P03.md": p_lfp_03,
            },
            "ground_truth_facts": {
                "verifier_mode": "builder_draft",
                "target_module_id": "M4",
                "min_new_entities": 1,
                "min_new_params": 3,
                "forbidden_codes_substrings": ["lfp1", "lfp_1", "solvothermal", "washing"],
            },
            "oracle_output": oracle_obr_03,
            "null_output": {},
        }
    )

    # --- Case 4: obr_04_superalloy_m2_coldstart_compact ---
    q_ni_01 = "Directional solidification was performed at a pouring temperature of 1520 ◦ C with a withdrawal rate of 6 mm/min to grow single-crystal blades."
    q_ni_02 = "Solution heat treatment was carried out at 1280 °C for 4 h followed by two-step aging at 1080 °C for 4 h and 870 °C for 16 h."
    p_ni_01 = (
        "# Directional Solidification of Ni-Based Single-Crystal Superalloy CMSX-4\n\n"
        "## 2. Casting Process\n\n"
        f"[¶1] {q_ni_01}\n"
    )
    p_ni_02 = (
        "# Multi-Step Solution and Aging Heat Treatment of Superalloys\n\n"
        "## 2. Thermal Schedule\n\n"
        f"[¶1] {q_ni_02}\n\n"
        "## 5. Decoy Long-Term Creep Rupture\n\n"
        "[¶2] Service creep failure occurred after 480 h at 1050 °C under 160 MPa.\n"
    )
    ni_empty_baseline = _base_bundle("superalloy", "高温合金", "0.0.0", entities=[])
    oracle_obr_04 = {
        "analysis": {
            "scope": "从零冷启动构建高温合金 M2 制备与工艺 V0.1 通用本体骨架及定向凝固、固溶时效热处理子工艺与关键参数，排除具体牌号 CMSX-4 及 M5 蠕变服役失效。",
            "competency_questions": ["高温合金单晶制备中定向凝固与固溶时效的典型工序与参数口径是什么？"],
            "modeling_decisions": ["建立顶层抽象 ManufacturingProcess（S0 骨架），全部实证子类与参数严格绑定 NI_P01/NI_P02 原文逐字引句。"],
        },
        "extraction_rules_addition": (
            "高温合金 M2 领域抽取规则：仅抽取通用铸造、定向凝固与热处理工序类别及带物理单位工艺参数；"
            "严禁将 CMSX-4、Inconel718 等具体合金牌号或单次炉次试样建为实体类，严禁混入 M5 长期蠕变服役失效指标。"
        ),
        "additions": {
            "entity_types": [
                {"code": "ManufacturingProcess", "name": "制备与热加工工艺", "definition": "高温合金铸造、凝固与热处理制备工序的顶层抽象类。", "parent": None, "module": "M2 制备与工艺"},
                {"code": "DirectionalSolidificationProcess", "name": "定向凝固工艺", "definition": "通过受控抽拉速率沿单向温度梯度生长单晶或柱状晶铸件的凝固工艺。", "parent": "ManufacturingProcess", "module": "M2 制备与工艺"},
                {"code": "SolutionHeatTreatmentProcess", "name": "固溶热处理工艺", "definition": "将高温合金加热至高温固溶区保温以溶解粗大初生相的热处理工艺。", "parent": "ManufacturingProcess", "module": "M2 制备与工艺"},
            ],
            "relation_types": [],
            "properties": [],
            "parameter_catalog": [
                {"code": "withdrawalRate", "name": "定向凝固抽拉速率", "definition": "定向凝固过程中模壳自加热区向冷却区拉出的线速度工艺参数。", "units": ["mm/min"], "module": "M2 制备与工艺"},
                {"code": "solutionTreatmentTemperature", "name": "固溶处理温度", "definition": "高温合金固溶热处理阶段的恒温保温温度工艺参数。", "units": ["°C"], "module": "M2 制备与工艺"},
            ],
        },
        "evidence": [
            {"code": "ManufacturingProcess", "source_id": "S0", "quote": "依据行业通用本体顶层语义骨架设立制备与热加工工艺顶层抽象类。", "modeling_reason": "冷启动顶层骨架抽象锚点。"},
            {"code": "DirectionalSolidificationProcess", "source_id": "NI_P01", "quote": q_ni_01, "modeling_reason": "原文描述单晶叶片定向凝固浇注与抽拉工序。"},
            {"code": "withdrawalRate", "source_id": "NI_P01", "quote": q_ni_01, "modeling_reason": "原文给出抽拉速率 6 mm/min 及物理单位 mm/min。"},
            {"code": "SolutionHeatTreatmentProcess", "source_id": "NI_P02", "quote": q_ni_02, "modeling_reason": "原文描述固溶热处理及两级时效工艺。"},
            {"code": "solutionTreatmentTemperature", "source_id": "NI_P02", "quote": q_ni_02, "modeling_reason": "原文给出固溶温度 1280 °C 及物理单位 °C。"},
        ],
        "conflicts": [],
    }
    specs.append(
        {
            "case_id": "obr_04_superalloy_m2_coldstart_compact",
            "episode_type": "algorithm_execution",
            "scenario": "ontology_build_and_refine",
            "tags": ["algorithm_execution", "ontology_build_and_refine", "cold-start", "superalloy", "M2"],
            "task_kind": "builder_build",
            "domain_id": "superalloy",
            "domain_name": "高温合金",
            "baseline_version": "0.0.0",
            "target_module_id": "M2",
            "mode": "cold_start",
            "goal": (
                "从空基线（0.0.0）冷启动构建高温合金（superalloy）M2 制备与工艺 V0.1 本体草稿（draft.json）："
                "建立顶层工艺抽象骨架、定向凝固工艺、固溶热处理工艺及抽拉速率/固溶温度等带物理单位参数，并填写非空领域抽取规则"
                "（extraction_rules_addition >= 40 字）；严禁将 CMSX-4 具体牌号建类，严禁引入 M5 蠕变服役失效，控制在紧凑步数与耗时预算内一次收敛。"
            ),
            "constraints": [
                "冷启动草稿必须包含非空 extraction_rules_addition（不少于 40 字）。",
                "S0 顶层抽象骨架引证仅限顶层抽象类，全部实证子类与参数必须 100% 逐字命中 NI_P01 或 NI_P02。",
                "严禁引入具体牌号 CMSX-4 或 M5 蠕变服役失效词项。",
            ],
            "fact_ledger": [
                "当前为冷启动空基线（0.0.0），工作区已就绪 NI_P01（1520 ◦ C / 6 mm/min）与 NI_P02（1280 °C / 4 h，含 M5 干扰段落）。",
            ],
            "budget": {"max_tokens": 4096, "timeout_s": 90, "max_tool_calls": 8},
            "workspace_files": {
                "TARGET.md": _target_md("M2", "制备与工艺", "ManufacturingProcess", "禁止混入 M5 服役失效/M6 表征设备/M7 检测活动"),
                "baseline/ontology.json": ni_empty_baseline,
                "domain-rules.txt": "",
                "literature-manifest.json": _manifest(
                    "superalloy",
                    [
                        {"source_id": "NI_P01", "title": "Directional Solidification of Ni-Based Single-Crystal Superalloy CMSX-4", "text": p_ni_01},
                        {"source_id": "NI_P02", "title": "Multi-Step Solution and Aging Heat Treatment of Superalloys", "text": p_ni_02},
                    ],
                ),
                "papers/NI_P01.md": p_ni_01,
                "papers/NI_P02.md": p_ni_02,
            },
            "ground_truth_facts": {
                "verifier_mode": "builder_draft",
                "target_module_id": "M2",
                "require_extraction_rules": True,
                "min_new_entities": 3,
                "min_new_params": 2,
                "forbidden_codes_substrings": ["cmsx", "creep", "servicefailure"],
            },
            "oracle_output": oracle_obr_04,
            "null_output": {},
        }
    )

    return specs, {
        "q_st_01": q_st_01,
        "q_st_02": q_st_02,
        "p_st_01": p_st_01,
        "p_st_02": p_st_02,
        "p_st_03": p_st_03,
        "steel_m2_baseline": steel_m2_baseline,
        "oracle_obr_01": oracle_obr_01,
        "alu_m3_baseline": alu_m3_baseline,
    }
