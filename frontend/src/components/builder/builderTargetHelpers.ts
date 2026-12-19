import {
  ATLAS_V1_MODULE_MAP,
  type AtlasModuleId,
  type DomainInfo,
  type ExtractionMode,
  type PanoramaCoverageResponse,
} from '../../types/ontology';

export interface LegacyBuilderBridgeRequest {
  mode?: ExtractionMode;
  domainId?: string;
  baselineVersion?: string;
  prompt?: string;
  openSessionId?: string;
}

export function isValidAtlasModule(value: string | null | undefined): value is AtlasModuleId {
  if (!value) return false;
  return value in ATLAS_V1_MODULE_MAP;
}

export function formatBuilderModuleBadge(moduleId?: AtlasModuleId | '' | null): string {
  if (!moduleId || !isValidAtlasModule(moduleId)) {
    return '通用/全领域';
  }
  const meta = ATLAS_V1_MODULE_MAP[moduleId];
  return `${meta.id} ${meta.name}`;
}

export function getMountedTermCount(
  coverage: PanoramaCoverageResponse | null | undefined,
  domainId: string,
  moduleId: AtlasModuleId | '',
): number | null {
  if (!coverage || !domainId || !moduleId) return null;
  const row = coverage.mounted_matrix?.[domainId];
  if (!row) return 0;
  return typeof row[moduleId] === 'number' ? row[moduleId] : 0;
}

export function buildBuilderStarterPrompts(opts: {
  draftMode: ExtractionMode;
  draftColdDomainName: string;
  selectedDomainInfo: DomainInfo | null;
  draftTargetModuleId: AtlasModuleId | '';
}): string[] {
  const { draftMode, draftColdDomainName, selectedDomainInfo, draftTargetModuleId } = opts;
  const modMeta =
    draftTargetModuleId && isValidAtlasModule(draftTargetModuleId)
      ? ATLAS_V1_MODULE_MAP[draftTargetModuleId]
      : null;

  if (draftMode === 'cold_start') {
    const targetLabel = draftColdDomainName.trim() || '固态电解质';
    if (modMeta) {
      return [
        `从零构建${targetLabel}在「${modMeta.id} ${modMeta.name}」模块的单一边界本体（先检索开放获取候选论文供我确认）`,
        `梳理${targetLabel}的${modMeta.name}核心概念、关系与带单位参数，严格排除其他模块内容`,
        `围绕${targetLabel}「${modMeta.id} ${modMeta.name}」，你自己挑开放获取论文直接抽完 V0.1 初稿`,
      ];
    }
    return [
      `从零构建${targetLabel}行业通用本体，覆盖合成制备、微观结构与电化学表征（先检索开放获取候选论文供我确认）`,
      `帮我建立镁合金挤压与时效热处理领域本体，重点提取工艺工序、显微组织与力学性能指标`,
      `构建${targetLabel}通用本体，你自己挑开放获取论文直接抽完初稿给我看`,
    ];
  }

  const dName = selectedDomainInfo?.display_name || '当前领域';
  if (modMeta) {
    return [
      `围绕${dName}「${modMeta.id} ${modMeta.name}」模块补充新文献概念与关系，先检索候选论文供我确认`,
      `查找${dName}${modMeta.name}细分领域的开放获取论文，增量补齐该模块缺失的属性与参数指标`,
      `针对${dName}「${modMeta.id} ${modMeta.name}」，你自己挑论文直接增量抽完草稿给我看`,
    ];
  }

  return [
    `补充${dName}受控热调质工序与界面层表征相关通用概念，先检索候选论文供我确认`,
    `查找${dName}原料粒度与烧结致密化工艺控制相关开放获取论文，提取缺失的数据属性与带单位指标`,
    `针对${dName}表面改性与包覆均匀性检测，你自己挑论文直接抽完初稿给我看`,
  ];
}
