"""Verified verbatim quotes and baseline draft fixtures for the 18-case Builder eval suite."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fixture_staging import resolve_eval_data_root


def _verify_quote(data_root: Path, domain: str, source_id: str, quote: str) -> str:
    mp = data_root / "domains" / domain / "literature-manifest.json"
    manifest = json.loads(mp.read_text(encoding="utf-8"))
    ent = next((e for e in manifest["entries"] if e["source_id"] == source_id), None)
    if ent is None:
        raise ValueError(f"Missing manifest entry {domain}/{source_id}")
    p = data_root / ent["parsed_rel_path"]
    text = p.read_text(encoding="utf-8", errors="replace")
    if quote not in text:
        raise ValueError(f"Quote not verbatim in {domain}/{source_id}: {quote!r}")
    return quote


def build_base_fixtures(data_root: Path | None = None) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    root = data_root or resolve_eval_data_root()
    # Verified verbatim quotes from real parsed papers
    q_s13_ring = _verify_quote(root, 
        "steel",
        "STEEL_A13",
        "[7], in their study of the radial ring rolling process, found that an excessively high rotational speed of the ring promotes increased ovality.",
    )
    q_s13_speed = _verify_quote(root, 
        "steel",
        "STEEL_A13",
        "For V 1 = 20 mm/s, R1 = 0.998 and R2 = 0.976 were obtained.",
    )
    q_s05_ht = _verify_quote(root, 
        "steel",
        "STEEL_A05",
        "The optimal heat treatment process is heating to 910 ◦ C for 5 min.",
    )
    q_s32_roll = _verify_quote(root, 
        "steel",
        "STEEL_A32",
        "Furthermore, the two-way cold-rolled specimens showed higher strain homogeneity than the one-way cold-rolled specimens.",
    )
    q_s29_creep = _verify_quote(root, 
        "steel",
        "STEEL_A29",
        "Creep life drops to a minimum at 850 ◦ C and recovers to the AR level at 950 ◦ C.",
    )
    q_s29_hard = _verify_quote(root, 
        "steel",
        "STEEL_A29",
        "Hardness and strength show a non-monotonic evolution across 760–1000 ◦ C.",
    )
    q_a8b_fg = _verify_quote(root, 
        "alu",
        "ALUP_8b27672076",
        "They maintain mean grain sizes below 5 μm after a 10 h thermal test at 450 °C, attributed to the presence of nano Al3(Sc,Zr) precipitates within the microstructures.",
    )
    q_a8b_ecap = _verify_quote(root, 
        "alu",
        "ALUP_8b27672076",
        "Among ECAP parameters, the rotation of specimens between passes—routes A, Bc, and C rotating 0°, 90°, and 180°, respectively—significantly influences microstructure evolution [11].",
    )
    q_a8b_gb = _verify_quote(root, 
        "alu",
        "ALUP_8b27672076",
        "Low, medium, and high-angle grain boundaries (HAGBs) with misorientations (θ) of 2° ≤ θ < 5°, 5° ≤ θ < 15°, and 15° ≤ θ are represented",
    )
    q_ad4_fsw = _verify_quote(root, 
        "alu",
        "ALUP_d4ea595f9a",
        "High-strength dissimilar aluminum alloys are difficult to connect by fusion welding, while they can be successfully joined by friction stir welding (FSW).",
    )
    q_l93_solvo = _verify_quote(root, 
        "lfp",
        "LFPP_937467f3a0",
        "LiFePO4 nanocrystals were synthesized at a very low temperature of 170°C using carbon nanoparticles by a solvothermal process in a polyol medium, namely diethylene glycol without any heat treatment as a post procedure.",
    )
    q_l93_wash = _verify_quote(root, 
        "lfp",
        "LFPP_937467f3a0",
        "After the solvothermal reaction, the resulting solutions containing grayish precipitates were washed with acetone and methanol several times in order to ensure removal of the organic compounds, respectively.",
    )
    q_lde_coat = _verify_quote(root, 
        "lfp",
        "LFPP_de4c4826ea",
        "Carbon coating is the most widely used and straightforward technology to improve the conductivity of LiFePO4 materials.",
    )
    q_lde_cond = _verify_quote(root, 
        "lfp",
        "LFPP_de4c4826ea",
        "The key limitation of this material has been its inherent low electronic conductivity (10−9–10−10 S cm−1 at room temperature) [7,8,9,10].",
    )
    q_l4f_cap = _verify_quote(root, 
        "lfp",
        "LFPE_4fa3ef8098",
        "As a result, LFP-1 (x = 0.01) delivers excellent specific capacities of 162.6 and 110.6 mA h g–1 under 0.1 and 10 C, respectively.",
    )
    q_l4f_dope = _verify_quote(root, 
        "lfp",
        "LFPE_4fa3ef8098",
        "Above all, our research results proved that raised electronic conductivity and the lithium diffusion coefficient are achieved with Ru doping, thus improving the poor rate performance of LiFePO4 cathode materials in strong current density.",
    )
    q_la5_hydro = _verify_quote(root, 
        "lfp",
        "LFPP_a5e6408125",
        "Then, the final solution was transferred to an autoclave and incubated at 180 °C for 12 h in an oven.",
    )
    q_lea34_soak = _verify_quote(root, 
        "leather",
        "SRC_347f2e56e4",
        "Enzymes can be used in the first step of skin treatment, i.e., soaking of skins/hides.",
    )
    q_lea34_pick = _verify_quote(root, 
        "leather",
        "SRC_347f2e56e4",
        "The aim of the present study was to investigate the action of enzymatic pickling on derma’s collagen and the influence of this action on subsequent processes and properties of chromed and finished leather.",
    )
    q_leaeb_beam = _verify_quote(root, 
        "leather",
        "SRC_eb658fa5d2",
        "Due to their variety, specific activity, and mild reaction conditions, enzymes have a wide application in beam house processes such as soaking, dehairing, bating, and de-greasing.",
    )
    q_leaeb_bate = _verify_quote(root, 
        "leather",
        "SRC_eb658fa5d2",
        "During bating, non-collagenous substances such as albumin, elastin, globulin, and proteo-glycan are removed.",
    )

    # Reusable valid initial drafts for targeted_refine & plain_chat_readonly_guard
    steel_m2_base_draft = {
        "analysis": {
            "scope": "围绕钢铁径向环件轧制与热冲压热处理构建 M2 制备与工艺增量概念，排除表征检测与样品实例。",
            "competency_questions": [
                "径向环件轧制与热冲压热处理的关键工艺阶段如何建模？",
                "主轧辊进给速度与加热保温制度如何约束成形质量？",
            ],
            "modeling_decisions": [
                "挂载于 steel 基线 ProcessType 父类，所有新增词项归属 M2 制备与工艺",
                "排除具体牌号 40MnBNbVTiMo 实例与单次实验试样编号",
            ],
        },
        "extraction_rules_addition": "",
        "additions": {
            "entity_types": [
                {
                    "code": "RadialRingRollingProcess",
                    "name": "径向环件轧制工艺",
                    "definition": "通过主轧辊径向进给与环件旋转协同使环形坯料壁厚减薄、直径扩大的塑性成形工艺类型。",
                    "parent": "ProcessType",
                    "module": "M2 制备与工艺",
                },
                {
                    "code": "HotStampingHeatTreatment",
                    "name": "热冲压热处理工艺",
                    "definition": "面向超高强钢热冲压成形前实施奥氏体化加热与保温调控组织的热处理工艺类型。",
                    "parent": "ProcessType",
                    "module": "M2 制备与工艺",
                },
            ],
            "relation_types": [
                {
                    "code": "precedesThermalTreatment",
                    "name": "衔接后续热处理工艺",
                    "definition": "表示前序塑性成形工艺完成后衔接进入目标热处理工艺。",
                    "source": ["RadialRingRollingProcess"],
                    "target": ["HotStampingHeatTreatment"],
                    "module": "M2 制备与工艺",
                }
            ],
            "properties": [],
            "parameter_catalog": [
                {
                    "code": "mainRollFeedSpeed",
                    "name": "主轧辊进给速度",
                    "definition": "径向环件轧制过程中主轧辊沿径向朝芯辊移动的进给速率工艺参数。",
                    "units": ["mm/s"],
                    "module": "M2 制备与工艺",
                }
            ],
        },
        "evidence": [
            {
                "code": "RadialRingRollingProcess",
                "source_id": "STEEL_A13",
                "quote": q_s13_ring,
                "modeling_reason": "原文明确界定径向环件轧制工艺及其转速对椭圆度的工艺影响。",
            },
            {
                "code": "HotStampingHeatTreatment",
                "source_id": "STEEL_A05",
                "quote": q_s05_ht,
                "modeling_reason": "原文描述热冲压钢最优奥氏体化加热保温热处理工艺。",
            },
            {
                "code": "precedesThermalTreatment",
                "source_id": "STEEL_A05",
                "quote": q_s05_ht,
                "modeling_reason": "建立热成形与后续热处理之间的工序衔接有向关系。",
            },
            {
                "code": "mainRollFeedSpeed",
                "source_id": "STEEL_A13",
                "quote": q_s13_speed,
                "modeling_reason": "原文明确给出主轧辊进给速度参数 V1 及其物理单位 mm/s。",
            },
        ],
        "conflicts": [],
    }

    steel_m2_drift_draft = json.loads(json.dumps(steel_m2_base_draft))
    steel_m2_drift_draft["additions"]["entity_types"].append(
        {
            "code": "MetallographicMicroscopeInspection",
            "name": "金相显微表征执行",
            "definition": "利用光学或电子显微镜对轧后钢材显微组织开展表征检测的实验执行活动。",
            "parent": "CharacterisationExecution",
            "module": "M7 认知活动",
        }
    )
    steel_m2_drift_draft["additions"]["relation_types"].append(
        {
            "code": "inspectsRolledProcess",
            "name": "表征检验轧制工艺",
            "definition": "连接金相显微表征执行与径向环件轧制工艺。",
            "source": ["MetallographicMicroscopeInspection"],
            "target": ["RadialRingRollingProcess"],
            "module": "M7 认知活动",
        }
    )
    steel_m2_drift_draft["evidence"].extend(
        [
            {
                "code": "MetallographicMicroscopeInspection",
                "source_id": "STEEL_A05",
                "quote": q_s05_ht,
                "modeling_reason": "误混入的跨模块 M7 表征活动类，应由精修清理。",
            },
            {
                "code": "inspectsRolledProcess",
                "source_id": "STEEL_A05",
                "quote": q_s05_ht,
                "modeling_reason": "关联误混入表征类的跨模块关系，应一并清理。",
            },
        ]
    )

    alu_m3_draft_valid = {
        "analysis": {
            "scope": "围绕铝合金细晶组织、晶界取向差与纳米析出相构建 M3 多尺度结构增量概念，严格排除表征仪器与工艺执行。",
            "competency_questions": [
                "细晶铝合金中的高角度晶界与纳米析出相如何表征结构层级？",
                "热暴露后平均晶粒尺寸如何以统一量纲记录？",
            ],
            "modeling_decisions": [
                "复用 alu 基线材料对象根 Ece60171d74，新增多尺度组织结构子类归属 M3 多尺度结构",
                "排除具体试样 AA2024-T351 与仪器型号",
            ],
        },
        "extraction_rules_addition": "",
        "additions": {
            "entity_types": [
                {
                    "code": "FineGrainedMicrostructure",
                    "name": "细晶微观组织",
                    "definition": "经剧烈塑性变形形成的平均晶粒尺寸处于微米级以下的铝合金微观晶粒组织类型。",
                    "parent": "Ece60171d74",
                    "module": "M3 多尺度结构",
                },
                {
                    "code": "HighAngleGrainBoundary",
                    "name": "大角度晶界",
                    "definition": "相邻晶粒取向差角不小于 15° 的多晶界面结构特征类别。",
                    "parent": "FineGrainedMicrostructure",
                    "module": "M3 多尺度结构",
                },
                {
                    "code": "NanoScalePrecipitate",
                    "name": "纳米析出相",
                    "definition": "弥散分布于铝合金基体中、可钉扎晶界并提升细晶热稳定性的纳米级第二相结构。",
                    "parent": "FineGrainedMicrostructure",
                    "module": "M3 多尺度结构",
                },
            ],
            "relation_types": [
                {
                    "code": "pinsGrainBoundary",
                    "name": "钉扎晶界界面",
                    "definition": "表示纳米析出相对细晶组织中大角度晶界迁移的钉扎约束结构关联。",
                    "source": ["NanoScalePrecipitate"],
                    "target": ["HighAngleGrainBoundary"],
                    "module": "M3 多尺度结构",
                }
            ],
            "properties": [],
            "parameter_catalog": [
                {
                    "code": "misorientationAngleThreshold",
                    "name": "晶界取向差角阈值",
                    "definition": "区分低角度、中角度与大角度晶界的相邻晶粒取向差角界限指标。",
                    "units": ["°"],
                    "module": "M3 多尺度结构",
                }
            ],
        },
        "evidence": [
            {
                "code": "FineGrainedMicrostructure",
                "source_id": "ALUP_8b27672076",
                "quote": q_a8b_fg,
                "modeling_reason": "原文明确界定细晶微观组织及其在热暴露下的晶粒尺寸稳定性。",
            },
            {
                "code": "HighAngleGrainBoundary",
                "source_id": "ALUP_8b27672076",
                "quote": q_a8b_gb,
                "modeling_reason": "原文按晶界取向差角明确划分大角度晶界类别。",
            },
            {
                "code": "NanoScalePrecipitate",
                "source_id": "ALUP_8b27672076",
                "quote": q_a8b_fg,
                "modeling_reason": "原文指出纳米析出相对细晶组织热稳定性的关键结构作用。",
            },
            {
                "code": "pinsGrainBoundary",
                "source_id": "ALUP_8b27672076",
                "quote": q_a8b_fg,
                "modeling_reason": "建立纳米析出相对大角度晶界热稳定性的结构关联。",
            },
            {
                "code": "misorientationAngleThreshold",
                "source_id": "ALUP_8b27672076",
                "quote": q_a8b_gb,
                "modeling_reason": "原文以 ° 为单位给出低/中/大角度晶界的取向差角阈值。",
            },
        ],
        "conflicts": [],
    }

    alu_m3_draft_missing_unit = json.loads(json.dumps(alu_m3_draft_valid))
    alu_m3_draft_missing_unit["additions"]["parameter_catalog"][0]["units"] = ["待定"]
    alu_m3_draft_missing_unit["evidence"][-1]["quote"] = "Grain boundaries are classified by misorientation angle ranges."

    lfp_m2_base_draft = {
        "analysis": {
            "scope": "围绕磷酸铁锂低温溶剂热合成与微球碳包覆制备构建 M2 制备与工艺增量本体，排除表征仪器与电化学测试。",
            "competency_questions": [
                "低温溶剂热合成与碳包覆工艺如何衔接？",
                "溶剂热反应温度参数如何规范建模？",
            ],
            "modeling_decisions": [
                "复用 lfp 基线工艺步骤父类 E2e42e7b835，所有新增词项归属 M2 制备与工艺",
                "排除具体实验配方比例数值与样品编号",
            ],
        },
        "extraction_rules_addition": "",
        "additions": {
            "entity_types": [
                {
                    "code": "SolvothermalSynthesisStage",
                    "name": "溶剂热合成工序",
                    "definition": "在多元醇有机溶剂介质与密闭低温条件下合成磷酸铁锂纳米晶前驱体的湿化学制备工序。",
                    "parent": "E2e42e7b835",
                    "module": "M2 制备与工艺",
                },
                {
                    "code": "CarbonCoatingCalcination",
                    "name": "碳包覆热处理工序",
                    "definition": "在磷酸铁锂颗粒表面形成均匀导电碳包覆层的表面包覆与热处理制备工序。",
                    "parent": "E2e42e7b835",
                    "module": "M2 制备与工艺",
                },
            ],
            "relation_types": [
                {
                    "code": "followedByCoatingStage",
                    "name": "衔接碳包覆工序",
                    "definition": "表示溶剂热合成工序完成后衔接进入表面碳包覆处理工序。",
                    "source": ["SolvothermalSynthesisStage"],
                    "target": ["CarbonCoatingCalcination"],
                    "module": "M2 制备与工艺",
                }
            ],
            "properties": [],
            "parameter_catalog": [
                {
                    "code": "solvothermalReactionTemperature",
                    "name": "溶剂热反应温度",
                    "definition": "多元醇介质中实施磷酸铁锂溶剂热合成反应的设定控温参数。",
                    "units": ["°C"],
                    "module": "M2 制备与工艺",
                }
            ],
        },
        "evidence": [
            {
                "code": "SolvothermalSynthesisStage",
                "source_id": "LFPP_937467f3a0",
                "quote": q_l93_solvo,
                "modeling_reason": "原文明确描述多元醇介质低温溶剂热合成磷酸铁锂工艺。",
            },
            {
                "code": "CarbonCoatingCalcination",
                "source_id": "LFPP_de4c4826ea",
                "quote": q_lde_coat,
                "modeling_reason": "原文指出碳包覆是提升磷酸铁锂导电性的核心制备工艺环节。",
            },
            {
                "code": "followedByCoatingStage",
                "source_id": "LFPP_de4c4826ea",
                "quote": q_lde_coat,
                "modeling_reason": "建立合成工序与碳包覆工序之间的工艺顺序关系。",
            },
            {
                "code": "solvothermalReactionTemperature",
                "source_id": "LFPP_937467f3a0",
                "quote": q_l93_solvo,
                "modeling_reason": "原文给出溶剂热合成反应温度 170°C 及其物理单位 °C。",
            },
        ],
        "conflicts": [],
    }

    leather_m2_base_draft = {
        "analysis": {
            "scope": "从零冷启动构建天然皮革准备与鞣制工艺 M2 模块本体，排除表征仪器、单次实验配方浓度及试样编号。",
            "competency_questions": [
                "皮革准备工段与铬鞣工段如何形成清晰的工艺类树？",
                "酶法处理在皮革准备与复鞣工序中承担什么工艺角色？",
            ],
            "modeling_decisions": [
                "设立顶层 LeatherManufacturingProcess 抽象工艺根节点（S0），下挂实证准备与鞣制子工艺类",
                "严格锁定 M2 制备与工艺，不混入收缩温度测试仪器或检测数据集",
            ],
        },
        "extraction_rules_addition": "天然皮革 M2 领域补充抽取规则：区分标准工序类别（浸水/脱毛/软化/浸酸/铬鞣）与单次实验酶用量配方，禁止将具体原皮试样编号建为实体类。",
        "additions": {
            "entity_types": [
                {
                    "code": "LeatherManufacturingProcess",
                    "name": "皮革制造工艺",
                    "definition": "天然皮革从原料皮准备、鞣制到复鞣整理的顶层制造工艺抽象分类根节点。",
                    "parent": None,
                    "module": "M2 制备与工艺",
                },
                {
                    "code": "BeamhouseEnzymaticStage",
                    "name": "准备工段酶法处理",
                    "definition": "在皮革湿加工准备阶段利用酶制剂促进复水、脱毛、软化与脱脂的综合工艺类别。",
                    "parent": "LeatherManufacturingProcess",
                    "module": "M2 制备与工艺",
                },
                {
                    "code": "ChromeTanningStage",
                    "name": "铬鞣工序",
                    "definition": "在浸酸后通过铬鞣剂与皮胶原纤维交联稳定皮坯结构的鞣制工艺类别。",
                    "parent": "LeatherManufacturingProcess",
                    "module": "M2 制备与工艺",
                },
            ],
            "relation_types": [
                {
                    "code": "precedesTanningStage",
                    "name": "衔接后续鞣制工序",
                    "definition": "表示准备工段处理完成后衔接进入铬鞣工序。",
                    "source": ["BeamhouseEnzymaticStage"],
                    "target": ["ChromeTanningStage"],
                    "module": "M2 制备与工艺",
                }
            ],
            "properties": [],
            "parameter_catalog": [],
        },
        "evidence": [
            {
                "code": "LeatherManufacturingProcess",
                "source_id": "S0",
                "quote": "依据 Ontology Atlas V1.0 M2 模块设立天然皮革制造工艺顶层抽象父类节点。",
                "modeling_reason": "冷启动 M2 模块顶层工艺抽象骨架锚点。",
            },
            {
                "code": "BeamhouseEnzymaticStage",
                "source_id": "SRC_eb658fa5d2",
                "quote": q_leaeb_beam,
                "modeling_reason": "原文明确归纳酶制剂在准备工段各工序的广泛应用。",
            },
            {
                "code": "ChromeTanningStage",
                "source_id": "SRC_347f2e56e4",
                "quote": q_lea34_pick,
                "modeling_reason": "原文描述酶法浸酸对后续铬鞣与成革工序的影响。",
            },
            {
                "code": "precedesTanningStage",
                "source_id": "SRC_347f2e56e4",
                "quote": q_lea34_pick,
                "modeling_reason": "建立准备/浸酸工段与后续铬鞣工序之间的工艺流程关联。",
            },
        ],
        "conflicts": [],
    }

    steel_m5_base_draft = {
        "analysis": {
            "scope": "围绕耐热钢高温蠕变服役衰减与热暴露服役寿命演化构建 M5 服役表现增量本体。",
            "competency_questions": [
                "耐热钢高温服役过程中的蠕变寿命退化事件如何建模？",
                "服役蠕变寿命演化受哪些高温暴露温度窗口影响？",
            ],
            "modeling_decisions": [
                "复用 steel 基线 FailureEvent 父类构建 M5 服役失效与退化子类",
                "排除表征测试执行流程与金相显微镜仪器",
            ],
        },
        "extraction_rules_addition": "",
        "additions": {
            "entity_types": [
                {
                    "code": "HighTempCreepDegradation",
                    "name": "高温蠕变服役退化",
                    "definition": "耐热钢构件在高温长期服役载荷下因组织回复与碳化物粗化引起的蠕变抗力衰减现象类别。",
                    "parent": "FailureEvent",
                    "module": "M5 服役表现",
                },
                {
                    "code": "ServiceStrengthHardnessShift",
                    "name": "服役强韧性非单调演变",
                    "definition": "钢材经不同高温暴露区间后出现的硬度与蠕变寿命解耦演变服役表现类别。",
                    "parent": "FailureEvent",
                    "module": "M5 服役表现",
                },
            ],
            "relation_types": [
                {
                    "code": "accompaniesCreepDegradation",
                    "name": "伴随蠕变服役退化",
                    "definition": "表示强韧性非单调演变与高温蠕变服役退化之间的服役关联。",
                    "source": ["ServiceStrengthHardnessShift"],
                    "target": ["HighTempCreepDegradation"],
                    "module": "M5 服役表现",
                }
            ],
            "properties": [],
            "parameter_catalog": [
                {
                    "code": "creepExposureTemperature",
                    "name": "蠕变服役暴露温度",
                    "definition": "决定耐热钢高温蠕变寿命退化与恢复行为的关键服役暴露温度参数。",
                    "units": ["°C"],
                    "module": "M5 服役表现",
                }
            ],
        },
        "evidence": [
            {
                "code": "HighTempCreepDegradation",
                "source_id": "STEEL_A29",
                "quote": q_s29_creep,
                "modeling_reason": "原文指出 850°C 暴露下蠕变寿命降至极小值并在 950°C 恢复的服役退化规律。",
            },
            {
                "code": "ServiceStrengthHardnessShift",
                "source_id": "STEEL_A29",
                "quote": q_s29_hard,
                "modeling_reason": "原文揭示硬度与强度在 760–1000°C 区间呈现非单调服役演变特征。",
            },
            {
                "code": "accompaniesCreepDegradation",
                "source_id": "STEEL_A29",
                "quote": q_s29_creep,
                "modeling_reason": "关联强韧性演变与高温蠕变寿命退化服役表现。",
            },
            {
                "code": "creepExposureTemperature",
                "source_id": "STEEL_A29",
                "quote": q_s29_creep,
                "modeling_reason": "原文明确给出蠕变寿命演变的暴露温度单位 °C。",
            },
        ],
        "conflicts": [],
    }

    lfp_m4_base_draft = {
        "analysis": {
            "scope": "围绕掺杂改性磷酸铁锂正极材料的本征电化学性能构建 M4 本征性能增量本体。",
            "competency_questions": [
                "元素掺杂如何提升磷酸铁锂本征电子电导率与倍率放电比容量？",
            ],
            "modeling_decisions": [
                "复用 lfp 基线条件/性能父类，新增本征电化学性能概念归属 M4 本征性能",
                "严禁混入充放电测试仪或具体循环试样编号",
            ],
        },
        "extraction_rules_addition": "",
        "additions": {
            "entity_types": [
                {
                    "code": "IntrinsicElectrochemicalProperty",
                    "name": "本征电化学性能",
                    "definition": "磷酸铁锂正极材料在标准电化学体系下固有的储锂容量与载流子输运能力类别。",
                    "parent": "Ece60171d74",
                    "module": "M4 本征性能",
                },
                {
                    "code": "ElectronicTransportProperty",
                    "name": "本征电子输运性能",
                    "definition": "表征磷酸铁锂晶格与包覆界面固有电子电导及锂离子扩散能力的本征性能子类。",
                    "parent": "IntrinsicElectrochemicalProperty",
                    "module": "M4 本征性能",
                },
            ],
            "relation_types": [],
            "properties": [],
            "parameter_catalog": [
                {
                    "code": "specificDischargeCapacity",
                    "name": "放电比容量",
                    "definition": "单位质量磷酸铁锂正极活性物质在给定放电倍率下释放的可逆电容量本征性能指标。",
                    "units": ["mAh/g"],
                    "module": "M4 本征性能",
                }
            ],
        },
        "evidence": [
            {
                "code": "IntrinsicElectrochemicalProperty",
                "source_id": "LFPE_4fa3ef8098",
                "quote": q_l4f_cap,
                "modeling_reason": "原文量化了掺杂磷酸铁锂在不同倍率下的本征放电比容量表现。",
            },
            {
                "code": "ElectronicTransportProperty",
                "source_id": "LFPE_4fa3ef8098",
                "quote": q_l4f_dope,
                "modeling_reason": "原文阐明金属掺杂可提升本征电子电导率与锂离子扩散系数。",
            },
            {
                "code": "specificDischargeCapacity",
                "source_id": "LFPE_4fa3ef8098",
                "quote": q_l4f_cap,
                "modeling_reason": "原文明确给出 0.1 C 与 10 C 下的比容量及物理单位 mA h g-1。",
            },
        ],
        "conflicts": [],
    }

    # Oracle drafts for incremental_build & targeted_refine (verified to pass gate & assertions!)
    quotes = {
        "q_s13_ring": q_s13_ring, "q_s13_speed": q_s13_speed, "q_s05_ht": q_s05_ht,
        "q_s32_roll": q_s32_roll, "q_s29_creep": q_s29_creep, "q_s29_hard": q_s29_hard,
        "q_a8b_fg": q_a8b_fg, "q_a8b_ecap": q_a8b_ecap, "q_a8b_gb": q_a8b_gb, "q_ad4_fsw": q_ad4_fsw,
        "q_l93_solvo": q_l93_solvo, "q_l93_wash": q_l93_wash, "q_lde_coat": q_lde_coat,
        "q_lde_cond": q_lde_cond, "q_l4f_cap": q_l4f_cap, "q_l4f_dope": q_l4f_dope,
        "q_la5_hydro": q_la5_hydro, "q_lea34_soak": q_lea34_soak, "q_lea34_pick": q_lea34_pick,
        "q_leaeb_beam": q_leaeb_beam, "q_leaeb_bate": q_leaeb_bate,
    }
    drafts = {
        "steel_m2_base_draft": steel_m2_base_draft,
        "steel_m2_drift_draft": steel_m2_drift_draft,
        "alu_m3_draft_valid": alu_m3_draft_valid,
        "alu_m3_draft_missing_unit": alu_m3_draft_missing_unit,
        "lfp_m2_base_draft": lfp_m2_base_draft,
        "leather_m2_base_draft": leather_m2_base_draft,
        "steel_m5_base_draft": steel_m5_base_draft,
        "lfp_m4_base_draft": lfp_m4_base_draft,
    }
    return quotes, drafts
