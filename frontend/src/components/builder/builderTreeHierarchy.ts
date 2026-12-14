import type {
  AutoReviewReport,
  EntityType,
  EvidenceAnchor,
  ExtractionSessionPrivateDraft,
  GateReport,
  OntologyBundle,
  PatchEntry,
} from '../../types/ontology';
import { extractEmpiricalAnchors } from '../termHelpers';

export type TermDraftOrigin = 'added' | 'modified' | 'baseline';
export type NonEntityKind = 'relation' | 'attribute' | 'parameter';

export type BuilderReviewTarget =
  | {
      section: 'entity';
      depth: number;
      parentFilterCode: string | null;
    }
  | {
      section: 'kind';
      kind: NonEntityKind;
    };

export interface AncestorBreadcrumbItem {
  code: string;
  name: string;
  depth: number;
}

export interface DirectChildSummary {
  code: string;
  name: string;
  depth: number;
  origin: TermDraftOrigin;
}

export interface LinkedEntityRef {
  code: string;
  name: string;
  depth: number | null;
}

export interface TermGateNote {
  ruleId: string;
  severity: 'error' | 'warning';
  message: string;
}

export interface EntityHierarchyRow {
  code: string;
  name: string;
  definition: string;
  module: string | null;
  depth: number;
  parentCode: string | null;
  rawParentCode: string | null;
  ancestorChain: AncestorBreadcrumbItem[];
  directChildren: DirectChildSummary[];
  addedDirectChildCount: number;
  addedDescendantCount: number;
  origin: TermDraftOrigin;
  anchors: EvidenceAnchor[];
  g11Notes: string[];
  gateNotes: TermGateNote[];
}

export interface NonEntityReviewRow {
  kind: NonEntityKind;
  code: string;
  name: string;
  definition: string;
  module: string | null;
  origin: TermDraftOrigin;
  sources: LinkedEntityRef[];
  targets: LinkedEntityRef[];
  owners: LinkedEntityRef[];
  datatype: string | null;
  units: string[];
  anchors: EvidenceAnchor[];
  g11Notes: string[];
  gateNotes: TermGateNote[];
}

export interface EntityLevelBucket {
  depth: number;
  rows: EntityHierarchyRow[];
  totalCount: number;
  addedCodes: string[];
}

export interface NonEntityCategoryBucket {
  kind: NonEntityKind;
  label: string;
  rows: NonEntityReviewRow[];
  totalCount: number;
  addedCodes: string[];
}

export interface BuilderTreeHierarchyModel {
  levels: EntityLevelBucket[];
  categories: Record<NonEntityKind, NonEntityCategoryBucket>;
  entityByCode: Map<string, EntityHierarchyRow>;
  entityDepthByCode: Map<string, number>;
  nonEntityByCode: Map<string, NonEntityReviewRow>;
  hasBaselineEntities: boolean;
  hasBaselineNonEntities: boolean;
}

const NON_ENTITY_LABELS: Record<NonEntityKind, string> = {
  relation: '关系',
  attribute: '属性',
  parameter: '指标',
};

