import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ChromeIconButton,
  FitCanvasIcon,
  ZoomInIcon,
  ZoomOutIcon,
} from '../common/ChromeIconButtons';
import type { PatchEntry } from '../../types/ontology';
import {
  layoutOrthogonalTreeCards,
  type YongxinOntologyIndex,
} from '../atlasG6GraphBuilder';

interface AtlasOrthogonalTreeViewProps {
  index: YongxinOntologyIndex;
  activeEntityCode: string | null;
  activeAttributeCode: string | null;
  filteredEntityCodeSet: ReadonlySet<string> | null;
  hasActiveFilter: boolean;
  diffOpByCode: ReadonlyMap<string, PatchEntry['op']>;
  onSelectCode: (code: string) => void;
}

const DIFF_TAG_LABELS: Record<PatchEntry['op'], string> = {
  add: '+新增',
  modify: '~修改',
  deprecate: '-废弃',
  delete: '-删除',
};

export const AtlasOrthogonalTreeView: React.FC<AtlasOrthogonalTreeViewProps> = ({
  index,
  activeEntityCode,
  activeAttributeCode,
  filteredEntityCodeSet,
  hasActiveFilter,
  diffOpByCode,
  onSelectCode,
}) => {
  const [focusLineageOnly, setFocusLineageOnly] = useState(true);
  const [showAttributes, setShowAttributes] = useState(true);
  const [includeInherited, setIncludeInherited] = useState(true);
  const [treeZoom, setTreeZoom] = useState(1);
  const [collapsedSet, setCollapsedSet] = useState<Set<string>>(() => new Set());
  const scrollHostRef = useRef<HTMLDivElement | null>(null);

  // When a filter (search/stage/module) is active, show all matching inheritance branches
  const effectiveFocusOnly = focusLineageOnly && !hasActiveFilter && Boolean(activeEntityCode);

  useEffect(() => {
    if (!effectiveFocusOnly || !activeEntityCode) return;
    const keepOpen = new Set<string>([
      activeEntityCode,
      ...(index.ancestorsByCode.get(activeEntityCode) ?? []),
    ]);
    const next = new Set<string>();
    for (const e of index.entities) {
      if ((index.childrenByCode.get(e.code)?.length ?? 0) > 0 && !keepOpen.has(e.code)) {
        next.add(e.code);
      }
    }
    setCollapsedSet(next);
  }, [activeEntityCode, effectiveFocusOnly, index]);

  const { rootCodes, allowedSet } = useMemo(() => {
    if (effectiveFocusOnly && activeEntityCode && index.entityByCode.has(activeEntityCode)) {
      const chain = index.ancestorsByCode.get(activeEntityCode) ?? [];
      const topRoot = chain.length > 0 ? chain[chain.length - 1] : activeEntityCode;
      const allowed = new Set<string>([topRoot, ...chain, activeEntityCode]);
      const addSubtree = (code: string, seen: Set<string>) => {
        for (const kid of index.childrenByCode.get(code) ?? []) {
          if (seen.has(kid)) continue;
          seen.add(kid);
          allowed.add(kid);
          addSubtree(kid, seen);
        }
      };
      addSubtree(activeEntityCode, new Set([activeEntityCode]));
      return { rootCodes: [topRoot], allowedSet: allowed };
    }

    if (filteredEntityCodeSet) {
      // Include ancestors of filtered entities so cards stay connected to their lineage roots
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
  }, [activeEntityCode, effectiveFocusOnly, filteredEntityCodeSet, index]);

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

  // Smoothly keep the selected entity card centered inside the viewport
  useEffect(() => {
    const host = scrollHostRef.current;
    if (!host || !activeEntityCode) return;
    const card = layout.cards.find((c) => c.code === activeEntityCode);
    if (!card) return;
    const targetLeft = Math.max(
      0,
      (card.x + card.width / 2) * treeZoom - host.clientWidth / 2,
    );
    const targetTop = Math.max(
      0,
      (card.y + card.height / 2) * treeZoom - host.clientHeight / 2,
    );
    host.scrollTo({ left: targetLeft, top: targetTop, behavior: 'smooth' });
  }, [activeEntityCode, layout.cards, treeZoom]);

  const toggleCardCollapse = (code: string, ev: React.MouseEvent) => {
    ev.stopPropagation();
    setCollapsedSet((prev) => {
      const next = new Set(prev);
      if (next.has(code)) next.delete(code);
      else next.add(code);
      return next;
    });
  };

  return (
    <div className="atlas-ortho-section" data-testid="atlas-orthogonal-tree-view">
      <div className="atlas-lens-subbar">
        <button
          type="button"
          data-testid="btn-tree-focus-toggle"
          className={`atlas-sub-btn${effectiveFocusOnly ? ' is-active' : ''}`}
          aria-pressed={effectiveFocusOnly}
          disabled={hasActiveFilter}
          onClick={() => setFocusLineageOnly((v) => !v)}
          title={
            hasActiveFilter
              ? '当前启用了搜索/环节/模块筛选，自动展示全部匹配谱系'
              : '切换仅看当前实体的上下位谱系或全部继承树'
          }
        >
          {effectiveFocusOnly ? '当前聚焦谱系' : '全部继承树'}
        </button>

        <button
          type="button"
          data-testid="btn-tree-expand-all"
          className="atlas-sub-btn"
          onClick={() => setCollapsedSet(new Set())}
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

        <div className="chrome-zoom-group" aria-label="卡片树缩放与适配">
          <ChromeIconButton
            size="sm"
            label="缩小卡片树"
            icon={<ZoomOutIcon size={14} />}
            onClick={() =>
              setTreeZoom((z) => Math.max(0.6, Math.round((z - 0.15) * 100) / 100))
            }
          />
          <button
            type="button"
            className="chrome-zoom-pct"
            onClick={() => setTreeZoom(1)}
            title="重置缩放为 100%"
          >
            {Math.round(treeZoom * 100)}%
          </button>
          <ChromeIconButton
            size="sm"
            label="放大卡片树"
            icon={<ZoomInIcon size={14} />}
            onClick={() =>
              setTreeZoom((z) => Math.min(1.4, Math.round((z + 0.15) * 100) / 100))
            }
          />
          <span className="chrome-toolbar-divider" aria-hidden="true" />
          <ChromeIconButton
            size="sm"
            label="适配画布"
            title="重置缩放并居中显示当前谱系"
            icon={<FitCanvasIcon size={15} />}
            onClick={() => {
              setTreeZoom(1);
              scrollHostRef.current?.scrollTo({ top: 0, left: 0, behavior: 'smooth' });
            }}
          />
        </div>
      </div>

      <div ref={scrollHostRef} className="atlas-dot-paper-stage atlas-ortho-scroll">
        {layout.cards.length === 0 ? (
          <div className="atlas-stage-empty">当前筛选条件下暂无匹配的实体谱系</div>
        ) : (
          <div
            className="atlas-ortho-inner"
            style={{
              width: Math.round(layout.totalWidth * treeZoom),
              height: Math.round(layout.totalHeight * treeZoom),
            }}
          >
            <div
              style={{
                width: layout.totalWidth,
                height: layout.totalHeight,
                transform: `scale(${treeZoom})`,
                transformOrigin: '0 0',
                position: 'relative',
              }}
            >
              <svg
                className="atlas-ortho-svg"
                width={layout.totalWidth}
                height={layout.totalHeight}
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
              </svg>

              {layout.cards.map((card) => {
                const isSelected = card.code === activeEntityCode;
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
                      left: card.x,
                      top: card.y,
                      width: card.width,
                    }}
                    onClick={() => onSelectCode(card.code)}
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
                              {card.entity.module}
                            </span>
                          )
                        )}
                      </div>
                      <span className="atlas-tree-card-code">{card.code}</span>
                    </div>

                    {showAttributes && (
                      <div className="atlas-tree-card-body">
                        {shownAttrs.length === 0 ? (
                          <div className="atlas-tree-attr-empty">未声明数据属性</div>
                        ) : (
                          shownAttrs.map((attr) => {
                            const isAttrActive = attr.code === activeAttributeCode;
                            return (
                              <div
                                key={`${card.code}-${attr.code}`}
                                className={[
                                  'atlas-tree-attr-row',
                                  attr.inherited ? 'is-inherited' : '',
                                  isAttrActive ? 'is-active-attr' : '',
                                ]
                                  .filter(Boolean)
                                  .join(' ')}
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
                              </div>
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
          </div>
        )}
      </div>

      <div className="atlas-stage-legend">
        <span>
          <i className="atlas-dot-entity" />
          实体卡片（点击联动右侧定义与文献证据）
        </span>
        <span>
          <i className="atlas-dot-attr" />
          本类 / 继承数据属性（点击可直接查看属性定义）
        </span>
        <span className="atlas-legend-summary">
          当前展示 {layout.cards.length} 张实体卡片 · {layout.edges.length} 条正交继承线
        </span>
      </div>
    </div>
  );
};
