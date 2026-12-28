import type { GraphData } from '@antv/g6';
import type {
  EntityType,
  OntologyBundle,
  ParameterDef,
  PatchEntry,
  PropertyDef,
  RelationType,
  TermKind,
} from '../../types/ontology';
import {
  normalizeRelEndpoints,
  type RolledUpEdgeSummary,
} from '../atlasHierarchyFolding';

/**
 * Yongxin Scholarly-Atlas visual tokens (derived 1:1 from 铝合金/磷酸铁锂 本体展示.html
 * & 钢铁本体结构关系图.html).
 */
export const YONGXIN_PALETTE = {
  paperBg: '#faf8f2',
  cardBg: '#fffdf7',
  ink: '#282622',
  inkSoft: '#454038',
  muted: '#7a756b',
  line: '#dcd5c7',

  accent: '#296b68',
  accentSoft: '#e4efec',

  entity: '#528e88',
  entityBorder: '#fffdf7',
  selectedGold: '#bf9d5c',

  capsuleFill: '#e3ede4',
  capsuleStroke: '#83a69a',
  capsuleText: '#294e47',

  inheritEdge: '#8faaa0',
  copperEdge: '#a57551',
  inheritedRelEdge: '#a8a197',
  attribute: '#8589a6',
  parameter: '#8a9264',

  diffAdd: '#25634d',
  diffAddBg: '#e4f0ea',
  diffMod: '#b57750',
  diffModBg: '#f6ebe2',
  diffDep: '#a64438',
  diffDepBg: '#f6e7e5',

  labelBackdrop: 'rgba(255, 253, 247, 0.88)',
  pillBackdrop: '#fffcf6',
  pillStroke: '#e2dacb',
} as const;

export const ATLAS_FONT_SANS =
  '"PingFang SC", "Hiragino Sans GB", "Noto Sans CJK SC", "Microsoft YaHei", sans-serif';

export type AtlasLensMode = 'tree' | 'entity';

export interface ResolvedAttributeItem {
  code: string;
  name: string;
  valueType: string;
  unit: string;
  kind: 'attribute' | 'parameter';
  inherited: boolean;
  fromEntityCode: string;
  fromEntityName: string;
}

export interface AllowedRelationEdge {
  key: string;
  relCode: string;
  relName: string;
  sourceCode: string;
  targetCode: string;
  inherited: boolean;
  declaredOnSource: string;
  declaredOnTarget: string;
}

export interface YongxinOntologyIndex {
  entities: EntityType[];
  entityByCode: Map<string, EntityType>;
  relations: RelationType[];
  relationByCode: Map<string, RelationType>;
  properties: PropertyDef[];
  parameters: ParameterDef[];
  ownersByAttrCode: Map<string, string[]>;
  childrenByCode: Map<string, string[]>;
  roots: string[];
  ancestorsByCode: Map<string, string[]>;
  descendantCountByCode: Map<string, number>;
  directAttrsByEntity: Map<string, ResolvedAttributeItem[]>;
  allAttrsByEntity: Map<string, ResolvedAttributeItem[]>;
  allowedRelationsForEntity: (entityCode: string, relFilter?: string) => AllowedRelationEdge[];
  allowedRelationsByRelCode: (relCode: string) => AllowedRelationEdge[];
}

export interface OrthogonalCardLayoutNode {
  code: string;
  entity: EntityType;
  x: number;
  y: number;
  width: number;
  height: number;
  parentCode: string | null;
  attrs: ResolvedAttributeItem[];
  hasChildren: boolean;
  isCollapsed: boolean;
  hiddenDescendantCount: number;
}

export interface OrthogonalCardEdge {
  key: string;
  fromCode: string;
  toCode: string;
  pathD: string;
}

export interface OrthogonalTreeLayoutResult {
  cards: OrthogonalCardLayoutNode[];
  edges: OrthogonalCardEdge[];
  totalWidth: number;
  totalHeight: number;
}

