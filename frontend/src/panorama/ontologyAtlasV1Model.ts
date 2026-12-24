/**
 * Ontology Atlas V1.0 (M1–M8) Pure Top-Level Standards & Reuse Model.
 * Faithfully ported from `/Users/dp/Downloads/ontology_atlas_v1_0.html`.
 * Uses Scholarly Atlas CSS variables (`var(--atlas-std-*)`) exclusively — zero raw hex colors.
 */
import type {
  AtlasModuleId,
  PanoramaStandardKey,
  PanoramaStandardMode,
} from '../types/atlasV1';

export interface StandardMetaItem {
  key: PanoramaStandardKey;
  label: string;
  fullLabel: string;
  colorVar: string;
  bgVar: string;
  borderVar: string;
  markerId: string;
}

export const STANDARD_META: Record<PanoramaStandardKey, StandardMetaItem> = {
  chameo: {
    key: 'chameo',
    label: 'CHAMEO',
    fullLabel: 'CHAMEO (EMMO)',
    colorVar: 'var(--atlas-std-chameo)',
    bgVar: 'var(--atlas-std-chameo-bg)',
    borderVar: 'var(--atlas-std-chameo-border)',
    markerId: 'pano-mk-chameo',
  },
  qudt: {
    key: 'qudt',
    label: 'QUDT',
    fullLabel: 'QUDT (Quantity / Unit)',
    colorVar: 'var(--atlas-std-qudt)',
    bgVar: 'var(--atlas-std-qudt-bg)',
    borderVar: 'var(--atlas-std-qudt-border)',
    markerId: 'pano-mk-qudt',
  },
  prov: {
    key: 'prov',
    label: 'PROV',
    fullLabel: 'W3C PROV-O',
    colorVar: 'var(--atlas-std-prov)',
    bgVar: 'var(--atlas-std-prov-bg)',
    borderVar: 'var(--atlas-std-prov-border)',
    markerId: 'pano-mk-prov',
  },
  dcat: {
    key: 'dcat',
    label: 'DCAT',
    fullLabel: 'W3C DCAT',
    colorVar: 'var(--atlas-std-dcat)',
    bgVar: 'var(--atlas-std-dcat-bg)',
    borderVar: 'var(--atlas-std-dcat-border)',
    markerId: 'pano-mk-dcat',
  },
  cif: {
    key: 'cif',
    label: 'CIF',
    fullLabel: 'CIF / EMMO-Crystallography',
    colorVar: 'var(--atlas-std-cif)',
    bgVar: 'var(--atlas-std-cif-bg)',
    borderVar: 'var(--atlas-std-cif-border)',
    markerId: 'pano-mk-cif',
  },
  chebi: {
    key: 'chebi',
    label: 'ChEBI',
    fullLabel: 'ChEBI (Chemical Entities)',
    colorVar: 'var(--atlas-std-chebi)',
    bgVar: 'var(--atlas-std-chebi-bg)',
    borderVar: 'var(--atlas-std-chebi-border)',
    markerId: 'pano-mk-chebi',
  },
  iof: {
    key: 'iof',
    label: 'IOF',
    fullLabel: 'IOF-Core (Manufacturing)',
    colorVar: 'var(--atlas-std-iof)',
    bgVar: 'var(--atlas-std-iof-bg)',
    borderVar: 'var(--atlas-std-iof-border)',
    markerId: 'pano-mk-iof',
  },
};

export interface StandardLegendGroup {
  id: string;
  label: string;
  colorVar: string;
}

export const STANDARD_LEGEND_GROUPS: readonly StandardLegendGroup[] = [
  { id: 'chameo', label: 'CHAMEO (表征方法与仪器)', colorVar: 'var(--atlas-std-chameo)' },
  { id: 'qudt', label: 'QUDT (量值单位)', colorVar: 'var(--atlas-std-qudt)' },
  { id: 'prov-dcat', label: 'PROV-O / DCAT (溯源数据)', colorVar: 'var(--atlas-std-prov)' },
  { id: 'cif', label: 'CIF (晶体结构)', colorVar: 'var(--atlas-std-cif)' },
  { id: 'chebi-iof', label: 'ChEBI / IOF (化学/制造)', colorVar: 'var(--atlas-std-chebi)' },
] as const;

export interface StandardMarkerDef {
  id: string;
  colorVar: string;
}

