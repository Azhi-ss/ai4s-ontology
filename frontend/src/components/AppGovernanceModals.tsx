import React, { useEffect } from 'react';
import { ChromeIconButton, CloseModalIcon } from './common/ChromeIconButtons';
import {
  ATLAS_V1_MODULES,
  ATLAS_V1_MODULE_MAP,
  type AtlasModuleId,
  type DomainRulesResponse,
  type ProcessStageId,
} from '../types/ontology';
import { formatDisplayVersion, formatVersionTitle } from '../utils/versionFormat';

export interface ProposalDraftState {
  target_code: string | null;
  stage: ProcessStageId | null;
  module_id: AtlasModuleId | null;
  gap_id: string | null;
  title: string;
  rationale: string;
  proposed_change_text: string;
}

interface AppGovernanceModalsProps {
  domainName: string;
  selectedVersion: string;
  rulesDrawerOpen: boolean;
  rulesData: DomainRulesResponse | null;
  rulesLoading: boolean;
  rulesError: string | null;
  onCloseRulesDrawer: () => void;
  proposalDraft: ProposalDraftState | null;
  proposalBusy: boolean;
  proposalError: string | null;
  onChangeProposalDraft: (next: ProposalDraftState) => void;
  onCloseProposalModal: () => void;
  onSubmitProposal: (e: React.FormEvent) => void;
}

