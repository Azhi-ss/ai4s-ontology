import React, { useEffect, useState } from 'react';
import { apiClient } from '../api/client';
import type {
  OntologyBundle,
  QaAskResponse,
  QaPathResult,
  QaSearchHit,
} from '../types/ontology';

type QaTab = 'paths' | 'search' | 'ask';

interface QaExplorerDrawerProps {
  open: boolean;
  domainId: string;
  domainName: string;
  version: string;
  bundle: OntologyBundle | null;
  initialTab?: QaTab;
  initialStartCode?: string;
  initialTargetCode?: string;
  onClose: () => void;
  onLocateNode: (code: string) => void;
}

export const QaExplorerDrawer: React.FC<QaExplorerDrawerProps> = ({
  open,
  domainId,
  domainName,
  version,
  bundle,
  initialTab = 'paths',
  initialStartCode = '',
  initialTargetCode = '',
  onClose,
  onLocateNode,
}) => {
  const [activeTab, setActiveTab] = useState<QaTab>(initialTab);

  // Path walk state
  const [startCode, setStartCode] = useState(initialStartCode);
  const [targetCode, setTargetCode] = useState(initialTargetCode);
  const [targetStage, setTargetStage] = useState('');
  const [maxHops, setMaxHops] = useState(5);
  const [pathsLoading, setPathsLoading] = useState(false);
  const [pathsError, setPathsError] = useState<string | null>(null);
  const [pathsResult, setPathsResult] = useState<QaPathResult[] | null>(null);

  // Search state
  const [searchQuery, setSearchQuery] = useState('');
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [searchHits, setSearchHits] = useState<QaSearchHit[] | null>(null);

  // Ask state
  const [askQuestion, setAskQuestion] = useState('');
  const [askLoading, setAskLoading] = useState(false);
  const [askError, setAskError] = useState<string | null>(null);
  const [askResponse, setAskResponse] = useState<QaAskResponse | null>(null);

  useEffect(() => {
    if (open) {
      setActiveTab(initialTab);
      if (initialStartCode) setStartCode(initialStartCode);
      if (initialTargetCode) setTargetCode(initialTargetCode);
    }
  }, [open, initialTab, initialStartCode, initialTargetCode]);

  useEffect(() => {
    setPathsResult(null);
    setPathsError(null);
    setSearchHits(null);
    setSearchError(null);
    setAskResponse(null);
    setAskError(null);
  }, [domainId, version]);

  if (!open) return null;

  const entitySuggestions = (bundle?.entity_types ?? []).slice(0, 8);

  const handleRunPathWalk = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!startCode.trim()) {
      setPathsError('请填写起点概念编码（如工艺步骤编码）。');
      return;
    }
    setPathsLoading(true);
    setPathsError(null);
    try {
      const res = await apiClient.qaPaths(domainId, {
        start_code: startCode.trim(),
        target_code: targetCode.trim() || undefined,
        target_stage: targetStage || undefined,
        max_hops: maxHops,
        version,
      });
      setPathsResult(res.paths ?? []);
    } catch (err) {
      setPathsError(err instanceof Error ? err.message : '路径走查失败');
    } finally {
      setPathsLoading(false);
    }
  };

  const handleRunSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!searchQuery.trim()) {
      setSearchError('请输入检索关键词（概念、指标、单位、DOI 或引句片段）。');
      return;
    }
    setSearchLoading(true);
    setSearchError(null);
    try {
      const res = await apiClient.qaSearch(domainId, searchQuery.trim(), version);
      setSearchHits(res.results ?? []);
    } catch (err) {
      setSearchError(err instanceof Error ? err.message : '全文检索失败');
    } finally {
      setSearchLoading(false);
    }
  };

  const handleRunAsk = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!askQuestion.trim()) {
      setAskError('请输入需要基于当前本体发布版作答的问题。');
      return;
    }
    setAskLoading(true);
    setAskError(null);
    try {
      const res = await apiClient.qaAsk(domainId, askQuestion.trim(), version);
      setAskResponse(res);
    } catch (err) {
      setAskError(err instanceof Error ? err.message : '有据问答请求失败');
    } finally {
      setAskLoading(false);
    }
  };

  return (
    <div className="drawer-backdrop" role="presentation" onClick={onClose}>
      <div
        className="drawer-panel"
        data-testid="qa-drawer"
        role="dialog"
        aria-modal="true"
        aria-label="多跳路径走查与有据 TBox 问答抽屉"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
          <div>
            <h2 style={{ fontSize: '18px', fontWeight: 800 }}>
              {domainName} · 检索与路径走查
            </h2>
            <p className="meta-text mono">绑定发布版：{version}</p>
          </div>
          <button type="button" onClick={onClose}>
            关闭抽屉
          </button>
        </div>

        <div className="row-wrap" role="tablist" aria-label="检索问答模式">
          <button
            type="button"
            role="tab"
            data-testid="qa-tab-paths"
            aria-selected={activeTab === 'paths'}
            className={activeTab === 'paths' ? 'is-active' : ''}
            onClick={() => setActiveTab('paths')}
          >
            多跳路径走查
          </button>
          <button
            type="button"
            role="tab"
            data-testid="qa-tab-search"
            aria-selected={activeTab === 'search'}
            className={activeTab === 'search' ? 'is-active' : ''}
            onClick={() => setActiveTab('search')}
          >
            证据全文检索
          </button>
          <button
            type="button"
            role="tab"
            data-testid="qa-tab-ask"
            aria-selected={activeTab === 'ask'}
            className={activeTab === 'ask' ? 'is-active' : ''}
            onClick={() => setActiveTab('ask')}
          >
            有据 TBox 问答
          </button>
        </div>

        {/* Tab 1: Multi-hop Path Walk */}
        {activeTab === 'paths' && (
          <div className="stack-md">
            <form className="inner-box form-grid" onSubmit={handleRunPathWalk}>
              <div className="field-group">
                <label className="field-label" htmlFor="qa-start-input">
                  起点概念编码或名称关键词 *
                </label>
                <input
                  id="qa-start-input"
                  data-testid="qa-start-input"
                  type="text"
                  value={startCode}
                  onChange={(e) => setStartCode(e.target.value)}
                  placeholder="输入起点编码（如工序实体 code）"
                />
                {entitySuggestions.length > 0 && (
                  <div className="row-wrap">
                    <span className="meta-text">快捷填入：</span>
                    {entitySuggestions.slice(0, 4).map((ent) => (
                      <button
                        key={ent.code}
                        type="button"
                        onClick={() => setStartCode(ent.code)}
                      >
                        {ent.name}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              <div className="row-wrap">
                <div className="field-group" style={{ flex: '1 1 180px' }}>
                  <label className="field-label" htmlFor="qa-target-input">
                    终点编码（可选）
                  </label>
                  <input
                    id="qa-target-input"
                    data-testid="qa-target-input"
                    type="text"
                    value={targetCode}
                    onChange={(e) => setTargetCode(e.target.value)}
                    placeholder="如检测指标或结果编码"
                  />
                </div>
                <div className="field-group" style={{ flex: '1 1 150px' }}>
                  <label className="field-label" htmlFor="qa-stage-select">
                    目标工艺环节（可选）
                  </label>
                  <select
                    id="qa-stage-select"
                    value={targetStage}
                    onChange={(e) => setTargetStage(e.target.value)}
                  >
                    <option value="">不限环节</option>
                    <option value="recipe">实验与配方</option>
                    <option value="process">工艺过程</option>
                    <option value="characterize">表征与检测</option>
                    <option value="quality">质量控制</option>
                  </select>
                </div>
                <div className="field-group" style={{ width: '90px' }}>
                  <label className="field-label" htmlFor="qa-hops-input">
                    最大跳数
                  </label>
                  <input
                    id="qa-hops-input"
                    type="number"
                    min={1}
                    max={8}
                    value={maxHops}
                    onChange={(e) => setMaxHops(Number(e.target.value) || 5)}
                  />
                </div>
              </div>

              <button
                type="submit"
                className="btn-primary"
                data-testid="btn-run-path-walk"
                disabled={pathsLoading}
              >
                {pathsLoading ? '正在走查关系路径…' : '执行多跳走查'}
              </button>
            </form>

            {pathsError && (
              <div className="banner banner-error">
                <span>{pathsError}</span>
              </div>
            )}

            <div className="stack-sm" data-testid="qa-paths-result">
              {pathsResult === null ? (
                <p className="meta-text">
                  输入起点编码沿允许关系端点约束执行确定性多跳走查（如 工序 → 检测活动 → 检测结果/指标）。
                </p>
              ) : pathsResult.length === 0 ? (
                <div className="inner-box">
                  <p className="meta-text">在 {maxHops} 跳内未找到符合关系约束的连通路径。</p>
                </div>
              ) : (
                pathsResult.map((pathItem, idx) => {
                  const steps = pathItem.edges ?? pathItem.steps ?? [];
                  return (
                    <div key={idx} className="evidence-card stack-sm">
                      <span className="field-label">路径 {idx + 1}</span>
                      {steps.length > 0 ? (
                        <div className="row-wrap">
                          {steps.map((st, sIdx) => (
                            <React.Fragment key={sIdx}>
                              {sIdx === 0 && (
                                <button
                                  type="button"
                                  onClick={() => onLocateNode(st.from_code)}
                                >
                                  {st.from_name || st.from_code}
                                </button>
                              )}
                              <span className="tag tag-selected">
                                {st.relation_name || st.relation_code}
                              </span>
                              <button
                                type="button"
                                onClick={() => onLocateNode(st.to_code)}
                              >
                                {st.to_name || st.to_code}
                              </button>
                            </React.Fragment>
                          ))}
                        </div>
                      ) : (
                        <div className="row-wrap">
                          {pathItem.nodes.map((n, nIdx) => (
                            <React.Fragment key={n.code}>
                              {nIdx > 0 && <span className="meta-text">—</span>}
                              <button
                                type="button"
                                onClick={() => onLocateNode(n.code)}
                              >
                                {n.name || n.code}
                              </button>
                            </React.Fragment>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </div>
        )}

        {/* Tab 2: FTS5 Search */}
        {activeTab === 'search' && (
          <div className="stack-md">
            <form className="inner-box form-grid" onSubmit={handleRunSearch}>
              <div className="field-group">
                <label className="field-label" htmlFor="qa-search-input">
                  全文检索关键词（概念 / 指标 / 单位 / DOI / 原文引句）
                </label>
                <input
                  id="qa-search-input"
                  data-testid="qa-search-input"
                  type="search"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="例如：比容量、mAh/g、XRD、10.1016/..."
                />
              </div>
              <button
                type="submit"
                className="btn-primary"
                data-testid="btn-run-qa-search"
                disabled={searchLoading}
              >
                {searchLoading ? '正在检索…' : '检索概念与证据'}
              </button>
            </form>

            {searchError && (
              <div className="banner banner-error">
                <span>{searchError}</span>
              </div>
            )}

            <div className="stack-sm" data-testid="qa-search-result">
              {searchHits === null ? (
                <p className="meta-text">支持 SQLite FTS5 零模型全文检索。</p>
              ) : searchHits.length === 0 ? (
                <div className="inner-box">
                  <p className="meta-text">未检索到与「{searchQuery}」匹配的条目或引句。</p>
                </div>
              ) : (
                searchHits.map((hit, idx) => (
                  <article key={`${hit.code}-${idx}`} className="evidence-card stack-sm">
                    <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                      <div className="row-wrap">
                        <span className="tag">{hit.kind}</span>
                        <strong>{hit.name}</strong>
                      </div>
                      <button
                        type="button"
                        onClick={() => onLocateNode(hit.code)}
                      >
                        定位 {hit.code}
                      </button>
                    </div>
                    {hit.definition && (
                      <p className="meta-text prose-measure">{hit.definition}</p>
                    )}
                    {hit.units && hit.units.length > 0 && (
                      <p className="meta-text mono">单位：{hit.units.join(', ')}</p>
                    )}
                    {hit.dois && hit.dois.length > 0 && (
                      <p className="meta-text mono">DOI：{hit.dois.join(', ')}</p>
                    )}
                    {hit.evidence_quotes &&
                      hit.evidence_quotes.map((q, qIdx) => (
                        <blockquote key={qIdx} className="evidence-quote wrap-anywhere">
                          {q}
                        </blockquote>
                      ))}
                    {hit.snippet && !hit.evidence_quotes?.length && (
                      <p className="meta-text wrap-anywhere">{hit.snippet}</p>
                    )}
                  </article>
                ))
              )}
            </div>
          </div>
        )}

        {/* Tab 3: Citation-bound TBox QA */}
        {activeTab === 'ask' && (
          <div className="stack-md">
            <form className="inner-box form-grid" onSubmit={handleRunAsk}>
              <div className="field-group">
                <label className="field-label" htmlFor="qa-ask-input">
                  输入本体定义、关系或指标溯源问题
                </label>
                <textarea
                  id="qa-ask-input"
                  data-testid="qa-ask-input"
                  rows={3}
                  value={askQuestion}
                  onChange={(e) => setAskQuestion(e.target.value)}
                  placeholder="仅依据当前发布版命中子图与 EvidenceAnchor 作答，超出范围将严格拒答。"
                />
              </div>
              <button
                type="submit"
                className="btn-primary"
                data-testid="btn-run-qa-ask"
                disabled={askLoading}
              >
                {askLoading ? '正在生成有据回答…' : '提交有据问答'}
              </button>
            </form>

            {askError && (
              <div className="banner banner-error">
                <span>{askError}</span>
              </div>
            )}

            <div className="stack-sm" data-testid="qa-ask-result">
              {askResponse ? (
                <div className="inner-box stack-md">
                  <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                    <span
                      className={`tag ${
                        askResponse.refused ? 'tag-warning' : 'tag-success'
                      }`}
                    >
                      {askResponse.refused ? '超出证据范围·拒答' : '有据作答'}
                    </span>
                    <span className="meta-text mono">模式：{askResponse.mode}</span>
                  </div>

                  <p className="prose-measure" style={{ whiteSpace: 'pre-wrap' }}>
                    {askResponse.answer}
                  </p>

                  {askResponse.citations && askResponse.citations.length > 0 && (
                    <div className="stack-sm">
                      <span className="field-label">
                        引用证据 ({askResponse.citations.length})
                      </span>
                      {askResponse.citations.map((cit, cIdx) => (
                        <div key={cIdx} className="evidence-card">
                          <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                            <div className="row-wrap">
                              {cit.code && (
                                <button
                                  type="button"
                                  onClick={() => onLocateNode(cit.code!)}
                                >
                                  {cit.name || cit.code}
                                </button>
                              )}
                              {cit.version && (
                                <span className="tag mono">v{cit.version}</span>
                              )}
                            </div>
                            {cit.doi && (
                              <span className="meta-text mono">DOI: {cit.doi}</span>
                            )}
                          </div>
                          {cit.location && (
                            <span className="meta-text">位置：{cit.location}</span>
                          )}
                          {cit.quote && (
                            <blockquote className="evidence-quote wrap-anywhere">
                              {cit.quote}
                            </blockquote>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ) : (
                <p className="meta-text">
                  未命中证据支撑或未配置模型时，系统将严格拒答或仅返回确定性命中摘要，绝不编造结论。
                </p>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