export const STANDARD_SVG_MARKERS: readonly StandardMarkerDef[] = [
  { id: 'pano-mk-chameo', colorVar: 'var(--atlas-std-chameo)' },
  { id: 'pano-mk-qudt', colorVar: 'var(--atlas-std-qudt)' },
  { id: 'pano-mk-prov', colorVar: 'var(--atlas-std-prov)' },
  { id: 'pano-mk-dcat', colorVar: 'var(--atlas-std-dcat)' },
  { id: 'pano-mk-cif', colorVar: 'var(--atlas-std-cif)' },
  { id: 'pano-mk-chebi', colorVar: 'var(--atlas-std-chebi)' },
  { id: 'pano-mk-iof', colorVar: 'var(--atlas-std-iof)' },
] as const;

export type StandardEntityId = string;

export interface AtlasStandardEntity {
  id: StandardEntityId;
  moduleId: AtlasModuleId;
  moduleLabel: string;
  std: PanoramaStandardKey;
  title: string;
  curie: string;
  desc: string;
  showIn: readonly 'chameo'[];
}

export const ENTITIES: Record<StandardEntityId, AtlasStandardEntity> = {
  // M1
  'chebi:ChemicalEntity': {
    id: 'chebi:ChemicalEntity',
    moduleId: 'M1',
    moduleLabel: 'M1 成分与配方',
    std: 'chebi',
    title: '化学实体',
    curie: 'chebi:ChemicalEntity',
    desc: '完全对齐纯分子、离子与化合物的化学身份定义，适用于分子设计或纯物质表征。',
    showIn: ['chameo'],
  },
  'chebi:Role': {
    id: 'chebi:Role',
    moduleId: 'M1',
    moduleLabel: 'M1 成分与配方',
    std: 'chebi',
    title: '化学角色',
    curie: 'chebi:Role',
    desc: '描述化学物质在体系中扮演的角色（如溶剂、催化剂、前驱体、掺杂剂）。',
    showIn: ['chameo'],
  },
  // M2
  'iof:ManufacturingProcess': {
    id: 'iof:ManufacturingProcess',
    moduleId: 'M2',
    moduleLabel: 'M2 制备与工艺',
    std: 'iof',
    title: '制造工序',
    curie: 'iof:ManufacturingProcess',
    desc: '来自工业本体铸造厂（IOF-Core），精准对齐离散/流程制造中的工序输入、输出与设备占用骨架。',
    showIn: ['chameo'],
  },
  // M3
  'cif:CrystalStructure': {
    id: 'cif:CrystalStructure',
    moduleId: 'M3',
    moduleLabel: 'M3 多尺度结构',
    std: 'cif',
    title: '晶体结构',
    curie: 'cif:CrystalStructure',
    desc: '原子与晶体尺度的黄金标准（CIF / EMMO-Crystallography），可直接无损对接材料计算数据库。',
    showIn: ['chameo'],
  },
  'cif:UnitCell': {
    id: 'cif:UnitCell',
    moduleId: 'M3',
    moduleLabel: 'M3 多尺度结构',
    std: 'cif',
    title: '晶胞参数',
    curie: 'cif:UnitCell',
    desc: '严格定义晶格常数 (a, b, c, α, β, γ) 与晶胞体积。',
    showIn: ['chameo'],
  },
  'cif:SpaceGroup': {
    id: 'cif:SpaceGroup',
    moduleId: 'M3',
    moduleLabel: 'M3 多尺度结构',
    std: 'cif',
    title: '空间群',
    curie: 'cif:SpaceGroup',
    desc: '国际晶体学表标准空间群对称性描述。',
    showIn: ['chameo'],
  },
  'cif:AtomSite': {
    id: 'cif:AtomSite',
    moduleId: 'M3',
    moduleLabel: 'M3 多尺度结构',
    std: 'cif',
    title: '原子占位',
    curie: 'cif:AtomSite',
    desc: '记录晶胞内原子的分数坐标、占位率与热振动因子。',
    showIn: ['chameo'],
  },
  // M4
  'qudt:QuantityKind': {
    id: 'qudt:QuantityKind',
    moduleId: 'M4',
    moduleLabel: 'M4 本征性能',
    std: 'qudt',
    title: '基础物理量类',
    curie: 'qudt:QuantityKind',
    desc: '覆盖密度、应力、电导率、温度等所有基础物理量纲与概念，是连接本征性能与观测数值的桥梁。',
    showIn: ['chameo'],
  },
  // M6 - CHAMEO
  'chameo:CharacterizationInstrument': {
    id: 'chameo:CharacterizationInstrument',
    moduleId: 'M6',
    moduleLabel: 'M6 工具与手段',
    std: 'chameo',
    title: '表征仪器',
    curie: 'chameo:CharacterizationInstrument',
    desc: 'EMMO 表征模块（CHAMEO）定义的物理表征硬件（如 SEM、XRD、压实密度仪）。',
    showIn: ['chameo'],
  },
  'chameo:CharacterizationMethod': {
    id: 'chameo:CharacterizationMethod',
    moduleId: 'M6',
    moduleLabel: 'M6 工具与手段',
    std: 'chameo',
    title: '表征方法规程',
    curie: 'chameo:CharacterizationMethod',
    desc: '定义标准化的测试方法、实验步骤与操作规程（SOP）。',
    showIn: ['chameo'],
  },
  'chameo:Calibration': {
    id: 'chameo:Calibration',
    moduleId: 'M6',
    moduleLabel: 'M6 工具与手段',
    std: 'chameo',
    title: '仪器校准',
    curie: 'chameo:Calibration',
    desc: 'CHAMEO 特有的严谨计量概念，记录表征仪器的校准状态与标定依据。',
    showIn: ['chameo'],
  },
  // M7 - CHAMEO
  'chameo:Sample': {
    id: 'chameo:Sample',
    moduleId: 'M7',
    moduleLabel: 'M7 认知活动',
    std: 'chameo',
    title: '物理试样',
    curie: 'chameo:Sample',
    desc: '经取样与制样后用于接受表征测量的具体物理样品实体。',
    showIn: ['chameo'],
  },
  'chameo:SamplePreparation': {
    id: 'chameo:SamplePreparation',
    moduleId: 'M7',
    moduleLabel: 'M7 认知活动',
    std: 'chameo',
    title: '制样前处理',
    curie: 'chameo:SamplePreparation',
    desc: '材料表征中极为关键的切片、抛光、喷金、烘干等前处理过程。',
    showIn: ['chameo'],
  },
  'chameo:CharacterizationMeasurementProcess': {
    id: 'chameo:CharacterizationMeasurementProcess',
    moduleId: 'M7',
    moduleLabel: 'M7 认知活动',
    std: 'chameo',
    title: '表征测量过程',
    curie: 'chameo:CharacterizationMeasurementProcess',
    desc: 'CHAMEO 核心活动类：仪器按规程对物理试样执行测量并产出原始数据。',
    showIn: ['chameo'],
  },
  'chameo:DataProcessing': {
    id: 'chameo:DataProcessing',
    moduleId: 'M7',
    moduleLabel: 'M7 认知活动',
    std: 'chameo',
    title: '数据处理过程',
    curie: 'chameo:DataProcessing',
    desc: '将仪器吐出的原始谱图/图像转化为可读结构或性能指标的后处理步骤。',
    showIn: ['chameo'],
  },
  // M7 - Shared PROV
  'prov:Activity': {
    id: 'prov:Activity',
    moduleId: 'M7',
    moduleLabel: 'M7 认知活动',
    std: 'prov',
    title: '通用活动',
    curie: 'prov:Activity',
    desc: 'W3C PROV-O 顶层活动类，为干/湿实验提供统一的时间戳与血缘溯源底座。',
    showIn: ['chameo'],
  },
  // M8
  'qudt:QuantityValue': {
    id: 'qudt:QuantityValue',
    moduleId: 'M8',
    moduleLabel: 'M8 观测数据',
    std: 'qudt',
    title: '量值',
    curie: 'qudt:QuantityValue',
    desc: '封装具体数值、不确定度并强制绑定计量单位的标准量值节点。',
    showIn: ['chameo'],
  },
  'qudt:Unit': {
    id: 'qudt:Unit',
    moduleId: 'M8',
    moduleLabel: 'M8 观测数据',
    std: 'qudt',
    title: '计量单位',
    curie: 'qudt:Unit',
    desc: '标准国际单位制（SI）与工程单位字典（如 g/cm³、mAh/g、MPa），彻底消除单位换算歧义。',
    showIn: ['chameo'],
  },
  'chameo:RawData': {
    id: 'chameo:RawData',
    moduleId: 'M8',
    moduleLabel: 'M8 观测数据',
    std: 'chameo',
    title: '原始数据',
    curie: 'chameo:RawData',
    desc: '表征仪器直接输出的未经处理原始信号、电镜原图或衍射谱图。',
    showIn: ['chameo'],
  },
  'chameo:ProcessedData': {
    id: 'chameo:ProcessedData',
    moduleId: 'M8',
    moduleLabel: 'M8 观测数据',
    std: 'chameo',
    title: '处理后数据',
    curie: 'chameo:ProcessedData',
    desc: '经去噪、拟合、图像分割等后处理得到的结构化特征或指标数据。',
    showIn: ['chameo'],
  },
  'prov:Entity': {
    id: 'prov:Entity',
    moduleId: 'M8',
    moduleLabel: 'M8 观测数据',
    std: 'prov',
    title: '溯源实体',
    curie: 'prov:Entity',
    desc: 'W3C PROV-O 实体类，让每一条数据记录都能追回产生它的活动与责任主体。',
    showIn: ['chameo'],
  },
  'prov:Agent': {
    id: 'prov:Agent',
    moduleId: 'M8',
    moduleLabel: 'M8 观测数据',
    std: 'prov',
    title: '责任主体',
    curie: 'prov:Agent',
    desc: '记录实验人员、审核专家、企业部门或自动化软件代理。',
    showIn: ['chameo'],
  },
  'dcat:Dataset': {
    id: 'dcat:Dataset',
    moduleId: 'M8',
    moduleLabel: 'M8 观测数据',
    std: 'dcat',
    title: '多模态数据集',
    curie: 'dcat:Dataset',
    desc: 'W3C DCAT 数据集标准，用于打包管理批量电镜图集、实验宽表或文献语料库。',
    showIn: ['chameo'],
  },
};

