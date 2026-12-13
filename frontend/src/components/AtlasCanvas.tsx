import React, { useEffect, useMemo, useRef, useState } from 'react';
import * as echarts from 'echarts';
import { getExportHtmlUrl } from '../api/client';
import { getAtlasChartPalette } from '../styles/themeTokens';
import type {
  EntityType,
  LiteratureOpenRequest,
  OntologyBundle,
  PatchEntry,
  ProcessStageId,
  SourceRecord,
  StageFilterId,
  UnifiedTermItem,
} from '../types/ontology';
import { LiteratureReaderDrawer } from './LiteratureReaderDrawer';
import { buildAtlasGraph } from './atlasGraphBuilder';

const STAGE_LABELS: Record<StageFilterId, string> = {
  all: '全部',
  recipe: '实验与配方',
  process: '工艺过程',
  characterize: '表征与检测',
  quality: '质量控制',
};

const KNOWN_STAGES = new Set<string>(['recipe', 'process', 'characterize', 'quality']);

function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

interface AtlasCanvasProps {
  bundle: OntologyBundle | null;
  domainId: string;
  selectedVersion: string;
  gapCount: number;
  stageAssignments: Record<string, string[]>;
  stageCounts: Record<string, number>;
  stageFilter: StageFilterId;
  onStageFilterChange: (stage: StageFilterId) => void;
  selectedCode: string | null;
  onSelectCode: (code: string) => void;
  onProposeFromNode: (term: UnifiedTermItem, stages: ProcessStageId[]) => void;
  onAskFromNode?: (term: UnifiedTermItem) => void;
  onOpenGapDrawer: () => void;
  onOpenDomainRules: () => void;
  diffEntries?: PatchEntry[];
  diffTitle?: string | null;
  onClearDiffPreview?: () => void;
  loading: boolean;
  error: string | null;
}

function buildCodeToStagesMap(
  stageAssignments: Record<string, string[]>,
): Map<string, ProcessStageId[]> {
  const result = new Map<string, ProcessStageId[]>();
  const entries = Object.entries(stageAssignments || {});
  if (entries.length === 0) return result;

  const keysLookLikeStages = entries.some(([k]) => KNOWN_STAGES.has(k));

  if (keysLookLikeStages) {
    for (const [stageKey, codes] of entries) {
      if (!KNOWN_STAGES.has(stageKey) || !Array.isArray(codes)) continue;
      const stageId = stageKey as ProcessStageId;
      for (const code of codes) {
        const prev = result.get(code) ?? [];
        if (!prev.includes(stageId)) {
          result.set(code, [...prev, stageId]);
        }
      }
    }
  } else {
    for (const [code, stages] of entries) {
      if (!Array.isArray(stages)) continue;
      const valid = stages.filter((s): s is ProcessStageId => KNOWN_STAGES.has(s));
      if (valid.length > 0) {
        result.set(code, valid);
      }
    }
  }

  return result;
}

interface TreeRowItem {
  entity: EntityType;
  depth: number;
}

