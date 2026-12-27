import {
  ATLAS_V1_MODULES,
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
const CANONICAL_ORDER: AtlasModuleId[] = ATLAS_V1_MODULES.map((m) => m.id);
export const ONTIC_MODULE_ID_LIST: AtlasModuleId[] = ['M1', 'M2', 'M3', 'M4', 'M5'];
export const EPISTEMIC_MODULE_ID_LIST: AtlasModuleId[] = ['M6', 'M7', 'M8'];

export function isValidColdStartSlug(value: string): boolean {
  const trimmed = value.trim();
  if (!trimmed) return true;
  return COLD_START_SLUG_RE.test(trimmed);
}

export function isValidAtlasModule(value: string | null | undefined): value is AtlasModuleId {
  if (!value) return false;
  return value in ATLAS_V1_MODULE_MAP;
}

export function normalizeTargetModuleIds(
  ids?: ReadonlyArray<string> | null,
  fallbackId?: string | null,
): AtlasModuleId[] {
  const set = new Set<AtlasModuleId>();
  if (Array.isArray(ids)) {
    for (const raw of ids) {
      if (isValidAtlasModule(raw)) set.add(raw);
    }
  }
  if (set.size === 0 && isValidAtlasModule(fallbackId)) {
    set.add(fallbackId);
  }
  return CANONICAL_ORDER.filter((id) => set.has(id));
}

export function formatBuilderModuleBadge(
  moduleId?: AtlasModuleId | '' | null,
  moduleIds?: ReadonlyArray<AtlasModuleId> | null,
): string {
  const mids = normalizeTargetModuleIds(moduleIds, moduleId);
  if (mids.length === 0) return '历史整域会话';
  if (mids.length === 1) return ATLAS_V1_MODULE_MAP[mids[0]].name;
  if (mids.length === CANONICAL_ORDER.length) return '全 8 模块统一大图';
  if (
    mids.length === ONTIC_MODULE_ID_LIST.length &&
    ONTIC_MODULE_ID_LIST.every((m) => mids.includes(m))
  ) {
    return 'C-PSPP 全部 5 模块';
  }
  if (
    mids.length === EPISTEMIC_MODULE_ID_LIST.length &&
    EPISTEMIC_MODULE_ID_LIST.every((m) => mids.includes(m))
  ) {
    return '认知观测域 3 模块';
  }
  if (mids.length <= 3) {
    return mids.map((m) => ATLAS_V1_MODULE_MAP[m].name).join(' + ');
  }
  return `${ATLAS_V1_MODULE_MAP[mids[0]].name} 等 ${mids.length} 模块`;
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

export function getMaterialTotalMountedTerms(
  coverage: PanoramaCoverageResponse | null | undefined,
  domainId: string,
): number {
  if (!coverage || !domainId) return 0;
  const row = coverage.mounted_matrix?.[domainId];
  if (!row) return 0;
  return CANONICAL_ORDER.reduce(
    (sum, id) => sum + (typeof row[id] === 'number' ? row[id] : 0),
    0,
  );
}

export function buildBuilderStarterPrompts(opts: {
  draftMode: ExtractionMode;
  draftColdDomainName: string;
  selectedDomainInfo: DomainInfo | null;
  draftTargetModuleIds: AtlasModuleId[];
}): string[] {
  const { draftMode, draftColdDomainName, selectedDomainInfo, draftTargetModuleIds } = opts;
  const mids = draftTargetModuleIds.length > 0 ? draftTargetModuleIds : (['M2'] as AtlasModuleId[]);
  const modDesc =
    mids.length === 1
      ? ATLAS_V1_MODULE_MAP[mids[0]].name
      : mids.length === 8
        ? 'C-PSPP 与认知观测域全 8 模块统一大图'
        : mids.map((m) => ATLAS_V1_MODULE_MAP[m].name).join('与');

  if (draftMode === 'cold_start') {
    const targetLabel = draftColdDomainName.trim() || '钙钛矿';
    return [
      `围绕${targetLabel}的${modDesc}，先检索代表性候选论文供我选择`,
      `构建${targetLabel}统一大图的${modDesc}核心概念、参数与跨模块关联`,
    ];
  }

  const dName = selectedDomainInfo?.display_name || '当前材料';
  return [
    `在「${dName}」统一大图上增量融合${modDesc}，先检索候选文献供我确认`,
    `围绕${dName}的${modDesc}补充下位概念、工况参数及与既有分区的语义关联`,
  ];
}