export interface AtlasStandardRelation {
  from: StandardEntityId;
  to: StandardEntityId;
  label: string;
  stdKey: PanoramaStandardKey;
  colorVar: string;
  markerId: string;
}

export const RELATIONS_COMMON: readonly AtlasStandardRelation[] = [
  {
    from: 'cif:CrystalStructure',
    to: 'cif:UnitCell',
    label: 'hasUnitCell',
    stdKey: 'cif',
    colorVar: STANDARD_META.cif.colorVar,
    markerId: STANDARD_META.cif.markerId,
  },
  {
    from: 'cif:CrystalStructure',
    to: 'cif:SpaceGroup',
    label: 'hasSpaceGroup',
    stdKey: 'cif',
    colorVar: STANDARD_META.cif.colorVar,
    markerId: STANDARD_META.cif.markerId,
  },
  {
    from: 'cif:CrystalStructure',
    to: 'cif:AtomSite',
    label: 'hasAtomSite',
    stdKey: 'cif',
    colorVar: STANDARD_META.cif.colorVar,
    markerId: STANDARD_META.cif.markerId,
  },
  {
    from: 'qudt:QuantityValue',
    to: 'qudt:Unit',
    label: 'qudt:unit',
    stdKey: 'qudt',
    colorVar: STANDARD_META.qudt.colorVar,
    markerId: STANDARD_META.qudt.markerId,
  },
  {
    from: 'qudt:QuantityValue',
    to: 'qudt:QuantityKind',
    label: 'qudt:hasQuantityKind',
    stdKey: 'qudt',
    colorVar: STANDARD_META.qudt.colorVar,
    markerId: STANDARD_META.qudt.markerId,
  },
  {
    from: 'prov:Entity',
    to: 'prov:Activity',
    label: 'wasGeneratedBy',
    stdKey: 'prov',
    colorVar: STANDARD_META.prov.colorVar,
    markerId: STANDARD_META.prov.markerId,
  },
  {
    from: 'prov:Entity',
    to: 'prov:Agent',
    label: 'wasAttributedTo',
    stdKey: 'prov',
    colorVar: STANDARD_META.prov.colorVar,
    markerId: STANDARD_META.prov.markerId,
  },
];

