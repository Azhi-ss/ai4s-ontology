import React, { useCallback, useEffect, useRef, useState } from 'react';
import { apiClient } from '../../api/client';
import {
  EPISTEMIC_MODULE_IDS,
  ONTIC_MODULE_IDS,
} from '../../panorama/ontologyAtlasV1Model';
import {
  ATLAS_V1_MODULE_MAP,
  type AtlasModuleFilterId,
  type AtlasModuleId,
  type PanoramaCoverageResponse,
  type PanoramaModuleCoverageItem,
} from '../../types/atlasV1';
import { formatDisplayVersion, formatVersionTitle } from '../../utils/versionFormat';

interface PanoramaMountedDomainsViewProps {
  activeDomainId?: string;
  highlightModuleId?: AtlasModuleId | null;
  onSelectDomainAndAtlasModule?: (domainId: string, moduleId: AtlasModuleFilterId) => void;
  onOpenQaForModule?: (domainId: string, moduleId?: AtlasModuleId | '') => void;
  onOpenBuilderForModule?: (moduleId: AtlasModuleId, domainId?: string) => void;
}

export const PanoramaMountedDomainsView: React.FC<PanoramaMountedDomainsViewProps> = ({
  activeDomainId,
  highlightModuleId = null,
  onSelectDomainAndAtlasModule,
  onOpenQaForModule,
  onOpenBuilderForModule,
}) => {
  const [coverage, setCoverage] = useState<PanoramaCoverageResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const moduleRefs = useRef<Partial<Record<AtlasModuleId, HTMLDivElement | null>>>({});

  const loadCoverage = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.getPanoramaCoverage();
      setCoverage(res);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : '加载全景图谱覆盖信息失败，请稍后重试。',
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadCoverage();
  }, [loadCoverage]);

  useEffect(() => {
    if (!highlightModuleId || loading) return;
    const el = moduleRefs.current[highlightModuleId];
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }, [highlightModuleId, loading, coverage]);

  if (loading && !coverage) {
    return (
      <div
        className="pano-state-panel"
        data-testid="panorama-mounted-loading"
        aria-busy="true"
      >
        <p className="meta-text">正在加载已接入材料领域图谱覆盖信息…</p>
      </div>
    );
  }

  if (error && !coverage) {
    return (
      <div
        className="pano-state-panel"
        data-testid="panorama-mounted-error"
        role="alert"
      >
        <strong style={{ color: 'var(--danger)' }}>未能获取全景覆盖数据</strong>
        <p className="meta-text">{error}</p>
        <button type="button" onClick={() => void loadCoverage()}>
          重新加载
        </button>
      </div>
    );
  }

  const byModuleId = new Map<AtlasModuleId, PanoramaModuleCoverageItem>();
  for (const item of coverage?.modules ?? []) {
    byModuleId.set(item.module_id, item);
  }

  const getModuleItem = (moduleId: AtlasModuleId): PanoramaModuleCoverageItem => {
    const found = byModuleId.get(moduleId);
    if (found) return found;
    const meta = ATLAS_V1_MODULE_MAP[moduleId];
    return {
      module_id: moduleId,
      module_name: meta.name,
      module_en: meta.en,
      domain: meta.domain,
      short_desc: meta.shortDesc,
      mounted_count: 0,
      cards: [],
      is_unbuilt: true,
    };
  };

  const renderModuleFrame = (moduleId: AtlasModuleId) => {
    const mod = getModuleItem(moduleId);
    const meta = ATLAS_V1_MODULE_MAP[moduleId];
    const isOntic = mod.domain === 'ontic';
    const isHighlighted = highlightModuleId === moduleId;

    return (
      <article
        key={moduleId}
        ref={(node) => {
          moduleRefs.current[moduleId] = node as HTMLDivElement | null;
        }}
        className={`pano-module-box ${isOntic ? 'is-ontic' : 'is-epistemic'}${
          isHighlighted ? ' is-highlighted' : ''
        }${mod.is_unbuilt ? ' is-unbuilt' : ''}`}
        data-module={moduleId}
        data-testid={`panorama-module-${moduleId}`}
      >
        <header className="pano-module-head">
          <div className="pano-module-title-row">
            <div className="pano-module-name-group">
              <h3 className="pano-module-title">{mod.module_name}</h3>
            </div>
            <span
              className={`pano-count-badge ${
                mod.mounted_count > 0 ? 'is-mounted' : 'is-unbuilt'
              }`}
              data-testid={`panorama-module-count-${moduleId}`}
            >
              {mod.mounted_count > 0
                ? `已接入 ${mod.mounted_count} 个领域`
                : '暂无领域图谱'}
            </span>
          </div>
          <span className="pano-module-en">{mod.module_en}</span>
          <p className="pano-module-desc">{mod.short_desc || meta.shortDesc}</p>
        </header>

        <div className="pano-mounted-list">
          {!(mod.is_unbuilt || mod.cards.length === 0) && (
            mod.cards.map((card) => {
              const isCurrentDomain = Boolean(
                activeDomainId && card.domain_id === activeDomainId,
              );
              const topTerms = (card.top_terms ?? []).slice(0, 4);
              return (
                <div
                  key={`${card.domain_id}-${card.module_id}`}
                  className="pano-domain-card"
                  data-testid={`panorama-card-${card.domain_id}-${card.module_id}`}
                  style={
                    isCurrentDomain
                      ? { borderColor: 'var(--accent-border)' }
                      : undefined
                  }
                >
                  <div className="pano-card-head">
                    <strong className="pano-card-title">{card.domain_name}</strong>
                    <span
                      className="pano-card-version"
                      title={formatVersionTitle(card.version, '绑定发布版本')}
                    >
                      {formatDisplayVersion(card.version)}
                    </span>
                  </div>

                  <div className="pano-card-metrics" aria-label="图谱规模指标">
                    <div className="pano-metric-cell">
                      <span className="pano-metric-val">{card.entity_count}</span>
                      <span className="pano-metric-label">实体</span>
                    </div>
                    <div className="pano-metric-cell">
                      <span className="pano-metric-val">{card.relation_count}</span>
                      <span className="pano-metric-label">关系</span>
                    </div>
                    <div className="pano-metric-cell">
                      <span className="pano-metric-val">{card.parameter_count}</span>
                      <span className="pano-metric-label">参数</span>
                    </div>
                    <div className="pano-metric-cell">
                      <span className="pano-metric-val">{card.document_count}</span>
                      <span className="pano-metric-label">文献</span>
                    </div>
                  </div>

                  {topTerms.length > 0 && (
                    <div className="pano-card-terms">
                      {topTerms.map((termLabel) => (
                        <span
                          key={termLabel}
                          className="pano-term-chip"
                          title={termLabel}
                        >
                          {termLabel}
                        </span>
                      ))}
                    </div>
                  )}

                  <div className="pano-card-actions">
                    <button
                      type="button"
                      className="pano-card-btn is-primary-subtle"
                      data-testid={`panorama-card-atlas-${card.domain_id}-${card.module_id}`}
                      onClick={() =>
                        onSelectDomainAndAtlasModule?.(card.domain_id, card.module_id)
                      }
                    >
                      查看此分区
                    </button>
                    <button
                      type="button"
                      className="pano-card-btn"
                      data-testid={`panorama-card-qa-${card.domain_id}-${card.module_id}`}
                      onClick={() => onOpenQaForModule?.(card.domain_id, '')}
                    >
                      全域问答
                    </button>
                  </div>
                </div>
              );
            })
          )}
        </div>

        <button
          type="button"
          className="pano-create-module-btn"
          data-testid={`panorama-create-module-${moduleId}`}
          onClick={() =>
            onOpenBuilderForModule?.(
              moduleId,
              mod.is_unbuilt && activeDomainId ? activeDomainId : undefined,
            )
          }
        >
          {mod.is_unbuilt && activeDomainId
            ? '+ 增量扩充当前材料此分区'
            : '+ 在此模块新建或扩充材料本体'}
        </button>
      </article>
    );
  };

  const domainsOverview = coverage?.domains_overview ?? [];

  return (
    <div className="pano-canvas-shell pano-mounted-view" data-testid="panorama-mounted-view">
      {domainsOverview.length > 0 && (
        <section
          className="pano-world-model-section"
          data-testid="panorama-world-model-strip"
          aria-label="材料级统一大图总览"
        >
          <div className="pano-band-head">
            <h2 className="pano-band-title is-ontic">
              材料统一大图（一材一图八分区 · World Model）
            </h2>
            <span className="pano-band-meta">
              同一材料的 M1–M8 为同一张连通大图上的八个分区；点击未建分区可直接在原图上增量融合
            </span>
          </div>

          <div className="pano-world-model-grid">
            {domainsOverview.map((dm) => {
              const isCurrent = Boolean(activeDomainId && dm.domain_id === activeDomainId);
              return (
                <div
                  key={dm.domain_id}
                  className={`pano-wm-card ${isCurrent ? 'is-current' : ''}`}
                  data-testid={`panorama-wm-card-${dm.domain_id}`}
                >
                  <div className="pano-wm-card-head">
                    <strong className="pano-wm-card-title">{dm.domain_name}</strong>
                    <span
                      className="pano-card-version"
                      title={formatVersionTitle(dm.version, '当前发布版本')}
                    >
                      {formatDisplayVersion(dm.version)}
                    </span>
                  </div>

                  <div className="pano-wm-card-stats">
                    <span>
                      总术语 <strong>{dm.total_terms}</strong>
                    </span>
                    <span>
                      已建分区{' '}
                      <strong>
                        {dm.mounted_module_count}/{dm.total_modules}
                      </strong>
                    </span>
                    <span>
                      跨分区连线 <strong>{dm.cross_module_edge_count}</strong>
                    </span>
                  </div>

                  <div className="pano-wm-partitions" aria-label={`${dm.domain_name} 八分区覆盖`}>
                    {dm.modules.map((m) => {
                      const mounted = m.term_count > 0;
                      const isEpistemic = m.domain === 'epistemic';
                      return (
                        <button
                          key={m.module_id}
                          type="button"
                          data-testid={`panorama-wm-part-${dm.domain_id}-${m.module_id}`}
                          className={`pano-wm-part-chip ${isEpistemic ? 'is-epistemic' : ''} ${
                            mounted ? 'is-mounted' : 'is-unbuilt'
                          }`}
                          title={
                            mounted
                              ? `${m.module_name}（${m.maturity_label} · ${m.term_count} 项），点击在本体图谱查看此分区`
                              : `${m.module_name} 尚未构建，点击在「${dm.domain_name}」统一大图上增量扩充此分区`
                          }
                          onClick={() => {
                            if (mounted) {
                              onSelectDomainAndAtlasModule?.(dm.domain_id, m.module_id);
                            } else {
                              onOpenBuilderForModule?.(m.module_id, dm.domain_id);
                            }
                          }}
                        >
                          <span>{m.module_name}</span>
                          <span>{mounted ? m.term_count : '+扩充'}</span>
                        </button>
                      );
                    })}
                  </div>

                  <div className="pano-wm-card-actions">
                    <button
                      type="button"
                      className="pano-card-btn is-primary-subtle"
                      data-testid={`panorama-wm-atlas-${dm.domain_id}`}
                      onClick={() => onSelectDomainAndAtlasModule?.(dm.domain_id, 'all')}
                    >
                      查看统一大图
                    </button>
                    <button
                      type="button"
                      className="pano-card-btn"
                      data-testid={`panorama-wm-qa-${dm.domain_id}`}
                      onClick={() => onOpenQaForModule?.(dm.domain_id, '')}
                    >
                      全域知识问答
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}

      <div className="pano-band-head">
        <h2 className="pano-band-title is-ontic">
          客观本体域 · OnticDomain (C-PSPP)
        </h2>
        <span className="pano-band-meta">
          已接入领域图谱
        </span>
      </div>

      <section className="pano-row-ontic" aria-label="客观本体域已接入图谱">
        {ONTIC_MODULE_IDS.map(renderModuleFrame)}
      </section>

      <div className="pano-ortho-divider" role="separator">
        <div className="pano-ortho-line" />
        <div className="pano-ortho-pill">
          <span className="pano-ortho-symbol">⊥</span>
          <span>
            正交观测边界：认知观测域不改变客观材料演化事实，仅对其进行方法观测与数据表征
          </span>
        </div>
      </div>

      <div className="pano-band-head">
        <h2 className="pano-band-title is-epistemic">
          认知观测域 · EpistemicDomain
        </h2>
        <span className="pano-band-meta">
          表征工具、实验/仿真活动与溯源观测数据
        </span>
      </div>

      <section className="pano-row-epistemic" aria-label="认知观测域已接入图谱">
        {EPISTEMIC_MODULE_IDS.map(renderModuleFrame)}
      </section>
    </div>
  );
};