export const AppGovernanceModals: React.FC<AppGovernanceModalsProps> = ({
  domainName,
  selectedVersion,
  rulesDrawerOpen,
  rulesData,
  rulesLoading,
  rulesError,
  onCloseRulesDrawer,
  proposalDraft,
  proposalBusy,
  proposalError,
  onChangeProposalDraft,
  onCloseProposalModal,
  onSubmitProposal,
}) => {
  useEffect(() => {
    if (!rulesDrawerOpen && !proposalDraft) return undefined;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      if (proposalDraft) {
        onCloseProposalModal();
      } else if (rulesDrawerOpen) {
        onCloseRulesDrawer();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [rulesDrawerOpen, proposalDraft, onCloseRulesDrawer, onCloseProposalModal]);

  return (
    <>
      {rulesDrawerOpen && (
        <div
          className="drawer-backdrop"
          role="presentation"
          onClick={onCloseRulesDrawer}
        >
          <div
            className="drawer-panel"
            data-testid="rules-drawer"
            role="dialog"
            aria-modal="true"
            aria-label="领域抽取规则抽屉"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="drawer-head-nowrap">
              <div className="drawer-head-main">
                <h2 style={{ fontSize: '18px', fontWeight: 700 }}>
                  {domainName} · 抽取规则 (domain-rules.txt)
                </h2>
                <p
                  className="meta-text"
                  title={formatVersionTitle(selectedVersion)}
                >
                  绑定发布版：{formatDisplayVersion(selectedVersion)}
                </p>
              </div>
              <ChromeIconButton
                label="关闭"
                title="关闭抽取规则抽屉"
                icon={<CloseModalIcon size={16} />}
                onClick={onCloseRulesDrawer}
              />
            </div>

            {rulesLoading ? (
              <p className="meta-text">正在读取领域抽取规则…</p>
            ) : rulesError ? (
              <div className="banner banner-error">
                <span>{rulesError}</span>
              </div>
            ) : rulesData ? (
              <div className="stack-md">
                <div className="subtle-region stack-sm">
                  <span className="field-label">领域抽取补充规则正文</span>
                  <pre className="bash-output-pre" style={{ maxHeight: '320px' }}>
                    {rulesData.domain_rules || '（当前版本未配置领域抽取规则）'}
                  </pre>
                </div>
                {rulesData.prompt_preview && (
                  <div className="subtle-region stack-sm">
                    <span className="field-label">插件宿主提示词组装预览</span>
                    <pre className="bash-output-pre" style={{ maxHeight: '260px' }}>
                      {rulesData.prompt_preview}
                    </pre>
                  </div>
                )}
              </div>
            ) : null}
          </div>
        </div>
      )}

      {proposalDraft && (
        <div
          className="modal-backdrop"
          role="presentation"
          onClick={onCloseProposalModal}
        >
          <form
            className="modal-card form-grid"
            role="dialog"
            aria-modal="true"
            aria-label="发起变更提案"
            onClick={(e) => e.stopPropagation()}
            onSubmit={onSubmitProposal}
          >
            <div className="drawer-head-nowrap">
              <h2 className="drawer-head-main" style={{ fontSize: '16px', fontWeight: 700 }}>
                发起变更提案
              </h2>
              <button
                type="button"
                className="drawer-close-btn"
                onClick={onCloseProposalModal}
              >
                取消
              </button>
            </div>

            <div className="row-wrap">
              {proposalDraft.target_code && (
                <span className="tag code-id">目标：{proposalDraft.target_code}</span>
              )}
              {proposalDraft.module_id && (
                <span className="tag tag-selected">
                  模块：{ATLAS_V1_MODULE_MAP[proposalDraft.module_id].name}
                </span>
              )}
              {proposalDraft.stage && <span className="tag">环节：{proposalDraft.stage}</span>}
              {proposalDraft.gap_id && (
                <span className="tag tag-warning code-id">
                  缺口：{proposalDraft.gap_id}
                </span>
              )}
            </div>

            <div className="field-group">
              <label className="field-label" htmlFor="proposal-module-select">
                归属全景模块（可选）
              </label>
              <select
                id="proposal-module-select"
                data-testid="proposal-module-select"
                value={proposalDraft.module_id ?? ''}
                onChange={(e) =>
                  onChangeProposalDraft({
                    ...proposalDraft,
                    module_id: (e.target.value || null) as AtlasModuleId | null,
                  })
                }
              >
                <option value="">不限 / 跨模块</option>
                {ATLAS_V1_MODULES.map((mod) => (
                  <option key={mod.id} value={mod.id}>
                    {mod.name}
                  </option>
                ))}
              </select>
            </div>

            <div className="field-group">
              <label className="field-label" htmlFor="proposal-title-input">
                提案标题 *
              </label>
              <input
                id="proposal-title-input"
                data-testid="proposal-title-input"
                type="text"
                required
                value={proposalDraft.title}
                onChange={(e) =>
                  onChangeProposalDraft({ ...proposalDraft, title: e.target.value })
                }
              />
            </div>

            <div className="field-group">
              <label className="field-label" htmlFor="proposal-rationale-input">
                修订理由与依据 *
              </label>
              <textarea
                id="proposal-rationale-input"
                data-testid="proposal-rationale-input"
                rows={3}
                required
                value={proposalDraft.rationale}
                onChange={(e) =>
                  onChangeProposalDraft({ ...proposalDraft, rationale: e.target.value })
                }
                placeholder="说明需要补充或修订的定义、关系约束或文献证据"
              />
            </div>

            <div className="field-group">
              <label className="field-label" htmlFor="proposal-change-input">
                建议变更内容 (JSON)
              </label>
              <textarea
                id="proposal-change-input"
                rows={4}
                value={proposalDraft.proposed_change_text}
                onChange={(e) =>
                  onChangeProposalDraft({
                    ...proposalDraft,
                    proposed_change_text: e.target.value,
                  })
                }
              />
            </div>

            {proposalError && (
              <div className="banner banner-error">
                <span>{proposalError}</span>
              </div>
            )}

            <div className="row-wrap">
              <button
                type="submit"
                className="btn-primary"
                data-testid="btn-submit-proposal"
                disabled={proposalBusy}
              >
                {proposalBusy ? '正在提交…' : '提交变更提案'}
              </button>
            </div>
          </form>
        </div>
      )}
    </>
  );
};