export const RELATIONS_CHAMEO: readonly AtlasStandardRelation[] = [
  ...RELATIONS_COMMON,
  {
    from: 'chameo:SamplePreparation',
    to: 'chameo:Sample',
    label: 'hasOutput',
    stdKey: 'chameo',
    colorVar: STANDARD_META.chameo.colorVar,
    markerId: STANDARD_META.chameo.markerId,
  },
  {
    from: 'chameo:CharacterizationMeasurementProcess',
    to: 'chameo:Sample',
    label: 'hasMeasurementSample',
    stdKey: 'chameo',
    colorVar: STANDARD_META.chameo.colorVar,
    markerId: STANDARD_META.chameo.markerId,
  },
  {
    from: 'chameo:CharacterizationMeasurementProcess',
    to: 'chameo:CharacterizationInstrument',
    label: 'usesInstrument',
    stdKey: 'chameo',
    colorVar: STANDARD_META.chameo.colorVar,
    markerId: STANDARD_META.chameo.markerId,
  },
  {
    from: 'chameo:CharacterizationMeasurementProcess',
    to: 'chameo:CharacterizationMethod',
    label: 'followsMethod',
    stdKey: 'chameo',
    colorVar: STANDARD_META.chameo.colorVar,
    markerId: STANDARD_META.chameo.markerId,
  },
  {
    from: 'chameo:Calibration',
    to: 'chameo:CharacterizationInstrument',
    label: 'calibrates',
    stdKey: 'chameo',
    colorVar: STANDARD_META.chameo.colorVar,
    markerId: STANDARD_META.chameo.markerId,
  },
  {
    from: 'chameo:CharacterizationMeasurementProcess',
    to: 'chameo:RawData',
    label: 'hasRawData',
    stdKey: 'chameo',
    colorVar: STANDARD_META.chameo.colorVar,
    markerId: STANDARD_META.chameo.markerId,
  },
  {
    from: 'chameo:DataProcessing',
    to: 'chameo:ProcessedData',
    label: 'hasProcessedData',
    stdKey: 'chameo',
    colorVar: STANDARD_META.chameo.colorVar,
    markerId: STANDARD_META.chameo.markerId,
  },
];