function escapeRegExp(raw: string): string {
  return raw.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function isBulkUnreviewedListIssue(issueText: string): boolean {
  const trimmed = issueText.trim();
  if (trimmed.startsWith('独立复核器漏审以下新增 code')) {
    return true;
  }
  const commaCount = (trimmed.match(/,/g) ?? []).length;
  return trimmed.length > 600 && commaCount >= 20;
}

function buildG11NotesIndex(
  allCodes: string[],
  autoReview: AutoReviewReport | null | undefined,
): Map<string, string[]> {
  const map = new Map<string, string[]>();
  const issues = (autoReview?.issues ?? []).filter(
    (iss) => typeof iss === 'string' && iss.trim() && !isBulkUnreviewedListIssue(iss),
  );
  if (issues.length === 0 || allCodes.length === 0) {
    return map;
  }

  for (const code of allCodes) {
    const pattern = new RegExp(`(^|[^A-Za-z0-9_])${escapeRegExp(code)}([^A-Za-z0-9_]|$)`);
    const matched: string[] = [];
    for (const iss of issues) {
      if (pattern.test(iss)) {
        matched.push(iss.trim());
      }
    }
    if (matched.length > 0) {
      map.set(code, matched);
    }
  }
  return map;
}

function buildGateNotesIndex(gateReport: GateReport | null | undefined): Map<string, TermGateNote[]> {
  const map = new Map<string, TermGateNote[]>();
  if (!gateReport) return map;

  for (const errItem of gateReport.errors ?? []) {
    if (!errItem.code) continue;
    const list = map.get(errItem.code) ?? [];
    list.push({
      ruleId: errItem.rule_id,
      severity: 'error',
      message: errItem.message,
    });
    map.set(errItem.code, list);
  }
  for (const warnItem of gateReport.warnings ?? []) {
    if (!warnItem.code) continue;
    const list = map.get(warnItem.code) ?? [];
    list.push({
      ruleId: warnItem.rule_id,
      severity: 'warning',
      message: warnItem.message,
    });
    map.set(warnItem.code, list);
  }
  return map;
}

function resolveOrigin(patchByCode: Map<string, PatchEntry>, code: string): TermDraftOrigin {
  const entry = patchByCode.get(code);
  if (!entry) return 'baseline';
  if (entry.op === 'add') return 'added';
  if (entry.op === 'modify') return 'modified';
  return 'baseline';
}

function originPriority(origin: TermDraftOrigin, addedDescendants = 0): number {
  if (origin === 'added') return 0;
  if (origin === 'modified') return 1;
  if (addedDescendants > 0) return 2;
  return 3;
}

/**
 * Compute entity tree depths, parent-child chains, drilldown buckets, and category rows
 * using the EXACT same depth algorithm as backend `compute_ontology_tree_summary(merged_bundle, patch)`.
 */
export function buildBuilderTreeHierarchy(
  privateDraft: ExtractionSessionPrivateDraft | null,
): BuilderTreeHierarchyModel | null {
  if (!privateDraft) return null;

  const mergedBundle: OntologyBundle = privateDraft.merged_bundle;
  const patchByCode = new Map<string, PatchEntry>();
  for (const entry of privateDraft.patch?.entries ?? []) {
    patchByCode.set(entry.code, entry);
  }

  const activeEntities = (mergedBundle.entity_types ?? []).filter(
    (e) => e.lifecycle_status !== 'deprecated',
  );
  const activeRelations = (mergedBundle.relation_types ?? []).filter(
    (r) => r.lifecycle_status !== 'deprecated',
  );
  const activeProperties = (mergedBundle.properties ?? []).filter(
    (p) => p.lifecycle_status !== 'deprecated',
  );
  const activeParameters = (mergedBundle.parameter_catalog ?? []).filter(
    (pm) => pm.lifecycle_status !== 'deprecated',
  );

  const rawEntityByCode = new Map<string, EntityType>();
  for (const ent of activeEntities) {
    rawEntityByCode.set(ent.code, ent);
  }

  // Exact mirror of backend `compute_ontology_tree_summary._depth_of`
  const memoDepth = new Map<string, number>();
  const computeDepth = (code: string, visiting: Set<string>): number => {
    const cached = memoDepth.get(code);
    if (cached !== undefined) return cached;
    const ent = rawEntityByCode.get(code);
    const parentCode = ent?.parent ?? null;
    if (!ent || !parentCode || !rawEntityByCode.has(parentCode) || visiting.has(parentCode)) {
      memoDepth.set(code, 1);
      return 1;
    }
    visiting.add(code);
    const depth = 1 + computeDepth(parentCode, visiting);
    visiting.delete(code);
    memoDepth.set(code, depth);
    return depth;
  };

  for (const ent of activeEntities) {
    computeDepth(ent.code, new Set([ent.code]));
  }

  const allTermCodes = [
    ...activeEntities.map((e) => e.code),
    ...activeRelations.map((r) => r.code),
    ...activeProperties.map((p) => p.code),
    ...activeParameters.map((pm) => pm.code),
  ];
  const g11Index = buildG11NotesIndex(allTermCodes, privateDraft.auto_review);
  const gateIndex = buildGateNotesIndex(privateDraft.gate_report);

  // Build parent -> direct active children map (cycle-safe: only link when child depth === parent depth + 1 or valid active parent)
  const childrenCodesByParent = new Map<string, string[]>();
  const resolvedParentByCode = new Map<string, string | null>();

  for (const ent of activeEntities) {
    const pCode = ent.parent ?? null;
    const myDepth = memoDepth.get(ent.code) ?? 1;
    if (pCode && pCode !== ent.code && rawEntityByCode.has(pCode) && myDepth > 1) {
      resolvedParentByCode.set(ent.code, pCode);
      const list = childrenCodesByParent.get(pCode) ?? [];
      list.push(ent.code);
      childrenCodesByParent.set(pCode, list);
    } else {
      resolvedParentByCode.set(ent.code, null);
    }
  }

  const computeAncestorChain = (code: string): AncestorBreadcrumbItem[] => {
    const chain: AncestorBreadcrumbItem[] = [];
    const seen = new Set<string>([code]);
    let currParent = resolvedParentByCode.get(code) ?? null;
    while (currParent && !seen.has(currParent)) {
      seen.add(currParent);
      const parentEnt = rawEntityByCode.get(currParent);
      if (!parentEnt) break;
      chain.unshift({
        code: parentEnt.code,
        name: parentEnt.name,
        depth: memoDepth.get(parentEnt.code) ?? 1,
      });
      currParent = resolvedParentByCode.get(currParent) ?? null;
    }
    return chain;
  };

  const memoAddedDescendants = new Map<string, number>();
  const countAddedDescendants = (code: string, visiting: Set<string>): number => {
    const cached = memoAddedDescendants.get(code);
    if (cached !== undefined) return cached;
    let count = 0;
    for (const childCode of childrenCodesByParent.get(code) ?? []) {
      if (visiting.has(childCode)) continue;
      if (resolveOrigin(patchByCode, childCode) === 'added') {
        count += 1;
      }
      visiting.add(childCode);
      count += countAddedDescendants(childCode, visiting);
      visiting.delete(childCode);
    }
    memoAddedDescendants.set(code, count);
    return count;
  };

  const entityByCode = new Map<string, EntityHierarchyRow>();
  let hasBaselineEntities = false;

  for (const ent of activeEntities) {
    const depth = memoDepth.get(ent.code) ?? 1;
    const origin = resolveOrigin(patchByCode, ent.code);
    if (origin === 'baseline') {
      hasBaselineEntities = true;
    }
    const patchAfter = (patchByCode.get(ent.code)?.after ?? null) as Record<string, unknown> | null;
    const rawObj = patchAfter ?? (ent as unknown as Record<string, unknown>);
    const directChildren: DirectChildSummary[] = (childrenCodesByParent.get(ent.code) ?? []).map(
      (cCode) => {
        const cEnt = rawEntityByCode.get(cCode)!;
        return {
          code: cEnt.code,
          name: cEnt.name,
          depth: memoDepth.get(cCode) ?? depth + 1,
          origin: resolveOrigin(patchByCode, cCode),
        };
      },
    );
    directChildren.sort(
      (a, b) => originPriority(a.origin) - originPriority(b.origin),
    );

    const addedDescendantCount = countAddedDescendants(ent.code, new Set([ent.code]));
    const addedDirectChildCount = directChildren.filter((c) => c.origin === 'added').length;

    entityByCode.set(ent.code, {
      code: ent.code,
      name: ent.name,
      definition: ent.definition || '',
      module: ent.module ?? null,
      depth,
      parentCode: resolvedParentByCode.get(ent.code) ?? null,
      rawParentCode: ent.parent ?? null,
      ancestorChain: computeAncestorChain(ent.code),
      directChildren,
      addedDirectChildCount,
      addedDescendantCount,
      origin,
      anchors: extractEmpiricalAnchors(rawObj),
      g11Notes: g11Index.get(ent.code) ?? [],
      gateNotes: gateIndex.get(ent.code) ?? [],
    });
  }

  // Group entity rows into sorted depth buckets L1..Lmax
  const rowsByDepth = new Map<number, EntityHierarchyRow[]>();
  for (const row of entityByCode.values()) {
    const list = rowsByDepth.get(row.depth) ?? [];
    list.push(row);
    rowsByDepth.set(row.depth, list);
  }

  const sortedDepths = Array.from(rowsByDepth.keys()).sort((a, b) => a - b);
  const levels: EntityLevelBucket[] = sortedDepths.map((depth) => {
    const bucketRows = [...(rowsByDepth.get(depth) ?? [])];
    bucketRows.sort((a, b) => {
      const pa = originPriority(a.origin, a.addedDescendantCount);
      const pb = originPriority(b.origin, b.addedDescendantCount);
      if (pa !== pb) return pa - pb;
      // Put parents with children slightly ahead within same origin tier for smooth drilldown discovery
      if (b.directChildren.length !== a.directChildren.length && depth === 1) {
        return b.directChildren.length - a.directChildren.length;
      }
      return 0;
    });
    return {
      depth,
      rows: bucketRows,
      totalCount: bucketRows.length,
      addedCodes: bucketRows.filter((r) => r.origin === 'added').map((r) => r.code),
    };
  });

  const toEntityRef = (code: string): LinkedEntityRef => {
    const ent = entityByCode.get(code);
    return {
      code,
      name: ent?.name ?? code,
      depth: ent?.depth ?? null,
    };
  };

  let hasBaselineNonEntities = false;
  const nonEntityByCode = new Map<string, NonEntityReviewRow>();

  const buildNonEntityBucket = (
    kind: NonEntityKind,
    items: Array<{
      code: string;
      name: string;
      definition: string;
      module?: string | null;
      source?: string[];
      target?: string[];
      owners?: string[];
      datatype?: string;
      units?: string[];
    }>,
  ): NonEntityCategoryBucket => {
    const rows: NonEntityReviewRow[] = items.map((item) => {
      const origin = resolveOrigin(patchByCode, item.code);
      if (origin === 'baseline') {
        hasBaselineNonEntities = true;
      }
      const patchAfter = (patchByCode.get(item.code)?.after ?? null) as
        | Record<string, unknown>
        | null;
      const rawObj = patchAfter ?? (item as unknown as Record<string, unknown>);
      const row: NonEntityReviewRow = {
        kind,
        code: item.code,
        name: item.name,
        definition: item.definition || '',
        module: item.module ?? null,
        origin,
        sources: (item.source ?? []).map(toEntityRef),
        targets: (item.target ?? []).map(toEntityRef),
        owners: (item.owners ?? []).map(toEntityRef),
        datatype: item.datatype ?? null,
        units: item.units ?? [],
        anchors: extractEmpiricalAnchors(rawObj),
        g11Notes: g11Index.get(item.code) ?? [],
        gateNotes: gateIndex.get(item.code) ?? [],
      };
      nonEntityByCode.set(item.code, row);
      return row;
    });

    rows.sort((a, b) => originPriority(a.origin) - originPriority(b.origin));

    return {
      kind,
      label: NON_ENTITY_LABELS[kind],
      rows,
      totalCount: rows.length,
      addedCodes: rows.filter((r) => r.origin === 'added').map((r) => r.code),
    };
  };

  const categories: Record<NonEntityKind, NonEntityCategoryBucket> = {
    relation: buildNonEntityBucket('relation', activeRelations),
    attribute: buildNonEntityBucket('attribute', activeProperties),
    parameter: buildNonEntityBucket('parameter', activeParameters),
  };

  return {
    levels,
    categories,
    entityByCode,
    entityDepthByCode: memoDepth,
    nonEntityByCode,
    hasBaselineEntities,
    hasBaselineNonEntities,
  };
}

export function getDefaultReviewTarget(
  hierarchy: BuilderTreeHierarchyModel | null,
): BuilderReviewTarget {
  const firstDepth = hierarchy?.levels[0]?.depth ?? 1;
  return {
    section: 'entity',
    depth: firstDepth,
    parentFilterCode: null,
  };
}
