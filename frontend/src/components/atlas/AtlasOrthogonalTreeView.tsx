import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ChromeIconButton,
  FitCanvasIcon,
  ZoomInIcon,
  ZoomOutIcon,
} from '../common/ChromeIconButtons';
import type { PatchEntry } from '../../types/ontology';
import { stripModulePrefix } from '../termHelpers';
import {
  layoutOrthogonalTreeCards,
  type YongxinOntologyIndex,
} from '../atlasG6GraphBuilder';
import {
  useOrthoViewportPanZoom,
  type OrthoFocusAnchor,
} from './useOrthoViewportPanZoom';

interface AtlasOrthogonalTreeViewProps {
  index: YongxinOntologyIndex;
  activeEntityCode: string | null;
  activeAttributeCode: string | null;
  focusedTreeRootCode?: string | null;
  onFocusTreeRootChange?: (code: string | null) => void;
  filteredEntityCodeSet: ReadonlySet<string> | null;
  hasActiveFilter: boolean;
  diffOpByCode: ReadonlyMap<string, PatchEntry['op']>;
  onSelectCode: (code: string) => void;
  onClearSelection?: () => void;
  isFullscreen?: boolean;
}

const DIFF_TAG_LABELS: Record<PatchEntry['op'], string> = {
  add: '+新增',
  modify: '~修改',
  deprecate: '-废弃',
  delete: '-删除',
};

const STAGE_PAD = 24;
const READABLE_MIN_ZOOM = 0.72;

