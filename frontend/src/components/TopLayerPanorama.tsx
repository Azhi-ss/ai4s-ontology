import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  evidenceCase,
  findCoreNode,
  linkedNodes,
  MODULE_LABEL,
  PanoramaStage,
  visibleClassCount,
  visibleRelationCount,
  type CaseId,
  type ExpandableModuleId,
  type LayerScope,
  type PanoramaTier,
} from '../panorama/panoramaStage';

const THREE_CASES: { id: Exclude<CaseId, 'none'>; label: string }[] = [
  { id: 'caseA', label: '案例A 铝合金 6063' },
  { id: 'caseB', label: '案例B LFP 粉体' },
  { id: 'caseC', label: '案例C 钢铁归因' },
];

export const TopLayerPanorama: React.FC = () => {
  const hostRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const stageRef = useRef<PanoramaStage | null>(null);

  // Default first frame: Tier 1 (`layered`) with 6 empty short-title blocks & 2 switches
  const [tier, setTier] = useState<PanoramaTier>('layered');
  const [onlyPureL0, setOnlyPureL0] = useState(false);
  const [expandedModules, setExpandedModules] = useState<ReadonlySet<string>>(
    () => new Set<string>(),
  );

  // Full panorama controls (reset to PSSP=on, Firewall=off, Case=none whenever entering `full`)
  const [showPssp, setShowPssp] = useState(true);
  const [showFirewall, setShowFirewall] = useState(false);
  const [caseId, setCaseId] = useState<CaseId>('none');

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [zoomText, setZoomText] = useState('100%');

  const onlyPureL0Ref = useRef(onlyPureL0);
  onlyPureL0Ref.current = onlyPureL0;
  const expandedRef = useRef(expandedModules);
  expandedRef.current = expandedModules;
  const selectedIdRef = useRef(selectedId);
  selectedIdRef.current = selectedId;

  const scope: LayerScope = onlyPureL0 ? 'l0' : 'full';

  const handleToggleLayer = useCallback((moduleId: ExpandableModuleId) => {
    const next = new Set(expandedRef.current);
    const willCollapse = next.has(moduleId);
    if (willCollapse) {
      next.delete(moduleId);
    } else {
      next.add(moduleId);
    }
    setExpandedModules(next);

    // Linked close: collapsing the layer that hosts the open inspector closes the inspector
    if (willCollapse && selectedIdRef.current) {
      const node = findCoreNode(selectedIdRef.current);
      if (node && node.module === moduleId) {
        stageRef.current?.select(null);
        setSelectedId(null);
      }
    }
  }, []);

  useEffect(() => {
    const canvas = canvasRef.current;
    const host = hostRef.current;
    if (!canvas || !host) return;
    const stage = new PanoramaStage(canvas, host, {
      onChange: (snapshot) => {
        setZoomText(snapshot.zoomText);
        setSelectedId(snapshot.selectedId);
      },
      onToggleLayer: handleToggleLayer,
    });
    stageRef.current = stage;
    return () => {
      stage.destroy();
      stageRef.current = null;
    };
  }, [handleToggleLayer]);

  const uiState = useMemo(
    () => ({
      tier,
      scope,
      expandedModules,
      showPssp,
      showCapability: tier === 'full',
      showFirewall,
      caseId: tier === 'full' ? caseId : ('none' as CaseId),
    }),
    [tier, scope, expandedModules, showPssp, showFirewall, caseId],
  );

  useEffect(() => {
    stageRef.current?.setUi(uiState);
  }, [uiState]);

  const handleToggleOnlyPureL0 = () => {
    const next = !onlyPureL0Ref.current;
    setOnlyPureL0(next);
    // Always reset L0.5 to collapsed empty title so unchecking brings back an empty L0.5 block
    if (expandedRef.current.has('L05')) {
      const copy = new Set(expandedRef.current);
      copy.delete('L05');
      setExpandedModules(copy);
    }
    if (next && selectedIdRef.current) {
      const node = findCoreNode(selectedIdRef.current);
      if (node && node.module === 'L05') {
        stageRef.current?.select(null);
        setSelectedId(null);
      }
    }
  };

  const handleToggleFullPanorama = () => {
    if (tier === 'layered') {
      // Enter Tier 2 (`full`): carry `onlyPureL0` in, default PSSP=on, Firewall=off, Case=none
      setShowPssp(true);
      setShowFirewall(false);
      setCaseId('none');
      setTier('full');
    } else {
      // Exit Tier 2 back to Tier 1 (`layered`): collapse all previously opened layers & close inspector
      setExpandedModules(new Set<string>());
      setCaseId('none');
      setSelectedId(null);
      stageRef.current?.select(null);
      setTier('layered');
    }
  };

  const handleToggleCase = (targetCase: Exclude<CaseId, 'none'>) => {
    setCaseId((prev) => (prev === targetCase ? 'none' : targetCase));
  };

  const selected = selectedId ? findCoreNode(selectedId) : undefined;
  const activeCase = tier === 'full' && caseId !== 'none' ? evidenceCase(caseId) : null;
  const links = selectedId && tier === 'full' ? linkedNodes(selectedId, uiState) : [];

  return (
    <section
      className={`panorama-view ${tier === 'layered' ? 'is-layered' : 'is-full'}`}
      data-testid="panorama-view"
      aria-label="AI4S 全景本体"
    >
      <header className="panorama-toolbar">
        <p className="panorama-eyebrow">ONTOLOGY ATLAS / V1.0</p>
        <div className="panorama-title-row">
          <h1 className="panorama-title" data-testid="panorama-title">
            AI4S 全景本体
          </h1>
          {tier === 'full' && (
            <p className="panorama-stats" data-testid="panorama-count">
              <span className="panorama-stat">{visibleClassCount(scope)}</span>
              <span className="panorama-stat-label">类</span>
              <span className="panorama-stat is-copper">{visibleRelationCount(scope)}</span>
              <span className="panorama-stat-label">关系</span>
            </p>
          )}
        </div>

        <div className="panorama-controls" data-testid="panorama-controls">
          <button
            type="button"
            className="panorama-btn is-primary"
            data-testid="panorama-scope-l0"
            aria-pressed={onlyPureL0}
            onClick={handleToggleOnlyPureL0}
          >
            仅 Pure L0
          </button>
          <button
            type="button"
            className="panorama-btn is-primary"
            data-testid="panorama-toggle-full"
            aria-pressed={tier === 'full'}
            onClick={handleToggleFullPanorama}
          >
            完整全景
          </button>

          {tier === 'full' && (
            <>
              <button
                type="button"
                className="panorama-btn is-soft"
                data-testid="panorama-toggle-pssp"
                aria-pressed={showPssp}
                onClick={() => setShowPssp((value) => !value)}
              >
                PSSP 主链
              </button>
              <button
                type="button"
                className="panorama-btn is-soft"
                data-testid="panorama-toggle-firewall"
                aria-pressed={showFirewall}
                onClick={() => setShowFirewall((value) => !value)}
              >
                防幻觉红线
              </button>
              <div className="panorama-group" role="group" aria-label="实证案例">
                {THREE_CASES.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className="panorama-btn is-case"
                    data-testid={`panorama-${item.id}`}
                    aria-pressed={caseId === item.id}
                    onClick={() => handleToggleCase(item.id)}
                  >
                    {item.label}
                  </button>
                ))}
              </div>
              <button
                type="button"
                className="panorama-btn"
                data-testid="panorama-reset-view"
                onClick={() => stageRef.current?.reset()}
              >
                重置视图
              </button>
            </>
          )}
        </div>

        {activeCase && (
          <div className="panorama-case" data-testid="panorama-case-banner" role="status">
            <p className="panorama-case-kicker">{activeCase.badge}</p>
            <p className="panorama-case-title">{activeCase.title}</p>
            <p className="panorama-case-summary">{activeCase.summary}</p>
            <p className="panorama-case-evidence">{activeCase.evidence}</p>
          </div>
        )}

        {tier === 'full' && (
          <ul className="panorama-legend" data-testid="panorama-legend">
            <li>
              <span className="marker marker-entity" />
              实体
            </li>
            <li>
              <span className="marker marker-relation" />
              关系
            </li>
            <li>
              <span className="marker marker-attribute" />
              能力插头
            </li>
            <li>
              <span className="marker marker-metric" />
              指标
            </li>
            <li>
              <span className="marker marker-explicit" />
              显式关系
            </li>
            <li>
              <span className="marker marker-inherited" />
              继承或外挂
            </li>
          </ul>
        )}
      </header>

      <div className="panorama-stage-wrap" ref={hostRef}>
        <canvas
          ref={canvasRef}
          className="panorama-canvas"
          data-testid="panorama-canvas"
          aria-label="AI4S 全景本体图谱"
        />
        {tier === 'full' && (
          <div className="panorama-zoom" data-testid="panorama-zoom-controls">
            <button
              type="button"
              className="panorama-btn"
              data-testid="panorama-zoom-out"
              aria-label="缩小"
              onClick={() => stageRef.current?.zoomBy(0.87)}
            >
              −
            </button>
            <span className="panorama-zoom-text" data-testid="panorama-zoom">
              {zoomText}
            </span>
            <button
              type="button"
              className="panorama-btn"
              data-testid="panorama-zoom-in"
              aria-label="放大"
              onClick={() => stageRef.current?.zoomBy(1.15)}
            >
              +
            </button>
          </div>
        )}
        {selected && (
          <aside className="panorama-inspector" data-testid="panorama-inspector" aria-label="节点说明">
            <div className="panorama-inspector-head">
              <div>
                <p className="panorama-kicker">
                  {selected.layer} · {MODULE_LABEL[selected.module] ?? selected.module}
                </p>
                <h2>{selected.label}</h2>
                <p className="panorama-en">{selected.en}</p>
              </div>
              <button
                type="button"
                className="panorama-btn"
                data-testid="panorama-inspector-close"
                onClick={() => stageRef.current?.select(null)}
              >
                关闭
              </button>
            </div>
            <div className="panorama-field" data-testid="panorama-field-def">
              <span>形式定义</span>
              <p>{selected.def}</p>
            </div>
            <div className="panorama-field" data-testid="panorama-field-ext">
              <span>外部标准对齐</span>
              <p>{selected.ext}</p>
            </div>
            <div className="panorama-field" data-testid="panorama-field-int">
              <span>内部三域映射</span>
              <p>{selected.int}</p>
            </div>
            <div className="panorama-field" data-testid="panorama-field-boundary">
              <span>防幻觉边界</span>
              <p>{selected.boundary}</p>
            </div>
            {links.length > 0 && (
              <div className="panorama-field">
                <span>直接关联</span>
                <div className="panorama-links">
                  {links.map((link) => (
                    <button
                      key={`${link.id}-${link.code}`}
                      type="button"
                      className="panorama-btn"
                      onClick={() => stageRef.current?.select(link.id)}
                    >
                      {link.code} {link.label}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </aside>
        )}
      </div>
    </section>
  );
};
