import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ENTITIES,
  EPISTEMIC_MODULE_IDS,
  ONTIC_MODULE_IDS,
  STANDARD_META,
  STANDARD_SVG_MARKERS,
  getModuleBlankZone,
  getModuleSlotEntities,
  type AtlasStandardEntity,
  type AtlasStandardRelation,
} from '../../panorama/ontologyAtlasV1Model';
import {
  ATLAS_V1_MODULE_MAP,
  type AtlasModuleId,
  type PanoramaStandardMode,
} from '../../types/atlasV1';
import type { PanoramaDrawerSelection } from './PanoramaStandardDrawer';

interface PanoramaNarrowInlineFocusProps {
  standardMode: Exclude<PanoramaStandardMode, 'pure'>;
  activeRelations: AtlasStandardRelation[];
  highlightModuleId?: AtlasModuleId | null;
  onOpenDrawer: (selection: PanoramaDrawerSelection) => void;
}

interface FocusEdge {
  key: string;
  rel: AtlasStandardRelation;
  d: string;
  lx: number;
  ly: number;
  pillWidth: number;
}

function makeRoundedBusPath(
  x1: number,
  y1: number,
  x2: number,
  y2: number,
  laneX: number,
): string {
  const r = Math.min(
    6,
    Math.abs(laneX - x1) / 2,
    Math.abs(laneX - x2) / 2,
    Math.abs(y2 - y1) / 2,
  );
  const dirX1 = laneX >= x1 ? 1 : -1;
  const dirY = y2 >= y1 ? 1 : -1;
  const dirX2 = x2 >= laneX ? 1 : -1;
  if (r < 2) {
    return `M ${x1} ${y1} L ${laneX} ${y1} L ${laneX} ${y2} L ${x2} ${y2}`;
  }
  return [
    `M ${x1} ${y1}`,
    `L ${laneX - dirX1 * r} ${y1}`,
    `Q ${laneX} ${y1}, ${laneX} ${y1 + dirY * r}`,
    `L ${laneX} ${y2 - dirY * r}`,
    `Q ${laneX} ${y2}, ${laneX + dirX2 * r} ${y2}`,
    `L ${x2} ${y2}`,
  ].join(' ');
}

