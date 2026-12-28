import { ApiError } from '../api/client';
import {
  ATLAS_V1_MODULES,
  ATLAS_V1_MODULE_MAP,
  type AtlasModuleFilterId,
  type AtlasModuleId,
  type AtlasModuleMeta,
  type EvidenceAnchor,
  type ExcludedDependencyItem,
  type PatchEntry,
  type StageFilterId,
} from '../types/ontology';

export interface DependencyConflictState {
  message: string;
  excludedCodes: string[];
  affectedCodes: string[];
  dependencies: ExcludedDependencyItem[];
}

export function parseDependencyConflictError(
  err: unknown,
  fallbackExcludedCodes: string[],
): DependencyConflictState | null {
  if (
    !(err instanceof ApiError) ||
    err.status !== 422 ||
    typeof err.detail !== 'object' ||
    err.detail === null
  ) {
    return null;
  }
  const inner =
    'detail' in err.detail &&
    typeof (err.detail as { detail: unknown }).detail === 'object' &&
    (err.detail as { detail: unknown }).detail !== null
      ? (err.detail as { detail: Record<string, unknown> }).detail
      : (err.detail as Record<string, unknown>);
  const affectedCodes = Array.isArray(inner.affected_codes)
    ? (inner.affected_codes as string[])
    : [];
  const dependencies = Array.isArray(inner.dependencies)
    ? (inner.dependencies as ExcludedDependencyItem[])
    : [];
  const excludedCodes = Array.isArray(inner.excluded_codes)
    ? (inner.excluded_codes as string[])
    : fallbackExcludedCodes;
  if (affectedCodes.length === 0 && dependencies.length === 0 && !Array.isArray(inner.excluded_codes)) {
    return null;
  }
  return {
    message: typeof inner.message === 'string' ? inner.message : err.message,
    excludedCodes,
    affectedCodes,
    dependencies,
  };
}

export const STAGE_LABELS: Record<StageFilterId, string> = {
  all: '全部',
  recipe: '实验与配方',
  process: '工艺过程',
  characterize: '表征与检测',
  quality: '质量控制',
};

export const ATLAS_MODULE_FILTER_LABELS: Record<AtlasModuleFilterId, string> = {
  all: '全部融合大图',
  M1: '成分与配方',
  M2: '制备与工艺',
  M3: '多尺度结构',
  M4: '本征性能',
  M5: '服役表现',
  M6: '工具与手段',
  M7: '认知活动',
  M8: '观测数据',
};

const MODULE_ID_RE = /^M([1-8])$/i;
const LEADING_MODULE_CODE_RE = /^\s*M[1-8](?:\s*[·•:\-—–]\s*|\s+|(?=[\u4e00-\u9fff]))/i;
const INLINE_MODULE_BEFORE_CJK_RE =
  /(?<![A-Za-z0-9])M[1-8](?:\s*[·•:\-—–]\s*|\s*)(?=[\u4e00-\u9fff])/gi;
const SECTION_MODULE_CODE_RE = /§\s*M[1-8]\b/gi;
const BRACKET_SINGLE_MODULE_RE =
  /\[M[1-8](?:\s*[·•:\-—–]\s*|\s+|(?=[\u4e00-\u9fff]))([^\]]+)\]/gi;
const BRACKET_MULTI_MODULE_RE = /\[((?:M[1-8]\s*\+\s*)+M[1-8])([^\]]*)\]/gi;
const PAREN_RANGE_M_RE = /[（(][^）)]*M[1-8]\s*[–—\-~至到]\s*M[1-8][^）)]*[）)]/gi;
const INLINE_RANGE_M_RE = /\bM[1-8]\s*[–—\-~]\s*M[1-8]\b\s*/gi;

/**
 * Strip user-facing `M1`..`M8` internal partition code prefixes from module labels,
 * legacy ontology module fields, and saved session titles while preserving pure Chinese names.
 */