export interface AtlasG6NodeMeta {
  id: string;
  code: string;
  name: string;
  kind: TermKind | 'virtual_module';
  module: string;
  partitionId?: string;
  isVirtualModule: boolean;
  hasFoldableChildren: boolean;
  isCollapsed: boolean;
  hiddenDescendantCount: number;
  hiddenDirectChildCount?: number;
  diffOp?: PatchEntry['op'];
}

export interface AtlasG6EdgeMeta {
  id: string;
  source: string;
  target: string;
  label: string;
  kind: 'inherit' | 'rel' | 'prop' | 'rollup';
  inherited?: boolean;
  isRollup: boolean;
  rollupSummary?: RolledUpEdgeSummary;
}

export interface AtlasG6GraphResult {
  mode: 'entity';
  data: GraphData;
  focusCode: string | null;
  focusTermName: string;
  entityNodeCount: number;
  hiddenEntityCount: number;
  propertyNodeCount: number;
  totalEntityPoolCount: number;
  edgeCount: number;
  summaryText: string;
  masterBounds: { minX: number; maxX: number; minY: number; maxY: number };
  clusterBoundsByNodeId?: Map<
    string,
    { minX: number; maxX: number; minY: number; maxY: number }
  >;
  nodeMetaById: Map<string, AtlasG6NodeMeta>;
  edgeMetaById: Map<string, AtlasG6EdgeMeta>;
}

export function estimateTextWidth(text: string, fontSize: number): number {
  let w = 0;
  for (const ch of text) {
    w += ch.charCodeAt(0) > 255 ? fontSize * 1.02 : fontSize * 0.58;
  }
  return Math.ceil(w);
}

export function truncateText(text: string, maxChars: number): string {
  if (text.length <= maxChars) return text;
  return `${text.slice(0, Math.max(2, maxChars - 1))}…`;
}

export function isRemovalOp(op: PatchEntry['op'] | undefined): boolean {
  return op === 'deprecate' || op === 'delete';
}

export function diffStrokeForOp(op: PatchEntry['op'] | undefined, fallback: string): string {
  if (op === 'add') return YONGXIN_PALETTE.diffAdd;
  if (op === 'modify') return YONGXIN_PALETTE.diffMod;
  if (isRemovalOp(op)) return YONGXIN_PALETTE.diffDep;
  return fallback;
}

export function diffFillForOp(op: PatchEntry['op'] | undefined, fallback: string): string {
  if (op === 'add') return YONGXIN_PALETTE.diffAdd;
  if (op === 'modify') return YONGXIN_PALETTE.diffMod;
  if (isRemovalOp(op)) return YONGXIN_PALETTE.diffDep;
  return fallback;
}

export function diffBadgeForOp(
  op: PatchEntry['op'] | undefined,
): Array<{ text: string; placement: 'top-right'; fill: string; backgroundFill: string }> | undefined {
  if (op === 'add') {
    return [
      {
        text: '+新',
        placement: 'top-right',
        fill: '#ffffff',
        backgroundFill: YONGXIN_PALETTE.diffAdd,
      },
    ];
  }
  if (op === 'modify') {
    return [
      {
        text: '~改',
        placement: 'top-right',
        fill: '#ffffff',
        backgroundFill: YONGXIN_PALETTE.diffMod,
      },
    ];
  }
  if (isRemovalOp(op)) {
    return [
      {
        text: '-废',
        placement: 'top-right',
        fill: '#ffffff',
        backgroundFill: YONGXIN_PALETTE.diffDep,
      },
    ];
  }
  return undefined;
}

/**
 * Build O(1) ontology index for inheritance tree, attributes, and allowed business relations.
 */
