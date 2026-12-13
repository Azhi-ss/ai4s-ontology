import React, { useEffect, useMemo, useRef, useState } from 'react';
import { getExportHtmlUrl } from '../api/client';
import {
  echarts,
  type GraphECharts,
  type GraphEChartsOption,
} from '../utils/echartsGraph';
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
import { AtlasConceptTreePane, type TreeRowItem } from "./atlas/AtlasConceptTreePane";
import { AtlasTermInspector } from "./atlas/AtlasTermInspector";
import { STAGE_LABELS } from "./termHelpers";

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
  const chartInstanceRef = useRef<GraphECharts | null>(null);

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

    const option: GraphEChartsOption = {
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
        <AtlasConceptTreePane
          allTermsCount={allTerms.length}
          filteredTermsCount={filteredTerms.length}
          filteredEntitiesCount={filteredEntities.length}
          entityTreeRows={entityTreeRows}
          filteredRelations={filteredRelations}
          filteredProperties={filteredProperties}
          filteredParameters={filteredParameters}
          activeCode={activeTerm?.code ?? null}
          hasChildEntities={hasChildEntities}
          collapsedCodes={collapsedCodes}
          searchQuery={searchQuery}
          stageFilter={stageFilter}
          onSelectCode={onSelectCode}
          onToggleCollapse={toggleCollapse}
        />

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

        <AtlasTermInspector
          bundle={bundle}
          domainId={domainId}
          activeTerm={activeTerm}
          activeStages={activeStages}
          termByCode={termByCode}
          sourceMap={sourceMap}
          onSelectCode={onSelectCode}
          onProposeFromNode={onProposeFromNode}
          onAskFromNode={onAskFromNode}
          onOpenLiterature={setLitRequest}
        />
      </div>

      <LiteratureReaderDrawer
        request={litRequest}
        domainDisplayName={bundle?.domain_name}
        onClose={() => setLitRequest(null)}
      />
    </section>
  );
};
