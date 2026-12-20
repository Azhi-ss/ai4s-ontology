import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  EPISTEMIC_MODULE_IDS,
  ONTIC_MODULE_IDS,
  STANDARD_LEGEND_GROUPS,
  STANDARD_META,
  STANDARD_SVG_MARKERS,
  getModuleBlankZone,
  getModuleSlotEntities,
  getVisibleRelations,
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

const MODE_OPTIONS: ReadonlyArray<{
  mode: PanoramaStandardMode;
  label: string;
  testId: string;
}> = [
  { mode: 'pure', label: '仅 Pure L0', testId: 'panorama-std-mode-pure' },
  {
    mode: 'chameo',
    label: '完全复用填充（CHAMEO 主干）',
    testId: 'panorama-std-mode-chameo',
  },
  {
    mode: 'sosa',
    label: '对比：SOSA 轻量化主干',
    testId: 'panorama-std-mode-sosa',
  },
];

export const PanoramaStandardsView: React.FC<PanoramaStandardsViewProps> = ({
  highlightModuleId = null,
}) => {
  const [standardMode, setStandardMode] = useState<PanoramaStandardMode>('chameo');
  const [isNarrowStage, setIsNarrowStage] = useState<boolean>(() =>
    typeof window !== 'undefined' ? window.innerWidth <= 960 : false,
  );
  const [hoveredEntityId, setHoveredEntityId] = useState<string | null>(null);
  const [drawerSelection, setDrawerSelection] =
    useState<PanoramaDrawerSelection | null>(null);
  const [svgMetrics, setSvgMetrics] = useState<{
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

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const handleResize = () => setIsNarrowStage(window.innerWidth <= 960);
    handleResize();
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, []);

  const recomputeConnections = useCallback(() => {
    const canvasEl = canvasRef.current;
    if (!canvasEl || standardMode === 'pure' || isNarrowStage) {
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
        onClick={() => setDrawerSelection({ kind: 'entity', entity })}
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
    const blankZone = getModuleBlankZone(moduleId);
    const isTwoCol = moduleId === 'M3' || moduleId === 'M7' || moduleId === 'M8';
    const isHighlightedModule = highlightModuleId === moduleId;

    return (
      <div
        key={moduleId}
        ref={(node) => {
          moduleRefs.current[moduleId] = node;
        }}
        className={`pano-module-box ${isOntic ? 'is-ontic' : 'is-epistemic'}${
          isHighlightedModule ? ' is-highlighted' : ''
        }`}
        data-module={moduleId}
        data-testid={`panorama-std-module-${moduleId}`}
      >
        <div className="pano-module-head">
          <div className="pano-module-title-row">
            <div className="pano-module-name-group">
              <span className={`pano-module-badge ${isOntic ? 'is-ontic' : 'is-epistemic'}`}>
                {moduleId}
              </span>
              <h3 className="pano-module-title">{meta.name}</h3>
            </div>
            <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
              {moduleId === 'M8' && (
                <span className="pano-reuse-badge">基本完全复用</span>
              )}
              <span className="pano-module-en">{meta.en}</span>
            </div>
          </div>
        </div>

        {standardMode !== 'pure' && (
          <div className="pano-std-module-body">
            {entities.length > 0 && (
              <div className={isTwoCol ? 'pano-entity-grid-2' : 'pano-entity-list'}>
                {entities.map(renderEntityCard)}
              </div>
            )}
            {blankZone && (
              <button
                type="button"
                data-blank={blankZone.id}
                data-testid={`panorama-std-blank-${moduleId}`}
                className={`pano-blank-zone${blankZone.isFullBlank ? ' is-full-blank' : ''}${
                  hoveredEntityId ? ' is-dimmed' : ''
                }`}
                onClick={() => setDrawerSelection({ kind: 'blank', blank: blankZone })}
              >
                <span className="pano-blank-zone-title">{blankZone.slotTitle}</span>
                <span className="pano-blank-zone-sub">{blankZone.slotSubtitle}</span>
              </button>
            )}
          </div>
        )}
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
          {MODE_OPTIONS.map((opt) => {
            const isActive = standardMode === opt.mode;
            return (
              <button
                key={opt.mode}
                type="button"
                data-testid={opt.testId}
                className={`pano-mode-pill${isActive ? ' is-active' : ''}`}
                aria-pressed={isActive}
                onClick={() => handleChangeMode(opt.mode)}
              >
                {opt.label}
              </button>
            );
          })}
        </div>

        <div className="pano-std-legend" aria-label="外部标准图例">
          {STANDARD_LEGEND_GROUPS.map((grp) => (
            <div key={grp.id} className="pano-legend-item">
              <span
                className="pano-legend-dot"
                style={{ backgroundColor: grp.colorVar }}
                aria-hidden="true"
              />
              <span>{grp.label}</span>
            </div>
          ))}
          <div className="pano-legend-item pano-legend-blank-item">
            <span className="pano-legend-blank-swatch" aria-hidden="true" />
            <span>无法复用 · 留白待自建</span>
          </div>
        </div>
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
          className={`pano-canvas-shell${standardMode === 'pure' ? ' is-pure-l0' : ''}`}
          data-mode={standardMode}
        >
        {standardMode !== 'pure' && svgMetrics.width > 0 && svgMetrics.height > 0 && (
          <svg
            className="pano-connections-svg"
            width={svgMetrics.width}
            height={svgMetrics.height}
            viewBox={`0 0 ${svgMetrics.width} ${svgMetrics.height}`}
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

            {svgMetrics.edges.map((edge) => {
              const isConnected = Boolean(
                hoveredEntityId &&
                  (edge.rel.from === hoveredEntityId || edge.rel.to === hoveredEntityId),
              );
              const strokeOpacity = hoveredEntityId
                ? isConnected
                  ? 0.96
                  : 0.12
                : 0.5;
              const labelOpacity = hoveredEntityId ? (isConnected ? 1 : 0.1) : 0.9;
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
                      fontFamily="var(--font-mono)"
                    >
                      {edge.rel.label}
                    </text>
                  </g>
                </g>
              );
            })}
          </svg>
        )}

        <div className="pano-band-head">
          <h2 className="pano-band-title is-ontic">
            客观本体域 · OnticDomain (C-PSPP)
          </h2>
          <span className="pano-band-meta">
            纯粹标准复用与自建留白对照（不包含具体材料业务知识）
          </span>
        </div>

        <section className="pano-row-ontic" aria-label="客观本体域标准对照">
          {ONTIC_MODULE_IDS.map(renderModuleBox)}
        </section>

        <div className="pano-ortho-divider" role="separator">
          <div className="pano-ortho-line" />
          <div className="pano-ortho-pill">
            <span className="pano-ortho-pill-ontic">客观本体域 OnticDomain (C-PSPP)</span>
            <span className="pano-ortho-symbol">⊥</span>
            <span className="pano-ortho-pill-epistemic">认知观测域 EpistemicDomain</span>
          </div>
        </div>

        <div className="pano-band-head">
          <h2 className="pano-band-title is-epistemic">
            认知观测域 · EpistemicDomain
          </h2>
          <span className="pano-band-meta">
            {standardMode === 'sosa'
              ? '当前主干：W3C SOSA / SSN 轻量化模型'
              : standardMode === 'chameo'
                ? '当前主干：CHAMEO (EMMO) 细粒度表征模型'
                : '当前模式：仅 Pure L0 空骨架'}
          </span>
        </div>

        <section className="pano-row-epistemic" aria-label="认知观测域标准对照">
          {EPISTEMIC_MODULE_IDS.map(renderModuleBox)}
        </section>
      </div>
      )}

      <footer className="pano-std-footer">
        <span>
          提示：悬停任意实体卡片可高亮其标准关联关系；点击卡片或虚线留白区可在右侧查看标准定义与自建说明。
        </span>
        <span className="code-id">CHAMEO (EMMO) vs. W3C SOSA · 互不混用对照视图</span>
      </footer>

      <PanoramaStandardDrawer
        selection={drawerSelection}
        activeRelations={activeRelations}
        onClose={() => setDrawerSelection(null)}
      />
    </div>
  );
};