export const PanoramaNarrowInlineFocus: React.FC<PanoramaNarrowInlineFocusProps> = ({
  standardMode,
  activeRelations,
  highlightModuleId = null,
  onOpenDrawer,
}) => {
  const [pinnedEntityId, setPinnedEntityId] = useState<string | null>(null);
  const [hoveredEntityId, setHoveredEntityId] = useState<string | null>(null);
  const [stageSize, setStageSize] = useState<{ width: number; height: number }>({
    width: 0,
    height: 0,
  });
  const [focusEdges, setFocusEdges] = useState<FocusEdge[]>([]);

  const canvasRef = useRef<HTMLDivElement | null>(null);
  const activeFocusId = pinnedEntityId ?? hoveredEntityId;

  useEffect(() => {
    setPinnedEntityId(null);
    setHoveredEntityId(null);
  }, [standardMode]);

  const relationsByEntity = useMemo(() => {
    const map = new Map<
      string,
      Array<{ rel: AtlasStandardRelation; dir: 'out' | 'in'; partner: AtlasStandardEntity }>
    >();
    for (const rel of activeRelations) {
      const src = ENTITIES[rel.from];
      const dst = ENTITIES[rel.to];
      if (!src || !dst) continue;
      const outList = map.get(rel.from) ?? [];
      outList.push({ rel, dir: 'out', partner: dst });
      map.set(rel.from, outList);

      const inList = map.get(rel.to) ?? [];
      inList.push({ rel, dir: 'in', partner: src });
      map.set(rel.to, inList);
    }
    return map;
  }, [activeRelations]);

  const connectedIds = useMemo(() => {
    const set = new Set<string>();
    if (!activeFocusId) return set;
    set.add(activeFocusId);
    for (const rel of activeRelations) {
      if (rel.from === activeFocusId) set.add(rel.to);
      if (rel.to === activeFocusId) set.add(rel.from);
    }
    return set;
  }, [activeFocusId, activeRelations]);

  const recomputeFocusEdges = useCallback(() => {
    const canvasEl = canvasRef.current;
    if (!canvasEl) return;
    const rootRect = canvasEl.getBoundingClientRect();
    if (rootRect.width <= 0 || rootRect.height <= 0) return;
    setStageSize({ width: rootRect.width, height: rootRect.height });

    if (!activeFocusId) {
      setFocusEdges([]);
      return;
    }

    const focusRels = activeRelations.filter(
      (r) => r.from === activeFocusId || r.to === activeFocusId,
    );
    if (focusRels.length === 0) {
      setFocusEdges([]);
      return;
    }

    const obs = Array.from(
      canvasEl.querySelectorAll(
        '[data-std-entity], .pano-blank-zone, .pano-module-head, .pano-band-head, .pano-ortho-pill',
      ),
    ).map((el) => {
      const r = el.getBoundingClientRect();
      return {
        left: r.left - rootRect.left - 3,
        right: r.right - rootRect.left + 3,
        top: r.top - rootRect.top - 3,
        bottom: r.bottom - rootRect.top + 3,
      };
    });
    const placedPills: typeof obs = [];
    const hitsAny = (
      b: { left: number; right: number; top: number; bottom: number },
      arr: typeof obs,
    ) =>
      arr.some(
        (o) => b.left < o.right && b.right > o.left && b.top < o.bottom && b.bottom > o.top,
      );

    const edges: FocusEdge[] = [];
    const leftCount = { n: 0 };
    const rightCount = { n: 0 };
    const modBoxSample = canvasEl.querySelector('.pano-module-box');
    const modRect = modBoxSample ? modBoxSample.getBoundingClientRect() : null;
    const modLeft = modRect ? modRect.left - rootRect.left : 22;
    const modRight = modRect ? modRect.right - rootRect.left : rootRect.width - 22;

    focusRels.forEach((rel, idx) => {
      const fromEl = canvasEl.querySelector(`[data-std-entity="${rel.from}"]`);
      const toEl = canvasEl.querySelector(`[data-std-entity="${rel.to}"]`);
      if (!fromEl || !toEl) return;
      const rf = fromEl.getBoundingClientRect();
      const rt = toEl.getBoundingClientRect();
      const a = {
        left: rf.left - rootRect.left,
        right: rf.right - rootRect.left,
        top: rf.top - rootRect.top,
        bottom: rf.bottom - rootRect.top,
        cy: rf.top - rootRect.top + rf.height / 2,
      };
      const b = {
        left: rt.left - rootRect.left,
        right: rt.right - rootRect.left,
        top: rt.top - rootRect.top,
        bottom: rt.bottom - rootRect.top,
        cy: rt.top - rootRect.top + rt.height / 2,
      };

      const isLeft = idx % 2 === 0;
      const laneIdx = isLeft ? leftCount.n++ : rightCount.n++;
      const step = 7;
      const baseLeft = Math.max(4, modLeft - 6);
      const baseRight = Math.min(rootRect.width - 4, modRight + 6);
      const laneX = isLeft
        ? Math.max(4, baseLeft - laneIdx * step)
        : Math.min(rootRect.width - 4, baseRight + laneIdx * step);
      const yOff = ((laneIdx % 3) - 1) * 8;
      const x1 = isLeft ? a.left - 1 : a.right + 1;
      const x2 = isLeft ? b.left - 2 : b.right + 2;
      const y1 = a.cy + yOff;
      const y2 = b.cy - yOff;
      const d = makeRoundedBusPath(x1, y1, x2, y2, laneX);

      const pillWidth = Math.max(rel.label.length * 5.6 + 14, 54);
      const pillH = 16;
      const targetRef = rel.from === activeFocusId ? b : a;
      const anchorY = [targetRef.top - 14, targetRef.bottom + 14, (y1 + y2) / 2];
      let chosen = { x: rootRect.width / 2, y: targetRef.top - 14 };
      outer: for (const ay of anchorY) {
        for (const ox of [0, -50, 50, -90, 90]) {
          for (const dy of [0, -18, 18, -36, 36]) {
            const cx = Math.min(
              Math.max(rootRect.width / 2 + ox, pillWidth / 2 + 4),
              rootRect.width - pillWidth / 2 - 4,
            );
            const cy = Math.min(
              Math.max(ay + dy, pillH / 2 + 4),
              rootRect.height - pillH / 2 - 4,
            );
            const box = {
              left: cx - pillWidth / 2,
              right: cx + pillWidth / 2,
              top: cy - pillH / 2,
              bottom: cy + pillH / 2,
            };
            if (!hitsAny(box, obs) && !hitsAny(box, placedPills)) {
              chosen = { x: cx, y: cy };
              placedPills.push({
                left: box.left - 2,
                right: box.right + 2,
                top: box.top - 2,
                bottom: box.bottom + 2,
              });
              break outer;
            }
          }
        }
      }

      edges.push({
        key: `${rel.from}-${rel.label}-${rel.to}-${idx}`,
        rel,
        d,
        lx: chosen.x,
        ly: chosen.y,
        pillWidth,
      });
    });

    setFocusEdges(edges);
  }, [activeFocusId, activeRelations]);

  useEffect(() => {
    const raf = requestAnimationFrame(recomputeFocusEdges);
    const canvasEl = canvasRef.current;
    if (!canvasEl) return () => cancelAnimationFrame(raf);
    const ro = new ResizeObserver(() => requestAnimationFrame(recomputeFocusEdges));
    ro.observe(canvasEl);
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
    };
  }, [recomputeFocusEdges]);

  const jumpToEntity = (entityId: string) => {
    setPinnedEntityId(entityId);
    const el = canvasRef.current?.querySelector(`[data-std-entity="${entityId}"]`);
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  };

  const renderEntityCard = (entity: AtlasStandardEntity) => {
    const stdMeta = STANDARD_META[entity.std];
    const items = relationsByEntity.get(entity.id) ?? [];
    const isFocused = activeFocusId === entity.id;
    const isConnected = Boolean(activeFocusId && connectedIds.has(entity.id));
    const isDimmed = Boolean(activeFocusId && !connectedIds.has(entity.id));

    return (
      <div
        key={entity.id}
        data-std-entity={entity.id}
        data-testid={`panorama-std-entity-${entity.id}`}
        className={`pano-narrow-card${
          isFocused ? ' is-focused' : isConnected ? ' is-connected' : ''
        }${isDimmed ? ' is-dimmed' : ''}`}
        style={{ borderLeftColor: stdMeta.colorVar }}
        onMouseEnter={() => {
          if (!pinnedEntityId) setHoveredEntityId(entity.id);
        }}
        onMouseLeave={() => setHoveredEntityId(null)}
        onClick={() => setPinnedEntityId((prev) => (prev === entity.id ? null : entity.id))}
        role="button"
        tabIndex={0}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            setPinnedEntityId((prev) => (prev === entity.id ? null : entity.id));
          }
        }}
      >
        <div className="pano-narrow-card-head">
          <div className="pano-narrow-card-identity">
            <span
              className="pano-entity-dot"
              style={{ backgroundColor: stdMeta.colorVar }}
              aria-hidden="true"
            />
            <div className="pano-entity-text">
              <span className="pano-entity-title">{entity.title}</span>
              <span className="pano-entity-curie">{entity.curie}</span>
            </div>
          </div>
          <button
            type="button"
            className="pano-narrow-detail-btn"
            data-testid={`pano-narrow-detail-${entity.id}`}
            onClick={(e) => {
              e.stopPropagation();
              onOpenDrawer({ kind: 'entity', entity });
            }}
          >
            详情
          </button>
        </div>

        {items.length > 0 && (
          <div className="pano-narrow-chips" aria-label={`${entity.title} 标准关系芯片`}>
            {items.map((item) => (
              <button
                key={`${item.dir}-${item.rel.label}-${item.partner.id}`}
                type="button"
                className="pano-narrow-chip"
                data-testid={`pano-narrow-chip-${entity.id}-${item.partner.id}`}
                style={{
                  borderColor: STANDARD_META[item.rel.stdKey].borderVar,
                  color: item.rel.colorVar,
                }}
                onClick={(e) => {
                  e.stopPropagation();
                  jumpToEntity(item.partner.id);
                }}
                title={`定位到 ${item.partner.title} (${item.partner.curie})`}
              >
                <span className="pano-narrow-chip-dir">{item.dir === 'out' ? '→' : '←'}</span>
                <span className="pano-narrow-chip-pred">{item.rel.label}</span>
                <span aria-hidden="true">·</span>
                <span className="pano-narrow-chip-target">
                  {item.partner.title} [{item.partner.moduleId}]
                </span>
              </button>
            ))}
          </div>
        )}
      </div>
    );
  };

  const renderModuleBox = (moduleId: AtlasModuleId) => {
    const meta = ATLAS_V1_MODULE_MAP[moduleId];
    const isOntic = meta.domain === 'ontic';
    const entities = getModuleSlotEntities(moduleId, standardMode);
    const blankZone = getModuleBlankZone(moduleId);

    return (
      <div
        key={moduleId}
        className={`pano-module-box ${isOntic ? 'is-ontic' : 'is-epistemic'}${
          highlightModuleId === moduleId ? ' is-highlighted' : ''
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
            <div className="pano-narrow-module-meta">
              {moduleId === 'M8' && <span className="pano-reuse-badge">基本完全复用</span>}
              <span className="pano-module-en">{meta.en}</span>
            </div>
          </div>
        </div>

        <div className="pano-std-module-body">
          {entities.length > 0 && (
            <div className="pano-narrow-entity-list">{entities.map(renderEntityCard)}</div>
          )}
          {blankZone && (
            <button
              type="button"
              data-blank={blankZone.id}
              data-testid={`panorama-std-blank-${moduleId}`}
              className={`pano-blank-zone${blankZone.isFullBlank ? ' is-full-blank' : ''}${
                activeFocusId ? ' is-dimmed' : ''
              }`}
              onClick={() => onOpenDrawer({ kind: 'blank', blank: blankZone })}
            >
              <span className="pano-blank-zone-title">{blankZone.slotTitle}</span>
              <span className="pano-blank-zone-sub">{blankZone.slotSubtitle}</span>
            </button>
          )}
        </div>
      </div>
    );
  };

  const focusedEntity = activeFocusId
    ? ENTITIES[activeFocusId as keyof typeof ENTITIES]
    : null;
  const svgW = Math.max(1, stageSize.width);
  const svgH = Math.max(1, stageSize.height);

  return (
    <div
      ref={canvasRef}
      className="pano-canvas-shell pano-narrow-canvas"
      data-mode={standardMode}
      data-testid="panorama-narrow-inline-stage"
    >
      <svg
        className="pano-connections-svg"
        width={svgW}
        height={svgH}
        viewBox={`0 0 ${svgW} ${svgH}`}
        aria-hidden="true"
        data-testid="panorama-std-svg"
      >
        <defs>
          {STANDARD_SVG_MARKERS.map((mk) => (
            <marker
              key={mk.id}
              id={`narrow-${mk.id}`}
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
        {focusEdges.map((edge) => (
          <g key={edge.key} data-testid="pano-narrow-focus-edge">
            <path
              d={edge.d}
              fill="none"
              stroke={edge.rel.colorVar}
              strokeWidth={1.8}
              strokeOpacity={0.92}
              markerEnd={`url(#narrow-${edge.rel.markerId})`}
              className="pano-conn-path is-highlighted"
            />
            <g className="pano-conn-label">
              <rect
                x={edge.lx - edge.pillWidth / 2}
                y={edge.ly - 8}
                width={edge.pillWidth}
                height={16}
                rx={8}
                fill="var(--bg-panel)"
                fillOpacity={0.96}
                stroke={edge.rel.colorVar}
                strokeWidth={1}
              />
              <text
                x={edge.lx}
                y={edge.ly + 3.2}
                textAnchor="middle"
                fill={edge.rel.colorVar}
                fontSize="9"
                fontWeight="600"
                fontFamily="var(--font-mono)"
              >
                {edge.rel.label}
              </text>
            </g>
          </g>
        ))}
      </svg>

      <div className="pano-narrow-focus-banner" data-testid="pano-narrow-focus-banner">
        {focusedEntity ? (
          <>
            <span className="pano-narrow-focus-text">
              当前聚焦：<strong>{focusedEntity.title}</strong>（{focusEdges.length} 条 1-hop 关系）
            </span>
            <div className="pano-narrow-focus-actions">
              <button
                type="button"
                onClick={() => onOpenDrawer({ kind: 'entity', entity: focusedEntity })}
              >
                打开定义
              </button>
              <button
                type="button"
                data-testid="pano-narrow-clear-focus"
                onClick={() => {
                  setPinnedEntityId(null);
                  setHoveredEntityId(null);
                }}
              >
                清除聚焦
              </button>
            </div>
          </>
        ) : (
          <span className="pano-narrow-focus-hint">
            点击任意标准卡片或内联关系芯片，可按需聚焦 1-hop 标准关系连线；点击「详情」查看定义。
          </span>
        )}
      </div>

      <div className="pano-band-head">
        <h2 className="pano-band-title is-ontic">客观本体域 · OnticDomain (C-PSPP)</h2>
        <span className="pano-band-meta">内联关系芯片 · 按需聚焦</span>
      </div>
      <section className="pano-narrow-single-col">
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
        <h2 className="pano-band-title is-epistemic">认知观测域 · EpistemicDomain</h2>
        <span className="pano-band-meta">
          {standardMode === 'sosa'
            ? '当前主干：W3C SOSA / SSN 轻量化模型'
            : '当前主干：CHAMEO (EMMO) 细粒度表征模型'}
        </span>
      </div>
      <section className="pano-narrow-single-col">
        {EPISTEMIC_MODULE_IDS.map(renderModuleBox)}
      </section>
    </div>
  );
};