export const AtlasOrthogonalTreeView: React.FC<AtlasOrthogonalTreeViewProps> = ({
  index,
  activeEntityCode,
  activeAttributeCode,
  focusedTreeRootCode = null,
  onFocusTreeRootChange,
  filteredEntityCodeSet,
  hasActiveFilter,
  diffOpByCode,
  onSelectCode,
  onClearSelection,
  isFullscreen = false,
}) => {
  const [showAttributes, setShowAttributes] = useState(true);
  const [includeInherited, setIncludeInherited] = useState(true);
  const [collapsedSet, setCollapsedSet] = useState<Set<string>>(() => new Set());
  const [cameraMode, setCameraMode] = useState<'fit-all' | 'readable'>('readable');
  const viewportRef = useRef<HTMLDivElement | null>(null);
  const lastTopologyKeyRef = useRef<string>('');

  const {
    camera,
    isDragging,
    fitBounds,
    zoomStep,
    zoomAtCenter,
    handlePointerDown,
    handlePointerMove,
    handlePointerUp,
    handlePointerCancel,
    wasRecentDrag,
  } = useOrthoViewportPanZoom(viewportRef);

  const validFocusedRoot =
    focusedTreeRootCode && index.entityByCode.has(focusedTreeRootCode)
      ? focusedTreeRootCode
      : null;

  // When entering a focused entity lineage (OW-48), open its direct children cleanly
  // while keeping grandchildren that have their own children collapsed by default.
  useEffect(() => {
    if (!validFocusedRoot) return;
    const directKids = index.childrenByCode.get(validFocusedRoot) ?? [];
    const next = new Set<string>();
    for (const kid of directKids) {
      if ((index.childrenByCode.get(kid)?.length ?? 0) > 0) {
        next.add(kid);
      }
    }
    setCollapsedSet(next);
    setCameraMode('readable');
  }, [index, validFocusedRoot]);

  // Reset collapse state when leaving focused lineage back to full tree
  useEffect(() => {
    if (validFocusedRoot) return;
    const next = new Set<string>();
    for (const e of index.entities) {
      const anc = index.ancestorsByCode.get(e.code) ?? [];
      if (anc.length >= 1 && (index.childrenByCode.get(e.code)?.length ?? 0) > 0) {
        next.add(e.code);
      }
    }
    setCollapsedSet(next);
  }, [index, validFocusedRoot]);

  const { rootCodes, allowedSet } = useMemo(() => {
    if (validFocusedRoot) {
      const allowed = new Set<string>([validFocusedRoot]);
      const addSubtree = (code: string, seen: Set<string>) => {
        for (const kid of index.childrenByCode.get(code) ?? []) {
          if (seen.has(kid)) continue;
          seen.add(kid);
          allowed.add(kid);
          addSubtree(kid, seen);
        }
      };
      addSubtree(validFocusedRoot, new Set([validFocusedRoot]));
      return { rootCodes: [validFocusedRoot], allowedSet: allowed };
    }

    if (filteredEntityCodeSet) {
      const withAncestors = new Set<string>();
      for (const code of filteredEntityCodeSet) {
        if (!index.entityByCode.has(code)) continue;
        withAncestors.add(code);
        for (const anc of index.ancestorsByCode.get(code) ?? []) {
          withAncestors.add(anc);
        }
      }
      const roots = index.roots.filter((r) => withAncestors.has(r));
      return { rootCodes: roots, allowedSet: withAncestors };
    }

    return { rootCodes: index.roots, allowedSet: null };
  }, [filteredEntityCodeSet, index, validFocusedRoot]);

  const layout = useMemo(
    () =>
      layoutOrthogonalTreeCards({
        index,
        rootCodes,
        allowedSet,
        collapsedSet,
        showAttributes,
        includeInheritedAttributes: includeInherited,
      }),
    [allowedSet, collapsedSet, includeInherited, index, rootCodes, showAttributes],
  );

  const tightBounds = useMemo(() => {
    if (layout.cards.length === 0) {
      return { minX: 0, minY: 0, width: 320, height: 200 };
    }
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (const card of layout.cards) {
      if (card.x < minX) minX = card.x;
      if (card.y < minY) minY = card.y;
      if (card.x + card.width > maxX) maxX = card.x + card.width;
      if (card.y + card.height > maxY) maxY = card.y + card.height;
    }
    return {
      minX,
      minY,
      width: Math.max(160, Math.ceil(maxX - minX) + STAGE_PAD * 2),
      height: Math.max(120, Math.ceil(maxY - minY) + STAGE_PAD * 2),
    };
  }, [layout.cards]);

  const offsetX = STAGE_PAD - tightBounds.minX;
  const offsetY = STAGE_PAD - tightBounds.minY;

  const focusAnchor = useMemo<OrthoFocusAnchor | null>(() => {
    const targetCode = validFocusedRoot || activeEntityCode || layout.cards[0]?.code || null;
    if (!targetCode) return null;
    const card = layout.cards.find((c) => c.code === targetCode) ?? layout.cards[0];
    if (!card) return null;
    return {
      x: card.x + offsetX,
      y: card.y + offsetY,
      width: card.width,
      height: card.height,
    };
  }, [activeEntityCode, layout.cards, offsetX, offsetY, validFocusedRoot]);

  const applyCameraFraming = useCallback(
    (mode: 'fit-all' | 'readable') => {
      if (layout.cards.length === 0) return;
      if (mode === 'fit-all') {
        fitBounds(tightBounds, { minZoom: 0.2, maxZoom: 1.0, focusAnchor: null });
      } else {
        fitBounds(tightBounds, {
          minZoom: READABLE_MIN_ZOOM,
          maxZoom: 1.0,
          focusAnchor,
        });
      }
    },
    [fitBounds, focusAnchor, layout.cards.length, tightBounds],
  );

  // Auto-frame when topology, focused root, expand-all mode, or fullscreen changes
  const topologyKey = `${validFocusedRoot ?? 'ALL'}::${layout.cards.length}::${rootCodes.join(',')}::${cameraMode}::${isFullscreen ? 'fs' : 'norm'}`;
  useEffect(() => {
    if (lastTopologyKeyRef.current === topologyKey) return;
    lastTopologyKeyRef.current = topologyKey;
    const rafId = window.requestAnimationFrame(() => {
      applyCameraFraming(cameraMode);
    });
    return () => window.cancelAnimationFrame(rafId);
  }, [applyCameraFraming, cameraMode, topologyKey]);

  // Re-frame on viewport resize (fullscreen enter/exit, inspector toggle)
  useEffect(() => {
    const host = viewportRef.current;
    if (!host) return undefined;
    let lastW = Math.round(host.clientWidth);
    let lastH = Math.round(host.clientHeight);
    let timer: number | null = null;
    const ro = new ResizeObserver((entries) => {
      const rect = entries[0]?.contentRect;
      if (!rect) return;
      const nw = Math.round(rect.width);
      const nh = Math.round(rect.height);
      if (nw <= 0 || nh <= 0) return;
      if (Math.abs(nw - lastW) < 4 && Math.abs(nh - lastH) < 4) return;
      lastW = nw;
      lastH = nh;
      if (timer !== null) window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        timer = null;
        applyCameraFraming(cameraMode);
      }, 50);
    });
    ro.observe(host);
    return () => {
      if (timer !== null) window.clearTimeout(timer);
      ro.disconnect();
    };
  }, [applyCameraFraming, cameraMode]);

  const toggleCardCollapse = (code: string, ev: React.MouseEvent) => {
    ev.stopPropagation();
    setCollapsedSet((prev) => {
      const next = new Set(prev);
      if (next.has(code)) next.delete(code);
      else next.add(code);
      return next;
    });
  };

  const handleStageBlankClick = (ev: React.MouseEvent<HTMLDivElement>) => {
    if (wasRecentDrag()) return;
    const target = ev.target as HTMLElement | null;
    if (!target) return;
    if (target.closest('.atlas-tree-card')) return;
    onClearSelection?.();
  };

  const handleExpandAllDescendants = () => {
    setCollapsedSet(new Set());
    setCameraMode('readable');
    lastTopologyKeyRef.current = '';
    window.requestAnimationFrame(() => {
      applyCameraFraming('readable');
    });
  };

  const handleFitAllCanvas = () => {
    setCameraMode('fit-all');
    fitBounds(tightBounds, { minZoom: 0.2, maxZoom: 1.0, focusAnchor: null });
  };

  const handleDrillIntoEntity = (code: string, ev?: React.MouseEvent) => {
    if (ev) ev.stopPropagation();
    onSelectCode(code);
    onFocusTreeRootChange?.(code);
  };

  const handleExitFocus = () => {
    onFocusTreeRootChange?.(null);
    setCameraMode('readable');
  };

  const ancestorBreadcrumb = useMemo(() => {
    if (!validFocusedRoot) return [];
    const chain = [...(index.ancestorsByCode.get(validFocusedRoot) ?? [])].reverse();
    return chain
      .map((code) => ({
        code,
        name: index.entityByCode.get(code)?.name ?? code,
      }))
      .filter((item) => Boolean(item.name));
  }, [index.ancestorsByCode, index.entityByCode, validFocusedRoot]);

  const focusedRootEntity = validFocusedRoot
    ? index.entityByCode.get(validFocusedRoot) ?? null
    : null;

  return (
    <div className="atlas-ortho-section" data-testid="atlas-orthogonal-tree-view">
      <div className="atlas-lens-subbar">
        {validFocusedRoot ? (
          <button
            type="button"
            data-testid="btn-tree-focus-toggle"
            className="atlas-sub-btn is-active"
            aria-pressed="true"
            onClick={handleExitFocus}
            title="退出单谱系聚焦，返回全部继承谱系"
          >
            ← 返回全部谱系
          </button>
        ) : (
          <button
            type="button"
            data-testid="btn-tree-focus-toggle"
            className="atlas-sub-btn"
            aria-pressed="false"
            disabled={!activeEntityCode || !index.entityByCode.has(activeEntityCode)}
            onClick={() => {
              if (activeEntityCode && index.entityByCode.has(activeEntityCode)) {
                onFocusTreeRootChange?.(activeEntityCode);
              }
            }}
            title={
              hasActiveFilter
                ? '点击切入当前选中实体的独立谱系（也可直接点击左侧实体类型切入）'
                : '切入当前选中实体的独立继承谱系'
            }
          >
            切入选中谱系
          </button>
        )}

        <button
          type="button"
          data-testid="btn-tree-expand-all"
          className="atlas-sub-btn"
          onClick={handleExpandAllDescendants}
        >
          展开全部后代
        </button>

        <label className="atlas-inline-check">
          <input
            type="checkbox"
            data-testid="toggle-tree-show-attrs"
            checked={showAttributes}
            onChange={(e) => setShowAttributes(e.target.checked)}
          />
          <span>显示属性</span>
        </label>

        <label className="atlas-inline-check">
          <input
            type="checkbox"
            data-testid="toggle-tree-inherited-attrs"
            checked={includeInherited}
            disabled={!showAttributes}
            onChange={(e) => setIncludeInherited(e.target.checked)}
          />
          <span>含继承属性</span>
        </label>

        <div className="chrome-zoom-group" aria-label="卡片树缩放与复位">
          <ChromeIconButton
            size="sm"
            label="缩小卡片树"
            icon={<ZoomOutIcon size={14} />}
            onClick={() => zoomStep(-0.15)}
          />
          <button
            type="button"
            className="chrome-zoom-pct"
            data-testid="btn-tree-zoom-pct"
            onClick={() => zoomAtCenter(1)}
            title="重置缩放为 100%"
          >
            {Math.round(camera.zoom * 100)}%
          </button>
          <ChromeIconButton
            size="sm"
            label="放大卡片树"
            icon={<ZoomInIcon size={14} />}
            onClick={() => zoomStep(0.15)}
          />
          <span className="chrome-toolbar-divider" aria-hidden="true" />
          <ChromeIconButton
            size="sm"
            data-testid="btn-atlas-fit-view"
            label="复位视图与布局"
            title="复位视图并居中适配全部可见谱系"
            icon={<FitCanvasIcon size={15} />}
            onClick={handleFitAllCanvas}
          />
        </div>
      </div>

      {validFocusedRoot && focusedRootEntity && (
        <nav
          className="atlas-tree-breadcrumb"
          data-testid="tree-focus-breadcrumb"
          aria-label="当前聚焦谱系路径"
        >
          <button
            type="button"
            className="atlas-tree-crumb-back"
            data-testid="btn-tree-exit-focus"
            onClick={handleExitFocus}
          >
            ← 返回全部谱系
          </button>
          <span className="atlas-tree-crumb-sep" aria-hidden="true">/</span>
          {ancestorBreadcrumb.map((anc) => (
            <React.Fragment key={anc.code}>
              <button
                type="button"
                className="atlas-tree-crumb-btn"
                data-testid={`tree-crumb-${anc.code}`}
                onClick={() => handleDrillIntoEntity(anc.code)}
              >
                {anc.name}
              </button>
              <span className="atlas-tree-crumb-sep" aria-hidden="true">›</span>
            </React.Fragment>
          ))}
          <span
            className="atlas-tree-crumb-current"
            data-testid="tree-crumb-current"
          >
            {focusedRootEntity.name}
          </span>
        </nav>
      )}

      <div
        ref={viewportRef}
        className={`atlas-dot-paper-stage atlas-ortho-scroll atlas-ortho-viewport${
          isDragging ? ' is-dragging' : ''
        }`}
        data-testid="atlas-ortho-viewport"
        data-focused-root={validFocusedRoot ?? ''}
        data-zoom={String(camera.zoom)}
        data-pan-x={String(Math.round(camera.panX))}
        data-pan-y={String(Math.round(camera.panY))}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerCancel}
        onClick={handleStageBlankClick}
      >
        {layout.cards.length === 0 ? (
          <div className="atlas-stage-empty">当前筛选条件下暂无匹配的实体谱系</div>
        ) : (
          <div
            className="atlas-ortho-world"
            style={{
              width: tightBounds.width,
              height: tightBounds.height,
              transform: `translate3d(${camera.panX}px, ${camera.panY}px, 0) scale(${camera.zoom})`,
              transformOrigin: '0 0',
            }}
          >
            <svg
              className="atlas-ortho-svg"
              width={tightBounds.width}
              height={tightBounds.height}
            >
              <defs>
                <marker
                  id="atlas-ortho-arrow"
                  markerWidth="8"
                  markerHeight="8"
                  refX="6"
                  refY="4"
                  orient="auto"
                >
                  <path d="M0,1 L7,4 L0,7 Z" fill="var(--graph-edge)" />
                </marker>
              </defs>
              <g transform={`translate(${offsetX}, ${offsetY})`}>
                {layout.edges.map((edge) => (
                  <path
                    key={edge.key}
                    d={edge.pathD}
                    fill="none"
                    stroke="var(--graph-edge)"
                    strokeWidth={1.65}
                    markerEnd="url(#atlas-ortho-arrow)"
                  />
                ))}
              </g>
            </svg>

            {layout.cards.map((card) => {
              const isSelected = Boolean(activeEntityCode && card.code === activeEntityCode);
              const isFocusedRootCard = validFocusedRoot === card.code;
              const diffOp = diffOpByCode.get(card.code);
              const shownAttrs = card.attrs.slice(0, 7);
              const extraCount = Math.max(0, card.attrs.length - shownAttrs.length);

              const diffClass =
                diffOp === 'delete'
                  ? 'is-diff-deprecate'
                  : diffOp
                    ? `is-diff-${diffOp}`
                    : '';

              return (
                <article
                  key={card.code}
                  data-testid={`tree-card-${card.code}`}
                  className={[
                    'atlas-tree-card',
                    isSelected ? 'is-selected' : '',
                    diffClass,
                  ]
                    .filter(Boolean)
                    .join(' ')}
                  style={{
                    left: card.x + offsetX,
                    top: card.y + offsetY,
                    width: card.width,
                  }}
                  onClick={(ev) => {
                    ev.stopPropagation();
                    if (wasRecentDrag()) return;
                    onSelectCode(card.code);
                  }}
                  onDoubleClick={(ev) => {
                    ev.stopPropagation();
                    if (card.hasChildren || !isFocusedRootCard) {
                      handleDrillIntoEntity(card.code);
                    }
                  }}
                >
                  <div className="atlas-tree-card-head">
                    <div className="atlas-tree-card-title-row">
                      <span className="atlas-tree-card-title">{card.entity.name}</span>
                      {diffOp ? (
                        <span
                          className={`atlas-tree-diff-pill is-${diffOp === 'delete' ? 'deprecate' : diffOp}`}
                        >
                          {DIFF_TAG_LABELS[diffOp]}
                        </span>
                      ) : (
                        card.entity.module && (
                          <span className="atlas-tree-card-mod">
                            {stripModulePrefix(card.entity.module) || card.entity.module}
                          </span>
                        )
                      )}
                    </div>
                    <div className="atlas-tree-card-code-row">
                      <span className="atlas-tree-card-code">{card.code}</span>
                      {!isFocusedRootCard && onFocusTreeRootChange && (
                        <button
                          type="button"
                          className="atlas-tree-drill-btn"
                          data-testid={`btn-drill-lineage-${card.code}`}
                          title="单独切入并放大该实体谱系"
                          onClick={(ev) => handleDrillIntoEntity(card.code, ev)}
                        >
                          切入谱系
                        </button>
                      )}
                    </div>
                  </div>

                  {showAttributes && (
                    <div className="atlas-tree-card-body">
                      {shownAttrs.length === 0 ? (
                        <div className="atlas-tree-attr-empty">未声明数据属性</div>
                      ) : (
                        shownAttrs.map((attr) => {
                          const isAttrActive = attr.code === activeAttributeCode;
                          return (
                            <button
                              key={`${card.code}-${attr.code}`}
                              type="button"
                              className={[
                                'atlas-tree-attr-row',
                                attr.inherited ? 'is-inherited' : '',
                                isAttrActive ? 'is-active-attr' : '',
                              ]
                                .filter(Boolean)
                                .join(' ')}
                              aria-pressed={isAttrActive}
                              onClick={(ev) => {
                                ev.stopPropagation();
                                onSelectCode(attr.code);
                              }}
                              title={`${attr.name} (${attr.valueType}${attr.unit ? ` · ${attr.unit}` : ''}) — ${attr.inherited ? `继承自 ${attr.fromEntityName}` : '本类直接定义'}`}
                            >
                              <span className="atlas-tree-attr-name">{attr.name}</span>
                              <span className="atlas-tree-attr-tag">
                                {attr.inherited ? '继承' : '本类'}
                              </span>
                            </button>
                          );
                        })
                      )}
                      {extraCount > 0 && (
                        <div className="atlas-tree-attr-empty">
                          …另有 {extraCount} 项属性（点击看右侧详情）
                        </div>
                      )}
                    </div>
                  )}

                  {card.hasChildren && (
                    <div className="atlas-tree-card-foot">
                      <span className="atlas-tree-foot-meta">
                        {card.isCollapsed
                          ? `已收起 ${card.hiddenDescendantCount} 个子类`
                          : '下属子类已展开'}
                      </span>
                      <button
                        type="button"
                        className="atlas-tree-fold-btn"
                        onClick={(ev) => toggleCardCollapse(card.code, ev)}
                      >
                        {card.isCollapsed
                          ? `+${card.hiddenDescendantCount} 后代`
                          : '收起后代'}
                      </button>
                    </div>
                  )}
                </article>
              );
            })}
          </div>
        )}
      </div>

      <div className="atlas-stage-legend">
        <span>
          <i className="atlas-dot-entity" />
          实体卡片（滚轮/触控板缩放 · 拖拽平移 · 双击或点左侧目录切入谱系）
        </span>
        <span>
          <i className="atlas-dot-attr" />
          本类 / 继承数据属性（点击查看详情）
        </span>
        <span className="atlas-legend-summary">
          当前展示 {layout.cards.length} 张实体卡片 · {layout.edges.length} 条正交继承线
        </span>
      </div>
    </div>
  );
};