export interface AtlasModuleRelation {
  from: AtlasModuleId;
  to: AtlasModuleId;
  label: string;
}

export const TOP_LEVEL_MODULE_RELATIONS: readonly AtlasModuleRelation[] = [
  { from: 'M1', to: 'M2', label: '进入制备' },
  { from: 'M2', to: 'M3', label: '形成结构' },
  { from: 'M3', to: 'M4', label: '决定性能' },
  { from: 'M4', to: 'M5', label: '支撑服役' },
  { from: 'M3', to: 'M6', label: '通过方法观测' },
  { from: 'M6', to: 'M7', label: '执行活动' },
  { from: 'M7', to: 'M8', label: '产出数据' },
];

const MODULE_SLOT_ORDER: Record<AtlasModuleId, readonly StandardEntityId[]> = {
  M1: ['chebi:ChemicalEntity', 'chebi:Role'],
  M2: ['iof:ManufacturingProcess'],
  M3: ['cif:CrystalStructure', 'cif:UnitCell', 'cif:SpaceGroup', 'cif:AtomSite'],
  M4: ['qudt:QuantityKind'],
  M5: [],
  M6: ['chameo:CharacterizationInstrument', 'chameo:CharacterizationMethod', 'chameo:Calibration'],
  M7: ['chameo:Sample', 'chameo:SamplePreparation', 'chameo:CharacterizationMeasurementProcess', 'chameo:DataProcessing', 'prov:Activity'],
  M8: ['qudt:QuantityValue', 'qudt:Unit', 'chameo:RawData', 'chameo:ProcessedData', 'prov:Entity', 'prov:Agent', 'dcat:Dataset'],
};

export function getModuleSlotEntities(
  moduleId: AtlasModuleId,
  mode: PanoramaStandardMode,
): AtlasStandardEntity[] {
  if (mode === 'pure') return [];
  const ids = MODULE_SLOT_ORDER[moduleId] ?? [];
  return ids.map((id) => ENTITIES[id]).filter((e): e is AtlasStandardEntity => Boolean(e));
}

export function getVisibleRelations(mode: PanoramaStandardMode): AtlasStandardRelation[] {
  if (mode === 'pure') return [];
  const list = RELATIONS_CHAMEO;
  return list.filter((rel) => {
    const src = ENTITIES[rel.from];
    const dst = ENTITIES[rel.to];
    if (!src || !dst) return false;
    return src.showIn.includes(mode) && dst.showIn.includes(mode);
  });
}

export function isEntityVisibleInMode(
  entity: AtlasStandardEntity,
  mode: PanoramaStandardMode,
): boolean {
  if (mode === 'pure') return false;
  return entity.showIn.includes(mode);
}

export const ONTIC_MODULE_IDS: readonly AtlasModuleId[] = ['M1', 'M2', 'M3', 'M4', 'M5'];
export const EPISTEMIC_MODULE_IDS: readonly AtlasModuleId[] = ['M6', 'M7', 'M8'];
