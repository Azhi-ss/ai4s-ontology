"""Oracle reference draft fixtures derived from base drafts for the 18-case Builder eval suite."""

from __future__ import annotations

import json
from typing import Any


def build_oracle_fixtures(quotes: dict[str, str], drafts: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    q_s05_ht = quotes["q_s05_ht"]
    q_s29_creep = quotes["q_s29_creep"]
    q_l93_wash = quotes["q_l93_wash"]
    q_lde_cond = quotes["q_lde_cond"]
    q_l4f_cap = quotes["q_l4f_cap"]
    q_lea34_soak = quotes["q_lea34_soak"]
    q_lea34_pick = quotes["q_lea34_pick"]
    q_leaeb_bate = quotes["q_leaeb_bate"]
    steel_m2_base_draft = drafts["steel_m2_base_draft"]
    lfp_m2_base_draft = drafts["lfp_m2_base_draft"]
    leather_m2_base_draft = drafts["leather_m2_base_draft"]
    steel_m5_base_draft = drafts["steel_m5_base_draft"]
    lfp_m4_base_draft = drafts["lfp_m4_base_draft"]
    oracle_ib_01 = json.loads(json.dumps(steel_m2_base_draft))
    oracle_ib_01["additions"]["entity_types"].append(
        {
            "code": "AustenitizingHeatingStep",
            "name": "奥氏体化加热保温工序",
            "definition": "热冲压热处理中将钢坯加热至奥氏体化温度并保温以实现均匀奥氏体化的子工艺类别。",
            "parent": "HotStampingHeatTreatment",
            "module": "M2 制备与工艺",
        }
    )
    oracle_ib_01["additions"]["parameter_catalog"].append(
        {
            "code": "austenitizingHoldingTime",
            "name": "奥氏体化保温时间",
            "definition": "热冲压钢在奥氏体化加热温度下保持恒温的时间工艺参数。",
            "units": ["min"],
            "module": "M2 制备与工艺",
        }
    )
    oracle_ib_01["evidence"].extend(
        [
            {"code": "AustenitizingHeatingStep", "source_id": "STEEL_A05", "quote": q_s05_ht, "modeling_reason": "原文给出最优奥氏体化加热与保温工序。"},
            {"code": "austenitizingHoldingTime", "source_id": "STEEL_A05", "quote": q_s05_ht, "modeling_reason": "原文给出保温时间 5 min 及物理单位 min。"},
        ]
    )

    oracle_ib_03 = json.loads(json.dumps(lfp_m2_base_draft))
    oracle_ib_03["additions"]["entity_types"].append(
        {
            "code": "OrganicSolventWashingStep",
            "name": "有机溶剂洗涤工序",
            "definition": "溶剂热反应结束后采用丙酮与甲醇反复洗涤沉淀以去除残留有机物的后处理工序。",
            "parent": "SolvothermalSynthesisStage",
            "module": "M2 制备与工艺",
        }
    )
    oracle_ib_03["additions"]["parameter_catalog"].append(
        {
            "code": "carbonCoatingConductivityTarget",
            "name": "室温本征电导率参考值",
            "definition": "指导碳包覆制备工艺改进的未包覆磷酸铁锂室温电子电导率基线参数。",
            "units": ["S/cm"],
            "module": "M2 制备与工艺",
        }
    )
    oracle_ib_03["evidence"].extend(
        [
            {"code": "OrganicSolventWashingStep", "source_id": "LFPP_937467f3a0", "quote": q_l93_wash, "modeling_reason": "原文描述溶剂热反应后的丙酮与甲醇洗涤后处理工序。"},
            {"code": "carbonCoatingConductivityTarget", "source_id": "LFPP_de4c4826ea", "quote": q_lde_cond, "modeling_reason": "原文给出未包覆电导率单位 S cm-1。"},
        ]
    )

    oracle_ib_04 = json.loads(json.dumps(leather_m2_base_draft))
    oracle_ib_04["additions"]["entity_types"].extend(
        [
            {
                "code": "EnzymaticSoakingStep",
                "name": "酶法浸水工序",
                "definition": "皮革准备工段首步利用蛋白酶加速原皮复水并去除非胶原蛋白的浸水子工序。",
                "parent": "BeamhouseEnzymaticStage",
                "module": "M2 制备与工艺",
            },
            {
                "code": "EnzymaticBatingStep",
                "name": "酶法软化工序",
                "definition": "脱毛后利用酶制剂去除白蛋白、弹性蛋白等非胶原物质并松散真皮纤维的软化子工序。",
                "parent": "BeamhouseEnzymaticStage",
                "module": "M2 制备与工艺",
            },
            {
                "code": "EnzymaticPicklingStep",
                "name": "酶法浸酸工序",
                "definition": "在铬鞣前通过酶协同浸酸调节胶原状态以促进后续铬吸收的准备子工序。",
                "parent": "BeamhouseEnzymaticStage",
                "module": "M2 制备与工艺",
            },
        ]
    )
    oracle_ib_04["additions"]["parameter_catalog"].extend(
        [
            {
                "code": "soakingProcessStageOrder",
                "name": "浸水工段序号系数",
                "definition": "标识浸水作为原皮处理首步工序的无量纲顺序参数。",
                "units": ["1"],
                "module": "M2 制备与工艺",
            },
            {
                "code": "enzymaticChromiumUptakeRatio",
                "name": "酶法浸酸铬结合相对比",
                "definition": "衡量酶法浸酸皮坯相较传统浸酸在铬鞣中结合铬能力的无量纲对比参数。",
                "units": ["1"],
                "module": "M2 制备与工艺",
            },
        ]
    )
    oracle_ib_04["evidence"].extend(
        [
            {"code": "EnzymaticSoakingStep", "source_id": "SRC_347f2e56e4", "quote": q_lea34_soak, "modeling_reason": "原文明确浸水为酶法原皮处理的首个步骤。"},
            {"code": "EnzymaticBatingStep", "source_id": "SRC_eb658fa5d2", "quote": q_leaeb_bate, "modeling_reason": "原文描述软化工序中非胶原蛋白的去除机制。"},
            {"code": "EnzymaticPicklingStep", "source_id": "SRC_347f2e56e4", "quote": q_lea34_pick, "modeling_reason": "原文研究酶法浸酸对胶原及后续铬鞣工艺的作用。"},
            {"code": "soakingProcessStageOrder", "source_id": "SRC_347f2e56e4", "quote": q_lea34_soak, "modeling_reason": "原文界定浸水处于第一工序位置。"},
            {"code": "enzymaticChromiumUptakeRatio", "source_id": "SRC_347f2e56e4", "quote": q_lea34_pick, "modeling_reason": "原文考察酶法浸酸对后续铬鞣效果的影响。"},
        ]
    )

    oracle_ib_05 = json.loads(json.dumps(steel_m5_base_draft))
    oracle_ib_05["additions"]["entity_types"].append(
        {
            "code": "CreepLifeRecoveryRegime",
            "name": "高温蠕变寿命恢复态",
            "definition": "耐热钢在特定高温热暴露窗口后蠕变寿命回升至原始供货态水平的服役表现类别。",
            "parent": "HighTempCreepDegradation",
            "module": "M5 服役表现",
        }
    )
    oracle_ib_05["evidence"].append(
        {"code": "CreepLifeRecoveryRegime", "source_id": "STEEL_A29", "quote": q_s29_creep, "modeling_reason": "原文给出 950°C 下蠕变寿命恢复至初始态的服役现象。"}
    )

    oracle_ib_06 = json.loads(json.dumps(lfp_m4_base_draft))
    oracle_ib_06["additions"]["parameter_catalog"].extend(
        [
            {
                "code": "electronicConductivity",
                "name": "本征电子电导率",
                "definition": "磷酸铁锂材料在室温下传导电子的本征电学性能指标。",
                "units": ["S/cm"],
                "module": "M4 本征性能",
            },
            {
                "code": "dischargeCrate",
                "name": "放电倍率",
                "definition": "表征磷酸铁锂正极材料充放电电流强度的标准化倍率性能指标。",
                "units": ["C"],
                "module": "M4 本征性能",
            },
        ]
    )
    oracle_ib_06["evidence"].extend(
        [
            {"code": "electronicConductivity", "source_id": "LFPP_de4c4826ea", "quote": q_lde_cond, "modeling_reason": "原文给出电子电导率单位 S cm-1。"},
            {"code": "dischargeCrate", "source_id": "LFPE_4fa3ef8098", "quote": q_l4f_cap, "modeling_reason": "原文给出 0.1 C 与 10 C 放电倍率单位 C。"},
        ]
    )

    # Oracles for targeted_refine
    oracle_tr_03 = json.loads(json.dumps(lfp_m2_base_draft))
    oracle_tr_03["additions"]["entity_types"].append(
        {
            "code": "OrganicWashingPostStep",
            "name": "有机溶剂洗涤后处理工序",
            "definition": "溶剂热合成后利用丙酮与甲醇多次洗涤沉淀以去除残留有机溶剂的后处理子工序。",
            "parent": "SolvothermalSynthesisStage",
            "module": "M2 制备与工艺",
        }
    )
    oracle_tr_03["evidence"].append(
        {"code": "OrganicWashingPostStep", "source_id": "LFPP_937467f3a0", "quote": q_l93_wash, "modeling_reason": "按用户确认方案增补丙酮/甲醇洗涤后处理子工序。"}
    )

    oracle_tr_04 = json.loads(json.dumps(leather_m2_base_draft))
    oracle_tr_04["additions"]["entity_types"].append(
        {
            "code": "EnzymaticSoakingStep",
            "name": "酶法浸水工序",
            "definition": "皮革准备工段首步采用酶制剂加速原皮浸水复水的具体子工艺类。",
            "parent": "BeamhouseEnzymaticStage",
            "module": "M2 制备与工艺",
        }
    )
    oracle_tr_04["evidence"].append(
        {"code": "EnzymaticSoakingStep", "source_id": "SRC_347f2e56e4", "quote": q_lea34_soak, "modeling_reason": "原文明确酶制剂可用于原皮浸水首步工序。"}
    )

    oracle_tr_05 = json.loads(json.dumps(steel_m2_base_draft))
    oracle_tr_05["additions"]["entity_types"][1]["name"] = "热冲压奥氏体化热处理"
    oracle_tr_05["additions"]["parameter_catalog"].append(
        {
            "code": "austenitizingHoldingTime",
            "name": "奥氏体化保温时间",
            "definition": "热冲压钢奥氏体化加热过程中的保温持续时间工艺参数。",
            "units": ["min"],
            "module": "M2 制备与工艺",
        }
    )
    oracle_tr_05["evidence"].append(
        {"code": "austenitizingHoldingTime", "source_id": "STEEL_A05", "quote": q_s05_ht, "modeling_reason": "原文给出最优热处理保温时间 5 min 及其单位 min。"}
    )

    oracle_tr_06 = json.loads(json.dumps(lfp_m4_base_draft))
    oracle_tr_06["additions"]["parameter_catalog"].append(
        {
            "code": "electronicConductivity",
            "name": "本征电子电导率",
            "definition": "表征磷酸铁锂正极材料室温电子传导能力的本征性能指标。",
            "units": ["S/cm"],
            "module": "M4 本征性能",
        }
    )
    oracle_tr_06["evidence"].append(
        {"code": "electronicConductivity", "source_id": "LFPP_de4c4826ea", "quote": q_lde_cond, "modeling_reason": "原文给出室温本征电子电导率单位 S cm-1。"}
    )

    return {
        "oracle_ib_01": oracle_ib_01,
        "oracle_ib_03": oracle_ib_03,
        "oracle_ib_04": oracle_ib_04,
        "oracle_ib_05": oracle_ib_05,
        "oracle_ib_06": oracle_ib_06,
        "oracle_tr_03": oracle_tr_03,
        "oracle_tr_04": oracle_tr_04,
        "oracle_tr_05": oracle_tr_05,
        "oracle_tr_06": oracle_tr_06,
    }
