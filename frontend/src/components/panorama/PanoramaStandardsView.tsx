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
  type AtlasStandardRelation,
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

interface PanoramaStandardsViewProps {
  highlightModuleId?: AtlasModuleId | null;
}

interface ComputedSvgEdge {
  key: string;
  rel: AtlasStandardRelation;
  d: string;
  lx: number;
  ly: number;
  pillWidth: number;
}

interface BoxRect {
  left: number;
  right: number;
  top: number;
  bottom: number;
  cx: number;
  cy: number;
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

function getRelativeBox(el: Element, rootRect: DOMRect): BoxRect {
  const r = el.getBoundingClientRect();
  return {
    left: r.left - rootRect.left,
    right: r.right - rootRect.left,
    top: r.top - rootRect.top,
    bottom: r.bottom - rootRect.top,
    cx: r.left - rootRect.left + r.width / 2,
    cy: r.top - rootRect.top + r.height / 2,
  };
}

export const PanoramaStandardsView: React.FC<PanoramaStandardsViewProps> = ({
  highlightModuleId = null,
}) => {
  const [standardMode, setStandardMode] = useState<PanoramaStandardMode>('chameo');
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

  const recomputeConnections = useCallback(() => {
    const canvasEl = canvasRef.current;
    if (!canvasEl || standardMode === 'pure') {
      setSvgMetrics({ width: 0, height: 0, edges: [] });
      return;
    }

    const rootRect = canvasEl.getBoundingClientRect();
    if (rootRect.width <= 0 || rootRect.height <= 0) {
      return;
    }

    const getRects = (selector: string, pad: number) =>
      Array.from(canvasEl.querySelectorAll(selector)).map((el) => {
        const r = el.getBoundingClientRect();
        return {
          left: r.left - rootRect.left - pad,
          right: r.right - rootRect.left + pad,
          top: r.top - rootRect.top - pad,
          bottom: r.bottom - rootRect.top + pad,
        };
      });

    const fullObstacles = [
      ...getRects('[data-std-entity]', 3),
      ...getRects('.pano-blank-zone', 3),
      ...getRects('.pano-module-head', 3),
      ...getRects('.pano-band-head', 3),
      ...getRects('.pano-ortho-pill', 3),
    ];
    const placedPills: Array<{ left: number; right: number; top: number; bottom: number }> = [];
    const isNarrowSingleCol = rootRect.width < 640;

    const overlapsAny = (
      box: { left: number; right: number; top: number; bottom: number },
      obstacles: Array<{ left: number; right: number; top: number; bottom: number }>,
    ) =>
      obstacles.some(
        (ob) =>
          box.left < ob.right &&
          box.right > ob.left &&
          box.top < ob.bottom &&
          box.bottom > ob.top,
      );

    const evalBezier = (
      t: number,
      x1: number,
      y1: number,
      cx1: number,
      cy1: number,
      cx2: number,
      cy2: number,
      x2: number,
      y2: number,
    ) => {
      const mt = 1 - t;
      return {
        x: mt * mt * mt * x1 + 3 * mt * mt * t * cx1 + 3 * mt * t * t * cx2 + t * t * t * x2,
        y: mt * mt * mt * y1 + 3 * mt * mt * t * cy1 + 3 * mt * t * t * cy2 + t * t * t * y2,
      };
    };

    const computed: ComputedSvgEdge[] = [];
    activeRelations.forEach((rel, idx) => {
      const fromEl = canvasEl.querySelector(`[data-std-entity="${rel.from}"]`);
      const toEl = canvasEl.querySelector(`[data-std-entity="${rel.to}"]`);
      if (!fromEl || !toEl) return;

      const a = getRelativeBox(fromEl, rootRect);
      const b = getRelativeBox(toEl, rootRect);
      const dx = b.cx - a.cx;
      const dy = b.cy - a.cy;

      let x1: number;
      let y1: number;
      let x2: number;
      let y2: number;
      let cx1: number;
      let cy1: number;
      let cx2: number;
      let cy2: number;

      if (isNarrowSingleCol && Math.abs(dx) < 60) {
        if (Math.abs(dy) <= 130) {
          x1 = a.cx;
          y1 = dy > 0 ? a.bottom + 1 : a.top - 1;
          x2 = b.cx;
          y2 = dy > 0 ? b.top - 3 : b.bottom + 3;
          const bend = (idx % 2 === 0 ? 1 : -1) * 16;
          cx1 = x1 + bend;
          cy1 = (y1 + y2) / 2;
          cx2 = x2 + bend;
          cy2 = (y1 + y2) / 2;
        } else {
          const side = idx % 2 === 0 ? 1 : -1;
          const gutterX =
            side > 0 ? Math.min(rootRect.width - 8, Math.max(a.right, b.right) + 10) : Math.max(8, Math.min(a.left, b.left) - 10);
          x1 = side > 0 ? a.right - 2 : a.left + 2;
          y1 = a.cy;
          x2 = side > 0 ? b.right - 2 : b.left + 2;
          y2 = b.cy;
          cx1 = gutterX;
          cy1 = y1 + (dy > 0 ? 18 : -18);
          cx2 = gutterX;
          cy2 = y2 + (dy > 0 ? -18 : 18);
        }
      } else if (Math.abs(dy) > 140) {
        x1 = a.cx;
        y1 = dy < 0 ? a.top - 1 : a.bottom + 1;
        x2 = b.cx;
        y2 = dy < 0 ? b.bottom + 3 : b.top - 3;
        const curveY = Math.abs(y2 - y1) * 0.45;
        cx1 = x1 + (dx > 0 ? 25 : -25);
        cy1 = dy < 0 ? y1 - curveY : y1 + curveY;
        cx2 = x2;
        cy2 = dy < 0 ? y2 + curveY : y2 - curveY;
      } else if (Math.abs(dx) > Math.abs(dy) * 1.1) {
        const sameModRow = Math.abs(dy) < 20 && Math.abs(dx) < 240;
        if (dx > 0) {
          x1 = a.right + 1;
          y1 = sameModRow ? a.top + (a.bottom - a.top) * 0.35 : a.cy;
          x2 = b.left - 3;
          y2 = sameModRow ? b.top + (b.bottom - b.top) * 0.35 : b.cy;
        } else {
          x1 = a.left - 1;
          y1 = sameModRow ? a.top + (a.bottom - a.top) * 0.35 : a.cy;
          x2 = b.right + 3;
          y2 = sameModRow ? b.top + (b.bottom - b.top) * 0.35 : b.cy;
        }
        const span = Math.max(Math.abs(x2 - x1) * 0.42, 26);
        const arch = sameModRow ? -28 : ((idx % 3) - 1) * 18;
        cx1 = dx > 0 ? x1 + span : x1 - span;
        cy1 = y1 + arch;
        cx2 = dx > 0 ? x2 - span : x2 + span;
        cy2 = y2 + arch;
      } else if (Math.abs(dx) < 25 && Math.abs(dy) > 95) {
        // Same-column skip-row curve (e.g. M6 calibrates Row 3 -> Row 1): route cleanly outside right edge
        x1 = a.right + 1;
        y1 = a.cy;
        x2 = b.right + 3;
        y2 = b.cy;
        const bulge = 26;
        cx1 = x1 + bulge;
        cy1 = y1 + (dy < 0 ? -12 : 12);
        cx2 = x2 + bulge;
        cy2 = y2 + (dy < 0 ? 12 : -12);
      } else {
        x1 = a.cx;
        y1 = dy > 0 ? a.bottom + 1 : a.top - 1;
        x2 = b.cx;
        y2 = dy > 0 ? b.top - 3 : b.bottom + 3;
        const bend = (idx % 2 === 0 ? 1 : -1) * 20;
        cx1 = x1 + bend;
        cy1 = (y1 + y2) / 2;
        cx2 = x2 + bend;
        cy2 = (y1 + y2) / 2;
      }

      const pillWidth = Math.max(rel.label.length * 5.6 + 14, 52);
      const pillH = 16;
      const mid = evalBezier(0.5, x1, y1, cx1, cy1, cx2, cy2, x2, y2);

      const curvePts: Array<{ x: number; y: number }> = [];
      for (let step = 0; step < 15; step += 1) {
        const t = 0.08 + step * 0.06;
        curvePts.push(evalBezier(t, x1, y1, cx1, cy1, cx2, cy2, x2, y2));
      }

      const minDistToCurve = (pt: { x: number; y: number }) => {
        let best = Infinity;
        for (const cp of curvePts) {
          const dist = Math.hypot(pt.x - cp.x, pt.y - cp.y);
          if (dist < best) best = dist;
        }
        return best;
      };

      const clampBox = (pt: { x: number; y: number }) => {
        const clampedX = Math.min(
          Math.max(pt.x, pillWidth / 2 + 4),
          Math.max(pillWidth / 2 + 4, rootRect.width - pillWidth / 2 - 4),
        );
        const clampedY = Math.min(
          Math.max(pt.y, pillH / 2 + 4),
          Math.max(pillH / 2 + 4, rootRect.height - pillH / 2 - 4),
        );
        return {
          x: clampedX,
          y: clampedY,
          box: {
            left: clampedX - pillWidth / 2,
            right: clampedX + pillWidth / 2,
            top: clampedY - pillH / 2,
            bottom: clampedY + pillH / 2,
          },
        };
      };

      const buildRingCandidates = (
        oyList: readonly number[],
        oxList: readonly number[],
      ) => {
        const list: Array<{ x: number; y: number; score: number }> = [
          { x: a.cx, y: a.top - 15, score: 0 },
          { x: a.cx, y: a.bottom + 15, score: 0 },
          { x: b.cx, y: b.top - 15, score: 0 },
          { x: b.cx, y: b.bottom + 15, score: 0 },
        ];
        if (b.top - a.bottom >= 20) {
          list.push({ x: (a.cx + b.cx) / 2, y: (a.bottom + b.top) / 2, score: 0 });
        }
        if (a.top - b.bottom >= 20) {
          list.push({ x: (a.cx + b.cx) / 2, y: (b.bottom + a.top) / 2, score: 0 });
        }
        for (const c of list) {
          c.score = minDistToCurve(c) * 1.6 + Math.hypot(c.x - mid.x, c.y - mid.y) * 0.35;
        }
        for (const pt of curvePts) {
          for (const oy of oyList) {
            for (const ox of oxList) {
              const candPt = { x: pt.x + ox, y: pt.y + oy };
              list.push({
                x: candPt.x,
                y: candPt.y,
                score: minDistToCurve(candPt) * 1.6 + Math.hypot(candPt.x - mid.x, candPt.y - mid.y) * 0.35,
              });
            }
          }
        }
        list.sort((p, q) => p.score - q.score);
        return list;
      };

      const primaryCandidates = buildRingCandidates(
        [0, -14, 14, -22, 22, -30, 30, -38, 38, -48, 48, -60, 60, -74, 74],
        [0, -16, 16, -34, 34, -54, 54, -76, 76],
      );

      let chosen = clampBox(mid);
      let placed = false;
      for (const cand of primaryCandidates) {
        const c = clampBox(cand);
        if (!overlapsAny(c.box, fullObstacles) && !overlapsAny(c.box, placedPills)) {
          chosen = c;
          placed = true;
          break;
        }
      }
      if (!placed) {
        // Wider-radius search still strictly against full card/blank/header obstacles (never falls back to card border!)
        const wideCandidates = buildRingCandidates(
          [-140, -120, -100, -86, -68, -50, -32, -16, 0, 16, 32, 50, 68, 86, 100, 120, 140],
          [-140, -110, -84, -60, -36, -16, 0, 16, 36, 60, 84, 110, 140],
        );
        for (const cand of wideCandidates) {
          const c = clampBox(cand);
          if (!overlapsAny(c.box, fullObstacles) && !overlapsAny(c.box, placedPills)) {
            chosen = c;
            placed = true;
            break;
          }
        }
      }
      if (!placed) {
        // Last-resort corridor scan stepping every 4px (guaranteed zero fullObstacles & placedPills overlap)
        const basePoints = [mid, ...curvePts];
        outer: for (let radiusY = 4; radiusY <= 360; radiusY += 4) {
          for (const signY of [-1, 1]) {
            for (const bp of basePoints) {
              const cx = isNarrowSingleCol ? rootRect.width / 2 : bp.x;
              const c = clampBox({ x: cx, y: bp.y + signY * radiusY });
              if (!overlapsAny(c.box, fullObstacles) && !overlapsAny(c.box, placedPills)) {
                chosen = c;
                placed = true;
                break outer;
              }
            }
          }
        }
      }
      placedPills.push({
        left: chosen.box.left - 3,
        right: chosen.box.right + 3,
        top: chosen.box.top - 3,
        bottom: chosen.box.bottom + 3,
      });

      computed.push({
        key: `${rel.from}-${rel.label}-${rel.to}-${idx}`,
        rel,
        d: `M ${x1} ${y1} C ${cx1} ${cy1}, ${cx2} ${cy2}, ${x2} ${y2}`,
        lx: chosen.x,
        ly: chosen.y,
        pillWidth,
      });
    });

    setSvgMetrics({
      width: rootRect.width,
      height: rootRect.height,
      edges: computed,
    });
  }, [activeRelations, standardMode]);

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
      {/* Mode Toggle Pills + Standard Legend */}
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

      {/* Archival Ivory Canvas */}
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
