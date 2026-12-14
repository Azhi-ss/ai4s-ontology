import React, { useMemo, useRef } from 'react';
import type {
  EvidenceAnchor,
  ExtractionSessionDetail,
  LiteratureOpenRequest,
} from '../../types/ontology';
import { BuilderQuoteButton } from './BuilderQuoteButton';
import type {
  BuilderReviewTarget,
  BuilderTreeHierarchyModel,
  EntityHierarchyRow,
  LinkedEntityRef,
  NonEntityKind,
  NonEntityReviewRow,
  TermGateNote,
} from './builderTreeHierarchy';

interface BuilderLayeredReviewTableProps {
  activeSession: ExtractionSessionDetail | null;
  hierarchy: BuilderTreeHierarchyModel;
  excludedSet: Set<string>;
  reviewTarget: BuilderReviewTarget;
  wideMode?: boolean;
  onChangeReviewTarget: (target: BuilderReviewTarget) => void;
  onToggleExcludedCode: (code: string, includeTerm: boolean) => void;
  onOpenLiterature: (req: LiteratureOpenRequest) => void;
}

const NON_ENTITY_ORDER: NonEntityKind[] = ['relation', 'attribute', 'parameter'];

export const BuilderLayeredReviewTable: React.FC<BuilderLayeredReviewTableProps> = ({
  activeSession,
  hierarchy,
  excludedSet,
  reviewTarget,
  wideMode = false,
  onChangeReviewTarget,
  onToggleExcludedCode,
  onOpenLiterature,
}) => {
  const wrapperRef = useRef<HTMLDivElement | null>(null);
  const isSubmitted = activeSession?.status === 'submitted';

  const handleSelectTarget = (next: BuilderReviewTarget) => {
    onChangeReviewTarget(next);
    wrapperRef.current?.scrollIntoView({ behavior: 'auto', block: 'nearest' });
  };

  const activeLevelBucket = useMemo(() => {
    if (reviewTarget.section !== 'entity') return null;
    return (
      hierarchy.levels.find((l) => l.depth === reviewTarget.depth) ??
      hierarchy.levels[0] ??
      null
    );
  }, [hierarchy.levels, reviewTarget]);

  const parentFilterEntity: EntityHierarchyRow | null = useMemo(() => {
    if (reviewTarget.section !== 'entity' || !reviewTarget.parentFilterCode) {
      return null;
    }
    return hierarchy.entityByCode.get(reviewTarget.parentFilterCode) ?? null;
  }, [hierarchy.entityByCode, reviewTarget]);

  const visibleEntityRows: EntityHierarchyRow[] = useMemo(() => {
    if (!activeLevelBucket) return [];
    if (!parentFilterEntity) return activeLevelBucket.rows;
    return activeLevelBucket.rows.filter((r) => r.parentCode === parentFilterEntity.code);
  }, [activeLevelBucket, parentFilterEntity]);

  const activeCategoryBucket = useMemo(() => {
    if (reviewTarget.section !== 'kind') return null;
    return hierarchy.categories[reviewTarget.kind];
  }, [hierarchy.categories, reviewTarget]);

  const visibleNonEntityRows: NonEntityReviewRow[] = useMemo(() => {
    return activeCategoryBucket ? activeCategoryBucket.rows : [];
  }, [activeCategoryBucket]);

  const currentSelectionStats = useMemo(() => {
    const addedCodes =
      reviewTarget.section === 'entity'
        ? visibleEntityRows.filter((r) => r.origin === 'added').map((r) => r.code)
        : visibleNonEntityRows.filter((r) => r.origin === 'added').map((r) => r.code);
    const selectedCount = addedCodes.filter((c) => !excludedSet.has(c)).length;
    return {
      addedCount: addedCodes.length,
      selectedCount,
    };
  }, [reviewTarget.section, visibleEntityRows, visibleNonEntityRows, excludedSet]);

  const nextStepAction = useMemo((): {
    label: string;
    hint?: string;
    target: BuilderReviewTarget | null;
  } => {
    if (reviewTarget.section === 'entity' && activeLevelBucket) {
      const idx = hierarchy.levels.findIndex((l) => l.depth === activeLevelBucket.depth);
      const nextLevel = idx >= 0 ? hierarchy.levels[idx + 1] : undefined;
      if (nextLevel) {
        return {
          label: `确认本层，进入下一层 L${nextLevel.depth}`,
          target: {
            section: 'entity',
            depth: nextLevel.depth,
            parentFilterCode: null,
          },
        };
      }
      const firstNonEmptyCat = NON_ENTITY_ORDER.map((k) => hierarchy.categories[k]).find(
        (b) => b.totalCount > 0,
      );
      if (firstNonEmptyCat) {
        return {
          hint: `实体类树已审至最末层 L${activeLevelBucket.depth}，可继续审核关系 / 属性 / 指标或点击提交`,
          label: `继续审核：${firstNonEmptyCat.label} (${firstNonEmptyCat.totalCount})`,
          target: { section: 'kind', kind: firstNonEmptyCat.kind },
        };
      }
      return {
        hint: `实体类树已审至最末层 L${activeLevelBucket.depth}，确认无误后可右上角提交为待审草稿。`,
        label: '',
        target: null,
      };
    }

    if (reviewTarget.section === 'kind') {
      const currIdx = NON_ENTITY_ORDER.indexOf(reviewTarget.kind);
      for (let i = currIdx + 1; i < NON_ENTITY_ORDER.length; i += 1) {
        const cand = hierarchy.categories[NON_ENTITY_ORDER[i]];
        if (cand.totalCount > 0) {
          return {
            label: `确认本类，继续审核：${cand.label} (${cand.totalCount})`,
            target: { section: 'kind', kind: cand.kind },
          };
        }
      }
      return {
        hint: '全部层级与关系 / 属性 / 指标均已遍历，确认无误后可点击右上角「提交为待审草稿」。',
        label: '',
        target: null,
      };
    }

    return { label: '', target: null };
  }, [reviewTarget, activeLevelBucket, hierarchy]);

  const renderEntityRefChip = (ref: LinkedEntityRef, keyPrefix: string) => {
    if (ref.depth !== null) {
      return (
        <button
          key={`${keyPrefix}-${ref.code}`}
          type="button"
          className="layered-entity-ref-btn"
          title={`跳转查看 L${ref.depth} 实体：${ref.name} (${ref.code})`}
          onClick={() =>
            handleSelectTarget({
              section: 'entity',
              depth: ref.depth!,
              parentFilterCode: null,
            })
          }
        >
          <span>{ref.name}</span>
          <span className="layered-mini-level">L{ref.depth}</span>
        </button>
      );
    }
    return (
      <span key={`${keyPrefix}-${ref.code}`} className="layered-entity-ref-plain code-id">
        {ref.name}
      </span>
    );
  };

  const renderReviewNotesAndQuotes = (
    code: string,
    definition: string,
    gateNotes: TermGateNote[],
    g11Notes: string[],
    anchors: EvidenceAnchor[],
  ) => {
    const quoteLimit = wideMode ? 180 : 88;
    return (
      <div className="layered-def-stack">
        {definition ? (
          <p className="layered-def-text wrap-anywhere">{definition}</p>
        ) : (
          <span className="meta-text">—</span>
        )}

        {gateNotes.map((gn, gIdx) => (
          <div
            key={`gate-${gIdx}`}
            className={`layered-review-note ${
              gn.severity === 'error' ? 'is-error' : 'is-warning'
            }`}
          >
            <strong>[{gn.ruleId}]</strong>{' '}
            <span className="wrap-anywhere">{gn.message}</span>
          </div>
        ))}

        {g11Notes.map((note, nIdx) => (
          <div
            key={`g11-${nIdx}`}
            className="layered-review-note is-warning"
            data-testid={nIdx === 0 ? `layered-g11-note-${code}` : undefined}
          >
            <strong>G11 复核标注：</strong>
            <span className="wrap-anywhere">
              {wideMode || note.length <= 160 ? note : `${note.slice(0, 160)}…`}
            </span>
          </div>
        ))}

        {anchors.length > 0 &&
          activeSession &&
          anchors.map((anchor, qIdx) => (
            <BuilderQuoteButton
              key={`${anchor.source_id}-${qIdx}`}
              code={code}
              domainId={activeSession.domain_id}
              sessionId={activeSession.session_id}
              anchor={anchor}
              quoteIndex={qIdx}
              maxChars={quoteLimit}
              compact
              labelPrefix="引句"
              onOpenLiterature={onOpenLiterature}
            />
          ))}
      </div>
    );
  };

  return (
    <div
      ref={wrapperRef}
      className={`layered-review-shell stack-sm ${wideMode ? 'is-wide' : ''}`}
      data-testid="builder-layered-review-shell"
    >
      {/* Top Unified Depth & Category Switcher Bar */}
      <div
        className="layered-pill-bar"
        role="group"
        aria-label="实体层级与词项分类切换"
        data-testid="layered-category-pill-bar"
      >
        {hierarchy.levels.map((lvl) => {
          const isActive =
            reviewTarget.section === 'entity' && reviewTarget.depth === lvl.depth;
          const selectedInLvl = lvl.addedCodes.filter((c) => !excludedSet.has(c)).length;
          const hasExcluded = selectedInLvl < lvl.addedCodes.length;
          return (
            <button
              key={`lvl-${lvl.depth}`}
              type="button"
              className={`layered-switch-pill ${isActive ? 'is-selected' : ''}`}
              data-testid={`btn-layered-level-${lvl.depth}`}
              aria-pressed={isActive}
              title={`查看第 L${lvl.depth} 层实体（共 ${lvl.totalCount} 项，本次新增已选 ${selectedInLvl}/${lvl.addedCodes.length}）`}
              onClick={() =>
                handleSelectTarget({
                  section: 'entity',
                  depth: lvl.depth,
                  parentFilterCode: null,
                })
              }
            >
              <span>
                L{lvl.depth} ({lvl.totalCount})
              </span>
              {lvl.addedCodes.length > 0 && (
                <span className={`layered-pill-sub ${hasExcluded ? 'is-partial' : ''}`}>
                  {selectedInLvl}/{lvl.addedCodes.length}
                </span>
              )}
            </button>
          );
        })}

        <span className="layered-pill-divider" aria-hidden="true" />

        {NON_ENTITY_ORDER.map((kind) => {
          const bucket = hierarchy.categories[kind];
          const isActive = reviewTarget.section === 'kind' && reviewTarget.kind === kind;
          const selectedInCat = bucket.addedCodes.filter((c) => !excludedSet.has(c)).length;
          const hasExcluded = selectedInCat < bucket.addedCodes.length;
          return (
            <button
              key={`kind-${kind}`}
              type="button"
              className={`layered-switch-pill ${isActive ? 'is-selected' : ''}`}
              data-testid={`btn-layered-kind-${kind}`}
              aria-pressed={isActive}
              title={`查看${bucket.label}审核表（共 ${bucket.totalCount} 项，本次新增已选 ${selectedInCat}/${bucket.addedCodes.length}）`}
              onClick={() => handleSelectTarget({ section: 'kind', kind })}
            >
              <span>
                {bucket.label} ({bucket.totalCount})
              </span>
              {bucket.addedCodes.length > 0 && (
                <span className={`layered-pill-sub ${hasExcluded ? 'is-partial' : ''}`}>
                  {selectedInCat}/{bucket.addedCodes.length}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* Parent-Child Drilldown Breadcrumb Bar */}
      {reviewTarget.section === 'entity' && parentFilterEntity && activeLevelBucket && (
        <div
          className="layered-breadcrumb-bar"
          data-testid="layered-drilldown-breadcrumb"
          aria-label="父子下钻路径"
        >
          <div className="layered-breadcrumb-trail">
            {parentFilterEntity.ancestorChain.map((anc) => (
              <React.Fragment key={anc.code}>
                <button
                  type="button"
                  className="btn-ghost layered-crumb-link"
                  onClick={() => {
                    const ancRow = hierarchy.entityByCode.get(anc.code);
                    handleSelectTarget({
                      section: 'entity',
                      depth: anc.depth,
                      parentFilterCode: ancRow?.parentCode ?? null,
                    });
                  }}
                >
                  L{anc.depth}: {anc.name}
                </button>
                <span className="meta-text">›</span>
              </React.Fragment>
            ))}
            <span className="layered-crumb-parent">
              L{parentFilterEntity.depth}: {parentFilterEntity.name}
            </span>
            <span className="meta-text">›</span>
            <strong className="layered-crumb-current">
              L{activeLevelBucket.depth} 子类 ({visibleEntityRows.length})
            </strong>
          </div>

          <div className="row-wrap">
            <button
              type="button"
              className="btn-compact"
              data-testid="btn-drilldown-back-parent"
              onClick={() =>
                handleSelectTarget({
                  section: 'entity',
                  depth: parentFilterEntity.depth,
                  parentFilterCode: parentFilterEntity.parentCode,
                })
              }
            >
              返回 L{parentFilterEntity.depth}
            </button>
            <button
              type="button"
              className="btn-compact"
              data-testid="btn-drilldown-show-full-level"
              onClick={() =>
                handleSelectTarget({
                  section: 'entity',
                  depth: activeLevelBucket.depth,
                  parentFilterCode: null,
                })
              }
            >
              查看整层 L{activeLevelBucket.depth} ({activeLevelBucket.totalCount})
            </button>
          </div>
        </div>
      )}

      {/* Current Level Header & Selection Progress */}
      <div className="layered-status-bar">
        <div className="row-wrap">
          <strong>
            {reviewTarget.section === 'entity' && activeLevelBucket
              ? parentFilterEntity
                ? `L${parentFilterEntity.depth}「${parentFilterEntity.name}」直属 L${activeLevelBucket.depth} 子类（${visibleEntityRows.length} 项）`
                : activeLevelBucket.depth === 1
                  ? `L1 顶层根类审核（${visibleEntityRows.length} 项）`
                  : `L${activeLevelBucket.depth} 实体层级审核（${visibleEntityRows.length} 项）`
              : activeCategoryBucket
                ? `${activeCategoryBucket.label}逐项审核（${visibleNonEntityRows.length} 项）`
                : '逐层审核'}
          </strong>
          <span
            className="tag tag-selected"
            data-testid="layered-current-selection-count"
          >
            {currentSelectionStats.addedCount > 0
              ? `本层已勾选 ${currentSelectionStats.selectedCount} / ${currentSelectionStats.addedCount}`
              : '本层无本次新增项（基线只读）'}
          </span>
        </div>
      </div>

      {/* Main Layered Review Table */}
      <div className="layered-table-wrap">
        {reviewTarget.section === 'entity' ? (
          <table
            className="layered-review-table"
            data-testid="builder-layered-review-table"
          >
            <thead>
              <tr>
                <th className="col-check">选</th>
                <th className="col-name">概念与层级路径</th>
                <th className="col-drill">下级子类</th>
                <th className="col-detail">定义 · G11 复核与引句</th>
              </tr>
            </thead>
            <tbody>
              {visibleEntityRows.length === 0 ? (
                <tr>
                  <td colSpan={4} className="meta-text">
                    当前筛选条件下暂无实体词项。
                  </td>
                </tr>
              ) : (
                visibleEntityRows.map((row) => {
                  const isAdded = row.origin === 'added';
                  const checked = isAdded ? !excludedSet.has(row.code) : true;
                  return (
                    <tr
                      key={row.code}
                      className={
                        isAdded
                          ? checked
                            ? 'is-added-row'
                            : 'is-excluded-row'
                          : row.origin === 'modified'
                            ? 'is-modified-row'
                            : 'is-baseline-row'
                      }
                      data-testid={`layered-row-${row.code}`}
                    >
                      <td className="col-check">
                        {isAdded ? (
                          <label className="term-check-label">
                            <input
                              type="checkbox"
                              className="term-check-input"
                              data-testid={`chk-builder-term-${row.code}`}
                              checked={checked}
                              disabled={isSubmitted}
                              aria-label={`勾选 ${row.name}`}
                              onChange={(e) =>
                                onToggleExcludedCode(row.code, e.target.checked)
                              }
                            />
                          </label>
                        ) : (
                          <span
                            className="layered-readonly-dot"
                            title={
                              row.origin === 'modified'
                                ? '本次修改既有实体'
                                : '基线既有实体（只读保留层级链）'
                            }
                          >
                            —
                          </span>
                        )}
                      </td>

                      <td className="col-name">
                        <div className="layered-name-cell">
                          <div className="layered-title-line">
                            <span className="layered-level-badge">L{row.depth}</span>
                            <strong className="wrap-anywhere">{row.name}</strong>
                            {row.origin === 'baseline' && (
                              <span className="tag layered-origin-badge">基线已有</span>
                            )}
                            {row.origin === 'modified' && (
                              <span className="tag tag-warning layered-origin-badge">
                                本次修改
                              </span>
                            )}
                          </div>
                          <span className="code-id meta-text wrap-anywhere">
                            {row.code}
                          </span>
                          {row.ancestorChain.length > 0 && (
                            <div
                              className="layered-parent-path wrap-anywhere"
                              data-testid={`layered-parent-path-${row.code}`}
                            >
                              {row.ancestorChain.map((a) => a.name).join(' › ')} ›{' '}
                              {row.name}
                            </div>
                          )}
                        </div>
                      </td>

                      <td className="col-drill">
                        {row.directChildren.length > 0 ? (
                          <div className="stack-xs">
                            <button
                              type="button"
                              className="btn-compact layered-drill-btn"
                              data-testid={`btn-drill-children-${row.code}`}
                              onClick={() =>
                                handleSelectTarget({
                                  section: 'entity',
                                  depth: row.depth + 1,
                                  parentFilterCode: row.code,
                                })
                              }
                              title={`查看「${row.name}」下的 ${row.directChildren.length} 个直属 L${row.depth + 1} 子类`}
                            >
                              下级 L{row.depth + 1} ({row.directChildren.length}) ›
                            </button>
                            {hierarchy.hasBaselineEntities &&
                              row.addedDescendantCount > 0 && (
                                <span className="layered-added-subnote">
                                  支线新增 +{row.addedDescendantCount}
                                </span>
                              )}
                          </div>
                        ) : (
                          <span className="meta-text">叶子类</span>
                        )}
                      </td>

                      <td className="col-detail">
                        {renderReviewNotesAndQuotes(
                          row.code,
                          row.definition,
                          row.gateNotes,
                          row.g11Notes,
                          row.anchors,
                        )}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        ) : (
          <table
            className="layered-review-table"
            data-testid="builder-layered-review-table"
          >
            <thead>
              <tr>
                <th className="col-check">选</th>
                <th className="col-name">名称与编码</th>
                <th className="col-endpoints">
                  {reviewTarget.kind === 'relation'
                    ? '源实体 → 目标实体'
                    : '所属实体与层级'}
                </th>
                <th className="col-detail">定义 · G11 复核与引句</th>
              </tr>
            </thead>
            <tbody>
              {visibleNonEntityRows.length === 0 ? (
                <tr>
                  <td colSpan={4} className="meta-text">
                    当前类别暂无词项。
                  </td>
                </tr>
              ) : (
                visibleNonEntityRows.map((row) => {
                  const isAdded = row.origin === 'added';
                  const checked = isAdded ? !excludedSet.has(row.code) : true;
                  return (
                    <tr
                      key={row.code}
                      className={
                        isAdded
                          ? checked
                            ? 'is-added-row'
                            : 'is-excluded-row'
                          : row.origin === 'modified'
                            ? 'is-modified-row'
                            : 'is-baseline-row'
                      }
                      data-testid={`layered-row-${row.code}`}
                    >
                      <td className="col-check">
                        {isAdded ? (
                          <label className="term-check-label">
                            <input
                              type="checkbox"
                              className="term-check-input"
                              data-testid={`chk-builder-term-${row.code}`}
                              checked={checked}
                              disabled={isSubmitted}
                              aria-label={`勾选 ${row.name}`}
                              onChange={(e) =>
                                onToggleExcludedCode(row.code, e.target.checked)
                              }
                            />
                          </label>
                        ) : (
                          <span className="layered-readonly-dot">—</span>
                        )}
                      </td>

                      <td className="col-name">
                        <div className="layered-name-cell">
                          <div className="layered-title-line">
                            <span className="layered-level-badge">
                              {activeCategoryBucket?.label}
                            </span>
                            <strong className="wrap-anywhere">{row.name}</strong>
                            {row.origin === 'baseline' && (
                              <span className="tag layered-origin-badge">基线已有</span>
                            )}
                          </div>
                          <span className="code-id meta-text wrap-anywhere">
                            {row.code}
                          </span>
                          {row.datatype && (
                            <span className="meta-text wrap-anywhere">
                              类型：<code className="code-id">{row.datatype}</code>
                            </span>
                          )}
                          {row.units.length > 0 && (
                            <span className="meta-text wrap-anywhere">
                              单位：{row.units.join(' / ')}
                            </span>
                          )}
                        </div>
                      </td>

                      <td className="col-endpoints">
                        {row.kind === 'relation' ? (
                          <div className="layered-relation-flow">
                            <div className="layered-ref-group">
                              {row.sources.length > 0 ? (
                                row.sources.map((s) => renderEntityRefChip(s, 'src'))
                              ) : (
                                <span className="meta-text">—</span>
                              )}
                            </div>
                            <span className="layered-arrow-sep" aria-label="指向">
                              →
                            </span>
                            <div className="layered-ref-group">
                              {row.targets.length > 0 ? (
                                row.targets.map((t) => renderEntityRefChip(t, 'tgt'))
                              ) : (
                                <span className="meta-text">—</span>
                              )}
                            </div>
                          </div>
                        ) : row.owners.length > 0 ? (
                          <div className="layered-ref-group">
                            {row.owners.map((o) => renderEntityRefChip(o, 'own'))}
                          </div>
                        ) : (
                          <span className="meta-text">
                            {row.kind === 'parameter' ? '全局指标目录' : '—'}
                          </span>
                        )}
                      </td>

                      <td className="col-detail">
                        {renderReviewNotesAndQuotes(
                          row.code,
                          row.definition,
                          row.gateNotes,
                          row.g11Notes,
                          row.anchors,
                        )}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        )}
      </div>

      {/* Bottom Layer-by-Layer Progression Bar */}
      <div
        className="layered-progression-footer"
        data-testid="layered-progression-footer"
      >
        <div className="stack-xs">
          <span className="meta-text">
            {currentSelectionStats.addedCount > 0
              ? `本层已勾选 ${currentSelectionStats.selectedCount} / ${currentSelectionStats.addedCount}`
              : '当前层无本次新增词项'}
          </span>
          {nextStepAction.hint && (
            <span className="meta-text">{nextStepAction.hint}</span>
          )}
        </div>

        <div className="row-wrap">
          {parentFilterEntity && activeLevelBucket && (
            <button
              type="button"
              className="btn-compact"
              onClick={() =>
                handleSelectTarget({
                  section: 'entity',
                  depth: parentFilterEntity.depth,
                  parentFilterCode: parentFilterEntity.parentCode,
                })
              }
            >
              审完此支，返回 L{parentFilterEntity.depth}
            </button>
          )}
          {nextStepAction.target && nextStepAction.label && (
            <button
              type="button"
              className="layered-next-step-btn"
              data-testid="btn-layered-next-step"
              onClick={() => handleSelectTarget(nextStepAction.target!)}
            >
              {nextStepAction.label}
            </button>
          )}
        </div>
      </div>
    </div>
  );
};