export function buildYongxinOntologyIndex(
  bundle: OntologyBundle | null,
  showDeprecated = false,
): YongxinOntologyIndex {
  const entities = (bundle?.entity_types ?? []).filter(
    (e) => showDeprecated || e.lifecycle_status !== 'deprecated',
  );
  const relations = (bundle?.relation_types ?? []).filter(
    (r) => showDeprecated || r.lifecycle_status !== 'deprecated',
  );
  const properties = (bundle?.properties ?? []).filter(
    (p) => showDeprecated || p.lifecycle_status !== 'deprecated',
  );
  const parameters = (bundle?.parameter_catalog ?? []).filter(
    (p) => showDeprecated || p.lifecycle_status !== 'deprecated',
  );

  const entityByCode = new Map<string, EntityType>();
  for (const e of entities) entityByCode.set(e.code, e);

  const relationByCode = new Map<string, RelationType>();
  for (const r of relations) relationByCode.set(r.code, r);

  const ownersByAttrCode = new Map<string, string[]>();
  for (const p of properties) ownersByAttrCode.set(p.code, p.owners ?? []);
  for (const m of parameters) ownersByAttrCode.set(m.code, m.owners ?? []);

  const childrenByCode = new Map<string, string[]>();
  for (const e of entities) childrenByCode.set(e.code, []);

  const roots: string[] = [];
  for (const e of entities) {
    const p = (e.parent || '').trim();
    if (!p || p === e.code || !entityByCode.has(p)) {
      roots.push(e.code);
    } else {
      let cur: string | null | undefined = p;
      const seen = new Set<string>([e.code]);
      let hasCycle = false;
      while (cur && entityByCode.has(cur)) {
        if (seen.has(cur)) {
          hasCycle = true;
          break;
        }
        seen.add(cur);
        cur = entityByCode.get(cur)?.parent;
      }
      if (hasCycle) {
        roots.push(e.code);
      } else {
        childrenByCode.get(p)!.push(e.code);
      }
    }
  }

  const sortCodeZh = (a: string, b: string) =>
    (entityByCode.get(a)?.name ?? a).localeCompare(
      entityByCode.get(b)?.name ?? b,
      'zh-CN',
    );
  roots.sort(sortCodeZh);
  for (const list of childrenByCode.values()) {
    list.sort(sortCodeZh);
  }

  const ancestorsByCode = new Map<string, string[]>();
  for (const e of entities) {
    const chain: string[] = [];
    const seen = new Set<string>([e.code]);
    let cur = (e.parent || '').trim();
    while (cur && entityByCode.has(cur) && !seen.has(cur)) {
      seen.add(cur);
      chain.push(cur);
      cur = (entityByCode.get(cur)?.parent || '').trim();
    }
    ancestorsByCode.set(e.code, chain);
  }

  const descendantCountByCode = new Map<string, number>();
  const countDesc = (code: string, trail: Set<string>): number => {
    if (descendantCountByCode.has(code)) return descendantCountByCode.get(code)!;
    let total = 0;
    for (const child of childrenByCode.get(code) ?? []) {
      if (trail.has(child)) continue;
      const next = new Set(trail);
      next.add(child);
      total += 1 + countDesc(child, next);
    }
    descendantCountByCode.set(code, total);
    return total;
  };
  for (const e of entities) countDesc(e.code, new Set([e.code]));

  interface RawOwnerAttr {
    code: string;
    name: string;
    valueType: string;
    unit: string;
    kind: 'attribute' | 'parameter';
  }

  const directRawByEntity = new Map<string, RawOwnerAttr[]>();
  for (const e of entities) directRawByEntity.set(e.code, []);

  for (const p of properties) {
    for (const owner of p.owners ?? []) {
      if (directRawByEntity.has(owner)) {
        directRawByEntity.get(owner)!.push({
          code: p.code,
          name: p.name,
          valueType: p.datatype || 'Text',
          unit: '',
          kind: 'attribute',
        });
      }
    }
  }

  for (const m of parameters) {
    for (const owner of m.owners ?? []) {
      if (directRawByEntity.has(owner)) {
        directRawByEntity.get(owner)!.push({
          code: m.code,
          name: m.name,
          valueType: 'Number',
          unit: (m.units ?? []).join(' / '),
          kind: 'parameter',
        });
      }
    }
  }

  const directAttrsByEntity = new Map<string, ResolvedAttributeItem[]>();
  const allAttrsByEntity = new Map<string, ResolvedAttributeItem[]>();

  for (const e of entities) {
    const direct: ResolvedAttributeItem[] = (directRawByEntity.get(e.code) ?? []).map(
      (a) => ({
        ...a,
        inherited: false,
        fromEntityCode: e.code,
        fromEntityName: e.name,
      }),
    );
    directAttrsByEntity.set(e.code, direct);

    const seenNames = new Set(direct.map((d) => d.name));
    const all = [...direct];
    for (const ancCode of ancestorsByCode.get(e.code) ?? []) {
      const ancName = entityByCode.get(ancCode)?.name ?? ancCode;
      for (const a of directRawByEntity.get(ancCode) ?? []) {
        if (seenNames.has(a.name)) continue;
        seenNames.add(a.name);
        all.push({
          ...a,
          inherited: true,
          fromEntityCode: ancCode,
          fromEntityName: ancName,
        });
      }
    }
    allAttrsByEntity.set(e.code, all);
  }

  const normalizedRelations = relations.map((rel) => ({
    rel,
    sources: normalizeRelEndpoints(rel.source).filter((c) => entityByCode.has(c)),
    targets: normalizeRelEndpoints(rel.target).filter((c) => entityByCode.has(c)),
  }));

  const allowedRelationsForEntity = (
    entityCode: string,
    relFilter = 'all',
  ): AllowedRelationEdge[] => {
    if (!entityByCode.has(entityCode)) return [];
    const ancSet = new Set<string>([
      entityCode,
      ...(ancestorsByCode.get(entityCode) ?? []),
    ]);
    const results: AllowedRelationEdge[] = [];
    const seen = new Set<string>();

    for (const { rel, sources, targets } of normalizedRelations) {
      if (relFilter !== 'all' && rel.code !== relFilter) continue;

      const matchingSources = sources.filter((s) => ancSet.has(s));
      if (matchingSources.length > 0) {
        const directSrc = matchingSources.includes(entityCode);
        const declSrc = directSrc ? entityCode : matchingSources[0];
        for (const tgt of targets) {
          const key = `${entityCode}--${rel.code}-->${tgt}`;
          if (seen.has(key)) continue;
          seen.add(key);
          results.push({
            key,
            relCode: rel.code,
            relName: rel.name,
            sourceCode: entityCode,
            targetCode: tgt,
            inherited: !directSrc,
            declaredOnSource: declSrc,
            declaredOnTarget: tgt,
          });
        }
      }

      const matchingTargets = targets.filter((t) => ancSet.has(t));
      if (matchingTargets.length > 0) {
        const directTgt = matchingTargets.includes(entityCode);
        const declTgt = directTgt ? entityCode : matchingTargets[0];
        for (const src of sources) {
          const key = `${src}--${rel.code}-->${entityCode}`;
          if (seen.has(key)) continue;
          seen.add(key);
          results.push({
            key,
            relCode: rel.code,
            relName: rel.name,
            sourceCode: src,
            targetCode: entityCode,
            inherited: !directTgt,
            declaredOnSource: src,
            declaredOnTarget: declTgt,
          });
        }
      }
    }

    return results;
  };

  const allowedRelationsByRelCode = (relCode: string): AllowedRelationEdge[] => {
    const found = normalizedRelations.find((r) => r.rel.code === relCode);
    if (!found) return [];
    const results: AllowedRelationEdge[] = [];
    const seen = new Set<string>();
    for (const src of found.sources) {
      for (const tgt of found.targets) {
        const key = `${src}--${found.rel.code}-->${tgt}`;
        if (seen.has(key)) continue;
        seen.add(key);
        results.push({
          key,
          relCode: found.rel.code,
          relName: found.rel.name,
          sourceCode: src,
          targetCode: tgt,
          inherited: false,
          declaredOnSource: src,
          declaredOnTarget: tgt,
        });
      }
    }
    return results;
  };

  return {
    entities,
    entityByCode,
    relations,
    relationByCode,
    properties,
    parameters,
    ownersByAttrCode,
    childrenByCode,
    roots,
    ancestorsByCode,
    descendantCountByCode,
    directAttrsByEntity,
    allAttrsByEntity,
    allowedRelationsForEntity,
    allowedRelationsByRelCode,
  };
}
