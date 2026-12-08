import React, { useEffect, useMemo, useRef, useState } from 'react';
import * as echarts from 'echarts';
import type {
  EntityType,
  OntologyBundle,
  PatchEntry,
  ProcessStageId,
  SourceRecord,
  StageFilterId,
  UnifiedTermItem,
} from '../types/ontology';

const STAGE_LABELS: Record<StageFilterId, string> = {
  all: '全部环节',
  recipe: '实验与配方',
  process: '工艺过程',
  characterize: '表征与检测',
  quality: '质量控制',
};

const KNOWN_STAGES = new Set<string>(['recipe', 'process', 'characterize', 'quality']);

interface AtlasCanvasProps {
  bundle: OntologyBundle | null;
  stageAssignments: Record<string, string[]>;
  stageCounts: Record<string, number>;
  stageFilter: StageFilterId;
  onStageFilterChange: (stage: StageFilterId) => void;
  selectedCode: string | null;
  onSelectCode: (code: string) => void;
  onProposeFromNode: (term: UnifiedTermItem, stages: ProcessStageId[]) => void;
  onAskFromNode?: (term: UnifiedTermItem) => void;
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
  stageAssignments,
  stageCounts,
  stageFilter,
  onStageFilterChange,
  selectedCode,
  onSelectCode,
  onProposeFromNode,
  onAskFromNode,
  diffEntries = [],
  diffTitle = null,
  onClearDiffPreview,
  loading,
  error,
}) => {
  const [searchQuery, setSearchQuery] = useState('');
  const [moduleFilter, setModuleFilter] = useState<string>('all');
  const [showDeprecated, setShowDeprecated] = useState(false);
  const [graphCenterOverride, setGraphCenterOverride] = useState<string | null>(null);
  const [collapsedCodes, setCollapsedCodes] = useState<Set<string>>(new Set());

  const chartHostRef = useRef<HTMLDivElement | null>(null);
  const chartInstanceRef = useRef<echarts.ECharts | null>(null);

  useEffect(() => {
    setGraphCenterOverride(null);
  }, [bundle?.domain_id, bundle?.version, selectedCode]);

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
      // Flat matching list with parent context hint when filtered so every match is directly clickable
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

  // Build local neighborhood subgraph capped at 45 nodes so ECharts is crisp and never a hairball
  const localGraph = useMemo(() => {
    if (!bundle) {
      return { nodes: [], links: [], focusCode: null as string | null, totalNodes: 0 };
    }

    const focusCandidate =
      graphCenterOverride && termByCode.has(graphCenterOverride)
        ? graphCenterOverride
        : activeTerm?.code ?? bundle.root_code ?? bundle.entity_types[0]?.code ?? null;

    const MAX_NODES = 45;
    const pickedCodes = new Set<string>();
    const edges: Array<{ source: string; target: string; label: string; kind: 'inherit' | 'rel' | 'prop' }> = [];
    const edgeKeys = new Set<string>();

    const addCode = (code: string | null | undefined): boolean => {
      if (!code || !termByCode.has(code)) return false;
      const term = termByCode.get(code)!;
      if (!showDeprecated && term.lifecycle_status === 'deprecated' && code !== focusCandidate) {
        return false;
      }
      if (pickedCodes.has(code)) return true;
      if (pickedCodes.size >= MAX_NODES) return false;
      pickedCodes.add(code);
      return true;
    };

    const addEdge = (
      source: string,
      target: string,
      label: string,
      kind: 'inherit' | 'rel' | 'prop',
    ) => {
      if (!pickedCodes.has(source) || !pickedCodes.has(target)) return;
      const key = `${source}->${target}:${label}`;
      if (edgeKeys.has(key)) return;
      edgeKeys.add(key);
      edges.push({ source, target, label, kind });
    };

    if (focusCandidate) {
      addCode(focusCandidate);
      for (const entry of diffEntries) {
        addCode(entry.code);
      }
      const focusTerm = termByCode.get(focusCandidate);

      // If focus is an entity, walk ancestors (up to 3 hops) + direct children + siblings
      if (focusTerm?.kind === 'entity') {
        let cur: EntityType | undefined = focusTerm;
        for (let hop = 0; hop < 3 && cur?.parent; hop++) {
          if (addCode(cur.parent)) {
            addEdge(cur.code, cur.parent, '继承', 'inherit');
          }
          const next = termByCode.get(cur.parent);
          cur = next?.kind === 'entity' ? next : undefined;
        }

        // Direct children (and 2nd hop if filtered or small)
        for (const ent of bundle.entity_types) {
          if (ent.parent === focusCandidate) {
            if (addCode(ent.code)) {
              addEdge(ent.code, focusCandidate, '继承', 'inherit');
            }
          }
        }

        // Relations touching focus node
        for (const rel of bundle.relation_types) {
          if (!showDeprecated && rel.lifecycle_status === 'deprecated') continue;
          const touchesSource = rel.source.includes(focusCandidate);
          const touchesTarget = rel.target.includes(focusCandidate);
          if (touchesSource) {
            for (const tgt of rel.target) {
              if (addCode(tgt)) {
                addEdge(focusCandidate, tgt, rel.name, 'rel');
              }
            }
          }
          if (touchesTarget) {
            for (const src of rel.source) {
              if (addCode(src)) {
                addEdge(src, focusCandidate, rel.name, 'rel');
              }
            }
          }
        }

        // Attached properties & parameters
        for (const prop of bundle.properties) {
          if (prop.owners.includes(focusCandidate) && addCode(prop.code)) {
            addEdge(focusCandidate, prop.code, '属性', 'prop');
          }
        }
        for (const param of bundle.parameter_catalog) {
          if (param.owners.includes(focusCandidate) && addCode(param.code)) {
            addEdge(focusCandidate, param.code, '指标', 'prop');
          }
        }
      } else if (focusTerm?.kind === 'relation') {
        for (const src of focusTerm.source) {
          if (addCode(src)) addEdge(src, focusTerm.code, '起点', 'rel');
        }
        for (const tgt of focusTerm.target) {
          if (addCode(tgt)) addEdge(focusTerm.code, tgt, '终点', 'rel');
        }
      } else if (focusTerm?.kind === 'attribute' || focusTerm?.kind === 'parameter') {
        for (const owner of focusTerm.owners) {
          if (addCode(owner)) addEdge(owner, focusTerm.code, focusTerm.kind === 'parameter' ? '指标' : '属性', 'prop');
        }
      }

      // If still very sparse (< 8 nodes), enrich with filtered entities/children
      if (pickedCodes.size < 12) {
        for (const ent of filteredEntities) {
          if (pickedCodes.size >= MAX_NODES) break;
          if (addCode(ent.code) && ent.parent && pickedCodes.has(ent.parent)) {
            addEdge(ent.code, ent.parent, '继承', 'inherit');
          }
        }
      }
    }

    const nodes = Array.from(pickedCodes).map((code) => {
      const term = termByCode.get(code)!;
      const isFocus = code === activeTerm?.code;
      const isDeprecated = term.lifecycle_status === 'deprecated';
      const diffOp = diffOpByCode.get(code);

      let fill = '#4d8d87';
      let borderColor = '#fffcf6';
      let borderWidth = isFocus ? 3 : 1.5;
      let labelPrefix = '';
      if (diffOp === 'add') {
        fill = '#d9ece7';
        borderColor = '#296b68';
        borderWidth = 2.5;
        labelPrefix = '[+新增] ';
      } else if (diffOp === 'modify') {
        fill = '#f5e6d8';
        borderColor = '#b57750';
        borderWidth = 2.5;
        labelPrefix = '[~修改] ';
      } else if (diffOp === 'deprecate' || diffOp === 'delete') {
        fill = '#f4e1df';
        borderColor = '#9e3f3a';
        borderWidth = 2.5;
        labelPrefix = '[-废弃] ';
      } else if (isDeprecated) {
        fill = '#aeb7b5';
      } else if (term.kind === 'relation') {
        fill = '#bd865b';
      } else if (term.kind === 'parameter') {
        fill = '#5c7a99';
      } else if (term.kind === 'attribute') {
        fill = '#8588aa';
      }

      if (isFocus && !diffOp) {
        borderColor = '#b57750';
      }

      return {
        id: code,
        code,
        name: term.name,
        kind: term.kind,
        module: term.module ?? '',
        symbolSize: diffOp || isFocus ? 38 : term.kind === 'entity' ? 28 : 22,
        itemStyle: {
          color: fill,
          borderColor,
          borderWidth,
          borderType: diffOp === 'deprecate' || diffOp === 'delete' ? ('dashed' as const) : ('solid' as const),
        },
        label: {
          show: true,
          position: 'right' as const,
          color: '#263b3a',
          fontWeight: diffOp || isFocus ? 700 : 500,
          fontSize: diffOp || isFocus ? 12 : 11,
          formatter: () => {
            const raw = `${labelPrefix}${term.name}`;
            return raw.length > 18 ? `${raw.slice(0, 18)}…` : raw;
          },
        },
      };
    });

    return {
      nodes,
      links: edges.map((e) => {
        const srcOp = diffOpByCode.get(e.source);
        const tgtOp = diffOpByCode.get(e.target);
        const edgeColor =
          srcOp === 'add' || tgtOp === 'add'
            ? '#296b68'
            : srcOp === 'deprecate' || tgtOp === 'deprecate' || srcOp === 'delete' || tgtOp === 'delete'
              ? '#9e3f3a'
              : srcOp === 'modify' || tgtOp === 'modify'
                ? '#b57750'
                : e.kind === 'inherit'
                  ? '#4d8d87'
                  : '#8b8578';
        return {
          source: e.source,
          target: e.target,
          relationLabel: e.label,
          lineStyle: {
            color: edgeColor,
            width: srcOp || tgtOp || e.kind === 'rel' ? 2 : 1.4,
            type: e.kind === 'inherit' ? ('dashed' as const) : ('solid' as const),
            curveness: 0.12,
          },
          label: {
            show: true,
            formatter: e.label,
            fontSize: 10,
            color: '#74817c',
          },
        };
      }),
      focusCode: focusCandidate,
      totalNodes: allTerms.length,
    };
  }, [
    bundle,
    graphCenterOverride,
    activeTerm,
    termByCode,
    showDeprecated,
    filteredEntities,
    allTerms.length,
    diffEntries,
    diffOpByCode,
  ]);

  useEffect(() => {
    const host = chartHostRef.current;
    if (!host) return;

    if (!chartInstanceRef.current) {
      chartInstanceRef.current = echarts.init(host);
    }
    const chart = chartInstanceRef.current;

    const option: echarts.EChartsOption = {
      animationDuration: 180,
      tooltip: {
        trigger: 'item',
        backgroundColor: '#fffcf6',
        borderColor: '#dddcd2',
        borderWidth: 1,
        textStyle: {
          color: '#263b3a',
          fontSize: 12,
        },
        formatter: (params: unknown) => {
          const p = params as {
            dataType?: string;
            data?: { code?: string; name?: string; kind?: string; relationLabel?: string };
          };
          if (p.dataType === 'edge' && p.data) {
            return `关系：${p.data.relationLabel ?? ''}`;
          }
          if (p.data?.code) {
            return `<strong>${p.data.name ?? ''}</strong><br/>编码：${p.data.code}`;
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
          edgeSymbol: ['none', 'arrow'],
          edgeSymbolSize: [4, 8],
          force: {
            repulsion: 260,
            edgeLength: [95, 160],
            gravity: 0.08,
          },
          data: localGraph.nodes,
          links: localGraph.links,
          emphasis: {
            focus: 'adjacency',
            lineStyle: {
              width: 3,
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
  }, [localGraph, onSelectCode]);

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
      <section className="panel">
        <p>正在加载领域本体包…</p>
      </section>
    );
  }

  if (error) {
    return (
      <section className="panel">
        <div className="banner banner-error">
          <span>加载本体包失败：{error}</span>
        </div>
      </section>
    );
  }

  if (!bundle) {
    return (
      <section className="panel">
        <p>当前暂无可展示的本体数据。</p>
      </section>
    );
  }

  return (
    <section className="panel atlas-workspace" aria-label="本体图谱主画布">
      {diffEntries.length > 0 && (
        <div className="banner banner-warning" data-testid="atlas-diff-banner">
          <div className="row-wrap">
            <strong>图谱红绿 Diff 预览：{diffTitle || '草稿补丁'}</strong>
            <span className="tag tag-success">绿框=新增</span>
            <span className="tag tag-warning">黄框=修改</span>
            <span className="tag tag-error">粉虚框=软废弃</span>
          </div>
          {onClearDiffPreview && (
            <button type="button" onClick={onClearDiffPreview}>
              退出红绿 Diff 预览
            </button>
          )}
        </div>
      )}
      <div className="atlas-toolbar">
        <div className="atlas-search-group">
          <input
            type="search"
            data-testid="atlas-search-input"
            placeholder="检索编码、名称、定义、模块或原文引句…"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            aria-label="检索本体条目"
          />
          {modules.length > 0 && (
            <select
              aria-label="按域内模块筛选"
              value={moduleFilter}
              onChange={(e) => setModuleFilter(e.target.value)}
              style={{ width: 'auto', minWidth: '140px' }}
            >
              <option value="all">全部模块 ({modules.length})</option>
              {modules.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          )}
        </div>

        <div className="atlas-stage-filters" role="group" aria-label="工艺环节筛选">
          {(['all', 'recipe', 'process', 'characterize', 'quality'] as StageFilterId[]).map(
            (stageId) => {
              const isActive = stageFilter === stageId;
              const count =
                stageId === 'all'
                  ? allTerms.length
                  : stageCounts[stageId] ?? 0;
              return (
                <button
                  key={stageId}
                  type="button"
                  data-testid={`stage-filter-${stageId}`}
                  className={isActive ? 'is-active' : ''}
                  aria-pressed={isActive}
                  onClick={() => onStageFilterChange(stageId)}
                >
                  <span>{STAGE_LABELS[stageId]}</span>
                  <span className="tag stat-num">{count}</span>
                </button>
              );
            },
          )}

          <label className="actor-chip" style={{ cursor: 'pointer' }}>
            <input
              type="checkbox"
              data-testid="toggle-show-deprecated"
              checked={showDeprecated}
              onChange={(e) => setShowDeprecated(e.target.checked)}
              style={{ width: 'auto', minHeight: 'auto', margin: 0 }}
            />
            <span>显示已废弃 ({deprecatedCount})</span>
          </label>
        </div>
      </div>

      <div className="atlas-grid">
        {/* Left: Classification Tree & Term Index */}
        <aside className="atlas-tree-panel" aria-label="本体分类继承树">
          <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
            <strong>概念与条目目录</strong>
            <span className="meta-text">
              匹配 {filteredTerms.length} / {allTerms.length}
            </span>
          </div>

          <div className="atlas-tree-scroll" data-testid="atlas-tree">
            <div className="tree-section-label">
              实体类型 ({filteredEntities.length})
            </div>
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
                        style={{
                          fontFamily: 'var(--design-font-mono)',
                          fontSize: '11px',
                          padding: '0 4px',
                        }}
                      >
                        {isCollapsed ? '+' : '−'}
                      </span>
                    )}
                    <span className="wrap-anywhere">{entity.name}</span>
                  </span>
                  <span className="meta-text mono">{entity.code}</span>
                </button>
              );
            })}

            {filteredRelations.length > 0 && (
              <>
                <div className="tree-section-label">
                  关系类型 ({filteredRelations.length})
                </div>
                {filteredRelations.map((rel) => (
                  <button
                    key={rel.code}
                    type="button"
                    data-code={rel.code}
                    className={`tree-row ${
                      activeTerm?.code === rel.code ? 'is-selected' : ''
                    } ${rel.lifecycle_status === 'deprecated' ? 'is-deprecated' : ''}`}
                    onClick={() => onSelectCode(rel.code)}
                  >
                    <span className="wrap-anywhere">{rel.name}</span>
                    <span className="meta-text mono">{rel.code}</span>
                  </button>
                ))}
              </>
            )}

            {filteredProperties.length > 0 && (
              <>
                <div className="tree-section-label">
                  数据属性 ({filteredProperties.length})
                </div>
                {filteredProperties.map((prop) => (
                  <button
                    key={prop.code}
                    type="button"
                    data-code={prop.code}
                    className={`tree-row ${
                      activeTerm?.code === prop.code ? 'is-selected' : ''
                    }`}
                    onClick={() => onSelectCode(prop.code)}
                  >
                    <span className="wrap-anywhere">{prop.name}</span>
                    <span className="meta-text mono">{prop.code}</span>
                  </button>
                ))}
              </>
            )}

            {filteredParameters.length > 0 && (
              <>
                <div className="tree-section-label">
                  指标目录 ({filteredParameters.length})
                </div>
                {filteredParameters.map((param) => (
                  <button
                    key={param.code}
                    type="button"
                    data-code={param.code}
                    className={`tree-row ${
                      activeTerm?.code === param.code ? 'is-selected' : ''
                    }`}
                    onClick={() => onSelectCode(param.code)}
                  >
                    <span className="wrap-anywhere">{param.name}</span>
                    <span className="meta-text mono">{param.code}</span>
                  </button>
                ))}
              </>
            )}

            {filteredTerms.length === 0 && (
              <div className="subtle-box" style={{ marginTop: '8px' }}>
                <p className="meta-text">当前筛选条件下没有匹配条目，请调整关键词或切换工艺环节。</p>
              </div>
            )}
          </div>
        </aside>

        {/* Center: ECharts Local Neighborhood Graph */}
        <div className="atlas-graph-panel">
          <div
            className="row-wrap"
            style={{ justifyContent: 'space-between', marginBottom: '8px' }}
          >
            <div className="row-wrap">
              <strong>局部邻域关系图</strong>
              <span className="meta-text">
                展示 {localGraph.nodes.length} / {localGraph.totalNodes} 个节点（上限 45 节点）
              </span>
            </div>
            <div className="row-wrap">
              {activeTerm && (
                <button
                  type="button"
                  onClick={() => setGraphCenterOverride(activeTerm.code)}
                >
                  以选中节点为中心
                </button>
              )}
              {graphCenterOverride && (
                <button
                  type="button"
                  onClick={() => setGraphCenterOverride(null)}
                >
                  重置焦点
                </button>
              )}
            </div>
          </div>

          <div
            ref={chartHostRef}
            data-testid="atlas-echarts-canvas"
            className="atlas-canvas-container"
            aria-label="本体局部邻域交互关系图"
          />
        </div>

        {/* Right: Term Detail & Evidence Anchors */}
        <aside
          className="atlas-detail-panel"
          data-testid="atlas-detail-panel"
          aria-label="本体节点详情与原文证据"
        >
          {activeTerm ? (
            <div className="detail-scroll">
              <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                <div>
                  <h2 style={{ fontSize: '18px', fontWeight: 800 }}>
                    {activeTerm.name}
                  </h2>
                  <p className="meta-text mono wrap-anywhere">{activeTerm.code}</p>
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
                    className="btn-primary"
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
                {activeTerm.module && (
                  <span className="tag tag-selected">模块：{activeTerm.module}</span>
                )}
                {activeTerm.adoption_status && (
                  <span
                    className={`tag ${
                      activeTerm.adoption_status.includes('candidate')
                        ? 'tag-warning'
                        : 'tag-success'
                    }`}
                  >
                    {activeTerm.adoption_status}
                  </span>
                )}
                {activeTerm.lifecycle_status === 'deprecated' && (
                  <span className="tag tag-error">
                    已废弃
                    {activeTerm.replaced_by ? ` → ${activeTerm.replaced_by}` : ''}
                  </span>
                )}
                {activeStages.map((s) => (
                  <span key={s} className="tag">
                    {STAGE_LABELS[s]}
                  </span>
                ))}
              </div>

              <div className="stack-sm prose-measure">
                <span className="field-label">定义</span>
                <p>{activeTerm.definition || '暂无定义说明'}</p>
              </div>

              {activeTerm.why_needed && (
                <div className="stack-sm prose-measure">
                  <span className="field-label">建模理由（why_needed）</span>
                  <p className="meta-text" style={{ color: 'var(--design-text-primary)' }}>
                    {activeTerm.why_needed}
                  </p>
                </div>
              )}

              {activeTerm.kind === 'entity' && activeTerm.parent && (
                <div className="stack-sm">
                  <span className="field-label">父类继承</span>
                  <div className="row-wrap">
                    <button
                      type="button"
                      onClick={() => onSelectCode(activeTerm.parent!)}
                    >
                      {termByCode.get(activeTerm.parent)?.name ?? activeTerm.parent} (
                      {activeTerm.parent})
                    </button>
                  </div>
                </div>
              )}

              {activeTerm.kind === 'relation' && (
                <div className="stack-sm">
                  <span className="field-label">关系端点约束</span>
                  <p className="meta-text">
                    起点：{activeTerm.source.join(', ') || '无'}
                  </p>
                  <p className="meta-text">
                    终点：{activeTerm.target.join(', ') || '无'}
                  </p>
                </div>
              )}

              {activeTerm.kind === 'attribute' && (
                <div className="stack-sm">
                  <span className="field-label">数据类型与宿主</span>
                  <p className="meta-text mono">datatype: {activeTerm.datatype}</p>
                  <p className="meta-text">
                    宿主实体：{activeTerm.owners.join(', ') || '无'}
                  </p>
                </div>
              )}

              {activeTerm.kind === 'parameter' && (
                <div className="stack-sm">
                  <span className="field-label">计量单位与宿主</span>
                  <p className="meta-text">
                    单位：{activeTerm.units.join(', ') || '未标注'}
                  </p>
                  <p className="meta-text">
                    关联实体：{activeTerm.owners.join(', ') || '无'}
                  </p>
                </div>
              )}

              {activeTerm.iri && (
                <div className="stack-sm">
                  <span className="field-label">IRI / 对齐参考</span>
                  <p className="meta-text mono wrap-anywhere">{activeTerm.iri}</p>
                  {activeTerm.emmo_refs.length > 0 && (
                    <p className="meta-text mono wrap-anywhere">
                      EMMO: {activeTerm.emmo_refs.join(', ')}
                    </p>
                  )}
                </div>
              )}

              <div className="stack-sm">
                <span className="field-label">
                  证据锚点与原文引句 ({activeTerm.evidence?.length ?? 0})
                </span>
                {activeTerm.evidence && activeTerm.evidence.length > 0 ? (
                  activeTerm.evidence.map((ev, idx) => {
                    const src = sourceMap.get(ev.source_id);
                    return (
                      <div key={`${ev.source_id}-${idx}`} className="evidence-card">
                        <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                          <strong style={{ fontSize: '12px' }}>
                            {src?.name ?? ev.source_id}
                          </strong>
                          {(ev.doi || src?.doi) && (
                            <span className="meta-text mono">
                              DOI: {ev.doi || src?.doi}
                            </span>
                          )}
                        </div>
                        {ev.location && (
                          <span className="meta-text">位置：{ev.location}</span>
                        )}
                        {ev.quote ? (
                          <blockquote className="evidence-quote wrap-anywhere">
                            {ev.quote}
                          </blockquote>
                        ) : (
                          <span className="meta-text">（无连续原文引句）</span>
                        )}
                      </div>
                    );
                  })
                ) : (
                  <div className="subtle-box">
                    <p className="meta-text">
                      {activeTerm.source_note
                        ? `来源出处摘记：${activeTerm.source_note}`
                        : '暂无绑定到来源文献的连续原文引句。'}
                    </p>
                  </div>
                )}
              </div>
            </div>
          ) : (
            <p className="meta-text">请在左侧目录或中间关系图中选择一个本体条目。</p>
          )}
        </aside>
      </div>
    </section>
  );
};
