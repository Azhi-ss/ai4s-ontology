/**
 * Shared Ontology Atlas V1.0 (M1–M8) frontend contracts.
 * Single canonical source of truth for:
 *   OnticDomain (C-PSPP): M1–M5
 *   EpistemicDomain:      M6–M8
 * Strictly aligned with backend/workbench/meta_schema/atlas_v1.py.
 */

export type AtlasModuleId = 'M1' | 'M2' | 'M3' | 'M4' | 'M5' | 'M6' | 'M7' | 'M8';

export type AtlasModuleFilterId = 'all' | AtlasModuleId;

export type AtlasDomainRow = 'ontic' | 'epistemic';

export type PanoramaViewMode = 'mounted' | 'standards';

export type PanoramaStandardMode = 'pure' | 'chameo';

export type PanoramaStandardKey =
  | 'chameo'
  | 'qudt'
  | 'prov'
  | 'dcat'
  | 'cif'
  | 'chebi'
  | 'iof';

export interface AtlasModuleMeta {
  id: AtlasModuleId;
  domain: AtlasDomainRow;
  name: string;
  en: string;
  shortDesc: string;
  boundarySummary: string;
  negativeBoundary: string;
  standardAnchors: string[];
  blankSummary: string;
}

export const ATLAS_V1_MODULES: readonly AtlasModuleMeta[] = [
  {
    id: 'M1',
    domain: 'ontic',
    name: '成分与配方',
    en: 'Composition',
    shortDesc: '纯物质、合金牌号、正极前驱体与化学配方体系',
    boundarySummary: '聚焦材料本身的名义成分、配比体系、化学分子/相组成与原料牌号标识。',
    negativeBoundary: '不包含制备工艺路线、设备参数、微观形貌及表征实验记录。',
    standardAnchors: ['ChEBI / IOF MaterialEntity', 'emmo:Material / ChemicalSubstance'],
    blankSummary: '材料配比体系、牌号语义与行业特定原料边界需领域自建。',
  },
  {
    id: 'M2',
    domain: 'ontic',
    name: '制备与工艺',
    en: 'Process',
    shortDesc: '热处理、烧结、锻造、铸造、合成等工艺步骤与工况参数',
    boundarySummary: '聚焦材料合成、加工与制造路线、工序顺序、工况条件（温压气氛时间）及工装动作。',
    negativeBoundary: '不包含化学配方本体、成品晶体微观结构及表征检测仪器、测试过程、观测数据。',
    standardAnchors: ['CHAMEO SamplePreparation', 'IOF ManufacturingProcess', 'QUDT Parameter'],
    blankSummary: '工业冶金、锂电合成、热处理等多步骤具体工况边界与工艺模板需领域自建。',
  },
  {
    id: 'M3',
    domain: 'ontic',
    name: '多尺度结构',
    en: 'Structure',
    shortDesc: '晶格相变、晶粒尺度、孔隙率、界面相与微观组织',
    boundarySummary: '聚焦原子/分子、晶体相、微米晶粒组织、界面形貌与宏观构件的多尺度空间构型。',
    negativeBoundary: '不包含如何制备该结构、宏观力学/电化学性能指标或表征电镜设备本身。',
    standardAnchors: ['CIF CrystalStructure', 'ChEBI MolecularEntity', 'QUDT Dimension'],
    blankSummary: '微米级晶粒相变、枝晶形态、金属夹杂与缺陷演化的多尺度桥接关系需自建。',
  },
  {
    id: 'M4',
    domain: 'ontic',
    name: '本征性能',
    en: 'Property',
    shortDesc: '力学、电磁、热学、化学等材料固有物理化学能力',
    boundarySummary: '聚焦材料在标准态下的力学、电化学、热学、腐蚀敏感性等本征可量化能力。',
    negativeBoundary: '不包含实际终端服役耐久退化、测试步骤及原始测试曲线数据集。',
    standardAnchors: ['EMMO / CHAMEO Property', 'QUDT Quantity / QuantityKind'],
    blankSummary: 'C-PSPP 中微观结构到宏观性能的构效因果规则与指标体系需自建。',
  },
  {
    id: 'M5',
    domain: 'ontic',
    name: '服役表现',
    en: 'Performance',
    shortDesc: '实际终端服役工况下的耐久、蠕变、循环寿命与失效事件',
    boundarySummary: '聚焦材料进入零件/器件实际服役环境后的寿命衰减、疲劳失效、工况安全边际与服役归因。',
    negativeBoundary: '不包含实验室标准态本征物理常数、配方或单纯实验室检测流程。',
    standardAnchors: ['QUDT Quantity / PROV-O Activity'],
    blankSummary: '真实服役失效机理、C-PSPP 全链路失效归因与可靠性规则全量领域自建。',
  },
  {
    id: 'M6',
    domain: 'epistemic',
    name: '工具与手段',
    en: 'MethodTool',
    shortDesc: '仪器装置（XRD/TEM/万能试验机）与仿真计算/分析方法',
    boundarySummary: '聚焦用于观测、检测或计算材料的软硬件手段、传感器、谱仪、显微设备与理论模型。',
    negativeBoundary: '不包含被测材料本身、一次具体的实验执行事件或产出的原始谱图数据。',
    standardAnchors: ['CHAMEO CharacterisationMethod & Hardware'],
    blankSummary: '仪器标定参数、检测极限分辨率与国产检测装备细粒度能力模型需领域自建。',
  },
  {
    id: 'M7',
    domain: 'epistemic',
    name: '认知活动',
    en: 'CognitiveActivity',
    shortDesc: '具体的表征测试、仿真计算、测量采样与质检判断活动',
    boundarySummary: '聚焦在特定时间、操作者、样品与仪器参与下实施的测量、表征或数值计算行为（带时空与溯源）。',
    negativeBoundary: '不包含制备加工材料本身的工艺步骤、仪器设备静态定义及输出文件/结果。',
    standardAnchors: ['CHAMEO CharacterisationProcess', 'PROV-O Activity'],
    blankSummary: '跨实验室多步联合表征流转与采样复测策略需领域自建。',
  },
  {
    id: 'M8',
    domain: 'epistemic',
    name: '观测数据',
    en: 'ObservationData',
    shortDesc: '原始谱图文件、测量结果、标量带单位数值与合规判定报告',
    boundarySummary: '聚焦认知活动产出的数值结果、单位量纲、谱图/表格数据集、检验证书与质量合格判定记录。',
    negativeBoundary: '不包含材料客观结构与性能定义、测定流程本身及测量仪器硬件。',
    standardAnchors: ['CHAMEO Dataset & Result', 'QUDT QuantityValue', 'DCAT Dataset', 'PROV-O Entity'],
    blankSummary: '多模态谱图特征语义解析、合规判定阈值与行业质检凭证格式需领域自建。',
  },
] as const;

