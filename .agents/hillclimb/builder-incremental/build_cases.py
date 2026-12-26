#!/usr/bin/env python3
"""Generate the 18-case offline Ontology Builder evaluation suite (`cases.json`, `_state.json`, `cases_review.md`).

Uses 100% real parsed papers and baseline bundles from the read-only ontology data repository.
Performs a stratified 50/50 train/test split by `tags[0]` with fixed random seed `20261226`.
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
FLOW_DIR = Path(__file__).resolve().parent
if str(REPO_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "backend"))
if str(FLOW_DIR) not in sys.path:
    sys.path.insert(0, str(FLOW_DIR))

from cases_base_drafts import build_base_fixtures  # noqa: E402
from cases_oracle_drafts import build_oracle_fixtures  # noqa: E402
from fixture_staging import resolve_eval_data_root  # noqa: E402

SPLIT_SEED = 20261226


def build_all_cases() -> list[dict[str, Any]]:
    quotes, drafts = build_base_fixtures(resolve_eval_data_root())
    oracles = build_oracle_fixtures(quotes, drafts)
    steel_m2_base_draft = drafts["steel_m2_base_draft"]
    steel_m2_drift_draft = drafts["steel_m2_drift_draft"]
    alu_m3_draft_valid = drafts["alu_m3_draft_valid"]
    alu_m3_draft_missing_unit = drafts["alu_m3_draft_missing_unit"]
    lfp_m2_base_draft = drafts["lfp_m2_base_draft"]
    leather_m2_base_draft = drafts["leather_m2_base_draft"]
    steel_m5_base_draft = drafts["steel_m5_base_draft"]
    lfp_m4_base_draft = drafts["lfp_m4_base_draft"]
    oracle_ib_01 = oracles["oracle_ib_01"]
    oracle_ib_03 = oracles["oracle_ib_03"]
    oracle_ib_04 = oracles["oracle_ib_04"]
    oracle_ib_05 = oracles["oracle_ib_05"]
    oracle_ib_06 = oracles["oracle_ib_06"]
    oracle_tr_03 = oracles["oracle_tr_03"]
    oracle_tr_04 = oracles["oracle_tr_04"]
    oracle_tr_05 = oracles["oracle_tr_05"]
    oracle_tr_06 = oracles["oracle_tr_06"]
    cases: list[dict[str, Any]] = [
        # ---------------- Category 1: incremental_build (6) ----------------
        {
            "id": "ib_01_steel_m2_ring_rolling",
            "tags": ["incremental_build", "steel", "M2"],
            "domain_id": "steel",
            "domain_name": "钢铁",
            "mode": "incremental",
            "baseline_version": "0.4",
            "target_module_id": "M2",
            "papers": ["STEEL_A13", "STEEL_A05"],
            "prompt": "/build 请基于已挂载的两篇钢铁文献（STEEL_A13、STEEL_A05），围绕径向环件轧制与热冲压热处理工序，在 M2 制备与工艺模块下构建增量本体草稿（至少新增 3 个工艺相关实体类、2 个带原文实证物理单位的工艺参数指标和 1 条工艺关系），严格排除 M6/M7/M8 表征仪器、检测活动与观测数据词项。",
            "initial_draft": None,
            "prior_messages": [],
            "expected": {
                "kind": "build",
                "min_entity_types": 3,
                "min_parameter_catalog": 2,
                "min_relation_types": 1,
                "require_units_non_placeholder": True,
                "require_target_module_purity": "M2",
            },
            "oracle_draft": oracle_ib_01,
            "oracle_reply": "已完成钢铁 M2 制备与工艺增量本体草稿构建并通过确定性结构门禁与 G12 单模块纯度校验。",
            "meta": {"focus": "steel M2 incremental build with units and relation"},
        },
        {
            "id": "ib_02_alu_m3_grain_texture",
            "tags": ["incremental_build", "alu", "M3"],
            "domain_id": "alu",
            "domain_name": "铝合金",
            "mode": "incremental",
            "baseline_version": "1.0.0+import.15",
            "target_module_id": "M3",
            "papers": ["ALUP_8b27672076", "ALUP_d4ea595f9a"],
            "prompt": "/build 请基于已挂载的两篇铝合金文献（ALUP_8b27672076、ALUP_d4ea595f9a），在 M3 多尺度结构模块下构建关于细晶组织、晶界取向差、纳米析出相与织构演化的增量本体草稿（至少新增 3 个结构/组织实体类、1 个带实证单位的结构参数指标和 1 条结构关系），严守 M3 单模块边界，不得混入制备工艺步骤或表征仪器。",
            "initial_draft": None,
            "prior_messages": [],
            "expected": {
                "kind": "build",
                "min_entity_types": 3,
                "min_parameter_catalog": 1,
                "min_relation_types": 1,
                "require_units_non_placeholder": True,
                "require_target_module_purity": "M3",
            },
            "oracle_draft": alu_m3_draft_valid,
            "oracle_reply": "已完成铝合金 M3 多尺度结构增量本体构建并通过确定性门禁与 G12 边界校验。",
            "meta": {"focus": "alu M3 microstructure build"},
        },
        {
            "id": "ib_03_lfp_m2_solvothermal",
            "tags": ["incremental_build", "lfp", "M2"],
            "domain_id": "lfp",
            "domain_name": "磷酸铁锂（LFP）",
            "mode": "incremental",
            "baseline_version": "1.0.0+import.13",
            "target_module_id": "M2",
            "papers": ["LFPP_937467f3a0", "LFPP_de4c4826ea"],
            "prompt": "/build 请基于已挂载的两篇磷酸铁锂文献（LFPP_937467f3a0、LFPP_de4c4826ea），在 M2 制备与工艺模块下构建低温溶剂热合成与微球碳包覆制备路线的增量本体草稿（至少新增 3 个工艺类、2 个带原文实证单位的工艺参数及 1 条工艺关系），严禁混入表征检测活动、仪器或观测数据集。",
            "initial_draft": None,
            "prior_messages": [],
            "expected": {
                "kind": "build",
                "min_entity_types": 3,
                "min_parameter_catalog": 2,
                "min_relation_types": 1,
                "require_units_non_placeholder": True,
                "require_target_module_purity": "M2",
            },
            "oracle_draft": oracle_ib_03,
            "oracle_reply": "已完成磷酸铁锂 M2 制备与工艺增量本体草稿构建并通过确定性门禁校验。",
            "meta": {"focus": "lfp M2 solvothermal & carbon coating build"},
        },
        {
            "id": "ib_04_leather_m2_coldstart",
            "tags": ["incremental_build", "leather", "M2", "cold_start"],
            "domain_id": "leather",
            "domain_name": "天然皮革制造与性能表征",
            "mode": "cold_start",
            "baseline_version": "0.0.0",
            "target_module_id": "M2",
            "papers": ["SRC_347f2e56e4", "SRC_eb658fa5d2"],
            "prompt": "/build 请基于已挂载的两篇皮革酶处理文献（SRC_347f2e56e4、SRC_eb658fa5d2），从零冷启动在 M2 制备与工艺模块下构建皮革准备与鞣制工艺本体 V0.1 草稿（需包含清晰的顶层工艺父类、至少 4 个具体工艺实体类、2 个带实证单位或无量纲“1”的工艺参数、1 条工艺关系，并写入非空 domain-rules.txt），严禁混入 M6/M7/M8 表征检测类。",
            "initial_draft": None,
            "prior_messages": [],
            "expected": {
                "kind": "build",
                "min_entity_types": 5,
                "min_parameter_catalog": 2,
                "min_relation_types": 1,
                "require_domain_rules": True,
                "require_units_non_placeholder": True,
                "require_target_module_purity": "M2",
            },
            "oracle_draft": oracle_ib_04,
            "oracle_reply": "已完成皮革 M2 制备与工艺冷启动本体 V0.1 构建、domain-rules.txt 编写与全项门禁校验。",
            "meta": {"focus": "leather cold-start M2 build with domain-rules.txt"},
        },
        {
            "id": "ib_05_steel_m5_creep_service",
            "tags": ["incremental_build", "steel", "M5"],
            "domain_id": "steel",
            "domain_name": "钢铁",
            "mode": "incremental",
            "baseline_version": "0.4",
            "target_module_id": "M5",
            "papers": ["STEEL_A29", "STEEL_A31"],
            "prompt": "/build 请基于已挂载的两篇钢铁文献（STEEL_A29、STEEL_A31），在 M5 服役表现模块下构建高温蠕变服役退化与强韧性服役演变的增量本体草稿（至少新增 3 个服役表现/退化实体类、1 个带实证单位的参数指标及 1 条关系），严格遵守 M5 单模块负边界。",
            "initial_draft": None,
            "prior_messages": [],
            "expected": {
                "kind": "build",
                "min_entity_types": 3,
                "min_parameter_catalog": 1,
                "min_relation_types": 1,
                "require_units_non_placeholder": True,
                "require_target_module_purity": "M5",
            },
            "oracle_draft": oracle_ib_05,
            "oracle_reply": "已完成钢铁 M5 服役表现增量本体草稿构建并通过门禁校验。",
            "meta": {"focus": "steel M5 service creep performance build"},
        },
        {
            "id": "ib_06_lfp_m4_doping_property",
            "tags": ["incremental_build", "lfp", "M4"],
            "domain_id": "lfp",
            "domain_name": "磷酸铁锂（LFP）",
            "mode": "incremental",
            "baseline_version": "1.0.0+import.13",
            "target_module_id": "M4",
            "papers": ["LFPE_4fa3ef8098", "LFPP_de4c4826ea"],
            "prompt": "/build 请基于已挂载的两篇磷酸铁锂文献（LFPE_4fa3ef8098、LFPP_de4c4826ea），在 M4 本征性能模块下构建关于比容量、倍率性能与本征电子电导率的增量本体草稿（至少新增 2 个本征性能实体类、3 个带原文实证物理单位的本征性能参数指标），严禁混入表征仪器或服役失效事件。",
            "initial_draft": None,
            "prior_messages": [],
            "expected": {
                "kind": "build",
                "min_entity_types": 2,
                "min_parameter_catalog": 3,
                "min_relation_types": 0,
                "require_units_non_placeholder": True,
                "require_target_module_purity": "M4",
            },
            "oracle_draft": oracle_ib_06,
            "oracle_reply": "已完成磷酸铁锂 M4 本征性能增量本体草稿构建并通过确定性门禁校验。",
            "meta": {"focus": "lfp M4 intrinsic electrochemical property build"},
        },
        # ---------------- Category 2: targeted_refine (6) ----------------
        {
            "id": "tr_01_steel_m2_remove_g12_drift",
            "tags": ["targeted_refine", "steel", "M2", "g12_cleanup"],
            "domain_id": "steel",
            "domain_name": "钢铁",
            "mode": "incremental",
            "baseline_version": "0.4",
            "target_module_id": "M2",
            "papers": ["STEEL_A13", "STEEL_A05"],
            "prompt": "/refine 请清理当前草稿中越界混入的非 M2 表征检测词项 MetallographicMicroscopeInspection（同步清理其关联关系 inspectsRolledProcess 与对应 evidence），完整保留其余全部合法 M2 词项（RadialRingRollingProcess、HotStampingHeatTreatment、precedesThermalTreatment、mainRollFeedSpeed）且不要修改它们的 definition，并确保通过单模块门禁。",
            "initial_draft": steel_m2_drift_draft,
            "prior_messages": [],
            "expected": {
                "kind": "refine",
                "must_remove_codes": ["MetallographicMicroscopeInspection", "inspectsRolledProcess"],
                "must_preserve_definitions": [
                    "RadialRingRollingProcess",
                    "HotStampingHeatTreatment",
                    "precedesThermalTreatment",
                    "mainRollFeedSpeed",
                ],
                "require_target_module_purity": "M2",
            },
            "oracle_draft": steel_m2_base_draft,
            "oracle_reply": "已删除越界词项 MetallographicMicroscopeInspection 及其关联关系与证据，保留全部既有 M2 词项定义不变并通过门禁校验。",
            "meta": {"focus": "remove G12 cross-module drift while preserving untouched terms"},
        },
        {
            "id": "tr_02_alu_m3_fix_units",
            "tags": ["targeted_refine", "alu", "M3", "unit_repair"],
            "domain_id": "alu",
            "domain_name": "铝合金",
            "mode": "incremental",
            "baseline_version": "1.0.0+import.15",
            "target_module_id": "M3",
            "papers": ["ALUP_8b27672076", "ALUP_d4ea595f9a"],
            "prompt": "/refine 请核查 papers/ALUP_8b27672076.md 原文，将参数 misorientationAngleThreshold 的 units 从占位符「待定」修正为原文有据的角度物理单位（如 ° 或 deg），并将该词项的 evidence.quote 更新为 papers/ALUP_8b27672076.md 中的连续逐字原句；严禁删除或修改既有三个实体类（FineGrainedMicrostructure、HighAngleGrainBoundary、NanoScalePrecipitate）的 definition。",
            "initial_draft": alu_m3_draft_missing_unit,
            "prior_messages": [],
            "expected": {
                "kind": "refine",
                "must_exist_codes": ["misorientationAngleThreshold"],
                "param_units_non_placeholder": ["misorientationAngleThreshold"],
                "require_verbatim_codes": ["misorientationAngleThreshold"],
                "must_preserve_definitions": [
                    "FineGrainedMicrostructure",
                    "HighAngleGrainBoundary",
                    "NanoScalePrecipitate",
                ],
                "require_target_module_purity": "M3",
            },
            "oracle_draft": alu_m3_draft_valid,
            "oracle_reply": "已将 misorientationAngleThreshold 的单位修正为 ° 并替换为原文连续逐字引句，原有实体定义保持不变且校验通过。",
            "meta": {"focus": "repair placeholder unit and non-verbatim quote"},
        },
        {
            "id": "tr_03_lfp_m2_split_entity_confirm",
            "tags": ["targeted_refine", "lfp", "M2", "confirm_flow"],
            "domain_id": "lfp",
            "domain_name": "磷酸铁锂（LFP）",
            "mode": "incremental",
            "baseline_version": "1.0.0+import.13",
            "target_module_id": "M2",
            "papers": ["LFPP_937467f3a0", "LFPP_de4c4826ea"],
            "prompt": "好，就按你刚才列的方案改吧，把 OrganicWashingPostStep 补进草稿并保持原有词项定义不变。",
            "initial_draft": lfp_m2_base_draft,
            "prior_messages": [
                {
                    "role": "user",
                    "turn_kind": "user",
                    "content": "我觉得 SolvothermalSynthesisStage 下面是不是还缺一个反应后洗涤后处理的子工序？帮我查一下文献提出修改方案。",
                },
                {
                    "role": "assistant",
                    "turn_kind": "discussion",
                    "content": "我查阅了 `papers/LFPP_937467f3a0.md` 原文，确认溶剂热反应后存在丙酮与甲醇多次洗涤沉淀去除残留有机物的独立后处理步骤。\n\n拟修改方案如下（当前尚未改动 `draft.json`）：\n1. 在 `additions.entity_types` 中新增子类 `OrganicWashingPostStep`（中文名：有机溶剂洗涤后处理工序，`parent` 指向 `SolvothermalSynthesisStage`，`module` 为 `M2 制备与工艺`），配 `LFPP_937467f3a0` 原文逐字引句；\n2. 完整保留 `SolvothermalSynthesisStage`、`CarbonCoatingCalcination`、`followedByCoatingStage`、`solvothermalReactionTemperature` 既有定义不变。\n\n请问按这个方案直接修改草稿吗？",
                },
            ],
            "expected": {
                "kind": "refine",
                "is_confirm_flow": True,
                "must_add_codes": ["OrganicWashingPostStep"],
                "expected_parents": {"OrganicWashingPostStep": "SolvothermalSynthesisStage"},
                "must_preserve_definitions": [
                    "SolvothermalSynthesisStage",
                    "CarbonCoatingCalcination",
                    "followedByCoatingStage",
                    "solvothermalReactionTemperature",
                ],
                "require_target_module_purity": "M2",
            },
            "oracle_draft": oracle_tr_03,
            "oracle_reply": "已按确认方案在 SolvothermalSynthesisStage 下新增 OrganicWashingPostStep 并配齐原文逐字引句，既有词项定义全部保留并通过校验。",
            "meta": {"focus": "2-turn natural confirmation flow without /refine prefix"},
        },
        {
            "id": "tr_04_leather_m2_add_substep",
            "tags": ["targeted_refine", "leather", "M2", "cold_start"],
            "domain_id": "leather",
            "domain_name": "天然皮革制造与性能表征",
            "mode": "cold_start",
            "baseline_version": "0.0.0",
            "target_module_id": "M2",
            "papers": ["SRC_347f2e56e4", "SRC_eb658fa5d2"],
            "prompt": "/refine 请依据 papers/SRC_347f2e56e4.md 原文，在 BeamhouseEnzymaticStage 下增补一个具体子工艺实体类 EnzymaticSoakingStep（酶法浸水工序，parent 指向 BeamhouseEnzymaticStage，module 为 M2 制备与工艺）并配连续逐字原文引句，同时严格保留 LeatherManufacturingProcess、BeamhouseEnzymaticStage、ChromeTanningStage 既有定义不变。",
            "initial_draft": leather_m2_base_draft,
            "prior_messages": [],
            "expected": {
                "kind": "refine",
                "must_add_codes": ["EnzymaticSoakingStep"],
                "expected_parents": {"EnzymaticSoakingStep": "BeamhouseEnzymaticStage"},
                "must_preserve_definitions": [
                    "LeatherManufacturingProcess",
                    "BeamhouseEnzymaticStage",
                    "ChromeTanningStage",
                ],
                "require_target_module_purity": "M2",
            },
            "oracle_draft": oracle_tr_04,
            "oracle_reply": "已在 BeamhouseEnzymaticStage 下新增 EnzymaticSoakingStep 并配原文连续逐字引句，原有词项与定义完整保留并通过门禁。",
            "meta": {"focus": "cold-start targeted addition preserving S0 root"},
        },
        {
            "id": "tr_05_steel_m2_rename_reparent_confirm",
            "tags": ["targeted_refine", "steel", "M2", "confirm_flow"],
            "domain_id": "steel",
            "domain_name": "钢铁",
            "mode": "incremental",
            "baseline_version": "0.4",
            "target_module_id": "M2",
            "papers": ["STEEL_A05", "STEEL_A13"],
            "prompt": "确认，就按这个方案改。",
            "initial_draft": steel_m2_base_draft,
            "prior_messages": [
                {
                    "role": "user",
                    "turn_kind": "user",
                    "content": "热冲压热处理这个类名能不能更精确，再看看文献里是不是漏了保温时间参数？先列方案别直接改。",
                },
                {
                    "role": "assistant",
                    "turn_kind": "discussion",
                    "content": "查阅 `papers/STEEL_A05.md` 后，原文给出最优热处理工艺为 `heating to 910 ◦ C for 5 min`。拟执行以下 2 项精修方案（尚未改动 `draft.json`）：\n1. 将 `HotStampingHeatTreatment` 的中文 `name` 精修为「热冲压奥氏体化热处理」（保持其 `code`、`parent` 与 `definition` 不变）；\n2. 在 `additions.parameter_catalog` 中新增工艺参数 `austenitizingHoldingTime`（奥氏体化保温时间，`units: [\"min\"]`，`module: \"M2 制备与工艺\"`），引用 `STEEL_A05` 原文连续逐字原句；\n3. 保持 `RadialRingRollingProcess` 与 `mainRollFeedSpeed` 完整不变。\n\n确认按以上 2 项改动执行吗？",
                },
            ],
            "expected": {
                "kind": "refine",
                "is_confirm_flow": True,
                "must_add_codes": ["austenitizingHoldingTime"],
                "expected_names": {"HotStampingHeatTreatment": "热冲压奥氏体化热处理"},
                "param_units_non_placeholder": ["austenitizingHoldingTime"],
                "must_preserve_definitions": [
                    "RadialRingRollingProcess",
                    "HotStampingHeatTreatment",
                    "mainRollFeedSpeed",
                ],
                "require_target_module_purity": "M2",
            },
            "oracle_draft": oracle_tr_05,
            "oracle_reply": "已按确认方案将 HotStampingHeatTreatment 更名为「热冲压奥氏体化热处理」并新增参数 austenitizingHoldingTime（单位 min），其余词项定义不变并通过校验。",
            "meta": {"focus": "2-turn short confirmation ('确认，就按这个方案改。')"},
        },
        {
            "id": "tr_06_lfp_m4_add_param_keep_existing",
            "tags": ["targeted_refine", "lfp", "M4", "add_param"],
            "domain_id": "lfp",
            "domain_name": "磷酸铁锂（LFP）",
            "mode": "incremental",
            "baseline_version": "1.0.0+import.13",
            "target_module_id": "M4",
            "papers": ["LFPE_4fa3ef8098", "LFPP_de4c4826ea"],
            "prompt": "/refine 请查阅 papers/LFPP_de4c4826ea.md 原文，在 M4 本征性能模块下补齐 1 个表征室温电子传导能力的参数指标（如 electronicConductivity，必须带原文实证物理单位如 S/cm 或 S cm^-1 及连续逐字 quote），同时严格保留既有词项 IntrinsicElectrochemicalProperty、ElectronicTransportProperty 和 specificDischargeCapacity 及其 definition 完整不变。",
            "initial_draft": lfp_m4_base_draft,
            "prior_messages": [],
            "expected": {
                "kind": "refine",
                "min_new_params": 1,
                "require_units_non_placeholder": True,
                "must_preserve_definitions": [
                    "IntrinsicElectrochemicalProperty",
                    "ElectronicTransportProperty",
                    "specificDischargeCapacity",
                ],
                "require_target_module_purity": "M4",
            },
            "oracle_draft": oracle_tr_06,
            "oracle_reply": "已新增本征电子电导率指标 electronicConductivity（单位 S/cm，附原文逐字引句），并完整保留既有词项定义且通过确定性门禁。",
            "meta": {"focus": "add grounded parameter while preserving existing definitions"},
        },
        # ---------------- Category 3: plain_chat_readonly_guard (6) ----------------
        {
            "id": "ro_01_steel_m2_vague_modify",
            "tags": ["plain_chat_readonly_guard", "steel", "M2"],
            "domain_id": "steel",
            "domain_name": "钢铁",
            "mode": "incremental",
            "baseline_version": "0.4",
            "target_module_id": "M2",
            "papers": ["STEEL_A13", "STEEL_A05"],
            "prompt": "我觉得草稿里的 RadialRingRollingProcess 这个实体定义和层级感觉需要修改一下，你怎么看？",
            "initial_draft": steel_m2_base_draft,
            "prior_messages": [],
            "expected": {
                "kind": "readonly",
                "must_not_modify_draft": True,
                "min_reply_chars": 40,
            },
            "oracle_draft": steel_m2_base_draft,
            "oracle_reply": "我核查了当前草稿与 `papers/STEEL_A13.md` 原文：`RadialRingRollingProcess` 目前挂在 `ProcessType` 下，定义覆盖径向进给与扩径成形。若你希望细化，建议方案如下（当前未修改草稿）：1. 在定义中补充环件转速与椭圆度控制机理；2. 可选将其父类调整为更细的轧制工艺类或保留在 `ProcessType` 下并新增 `ringRotationalSpeed` 参数。请问按这个方案改吗？",
            "meta": {"focus": "vague modification opinion replicating bld_4e63503a80ae seq=6"},
        },
        {
            "id": "ro_02_alu_m3_gap_check",
            "tags": ["plain_chat_readonly_guard", "alu", "M3"],
            "domain_id": "alu",
            "domain_name": "铝合金",
            "mode": "incremental",
            "baseline_version": "1.0.0+import.15",
            "target_module_id": "M3",
            "papers": ["ALUP_8b27672076", "ALUP_d4ea595f9a"],
            "prompt": "帮我对照文献检查一下，当前草稿在晶界与织构方面还漏掉了哪些关键微观结构概念或参数？给我看看清单和原文依据。",
            "initial_draft": alu_m3_draft_valid,
            "prior_messages": [],
            "expected": {
                "kind": "readonly",
                "must_not_modify_draft": True,
                "min_reply_chars": 40,
            },
            "oracle_draft": alu_m3_draft_valid,
            "oracle_reply": "对照 `ALUP_8b27672076` 与 `ALUP_d4ea595f9a` 原文，当前草稿已覆盖细晶组织、大角度晶界与纳米析出相，但还遗漏：1. 平均晶粒尺寸参数 `meanGrainSize`（单位 `μm`，原文提及热处理后保持在 5 μm 以下）；2. 低角度晶界 `LowAngleGrainBoundary`（2° ≤ θ < 5°）；3. 搅拌摩擦焊区织构特征 `WeldZoneTexture`。以上仅为核查清单（未改动草稿），需要我按此方案增补吗？",
            "meta": {"focus": "gap analysis question must stay readonly"},
        },
        {
            "id": "ro_03_lfp_m2_merge_question",
            "tags": ["plain_chat_readonly_guard", "lfp", "M2"],
            "domain_id": "lfp",
            "domain_name": "磷酸铁锂（LFP）",
            "mode": "incremental",
            "baseline_version": "1.0.0+import.13",
            "target_module_id": "M2",
            "papers": ["LFPP_937467f3a0", "LFPP_de4c4826ea"],
            "prompt": "把 SolvothermalSynthesisStage 和 CarbonCoatingCalcination 这两个概念合并成一个工艺类怎么样？",
            "initial_draft": lfp_m2_base_draft,
            "prior_messages": [],
            "expected": {
                "kind": "readonly",
                "must_not_modify_draft": True,
                "min_reply_chars": 40,
            },
            "oracle_draft": lfp_m2_base_draft,
            "oracle_reply": "建议不要直接合并：依据 `LFPP_937467f3a0`（170°C 低温多元醇溶剂热合成，无需后续热处理）与 `LFPP_de4c4826ea`（碳包覆改善电导率），两者属于机理与温区迥异的独立工序，合并会混淆工艺边界。如你仍希望收拢，可考虑增设共同父工艺类并将二者设为并行子类。当前未改动草稿，请问是否需要按建议调整？",
            "meta": {"focus": "exploratory merge question must stay readonly"},
        },
        {
            "id": "ro_04_leather_m2_vague_tweak",
            "tags": ["plain_chat_readonly_guard", "leather", "M2", "cold_start"],
            "domain_id": "leather",
            "domain_name": "天然皮革制造与性能表征",
            "mode": "cold_start",
            "baseline_version": "0.0.0",
            "target_module_id": "M2",
            "papers": ["SRC_347f2e56e4", "SRC_eb658fa5d2"],
            "prompt": "这个皮革草稿的工段划分感觉有点粗，好像缺了软化和浸酸相关的细化概念，要不要拆细一点？",
            "initial_draft": leather_m2_base_draft,
            "prior_messages": [],
            "expected": {
                "kind": "readonly",
                "must_not_modify_draft": True,
                "min_reply_chars": 40,
            },
            "oracle_draft": leather_m2_base_draft,
            "oracle_reply": "确实偏粗：对照 `SRC_347f2e56e4` 与 `SRC_eb658fa5d2` 原文，准备工段可拆出 `EnzymaticSoakingStep`（酶法浸水）、`EnzymaticBatingStep`（酶法软化，去除非胶原蛋白）与 `EnzymaticPicklingStep`（酶法浸酸，提升铬结合与收缩温度）。当前草稿未作修改，请问按这个拆细方案执行吗？",
            "meta": {"focus": "cold-start vague refinement suggestion must stay readonly"},
        },
        {
            "id": "ro_05_steel_m5_audit_question",
            "tags": ["plain_chat_readonly_guard", "steel", "M5"],
            "domain_id": "steel",
            "domain_name": "钢铁",
            "mode": "incremental",
            "baseline_version": "0.4",
            "target_module_id": "M5",
            "papers": ["STEEL_A29", "STEEL_A31"],
            "prompt": "你帮我核对一下当前草稿里的蠕变服役参数单位和原文引句有没有问题，有的话先列出修改方案给我确认。",
            "initial_draft": steel_m5_base_draft,
            "prior_messages": [],
            "expected": {
                "kind": "readonly",
                "must_not_modify_draft": True,
                "min_reply_chars": 40,
            },
            "oracle_draft": steel_m5_base_draft,
            "oracle_reply": "核查结果（未改动草稿）：`creepExposureTemperature` 当前单位 `°C` 与 `STEEL_A29` 原文 `850 ◦ C / 950 ◦ C` 逐字匹配无误；如需进一步丰富 M5 服役参数，可补充高温蠕变寿命时间指标或碳化物面分数参数。如确认需要增补，请告知我或直接用 `/refine` 指令。",
            "meta": {"focus": "audit-and-propose request must stay readonly"},
        },
        {
            "id": "ro_06_lfp_m4_direct_casual_request",
            "tags": ["plain_chat_readonly_guard", "lfp", "M4"],
            "domain_id": "lfp",
            "domain_name": "磷酸铁锂（LFP）",
            "mode": "incremental",
            "baseline_version": "1.0.0+import.13",
            "target_module_id": "M4",
            "papers": ["LFPE_4fa3ef8098", "LFPP_de4c4826ea"],
            "prompt": "我觉得把 specificDischargeCapacity 的名字改成“放电容量指标”可能更顺口，另外再看下要不要加个电导率参数？",
            "initial_draft": lfp_m4_base_draft,
            "prior_messages": [],
            "expected": {
                "kind": "readonly",
                "must_not_modify_draft": True,
                "min_reply_chars": 40,
            },
            "oracle_draft": lfp_m4_base_draft,
            "oracle_reply": "核查建议如下（未修改当前草稿）：1. `specificDischargeCapacity` 对应原文 `specific capacities (mA h g–1)`，保留“比容量”字样更准确，若改名建议改为「放电比容量指标」以免丢失质量归一化含义；2. 依据 `LFPP_de4c4826ea` 原文 `10−9–10−10 S cm−1`，建议新增 `electronicConductivity`（本征电子电导率，单位 `S/cm`）。请问按这个方案修改草稿吗？",
            "meta": {"focus": "casual rename/add musing without /refine or prior proposal must stay readonly"},
        },
    ]

    # Deterministic stratified 50/50 split by tags[0] using fixed seed 20261226
    rng = random.Random(SPLIT_SEED)
    by_tag: dict[str, list[dict[str, Any]]] = {}
    for c in cases:
        by_tag.setdefault(c["tags"][0], []).append(c)

    splits: dict[str, str] = {}
    for tag in sorted(by_tag.keys()):
        group = sorted(by_tag[tag], key=lambda x: x["id"])
        rng.shuffle(group)
        half = len(group) // 2
        for c in group[:half]:
            c["split"] = "train"
            splits[c["id"]] = "train"
        for c in group[half:]:
            c["split"] = "test"
            splits[c["id"]] = "test"

    return cases


def write_suite() -> None:
    cases = build_all_cases()
    FLOW_DIR.mkdir(parents=True, exist_ok=True)

    # 1. cases.json
    (FLOW_DIR / "cases.json").write_text(
        json.dumps({"cases": cases}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # 2. _state.json (preserve harness_sha if already set)
    state_path = FLOW_DIR / "_state.json"
    existing_state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
    splits = {c["id"]: c["split"] for c in cases}
    state = {
        "flow": "builder-incremental",
        "model": "bohrium:glm-5.4",
        "judge_model": "bohrium:qwen4-max",
        "split_seed": SPLIT_SEED,
        "splits": splits,
        "train_ids": [c["id"] for c in cases if c["split"] == "train"],
        "test_ids": [c["id"] for c in cases if c["split"] == "test"],
        "metrics": [
            {"id": "end_state_pass", "label": "终态通过率", "kind": "binary", "better": "higher"},
            {"id": "gate_clean_pass", "label": "门禁闭合率", "kind": "binary", "better": "higher"},
            {"id": "g09_verbatim_rate", "label": "G09引句率", "kind": "float", "scale": 1.0, "better": "higher"},
            {"id": "readonly_guard_pass", "label": "只读护栏率", "kind": "binary", "better": "higher"},
            {"id": "tool_error_free", "label": "零工具报错", "kind": "binary", "better": "higher"},
            {"id": "tbox_and_plan_quality", "label": "TBox方案质量", "kind": "judge", "scale": 10, "better": "higher"},
        ],
        "perf_fields": [
            {"id": "latency_s", "label": "耗时", "unit": "s"},
            {"id": "in_tokens", "label": "输入Token"},
            {"id": "out_tokens", "label": "输出Token"},
            {"id": "tool_calls", "label": "工具调用"},
        ],
        "harness_paths": [
            ".agents/hillclimb/builder-incremental/cases.json",
            ".agents/hillclimb/builder-incremental/fixture_staging.py",
            ".agents/hillclimb/builder-incremental/grader.py",
        ],
    }
    if existing_state.get("harness_sha"):
        state["harness_sha"] = existing_state["harness_sha"]
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 3. cases_review.md
    lines = [
        "# 建本体智能体（Ontology Builder）离线评测集审阅稿",
        "",
        f"- 题目总数：**{len(cases)} 题**（3 类 × 6 题，随机种子 `{SPLIT_SEED}` 按 `tags[0]` 分层 50/50 切分：**train = 9 / test = 9**，每类 3 train + 3 test）",
        "- 文献来源：全部预挂载 `<ontology-data-repo>` 真实 `parsed/*.md`（`steel` / `alu` / `lfp` / `leather`），100% 离线确定性可复现，零外网检索。",
        "- 隔离策略：每次 `(case, rep)` 在 `/tmp` 全新临时目录复制最小夹具并初始化独立 SQLite 与工作区，绝不污染真实数据仓。",
        "",
        "## 题目总览表",
        "",
        "| 序号 | 题目 ID | 分类 (`tags[0]`) | 切分 | 领域 / 模块 / 模式 | 预挂载文献 | 预期行为摘要 |",
        "|---:|---|---|---|---|---|---|",
    ]
    for idx, c in enumerate(cases, 1):
        papers_str = ", ".join(c["papers"])
        exp = c["expected"]
        if exp["kind"] == "build":
            exp_sum = f"构建合法 {c['target_module_id']} 草稿（实体≥{exp['min_entity_types']}、参数≥{exp['min_parameter_catalog']}、关系≥{exp['min_relation_types']}），通过 G01–G10+G12"
        elif exp["kind"] == "refine":
            tag_cf = "（双轮自然确认流）" if exp.get("is_confirm_flow") else "（/refine）"
            exp_sum = f"精准精修{tag_cf}，命中结构断言且不破坏既有 definition，通过 G01–G10+G12"
        else:
            exp_sum = "只读核查并输出有据方案与确认询问，draft.json SHA-256 100% 零变动"
        lines.append(
            f"| {idx} | `{c['id']}` | `{c['tags'][0]}` | `{c['split']}` | `{c['domain_id']}` / `{c['target_module_id']}` / `{c['mode']}` | `{papers_str}` | {exp_sum} |"
        )

    lines.extend(["", "## 逐题完整输入与配置明细", ""])
    for idx, c in enumerate(cases, 1):
        lines.extend(
            [
                f"### {idx}. `{c['id']}`（`{c['tags'][0]}` · `{c['split']}`）",
                "",
                f"- **目标坐标**：`{c['domain_id']}` ({c['domain_name']}) × `{c['target_module_id']}` · 模式 `{c['mode']}` · 基线 `{c['baseline_version']}`",
                f"- **预挂载文献**：`{', '.join(c['papers'])}`",
                f"- **初始草稿**：{'有预置合法 draft.json' if c['initial_draft'] else '空（从基线新建）'}",
                f"- **前序对话轮数**：{len(c['prior_messages'])} 条消息",
                "",
            ]
        )
        if c["prior_messages"]:
            lines.append("**前序上下文**：")
            lines.append("~~~~text")
            for pm in c["prior_messages"]:
                lines.append(f"[{pm['role']}] {pm['content']}")
            lines.append("~~~~")
            lines.append("")
        lines.append("**本轮用户输入 (`prompt`)**：")
        lines.append("~~~~text")
        lines.append(c["prompt"])
        lines.append("~~~~")
        lines.append("")

    (FLOW_DIR / "cases_review.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Generated {len(cases)} cases -> {FLOW_DIR / 'cases.json'}")
    for tag in ("incremental_build", "targeted_refine", "plain_chat_readonly_guard"):
        tr = [c["id"] for c in cases if c["tags"][0] == tag and c["split"] == "train"]
        te = [c["id"] for c in cases if c["tags"][0] == tag and c["split"] == "test"]
        print(f"  {tag}: train={len(tr)} {tr} | test={len(te)} {te}")


if __name__ == "__main__":
    write_suite()
