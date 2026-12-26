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

const COLD_START_SLUG_RE = /^[a-z0-9][a-z0-9_-]{0,63}$/;

export function isValidColdStartSlug(value: string): boolean {
  const trimmed = value.trim();
  if (!trimmed) return true;
  return COLD_START_SLUG_RE.test(trimmed);
}

export function isValidAtlasModule(value: string | null | undefined): value is AtlasModuleId {
  if (!value) return false;
  return value in ATLAS_V1_MODULE_MAP;
}

export function formatBuilderModuleBadge(moduleId?: AtlasModuleId | '' | null): string {
  if (!moduleId || !isValidAtlasModule(moduleId)) {
    return '历史整域会话';
  }
  const meta = ATLAS_V1_MODULE_MAP[moduleId];
  return meta.name;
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
      : ATLAS_V1_MODULE_MAP.M2;

  if (draftMode === 'cold_start') {
    const targetLabel = draftColdDomainName.trim() || '固态电解质';
    return [
      `围绕${targetLabel}的${modMeta.name}，先检索候选论文供我选择`,
      `梳理${targetLabel}的${modMeta.name}核心概念与参数，严格限定本模块`,
    ];
  }

  const dName = selectedDomainInfo?.display_name || '当前领域';
  return [
    `围绕${dName}的${modMeta.name}补充文献概念与关系，先给我候选论文`,
    `查找${dName}${modMeta.name}缺失的属性与参数指标`,
  ];
}