export const ATLAS_V1_MODULE_MAP: Record<AtlasModuleId, AtlasModuleMeta> = Object.fromEntries(
  ATLAS_V1_MODULES.map((item) => [item.id, item]),
) as Record<AtlasModuleId, AtlasModuleMeta>;

export interface PanoramaMountedGraphCard {
  domain_id: string;
  domain_name: string;
  version: string;
  module_id: AtlasModuleId;
  module_name: string;
  entity_count: number;
  relation_count: number;
  parameter_count: number;
  document_count: number;
  term_count: number;
  summary: string;
  top_terms: string[];
}

export interface PanoramaModuleCoverageItem {
  module_id: AtlasModuleId;
  module_name: string;
  module_en: string;
  domain: AtlasDomainRow;
  short_desc: string;
  mounted_count: number;
  cards: PanoramaMountedGraphCard[];
  is_unbuilt: boolean;
}

export interface ModuleMaturityItem {
  module_id: AtlasModuleId;
  module_name: string;
  domain: AtlasDomainRow;
  status: 'mounted' | 'unbuilt';
  term_count: number;
  entity_count: number;
  relation_count: number;
  parameter_count: number;
  cross_module_edge_count: number;
  review_status: 'approved' | 'pending' | 'changes_requested' | 'unbuilt';
  maturity_label: string;
  version: string;
  reviewer: string;
  comment: string;
  updated_at: string;
}

export interface DomainWorldModelOverview {
  domain_id: string;
  domain_name: string;
  version: string;
  total_terms: number;
  mounted_module_count: number;
  total_modules: number;
  cross_module_edge_count: number;
  modules: ModuleMaturityItem[];
}

export interface DraftModuleSummaryItem {
  module_id: AtlasModuleId;
  module_name: string;
  domain: AtlasDomainRow;
  baseline_count: number;
  merged_count: number;
  added_count: number;
  modified_count: number;
  removed_count: number;
  touched_count: number;
  touched_codes: string[];
  review_status: 'approved' | 'pending' | 'changes_requested' | 'untouched' | 'unbuilt';
  maturity_label: string;
  reviewer: string;
  comment: string;
  reviewed_at: string;
}

export interface PanoramaCoverageResponse {
  schema_version: string;
  architecture_name: string;
  modules: PanoramaModuleCoverageItem[];
  mounted_matrix: Record<string, Record<AtlasModuleId, number>>;
  domains_overview?: DomainWorldModelOverview[];
}

export interface BuilderPrefillRequest {
  request_id: string;
  domain_id?: string;
  domain_name?: string;
  target_module_id: AtlasModuleId;
  target_module_ids?: AtlasModuleId[];
  topic?: string;
  source?: 'panorama' | 'qa-redirect' | 'atlas';
}

export interface QaPrefillRequest {
  request_id: string;
  domain_id: string;
  module_id?: AtlasModuleId | '';
  question?: string;
  prefer_existing_session?: boolean;
  source?: 'panorama' | 'qa-redirect' | 'atlas';
}

export type QaRedirectActionStatus = 'mounted' | 'unbuilt';

export interface QaModuleRedirectSpec {
  domain_id: string;
  domain_name: string;
  current_module_id: AtlasModuleId | '';
  current_module_name: string;
  target_module_id: AtlasModuleId;
  target_module_name: string;
  target_status: QaRedirectActionStatus;
  target_version?: string;
  target_term_count?: number;
  target_session_id?: string | null;
  same_module_unbuilt?: boolean;
  reason: string;
  question: string;
}