export function stripModulePrefix(raw: string | null | undefined): string {
  const text = (raw ?? '').trim();
  if (!text) return '';
  const exactMatch = MODULE_ID_RE.exec(text);
  if (exactMatch) {
    const mid = `M${exactMatch[1]}` as AtlasModuleId;
    return ATLAS_V1_MODULE_MAP[mid]?.name ?? text;
  }
  let cleaned = text.replace(BRACKET_SINGLE_MODULE_RE, (_m, label: string) => `[${label.trim()}]`);
  cleaned = cleaned.replace(
    BRACKET_MULTI_MODULE_RE,
    (_m, codesPart: string, suffix: string) => {
      const names = codesPart
        .split('+')
        .map((c) => {
          const id = c.trim().toUpperCase() as AtlasModuleId;
          return ATLAS_V1_MODULE_MAP[id]?.name ?? c.trim();
        })
        .join('+');
      return `[${names}${suffix}]`;
    },
  );
  cleaned = cleaned.replace(PAREN_RANGE_M_RE, '');
  cleaned = cleaned.replace(INLINE_RANGE_M_RE, '');
  cleaned = cleaned.replace(SECTION_MODULE_CODE_RE, '');
  cleaned = cleaned.replace(INLINE_MODULE_BEFORE_CJK_RE, '');
  cleaned = cleaned.replace(LEADING_MODULE_CODE_RE, '');
  return cleaned.replace(/\s{2,}/g, ' ').trim();
}

export function formatModuleDisplayName(
  raw: string | null | undefined,
  fallback = '',
): string {
  const cleaned = stripModulePrefix(raw);
  return cleaned || fallback;
}

export function getAtlasModuleMeta(moduleId: AtlasModuleId): AtlasModuleMeta {
  return ATLAS_V1_MODULE_MAP[moduleId];
}

export function formatAtlasModuleLabel(moduleId: AtlasModuleId): string {
  const meta = ATLAS_V1_MODULE_MAP[moduleId];
  return meta ? meta.name : moduleId;
}

export function formatAtlasModuleTag(moduleId: AtlasModuleId): string {
  const meta = ATLAS_V1_MODULE_MAP[moduleId];
  return meta ? `[${meta.name}]` : `[${moduleId}]`;
}

export function listAtlasModuleIds(): AtlasModuleId[] {
  return ATLAS_V1_MODULES.map((m) => m.id);
}

export const KIND_LABELS: Record<PatchEntry['kind'], string> = {
  entity: '实体类',
  relation: '关系类',
  attribute: '数据属性',
  parameter: '参数指标',
};

export const OP_LABELS: Record<PatchEntry['op'], string> = {
  add: '新增',
  modify: '修改',
  deprecate: '软废弃',
  delete: '删除',
};

export const DRAFT_STATUS_LABELS: Record<string, string> = {
  draft_for_audit: '待审草稿',
  approved_released: '已批准发版',
  rejected: '已驳回',
  needs_rebase: '基线落后需变基',
};

export const SOURCE_MODE_LABELS: Record<string, string> = {
  existing_asset: '现成资产展示',
  imported_bundle: '导入包草稿',
  manual_patch: '手工补丁',
  online_extraction: '建本体智能体提交',
};

export function extractEmpiricalAnchors(
  obj: Record<string, unknown> | null | undefined,
): EvidenceAnchor[] {
  if (!obj || !Array.isArray(obj.evidence)) return [];
  const anchors: EvidenceAnchor[] = [];
  for (const raw of obj.evidence) {
    if (
      raw &&
      typeof raw === 'object' &&
      typeof (raw as { source_id?: unknown }).source_id === 'string'
    ) {
      const sid = ((raw as { source_id: string }).source_id || '').trim();
      if (sid && sid !== 'S0') {
        anchors.push(raw as EvidenceAnchor);
      }
    }
  }
  return anchors;
}

export function extractFirstEmpiricalAnchor(
  obj: Record<string, unknown> | null | undefined,
): EvidenceAnchor | null {
  return extractEmpiricalAnchors(obj)[0] ?? null;
}

export function summarizeTermObject(
  obj: Record<string, unknown> | null | undefined,
): string {
  if (!obj) return '—';
  const parts: string[] = [];
  if (obj.name) parts.push(`名称: ${String(obj.name)}`);
  if (obj.module) parts.push(`模块: ${stripModulePrefix(String(obj.module))}`);
  if (obj.parent) parts.push(`父类: ${String(obj.parent)}`);
  if (obj.adoption_status) parts.push(`采纳态: ${String(obj.adoption_status)}`);
  if (obj.lifecycle_status) parts.push(`生命周期: ${String(obj.lifecycle_status)}`);
  if (obj.replaced_by) parts.push(`替代编码: ${String(obj.replaced_by)}`);
  if (Array.isArray(obj.evidence)) parts.push(`证据: ${obj.evidence.length} 条`);
  return parts.join(' | ') || JSON.stringify(obj).slice(0, 120);
}