export const AtlasCanvas: React.FC<AtlasCanvasProps> = ({
  bundle,
  domainId,
  selectedVersion,
  gapCount,
  stageAssignments,
  stageCounts,
  stageFilter,
  onStageFilterChange,
  selectedCode,
  onSelectCode,
  onProposeFromNode,
  onAskFromNode,
  onOpenGapDrawer,
  onOpenDomainRules,
  diffEntries = [],
  diffTitle = null,
  onClearDiffPreview,
  loading,
  error,
}) => {
  const [searchQuery, setSearchQuery] = useState('');
  const [moduleFilter, setModuleFilter] = useState<string>('all');
  const [showDeprecated, setShowDeprecated] = useState(false);
  const [showAllLabels, setShowAllLabels] = useState(false);
  const [expandProperties, setExpandProperties] = useState(false);
  const [focusMode, setFocusMode] = useState(false);
  const [collapsedCodes, setCollapsedCodes] = useState<Set<string>>(new Set());
  const [litRequest, setLitRequest] = useState<LiteratureOpenRequest | null>(null);

  const chartHostRef = useRef<HTMLDivElement | null>(null);
  const chartInstanceRef = useRef<echarts.ECharts | null>(null);

  useEffect(() => {
    setFocusMode(false);
  }, [bundle?.domain_id, bundle?.version]);

  const codeToStages = useMemo(
    () => buildCodeToStagesMap(stageAssignments),
    [stageAssignments],
  );

  const sourceMap = useMemo(() => {
    const map = new Map<string, SourceRecord>();
    for (const src of bundle?.sources ?? []) {
      map.set(src.id, src);
    }
    return map;
  }, [bundle]);

  const allTerms = useMemo<UnifiedTermItem[]>(() => {
    if (!bundle) return [];
    return [
      ...bundle.entity_types.map((e) => ({ ...e, kind: 'entity' as const })),
      ...bundle.relation_types.map((r) => ({ ...r, kind: 'relation' as const })),
      ...bundle.properties.map((p) => ({ ...p, kind: 'attribute' as const })),
      ...bundle.parameter_catalog.map((p) => ({ ...p, kind: 'parameter' as const })),
    ];
  }, [bundle]);

  const termByCode = useMemo(() => {
    const map = new Map<string, UnifiedTermItem>();
    for (const item of allTerms) {
      map.set(item.code, item);
    }
    return map;
  }, [allTerms]);

  const modules = useMemo(() => {
    const set = new Set<string>();
    for (const t of allTerms) {
      if (t.module) set.add(t.module);
    }
    return Array.from(set).sort();
  }, [allTerms]);

  const deprecatedCount = useMemo(
    () => allTerms.filter((t) => t.lifecycle_status === 'deprecated').length,
    [allTerms],
  );

  const matchesFilters = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return (term: UnifiedTermItem): boolean => {
      if (!showDeprecated && term.lifecycle_status === 'deprecated') {
        return false;
      }
      if (moduleFilter !== 'all' && term.module !== moduleFilter) {
        return false;
      }
      if (stageFilter !== 'all') {
        const stages = codeToStages.get(term.code) ?? [];
        if (!stages.includes(stageFilter)) return false;
      }
      if (q) {
        const haystack = [
          term.code,
          term.name,
          term.definition,
          term.module ?? '',
          term.why_needed,
          ...(term.evidence ?? []).map((ev) => `${ev.quote} ${ev.doi ?? ''}`),
        ]
          .join(' ')
          .toLowerCase();
        if (!haystack.includes(q)) return false;
      }
      return true;
    };
  }, [showDeprecated, moduleFilter, stageFilter, codeToStages, searchQuery]);

  const filteredTerms = useMemo(
    () => allTerms.filter(matchesFilters),
    [allTerms, matchesFilters],
  );

  const filteredEntities = useMemo(
    () =>
      filteredTerms.filter(
        (t): t is UnifiedTermItem & { kind: 'entity' } => t.kind === 'entity',
      ),
    [filteredTerms],
  );

  const filteredRelations = useMemo(
    () =>
      filteredTerms.filter(
        (t): t is UnifiedTermItem & { kind: 'relation' } => t.kind === 'relation',
      ),
    [filteredTerms],
  );

  const filteredProperties = useMemo(
    () =>
      filteredTerms.filter(
        (t): t is UnifiedTermItem & { kind: 'attribute' } => t.kind === 'attribute',
      ),
    [filteredTerms],
  );

  const filteredParameters = useMemo(
    () =>
      filteredTerms.filter(
        (t): t is UnifiedTermItem & { kind: 'parameter' } => t.kind === 'parameter',
      ),
    [filteredTerms],
  );

  const entityTreeRows = useMemo<TreeRowItem[]>(() => {
    if (!bundle) return [];
    const entities = bundle.entity_types.filter((e) =>
      showDeprecated ? true : e.lifecycle_status !== 'deprecated',
    );
    const matchingSet = new Set(filteredEntities.map((e) => e.code));
    const byCode = new Map(entities.map((e) => [e.code, e]));
    const childrenMap = new Map<string, EntityType[]>();
    const roots: EntityType[] = [];

    for (const e of entities) {
      if (e.parent && byCode.has(e.parent) && e.parent !== e.code) {
        const arr = childrenMap.get(e.parent) ?? [];
        arr.push(e);
        childrenMap.set(e.parent, arr);
      } else {
        roots.push(e);
      }
    }

    const isFilteredMode =
      searchQuery.trim() !== '' || stageFilter !== 'all' || moduleFilter !== 'all';

    if (isFilteredMode) {
      return filteredEntities.map((e) => ({ entity: e, depth: 0 }));
    }

    const rows: TreeRowItem[] = [];
    const visited = new Set<string>();
    const visit = (node: EntityType, depth: number) => {
      if (visited.has(node.code)) return;
      visited.add(node.code);
      if (matchingSet.has(node.code)) {
        rows.push({ entity: node, depth });
      }
      if (collapsedCodes.has(node.code)) return;
      const children = childrenMap.get(node.code) ?? [];
      for (const child of children) {
        visit(child, depth + 1);
      }
    };

    for (const root of roots) {
      visit(root, 0);
    }
    for (const e of filteredEntities) {
      if (!visited.has(e.code)) {
        rows.push({ entity: e, depth: 0 });
      }
    }
    return rows;
  }, [
    bundle,
    showDeprecated,
    filteredEntities,
    searchQuery,
    stageFilter,
    moduleFilter,
    collapsedCodes,
  ]);

  const diffOpByCode = useMemo(() => {
    const map = new Map<string, PatchEntry['op']>();
    for (const entry of diffEntries) {
      map.set(entry.code, entry.op);
    }
    return map;
  }, [diffEntries]);

  const activeTerm = useMemo<UnifiedTermItem | null>(() => {
    if (!bundle) return null;
    if (selectedCode && termByCode.has(selectedCode)) {
      return termByCode.get(selectedCode) ?? null;
    }
    if (bundle.root_code && termByCode.has(bundle.root_code)) {
      return termByCode.get(bundle.root_code) ?? null;
    }
    return filteredTerms[0] ?? allTerms[0] ?? null;
  }, [bundle, selectedCode, termByCode, filteredTerms, allTerms]);

  const atlasGraph = useMemo(
    () =>
      buildAtlasGraph({
        bundle,
        termByCode,
        filteredEntities,
        activeTerm,
        focusMode,
        expandProperties,
        showDeprecated,
        showAllLabels,
        diffEntries,
        diffOpByCode,
        palette: getAtlasChartPalette(),
      }),
    [
      bundle,
      termByCode,
      filteredEntities,
      activeTerm,
      focusMode,
      expandProperties,
      showDeprecated,
      showAllLabels,
      diffEntries,
      diffOpByCode,
    ],
  );

  useEffect(() => {
    const host = chartHostRef.current;
    if (!host) return;
    const pal = getAtlasChartPalette();

    if (!chartInstanceRef.current) {
      chartInstanceRef.current = echarts.init(host);
    }
    const chart = chartInstanceRef.current;
    const nodeCount = atlasGraph.nodes.length;
    const isDenseFull = atlasGraph.mode === 'full' && nodeCount > 45;
    const defaultZoom =
      atlasGraph.mode === 'focus'
        ? 1
        : nodeCount > 170
          ? 0.62
          : nodeCount > 90
            ? 0.76
            : 0.92;

    const option: echarts.EChartsOption = {
      animationDuration: isDenseFull ? 0 : 180,
      tooltip: {
        trigger: 'item',
        backgroundColor: pal.bgPanel,
        borderColor: pal.line,
        borderWidth: 1,
        textStyle: {
          color: pal.textPrimary,
          fontSize: 12,
        },
        formatter: (params: unknown) => {
          const p = params as {
            dataType?: string;
            data?: { code?: string; name?: string; relationLabel?: string };
          };
          if (p.dataType === 'edge' && p.data) {
            return `关系：${escapeHtml(p.data.relationLabel ?? '')}`;
          }
          if (p.data?.code) {
            return `<strong>${escapeHtml(p.data.name ?? '')}</strong><br/>${escapeHtml(p.data.code)}`;
          }
          return '';
        },
      },
      series: [
        {
          type: 'graph',
          layout: 'force',
          roam: true,
          draggable: true,
          zoom: defaultZoom,
          edgeSymbol: ['none', 'arrow'],
          edgeSymbolSize: isDenseFull ? [3, 5.5] : [4, 7],
          labelLayout: isDenseFull ? { hideOverlap: true } : undefined,
          force: isDenseFull
            ? {
                repulsion: 170,
                edgeLength: [48, 96],
                gravity: 0.16,
                friction: 0.6,
                layoutAnimation: false,
              }
            : {
                repulsion: 260,
                edgeLength: [95, 160],
                gravity: 0.08,
                layoutAnimation: true,
              },
          data: atlasGraph.nodes,
          links: atlasGraph.links,
          emphasis: {
            focus: 'adjacency',
            lineStyle: {
              width: 2.5,
              opacity: 1,
            },
          },
        },
      ],
    };

    chart.setOption(option, true);

    const handleClick = (params: unknown) => {
      const p = params as { dataType?: string; data?: { code?: string } };
      if (p.dataType === 'node' && p.data?.code) {
        onSelectCode(p.data.code);
      }
    };

    chart.off('click');
    chart.on('click', handleClick);

    const observer = new ResizeObserver(() => {
      chart.resize();
    });
    observer.observe(host);

    return () => {
      observer.disconnect();
    };
  }, [atlasGraph, onSelectCode]);

  useEffect(() => {
    return () => {
      if (chartInstanceRef.current) {
        chartInstanceRef.current.dispose();
        chartInstanceRef.current = null;
      }
    };
  }, []);

  const hasChildEntities = useMemo(() => {
    const set = new Set<string>();
    for (const e of bundle?.entity_types ?? []) {
      if (e.parent && e.parent !== e.code) set.add(e.parent);
    }
    return set;
  }, [bundle]);

  const toggleCollapse = (code: string, e: React.MouseEvent) => {
    e.stopPropagation();
    setCollapsedCodes((prev) => {
      const next = new Set(prev);
      if (next.has(code)) next.delete(code);
      else next.add(code);
      return next;
    });
  };

  const activeStages = activeTerm ? codeToStages.get(activeTerm.code) ?? [] : [];

  if (loading && !bundle) {
    return (
      <section className="page-surface surface-pane">
        <p className="meta-text">正在加载领域本体包…</p>
      </section>
    );
  }

  if (error) {
    return (
      <section className="page-surface surface-pane">
        <div className="banner banner-error">
          <span>加载本体包失败：{error}</span>
        </div>
      </section>
    );
  }

  if (!bundle) {
    return (
      <section className="page-surface surface-pane">
        <p className="meta-text">当前暂无可展示的本体数据。</p>
      </section>
    );
  }

  return (
    <section className="page-surface" aria-label="本体图谱主画布">
      {diffEntries.length > 0 && (
        <div className="surface-toolbar banner-warning" data-testid="atlas-diff-banner">
          <div className="row-wrap">
            <strong>红绿 Diff 预览：{diffTitle || '草稿补丁'}</strong>
            <span className="tag tag-success">新增</span>
            <span className="tag tag-warning">修改</span>
            <span className="tag tag-error">软废弃</span>
          </div>
          {onClearDiffPreview && (
            <button type="button" onClick={onClearDiffPreview}>
              退出红绿 Diff 预览
            </button>
          )}
        </div>
      )}

      {/* UI-SPEC §6.1: Single-line toolbar (Left filters & module dropdown; Right secondary utility actions) */}
      <div className="surface-toolbar">
        <div className="atlas-toolbar-left">
          <input
            type="search"
            className="atlas-search-input"
            data-testid="atlas-search-input"
            placeholder="搜索编码、名称、定义或引句…"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            aria-label="检索本体条目"
          />

          <div className="row-wrap" role="group" aria-label="工艺环节筛选">
            {(['all', 'recipe', 'process', 'characterize', 'quality'] as StageFilterId[]).map(
              (stageId) => {
                const isActive = stageFilter === stageId;
                const count =
                  stageId === 'all' ? allTerms.length : stageCounts[stageId] ?? 0;
                return (
                  <button
                    key={stageId}
                    type="button"
                    data-testid={`stage-filter-${stageId}`}
                    className={isActive ? 'is-selected' : ''}
                    aria-pressed={isActive}
                    onClick={() => onStageFilterChange(stageId)}
                  >
                    <span>{STAGE_LABELS[stageId]}</span>
                    <span className="meta-text">{count}</span>
                  </button>
                );
              },
            )}
          </div>

          {modules.length > 0 && (
            <select
              aria-label="按域内模块筛选"
              data-testid="atlas-module-select"
              value={moduleFilter}
              onChange={(e) => setModuleFilter(e.target.value)}
              style={{ width: 'auto', minWidth: '130px' }}
            >
              <option value="all">全部模块 ({modules.length})</option>
              {modules.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          )}

          <label className="switch-label">
            <input
              type="checkbox"
              data-testid="toggle-show-deprecated"
              checked={showDeprecated}
              onChange={(e) => setShowDeprecated(e.target.checked)}
            />
            <span>显示已废弃 ({deprecatedCount})</span>
          </label>

          <label className="switch-label">
            <input
              type="checkbox"
              data-testid="toggle-show-all-labels"
              checked={showAllLabels}
              onChange={(e) => setShowAllLabels(e.target.checked)}
            />
            <span>显示全部标签</span>
          </label>

          <label className="switch-label">
            <input
              type="checkbox"
              data-testid="toggle-expand-properties"
              checked={expandProperties}
              disabled={focusMode}
              onChange={(e) => setExpandProperties(e.target.checked)}
            />
            <span>展开属性节点</span>
          </label>
        </div>

        <div className="atlas-toolbar-right">
          <button
            type="button"
            data-testid="btn-gap-drawer"
            onClick={onOpenGapDrawer}
          >
            <span>缺口候选</span>
            {gapCount > 0 && (
              <span className="tag" data-testid="gap-actionable-badge">
                {gapCount}
              </span>
            )}
          </button>

          <button
            type="button"
            data-testid="btn-domain-rules"
            onClick={onOpenDomainRules}
          >
            抽取规则
          </button>

          {domainId && selectedVersion && (
            <a
              className="btn-link"
              data-testid="btn-export-offline-html"
              href={getExportHtmlUrl(domainId, selectedVersion)}
              download={`${domainId}-${selectedVersion}-atlas.html`}
            >
              导出离线图谱
            </a>
          )}
        </div>
      </div>

      {/* Three Continuous Columns with 1px Dividers */}
      <div className="atlas-grid">
        {/* Left: Concept Catalog Tree */}
        <aside className="atlas-tree-panel" aria-label="概念目录">
          <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
            <strong>概念目录</strong>
            <span className="meta-text">
              {filteredTerms.length} / {allTerms.length}
            </span>
          </div>

          <div className="atlas-tree-scroll" data-testid="atlas-tree">
            <div className="tree-section-label">实体类型 ({filteredEntities.length})</div>
            {entityTreeRows.map(({ entity, depth }) => {
              const isSelected = activeTerm?.code === entity.code;
              const hasChildren = hasChildEntities.has(entity.code);
              const isCollapsed = collapsedCodes.has(entity.code);
              const isDeprecated = entity.lifecycle_status === 'deprecated';
              return (
                <button
                  key={entity.code}
                  type="button"
                  data-code={entity.code}
                  className={`tree-row ${isSelected ? 'is-selected' : ''} ${
                    isDeprecated ? 'is-deprecated' : ''
                  }`}
                  title={entity.code}
                  style={{ paddingLeft: `${8 + Math.min(depth, 5) * 14}px` }}
                  onClick={() => onSelectCode(entity.code)}
                >
                  <span
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: '6px',
                      minWidth: 0,
                    }}
                  >
                    {hasChildren && searchQuery.trim() === '' && stageFilter === 'all' && (
                      <span
                        role="button"
                        tabIndex={0}
                        aria-label={isCollapsed ? '展开子概念' : '收起子概念'}
                        onClick={(e) => toggleCollapse(entity.code, e)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter' || e.key === ' ') {
                            toggleCollapse(entity.code, e as unknown as React.MouseEvent);
                          }
                        }}
                        style={{ padding: '0 4px', fontSize: '12px' }}
                      >
                        {isCollapsed ? '+' : '−'}
                      </span>
                    )}
                    <span className="wrap-anywhere">{entity.name}</span>
                  </span>
                  <span className="meta-text">{entity.code}</span>
                </button>
              );
            })}

            {filteredRelations.length > 0 && (
              <>
                <div className="tree-section-label">关系类型 ({filteredRelations.length})</div>
                {filteredRelations.map((rel) => (
                  <button
                    key={rel.code}
                    type="button"
                    data-code={rel.code}
                    className={`tree-row ${activeTerm?.code === rel.code ? 'is-selected' : ''} ${
                      rel.lifecycle_status === 'deprecated' ? 'is-deprecated' : ''
                    }`}
                    title={rel.code}
                    onClick={() => onSelectCode(rel.code)}
                  >
                    <span className="wrap-anywhere">{rel.name}</span>
                    <span className="meta-text">{rel.code}</span>
                  </button>
                ))}
              </>
            )}

            {filteredProperties.length > 0 && (
              <>
                <div className="tree-section-label">数据属性 ({filteredProperties.length})</div>
                {filteredProperties.map((prop) => (
                  <button
                    key={prop.code}
                    type="button"
                    data-code={prop.code}
                    className={`tree-row ${activeTerm?.code === prop.code ? 'is-selected' : ''}`}
                    title={prop.code}
                    onClick={() => onSelectCode(prop.code)}
                  >
                    <span className="wrap-anywhere">{prop.name}</span>
                    <span className="meta-text">{prop.code}</span>
                  </button>
                ))}
              </>
            )}

            {filteredParameters.length > 0 && (
              <>
                <div className="tree-section-label">指标目录 ({filteredParameters.length})</div>
                {filteredParameters.map((param) => (
                  <button
                    key={param.code}
                    type="button"
                    data-code={param.code}
                    className={`tree-row ${activeTerm?.code === param.code ? 'is-selected' : ''}`}
                    title={param.code}
                    onClick={() => onSelectCode(param.code)}
                  >
                    <span className="wrap-anywhere">{param.name}</span>
                    <span className="meta-text">{param.code}</span>
                  </button>
                ))}
              </>
            )}

            {filteredTerms.length === 0 && (
              <div className="subtle-region" style={{ marginTop: '8px' }}>
                <p className="meta-text">当前筛选条件下没有匹配条目。</p>
              </div>
            )}
          </div>
        </aside>

        {/* Center: ECharts Full-Overview & 1-Hop Focused Graph */}
        <div className="atlas-graph-panel">
          <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
            <div className="row-wrap" data-testid="atlas-graph-summary">
              <strong>{atlasGraph.summaryText}</strong>
            </div>
            <div className="row-wrap" role="group" aria-label="图谱视图模式">
              <button
                type="button"
                data-testid="btn-atlas-mode-full"
                className={!focusMode ? 'is-selected' : ''}
                aria-pressed={!focusMode}
                onClick={() => setFocusMode(false)}
              >
                全图总览
              </button>
              <button
                type="button"
                data-testid="btn-atlas-focus-selected"
                className={focusMode ? 'is-selected' : ''}
                aria-pressed={focusMode}
                disabled={!activeTerm}
                onClick={() => setFocusMode((prev) => !prev)}
              >
                聚焦选中节点
              </button>
            </div>
          </div>

          <div
            ref={chartHostRef}
            data-testid="atlas-echarts-canvas"
            data-mode={atlasGraph.mode}
            data-node-count={String(atlasGraph.nodes.length)}
            data-entity-count={String(atlasGraph.entityNodeCount)}
            data-property-count={String(atlasGraph.propertyNodeCount)}
            data-total-entities={String(atlasGraph.totalEntityPoolCount)}
            data-edge-count={String(atlasGraph.links.length)}
            className="atlas-canvas-container"
            aria-label={focusMode ? '本体局部邻域聚焦图' : '本体全域实体关系图'}
          />
        </div>

        {/* Right: Term Detail & Evidence Anchors */}
        <aside
          className="atlas-detail-panel"
          data-testid="atlas-detail-panel"
          aria-label="节点详情"
        >
          {activeTerm ? (
            <div className="detail-scroll">
              <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                <div style={{ minWidth: 0 }}>
                  <h2 style={{ fontSize: '16px', fontWeight: 700 }}>{activeTerm.name}</h2>
                  <p className="meta-text code-id wrap-anywhere">{activeTerm.code}</p>
                </div>
                <div className="row-wrap">
                  {onAskFromNode && (
                    <button
                      type="button"
                      data-testid="btn-ask-from-node"
                      onClick={() => onAskFromNode(activeTerm)}
                    >
                      就该节点提问
                    </button>
                  )}
                  <button
                    type="button"
                    data-testid="btn-propose-from-node"
                    onClick={() => onProposeFromNode(activeTerm, activeStages)}
                  >
                    针对节点提改
                  </button>
                </div>
              </div>

              <div className="row-wrap">
                <span className="tag">
                  {activeTerm.kind === 'entity'
                    ? '实体'
                    : activeTerm.kind === 'relation'
                      ? '关系'
                      : activeTerm.kind === 'attribute'
                        ? '属性'
                        : '指标'}
                </span>
                <span className="tag">
                  模块：{activeTerm.module || bundle.domain_name || bundle.domain_id}
                </span>
                {activeTerm.adoption_status && (
                  <span
                    className={`tag ${
                      activeTerm.adoption_status.includes('candidate') ||
                      activeTerm.adoption_status.includes('候选')
                        ? 'tag-warning'
                        : 'tag-success'
                    }`}
                  >
                    {activeTerm.adoption_status}
                  </span>
                )}
                {activeTerm.lifecycle_status === 'deprecated' && (
                  <span className="tag tag-error">
                    已废弃{activeTerm.replaced_by ? ` → ${activeTerm.replaced_by}` : ''}
                  </span>
                )}
                {activeStages.map((s) => (
                  <span key={s} className="tag">
                    {STAGE_LABELS[s]}
                  </span>
                ))}
              </div>

              <div className="detail-section prose-measure">
                <span className="field-label">定义</span>
                <p>{activeTerm.definition || '暂无定义说明'}</p>
              </div>

              {activeTerm.why_needed && (
                <div className="detail-section prose-measure">
                  <span className="field-label">建模理由</span>
                  <p className="meta-text" style={{ color: 'var(--text-primary)' }}>
                    {activeTerm.why_needed}
                  </p>
                </div>
              )}

              {activeTerm.kind === 'entity' && activeTerm.parent && (
                <div className="detail-section">
                  <span className="field-label">父类继承</span>
                  <div className="row-wrap">
                    <button type="button" onClick={() => onSelectCode(activeTerm.parent!)}>
                      {termByCode.get(activeTerm.parent)?.name ?? activeTerm.parent} (
                      {activeTerm.parent})
                    </button>
                  </div>
                </div>
              )}

              {activeTerm.kind === 'relation' && (
                <div className="detail-section">
                  <span className="field-label">关系端点约束</span>
                  <p className="meta-text">起点：{activeTerm.source.join(', ') || '无'}</p>
                  <p className="meta-text">终点：{activeTerm.target.join(', ') || '无'}</p>
                </div>
              )}

              {activeTerm.kind === 'attribute' && (
                <div className="detail-section">
                  <span className="field-label">数据类型与宿主</span>
                  <p className="meta-text code-id">datatype: {activeTerm.datatype}</p>
                  <p className="meta-text">宿主：{activeTerm.owners.join(', ') || '无'}</p>
                </div>
              )}

              {activeTerm.kind === 'parameter' && (
                <div className="detail-section">
                  <span className="field-label">计量单位与宿主</span>
                  <p className="meta-text">单位：{activeTerm.units.join(', ') || '未标注'}</p>
                  <p className="meta-text">宿主：{activeTerm.owners.join(', ') || '无'}</p>
                </div>
              )}

              {activeTerm.iri && (
                <div className="detail-section">
                  <span className="field-label">IRI 与对齐</span>
                  <p className="meta-text code-id wrap-anywhere">{activeTerm.iri}</p>
                  {activeTerm.emmo_refs.length > 0 && (
                    <p className="meta-text code-id wrap-anywhere">
                      EMMO: {activeTerm.emmo_refs.join(', ')}
                    </p>
                  )}
                </div>
              )}

              <div className="detail-section" data-testid="atlas-evidence-section">
                <span className="field-label">
                  证据锚点 ({activeTerm.evidence?.length ?? 0})
                </span>
                {activeTerm.evidence && activeTerm.evidence.length > 0 ? (
                  activeTerm.evidence.map((ev, idx) => {
                    const src = sourceMap.get(ev.source_id);
                    const isSummary =
                      ev.quote_kind === 'source_summary' || ev.source_id === 'S0';
                    return (
                      <div
                        key={`${ev.source_id}-${idx}`}
                        className="stack-sm"
                        data-testid={
                          isSummary ? 'evidence-item-summary' : 'evidence-item-verbatim'
                        }
                      >
                        <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                          <div className="row-wrap">
                            <strong style={{ fontSize: '12px' }}>
                              {src?.name ?? ev.source_id}
                            </strong>
                            <span
                              className={`tag ${isSummary ? 'tag-warning' : ''}`}
                              data-testid={
                                isSummary ? 'badge-source-summary' : 'badge-verbatim-quote'
                              }
                            >
                              {isSummary ? '来源摘要' : '原文引句'}
                            </span>
                          </div>
                          {(ev.doi || src?.doi) && (
                            <span className="meta-text">DOI: {ev.doi || src?.doi}</span>
                          )}
                        </div>
                        {ev.location && (
                          <span className="meta-text" data-testid="evidence-location">
                            位置：{ev.location}
                          </span>
                        )}
                        {(ev.modeling_reason || ev.role) && (
                          <span className="meta-text wrap-anywhere" data-testid="evidence-modeling-reason">
                            角色与理由：{ev.modeling_reason || ev.role}
                          </span>
                        )}
                        {ev.quote ? (
                          isSummary ? (
                            <div
                              className="evidence-summary wrap-anywhere"
                              data-testid="evidence-summary-text"
                            >
                              {ev.quote}
                            </div>
                          ) : (
                            <blockquote
                              className="evidence-quote wrap-anywhere"
                              data-testid="evidence-verbatim-quote"
                            >
                              “{ev.quote}”
                            </blockquote>
                          )
                        ) : (
                          <span className="meta-text">（无连续原文引句）</span>
                        )}
                        {ev.source_id && ev.source_id !== 'S0' && (
                          <div className="row-wrap">
                            <button
                              type="button"
                              data-testid={`atlas-btn-view-text-${ev.source_id}`}
                              onClick={() =>
                                setLitRequest({
                                  domainId: bundle.domain_id || domainId,
                                  sourceId: ev.source_id,
                                  location: ev.location,
                                  quote: ev.quote,
                                  quoteKind: ev.quote_kind,
                                  initialTab: 'text',
                                  fallbackTitle: src?.name ?? null,
                                  fallbackDoi: ev.doi ?? src?.doi ?? null,
                                })
                              }
                            >
                              查看原文段落
                            </button>
                            <button
                              type="button"
                              data-testid={`atlas-btn-view-pdf-${ev.source_id}`}
                              onClick={() =>
                                setLitRequest({
                                  domainId: bundle.domain_id || domainId,
                                  sourceId: ev.source_id,
                                  location: ev.location,
                                  quote: ev.quote,
                                  quoteKind: ev.quote_kind,
                                  initialTab: 'pdf',
                                  fallbackTitle: src?.name ?? null,
                                  fallbackDoi: ev.doi ?? src?.doi ?? null,
                                })
                              }
                            >
                              预览原版 PDF
                            </button>
                          </div>
                        )}
                      </div>
                    );
                  })
                ) : (
                  <p className="meta-text">
                    {activeTerm.source_note
                      ? `来源摘记：${activeTerm.source_note}`
                      : '暂无绑定来源文献的连续原文引句。'}
                  </p>
                )}
              </div>
            </div>
          ) : (
            <p className="meta-text">请在左侧目录或中间关系图中选择一个条目。</p>
          )}
        </aside>
      </div>

      <LiteratureReaderDrawer
        request={litRequest}
        domainDisplayName={bundle?.domain_name}
        onClose={() => setLitRequest(null)}
      />
    </section>
  );
};
