/* Edges, evidence cases, and causal firewall sets for AI4S Panorama core ontology. */
export const mataiCoreEdgesAndCases = {
  "EDGES": [
    {
      "id": "R01",
      "code": "hasMaterialInput",
      "label": "hasMaterialInput · 输入材料",
      "source": "ProcessExecution",
      "target": "MaterialEntity",
      "kind": "core",
      "curve": -18
    },
    {
      "id": "R02",
      "code": "generatesState",
      "label": "generatesState · 产出状态快照",
      "source": "ProcessExecution",
      "target": "MaterialStateSnapshot",
      "kind": "core",
      "curve": 42
    },
    {
      "id": "R03",
      "code": "drivenByMechanism",
      "label": "drivenByMechanism · 演化机理驱动",
      "source": "ProcessExecution",
      "target": "PhysicalPhenomenon",
      "kind": "core",
      "curve": 0
    },
    {
      "id": "R04",
      "code": "formsPhase",
      "label": "formsPhase · 强因果生成晶相",
      "source": "ProcessExecution",
      "target": "CrystallographicPhase",
      "kind": "firewall_strong",
      "curve": 18
    },
    {
      "id": "R05",
      "code": "describesMaterial",
      "label": "describesMaterial · 描述材料对象",
      "source": "MaterialStateSnapshot",
      "target": "MaterialEntity",
      "kind": "core",
      "curve": -28
    },
    {
      "id": "R06",
      "code": "hasComposition",
      "label": "hasComposition · 具有化学组分",
      "source": "MaterialStateSnapshot",
      "target": "ChemicalConstituent",
      "kind": "core",
      "curve": -14
    },
    {
      "id": "R07",
      "code": "hasConstituent",
      "label": "hasConstituent · 包含组织组元",
      "source": "MaterialStateSnapshot",
      "target": "MicrostructureConstituent",
      "kind": "core",
      "curve": 12
    },
    {
      "id": "R08",
      "code": "hasSurfaceLayer",
      "label": "hasSurfaceLayer · 具有真实表面层",
      "source": "MaterialEntity",
      "target": "InterfaceAndSurfaceLayer",
      "kind": "core",
      "curve": -24
    },
    {
      "id": "R09",
      "code": "sampledFrom",
      "label": "sampledFrom · 取样自母材",
      "source": "Sample",
      "target": "MaterialEntity",
      "kind": "core",
      "curve": 32
    },
    {
      "id": "R10",
      "code": "containsIdentifiedPhase",
      "label": "containsIdentifiedPhase · 弱认知检出",
      "source": "CharacterisationExecution",
      "target": "CrystallographicPhase",
      "kind": "firewall_weak",
      "curve": -22
    },
    {
      "id": "R11",
      "code": "executesWithEquipment",
      "label": "executesWithEquipment · 使用装备",
      "source": "CharacterisationExecution",
      "target": "Equipment",
      "kind": "core",
      "curve": -34
    },
    {
      "id": "R12a",
      "code": "underCondition",
      "label": "underCondition · 受控于工况条件",
      "source": "ProcessExecution",
      "target": "ConditionRecord",
      "kind": "core",
      "curve": 54
    },
    {
      "id": "R12b",
      "code": "underCondition",
      "label": "underCondition · 测量条件组",
      "source": "CharacterisationExecution",
      "target": "ConditionRecord",
      "kind": "core",
      "curve": -36
    },
    {
      "id": "R13a",
      "code": "producesDataset",
      "label": "producesDataset · 产出原始数据集",
      "source": "CharacterisationExecution",
      "target": "Dataset",
      "kind": "core",
      "curve": 16
    },
    {
      "id": "R13b",
      "code": "producesDataset",
      "label": "producesDataset · 产出仿真数据集",
      "source": "SimulationAndAnalysis",
      "target": "Dataset",
      "kind": "core",
      "curve": 22
    },
    {
      "id": "R14",
      "code": "hasQuantitativeFeature",
      "label": "hasQuantitativeFeature · 具有定量特征",
      "source": "MaterialStateSnapshot",
      "target": "QuantityRecord",
      "kind": "core",
      "curve": -16
    },
    {
      "id": "R15a",
      "code": "conformsToProtocol",
      "label": "conformsToProtocol · 遵循工艺规程",
      "source": "ProcessExecution",
      "target": "PlanAndProtocol",
      "kind": "core",
      "curve": 46
    },
    {
      "id": "R15b",
      "code": "conformsToProtocol",
      "label": "conformsToProtocol · 遵循测试标准",
      "source": "CharacterisationExecution",
      "target": "PlanAndProtocol",
      "kind": "core",
      "curve": 14
    },
    {
      "id": "R16a",
      "code": "evaluatedAgainst",
      "label": "evaluatedAgainst · 对照验收判据",
      "source": "QuantityRecord",
      "target": "AcceptanceCriterion",
      "kind": "l05",
      "curve": 38
    },
    {
      "id": "R16b",
      "code": "evaluatedAgainst",
      "label": "evaluatedAgainst · 依据判据放行",
      "source": "QualityAssessment",
      "target": "AcceptanceCriterion",
      "kind": "l05",
      "curve": 0
    },
    {
      "id": "R17",
      "code": "causalAssessmentFor",
      "label": "causalAssessmentFor · 失效归因评估",
      "source": "ProvenanceAndClaim",
      "target": "FailureOrDegradation",
      "kind": "firewall_weak",
      "curve": 30
    },
    {
      "id": "R18a",
      "code": "documentedBy",
      "label": "documentedBy · 文献原文溯源",
      "source": "QuantityRecord",
      "target": "ProvenanceAndClaim",
      "kind": "core",
      "curve": 18
    },
    {
      "id": "R18b",
      "code": "documentedBy",
      "label": "documentedBy · 状态档案溯源",
      "source": "MaterialStateSnapshot",
      "target": "ProvenanceAndClaim",
      "kind": "core",
      "curve": 14
    },
    {
      "id": "PSSP_1",
      "code": "PSSP: P → S",
      "label": "制备塑造结构",
      "source": "ProcessExecution",
      "target": "MaterialEntity",
      "kind": "pssp",
      "curve": -48
    },
    {
      "id": "PSSP_2",
      "code": "PSSP: S → P",
      "label": "结构决定性质",
      "source": "CrystallographicPhase",
      "target": "IntrinsicProperty",
      "kind": "pssp",
      "curve": -42
    },
    {
      "id": "PSSP_3",
      "code": "PSSP: P → P",
      "label": "性质支撑服役",
      "source": "IntrinsicProperty",
      "target": "PerformanceTesting",
      "kind": "pssp",
      "curve": -36
    },
    {
      "id": "CAP_E1",
      "code": "Capability Input/Output",
      "label": "原子结构仿真",
      "source": "CAP_SIM",
      "target": "AtomicStructure",
      "kind": "cap",
      "curve": 14
    },
    {
      "id": "CAP_E2",
      "code": "Capability Input/Output",
      "label": "构效性质预测",
      "source": "CAP_PRED",
      "target": "IntrinsicProperty",
      "kind": "cap",
      "curve": 18
    },
    {
      "id": "CAP_E3",
      "code": "Capability Action",
      "label": "逆向工艺推荐",
      "source": "CAP_OPT",
      "target": "PerformanceTesting",
      "kind": "cap",
      "curve": -12
    },
    {
      "id": "CAP_E4",
      "code": "Capability Feedback",
      "label": "受控规程写回",
      "source": "CAP_OPT",
      "target": "ProcessExecution",
      "kind": "cap",
      "curve": -58
    }
  ],
  "EVIDENCE_CASES": {
    "caseA": {
      "badge": "案例A · 铝合金 6063 防错链",
      "title": "验证“强因果 vs 弱认知”及“真实氧化膜 vs 金相磨料”双防错红线",
      "summary": "6063 挤压型材经阳极氧化与横截面取样后，金相/CT 检出粗大共晶 Mg₂Si（0.69 vol%，换算 0.51 wt%）；系统强制通过 containsIdentifiedPhase 建立弱认知边，禁止倒推“均匀化生成 Mg₂Si”，同时禁止将磨抛磨料建成表面层。",
      "evidence": "实证来源：10.3390/ma7064224（物理第6–7、15页，图3–4） · 10.3390/ma17246169（2.2 X-Ray CT Scan） · 10.1038/s41598-026-35825-7",
      "nodes": [
        "WorkpieceAndProduct",
        "MaterialEntity",
        "MaterialStateSnapshot",
        "ChemicalConstituent",
        "Sample",
        "SpatialRegion",
        "CharacterisationExecution",
        "CrystallographicPhase",
        "InterfaceAndSurfaceLayer",
        "QuantityRecord",
        "ProvenanceAndClaim"
      ],
      "edges": [
        "R05",
        "R06",
        "R08",
        "R09",
        "R10",
        "R14",
        "R18a"
      ]
    },
    "caseB": {
      "badge": "案例B · LFP 粉体表征链",
      "title": "验证多尺度颗粒组元分离、表面碳包覆层与行业团标规程绑定",
      "summary": "以磷酸铁/锂源为语境角色（AgentAndRole），经湿式球磨与碳热还原产出 LFP/C 粉体状态快照；严格区分一次纳米颗粒与二次微球（MicrostructureConstituent），通过 XRD/TEM 遵循团标 T/SNLCY 002-2022 观测 4 nm 碳包覆层并鉴定 Pnma 橄榄石晶相。",
      "evidence": "实证来源：10.3390/ma17020342 · 10.1155/2014/364327（TEM 图3 碳层约 4 nm） · 10.1039/d3ra00183k · 团标 T/SNLCY 002-2022",
      "nodes": [
        "MaterialEntity",
        "AgentAndRole",
        "ProcessExecution",
        "MaterialStateSnapshot",
        "MicrostructureConstituent",
        "InterfaceAndSurfaceLayer",
        "CharacterisationExecution",
        "PlanAndProtocol",
        "CrystallographicPhase",
        "Dataset",
        "QuantityRecord"
      ],
      "edges": [
        "R01",
        "R02",
        "R07",
        "R08",
        "R10",
        "R13a",
        "R14",
        "R15b"
      ]
    },
    "caseC": {
      "badge": "案例C · 钢铁实测/推算与归因链",
      "title": "验证 L0.5 批次谱系、实测(measured)/推算(derived)分流及失效归因评估",
      "summary": "围绕钢铁炉次批次（MaterialBatch）关联牌号规范与多轴钢类概念；中子衍射产出实测值（measured），仿真软件与模型工件产出推算值（derived）；夹杂物统计评级对照验收判据形成质量判定，并由溯源陈述以 causeCertainty 挂载失效归因。",
      "evidence": "实证来源：钢铁工艺本体 v0.4（MaterialBatch C001 / GradeSpecification C005 / InclusionRating / ModelArtifact / FailureEvent）",
      "nodes": [
        "MaterialBatch",
        "GradeAndProductSpec",
        "MaterialFamilyConcept",
        "CharacterisationExecution",
        "SimulationAndAnalysis",
        "ModelAndSoftware",
        "QuantityRecord",
        "DefectAndInclusionRating",
        "AcceptanceCriterion",
        "QualityAssessment",
        "ProvenanceAndClaim",
        "FailureOrDegradation"
      ],
      "edges": [
        "R13a",
        "R13b",
        "R16a",
        "R16b",
        "R17",
        "R18a"
      ]
    }
  },
  "FIREWALL_NODE_IDS": [
    "CharacterisationExecution",
    "MaterialStateSnapshot",
    "ConditionRecord",
    "QuantityRecord",
    "ProvenanceAndClaim",
    "ProcessExecution",
    "CrystallographicPhase"
  ],
  "FIREWALL_EDGE_IDS": [
    "R04",
    "R10",
    "R12a",
    "R12b",
    "R14",
    "R17",
    "R18a"
  ]
} as const;
