import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  EPISTEMIC_MODULE_IDS,
  ONTIC_MODULE_IDS,
  STANDARD_LEGEND_GROUPS,
  STANDARD_META,
  STANDARD_SVG_MARKERS,
  getModuleSlotEntities,
  getVisibleRelations,
  TOP_LEVEL_MODULE_RELATIONS,
  type AtlasStandardEntity,
} from '../../panorama/ontologyAtlasV1Model';
import {
  ATLAS_V1_MODULE_MAP,
  type AtlasModuleId,
  type PanoramaStandardMode,
} from '../../types/atlasV1';
import {
  PanoramaStandardDrawer,
  type PanoramaDrawerSelection,
} from './PanoramaStandardDrawer';
import {
  computePanoramaSvgEdges,
  type ComputedSvgEdge,
} from './computePanoramaEdges';
import { PanoramaNarrowInlineFocus } from './PanoramaNarrowInlineFocus';

interface PanoramaStandardsViewProps {
  highlightModuleId?: AtlasModuleId | null;
}

export const PanoramaStandardsView: React.FC<PanoramaStandardsViewProps> = ({
  highlightModuleId = null,
}) => {
  const [standardMode, setStandardMode] = useState<PanoramaStandardMode>('pure');
  const [isNarrowStage, setIsNarrowStage] = useState<boolean>(() =>
    typeof window !== 'undefined' ? window.innerWidth <= 960 : false,
  );
  const [hoveredEntityId, setHoveredEntityId] = useState<string | null>(null);
  const [focusedModuleId, setFocusedModuleId] = useState<AtlasModuleId | null>(null);
  const [drawerSelection, setDrawerSelection] =
    useState<PanoramaDrawerSelection | null>(null);
  const [svgMetrics, setSvgMetrics] = useState<{
    width: number;
    height: number;
    edges: ComputedSvgEdge[];
  }>({ width: 0, height: 0, edges: [] });
  const [moduleSvgMetrics, setModuleSvgMetrics] = useState<{
    width: number;
    height: number;
    edges: ComputedSvgEdge[];
  }>({ width: 0, height: 0, edges: [] });

  const canvasRef = useRef<HTMLDivElement | null>(null);
  const moduleRefs = useRef<Partial<Record<AtlasModuleId, HTMLDivElement | null>>>({});

  const activeRelations = useMemo(
    () => getVisibleRelations(standardMode),
    [standardMode],
  );

  const connectedEntityIds = useMemo(() => {
    const set = new Set<string>();
    if (!hoveredEntityId) return set;
    set.add(hoveredEntityId);
    for (const rel of activeRelations) {
      if (rel.from === hoveredEntityId) set.add(rel.to);
      if (rel.to === hoveredEntityId) set.add(rel.from);
    }
    return set;
  }, [activeRelations, hoveredEntityId]);

  const connectedModuleIds = useMemo(() => {
    const set = new Set<AtlasModuleId>();
    if (!focusedModuleId) return set;
    set.add(focusedModuleId);
    for (const relation of TOP_LEVEL_MODULE_RELATIONS) {
      if (relation.from === focusedModuleId) set.add(relation.to);
      if (relation.to === focusedModuleId) set.add(relation.from);
    }
    return set;
  }, [focusedModuleId]);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const handleResize = () => setIsNarrowStage(window.innerWidth <= 960);
    handleResize();
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, []);

  const recomputeConnections = useCallback(() => {
    const canvasEl = canvasRef.current;
    if (!canvasEl) {
      setModuleSvgMetrics({ width: 0, height: 0, edges: [] });
      setSvgMetrics({ width: 0, height: 0, edges: [] });
      return;
    }
    const moduleRelations = TOP_LEVEL_MODULE_RELATIONS.map((relation) => ({
      ...relation,
      colorVar: 'var(--accent)',
      markerId: 'pano-mk-chameo',
    }));
    setModuleSvgMetrics(
      computePanoramaSvgEdges(canvasEl, moduleRelations, (id) => `[data-module="${id}"]`),
    );
    if (standardMode === 'pure' || isNarrowStage) {
      setSvgMetrics({ width: 0, height: 0, edges: [] });
      return;
    }
    setSvgMetrics(computePanoramaSvgEdges(canvasEl, activeRelations));
  }, [activeRelations, isNarrowStage, standardMode]);

  useEffect(() => {
    const canvasEl = canvasRef.current;
    if (!canvasEl) return;

    let rafId = requestAnimationFrame(recomputeConnections);
    let cancelled = false;

    const ro = new ResizeObserver(() => {
      cancelAnimationFrame(rafId);
      rafId = requestAnimationFrame(recomputeConnections);
    });
    ro.observe(canvasEl);

    if (typeof document !== 'undefined' && document.fonts?.ready) {
      void document.fonts.ready.then(() => {
        if (!cancelled) {
          rafId = requestAnimationFrame(recomputeConnections);
        }
      });
    }

    return () => {
      cancelled = true;
      cancelAnimationFrame(rafId);
      ro.disconnect();
    };
  }, [recomputeConnections]);

  useEffect(() => {
    if (!highlightModuleId) return;
    const el = moduleRefs.current[highlightModuleId];
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }, [highlightModuleId]);

  const handleChangeMode = (nextMode: PanoramaStandardMode) => {
    setStandardMode(nextMode);
    setHoveredEntityId(null);
    setFocusedModuleId(null);
    setDrawerSelection(null);
  };

  const renderEntityCard = (entity: AtlasStandardEntity) => {
    const stdMeta = STANDARD_META[entity.std];
    const isHighlighted = Boolean(hoveredEntityId && connectedEntityIds.has(entity.id));
    const isDimmed = Boolean(hoveredEntityId && !connectedEntityIds.has(entity.id));
    return (
      <button
        key={entity.id}
        type="button"
        data-std-entity={entity.id}
        data-testid={`panorama-std-entity-${entity.id}`}
        className={`pano-entity-card${isHighlighted ? ' is-highlighted' : ''}${
          isDimmed ? ' is-dimmed' : ''
        }`}
        style={{ borderLeftColor: stdMeta.colorVar }}
        onMouseEnter={() => setHoveredEntityId(entity.id)}
        onMouseLeave={() => setHoveredEntityId(null)}
        onFocus={() => setHoveredEntityId(entity.id)}
        onBlur={() => setHoveredEntityId(null)}
        onClick={(e) => {
          e.stopPropagation();
          setDrawerSelection({ kind: 'entity', entity });
        }}
        title={`${entity.title} (${entity.curie})`}
      >
        <span
          className="pano-entity-dot"
          style={{ backgroundColor: stdMeta.colorVar }}
          aria-hidden="true"
        />
        <span className="pano-entity-text">
          <span className="pano-entity-title">{entity.title}</span>
          <span className="pano-entity-curie">{entity.curie}</span>
        </span>
      </button>
    );
  };

  const renderModuleBox = (moduleId: AtlasModuleId) => {
    const meta = ATLAS_V1_MODULE_MAP[moduleId];
    const isOntic = meta.domain === 'ontic';
    const entities = getModuleSlotEntities(moduleId, standardMode);
    const isTwoCol = moduleId === 'M3' || moduleId === 'M7' || moduleId === 'M8';
    const isHighlightedModule = highlightModuleId === moduleId;
    const isSelectedModule =
      drawerSelection?.kind === 'module' && drawerSelection.moduleId === moduleId;
    const isFocusDimmed = Boolean(focusedModuleId && !connectedModuleIds.has(moduleId));
    const isFocusLinked = Boolean(focusedModuleId && connectedModuleIds.has(moduleId));

    const handleOpenModuleDrawer = () => {
      setDrawerSelection({ kind: 'module', moduleId });
    };

    return (
      <div
        key={moduleId}
        ref={(node) => {
          moduleRefs.current[moduleId] = node;
        }}
        className={`pano-module-box pano-module-box-clickable ${isOntic ? 'is-ontic' : 'is-epistemic'}${
          isHighlightedModule ? ' is-highlighted' : ''
        }${isSelectedModule ? ' is-selected' : ''}${
          isFocusDimmed ? ' is-focus-dimmed' : ''
        }${isFocusLinked ? ' is-focus-linked' : ''}`}
        tabIndex={0}
        role="group"
        aria-label={`${meta.name} ${meta.en}（点击查看模块标准详情）`}
        data-module={moduleId}
        data-testid={`panorama-std-module-${moduleId}`}
        onClick={handleOpenModuleDrawer}
        onKeyDown={(e) => {
          if (e.target !== e.currentTarget) return;
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            handleOpenModuleDrawer();
          }
        }}
        onMouseEnter={() => setFocusedModuleId(moduleId)}
        onMouseLeave={() => setFocusedModuleId(null)}
        onFocus={() => setFocusedModuleId(moduleId)}
        onBlur={(event) => {
          const next = event.relatedTarget;
          if (!(next instanceof Node) || !event.currentTarget.contains(next)) {
            setFocusedModuleId(null);
          }
        }}
      >
        <div className="pano-module-head">
          <div className="pano-module-heading">
            <h3 className="pano-module-title">{meta.name}</h3>
            <span className="pano-module-en">{meta.en}</span>
          </div>
        </div>

        <div className="pano-std-module-body">
          {entities.length > 0 && (
            <div className={isTwoCol ? 'pano-entity-grid-2' : 'pano-entity-list'}>
              {entities.map(renderEntityCard)}
            </div>
          )}
        </div>
      </div>
    );
  };

  return (
    <div className="stack-md" data-testid="panorama-standards-view">
      <div className="pano-std-toolbar">
        <div
          className="pano-std-mode-pills"
          role="group"
          aria-label="顶层标准复用模式"
        >
          <button
            type="button"
            data-testid="panorama-domain-entities-toggle"
            className={`pano-mode-pill${standardMode === 'chameo' ? ' is-active' : ''}`}
            aria-pressed={standardMode === 'chameo'}
            onClick={() => handleChangeMode(standardMode === 'chameo' ? 'pure' : 'chameo')}
          >
            {standardMode === 'chameo' ? '收起领域实体' : '展示领域内实体'}
          </button>
        </div>

        {standardMode !== 'pure' && (
          <div className="pano-std-legend" aria-label="外部标准图例">
            {STANDARD_LEGEND_GROUPS.map((grp) => (
              <div key={grp.id} className="pano-legend-item" style={{ '--legend-color': grp.colorVar } as React.CSSProperties}>
                <span className="pano-legend-swatch" aria-hidden="true" />
                <span>{grp.label}</span>
              </div>
            ))}
          </div>
        )}
      </div>

      {isNarrowStage && standardMode !== 'pure' ? (
        <PanoramaNarrowInlineFocus
          standardMode={standardMode}
          activeRelations={activeRelations}
          highlightModuleId={highlightModuleId}
          onOpenDrawer={setDrawerSelection}
        />
      ) : (
        <div
          ref={canvasRef}
          className={`pano-canvas-shell pano-standards-architecture${
            standardMode === 'pure' ? ' is-pure-l0' : ''
          }`}
          data-mode={standardMode}
        >
        {(moduleSvgMetrics.width > 0 || (svgMetrics.width > 0 && svgMetrics.height > 0)) && (
          <svg
            className="pano-connections-svg"
            width={moduleSvgMetrics.width || svgMetrics.width}
            height={moduleSvgMetrics.height || svgMetrics.height}
            viewBox={`0 0 ${moduleSvgMetrics.width || svgMetrics.width} ${moduleSvgMetrics.height || svgMetrics.height}`}
            aria-hidden="true"
            data-testid="panorama-std-svg"
          >
            <defs>
              {STANDARD_SVG_MARKERS.map((mk) => (
                <marker
                  key={mk.id}
                  id={mk.id}
                  viewBox="0 0 10 10"
                  refX="8.5"
                  refY="5"
                  markerWidth="5.5"
                  markerHeight="5.5"
                  orient="auto-start-reverse"
                >
                  <path d="M 0 1.5 L 9 5 L 0 8.5 z" fill={mk.colorVar} />
                </marker>
              ))}
            </defs>

            {moduleSvgMetrics.edges.map((edge) => {
              const isEdgeLinked = Boolean(
                !focusedModuleId ||
                  edge.rel.from === focusedModuleId ||
                  edge.rel.to === focusedModuleId,
              );
              const edgeOpacity = focusedModuleId
                ? isEdgeLinked
                  ? 0.96
                  : 0.12
                : 0.34;
              const labelOpacity = focusedModuleId
                ? isEdgeLinked
                  ? 1
                  : 0
                : 0.72;
              return (
                <g key={edge.key} data-testid="panorama-std-module-edge">
                  <path
                    d={edge.d}
                    fill="none"
                    stroke={edge.rel.colorVar}
                    strokeWidth={isEdgeLinked ? 2.3 : 1.1}
                    strokeOpacity={edgeOpacity}
                    markerEnd={`url(#${edge.rel.markerId})`}
                    className={`pano-conn-path${isEdgeLinked ? ' is-highlighted' : ''}`}
                  />
                  <g className="pano-conn-label pano-module-conn-label" style={{ opacity: labelOpacity }}>
                    <rect
                      x={edge.lx - edge.pillWidth / 2}
                      y={edge.ly - 8}
                      width={edge.pillWidth}
                      height={16}
                      rx={8}
                      fill="var(--bg-panel)"
                      fillOpacity={0.94}
                      stroke={edge.rel.colorVar}
                      strokeOpacity={0.8}
                      strokeWidth={0.9}
                    />
                    <text
                      x={edge.lx}
                      y={edge.ly + 3.2}
                      textAnchor="middle"
                      fill={edge.rel.colorVar}
                      fontSize={isEdgeLinked ? '11.5' : '10.5'}
                      fontWeight={isEdgeLinked ? '700' : '500'}
                      fontFamily="inherit"
                    >
                      {edge.rel.label}
                    </text>
                  </g>
                </g>
              );
            })}

            {svgMetrics.edges.map((edge) => {
              const isConnected = Boolean(
                hoveredEntityId &&
                  (edge.rel.from === hoveredEntityId || edge.rel.to === hoveredEntityId),
              );
              if (!hoveredEntityId) return null;
              const strokeOpacity = hoveredEntityId
                ? isConnected
                  ? 0.96
                  : 0.12
                : 0.5;
              const labelOpacity = hoveredEntityId ? (isConnected ? 1 : 0) : 0;
              const strokeWidth = isConnected ? 1.9 : 1.15;

              return (
                <g key={edge.key}>
                  <path
                    d={edge.d}
                    fill="none"
                    stroke={edge.rel.colorVar}
                    strokeWidth={strokeWidth}
                    strokeOpacity={strokeOpacity}
                    markerEnd={`url(#${edge.rel.markerId})`}
                    className={`pano-conn-path${isConnected ? ' is-highlighted' : ''}`}
                  />
                  <g className="pano-conn-label" style={{ opacity: labelOpacity }}>
                    <rect
                      x={edge.lx - edge.pillWidth / 2}
                      y={edge.ly - 8}
                      width={edge.pillWidth}
                      height={16}
                      rx={8}
                      fill="var(--bg-panel)"
                      fillOpacity={0.94}
                      stroke={edge.rel.colorVar}
                      strokeOpacity={isConnected ? 0.8 : 0.35}
                      strokeWidth={0.9}
                    />
                    <text
                      x={edge.lx}
                      y={edge.ly + 3.2}
                      textAnchor="middle"
                      fill={edge.rel.colorVar}
                      fontSize="9"
                      fontWeight={isConnected ? '600' : '500'}
                      fontFamily="inherit"
                    >
                      {edge.rel.label}
                    </text>
                  </g>
                </g>
              );
            })}
          </svg>
        )}

        <div
          className="pano-std-band-well is-ontic"
          data-testid="panorama-band-ontic"
        >
          <div className="pano-band-head pano-standards-band-head">
            <h2 className="pano-band-title is-ontic">
              <span className="pano-band-dot is-ontic" aria-hidden="true" />
              <span>客观本体域 · OnticDomain</span>
            </h2>
            <span className="pano-band-meta">物质与工程演化主链 · 5 模块</span>
          </div>

          <section className="pano-row-ontic" aria-label="客观本体域标准对照">
            {ONTIC_MODULE_IDS.map(renderModuleBox)}
          </section>
        </div>

        <div
          className="pano-std-band-well is-epistemic"
          data-testid="panorama-band-epistemic"
        >
          <div className="pano-band-head pano-standards-band-head">
            <h2 className="pano-band-title is-epistemic">
              <span className="pano-band-dot is-epistemic" aria-hidden="true" />
              <span>认知观测域 · EpistemicDomain</span>
            </h2>
            <span className="pano-band-meta">科学表征与观测溯源 · 3 模块</span>
          </div>

          <section className="pano-row-epistemic" aria-label="认知观测域标准对照">
            {EPISTEMIC_MODULE_IDS.map(renderModuleBox)}
          </section>
        </div>
      </div>
      )}

      <PanoramaStandardDrawer
        selection={drawerSelection}
        activeRelations={activeRelations}
        onClose={() => setDrawerSelection(null)}
        onSelectEntity={(entity) => setDrawerSelection({ kind: 'entity', entity })}
      />
    </div>
  );
};
