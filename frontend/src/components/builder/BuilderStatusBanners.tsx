import React from 'react';
import type { RunningJobConflictSummary } from '../../types/ontology';
import { ChromeIconButton, CloseModalIcon } from '../common/ChromeIconButtons';

interface BuilderStatusBannersProps {
  lockConflict: {
    message: string;
    runningJob: RunningJobConflictSummary | null;
  } | null;
  errorBanner: string | null;
  uploadNotice: string | null;
  onDismissError: () => void;
  onDismissUploadNotice: () => void;
}

export const BuilderStatusBanners: React.FC<BuilderStatusBannersProps> = ({
  lockConflict,
  errorBanner,
  uploadNotice,
  onDismissError,
  onDismissUploadNotice,
}) => (
  <>
    {lockConflict && (
      <div
        className="surface-toolbar banner-error"
        data-testid="builder-lock-conflict-banner"
        role="alert"
      >
        <div className="stack-sm">
          <strong>409 Conflict · 当前建本体会话正在执行中</strong>
          <span>{lockConflict.message}</span>
          {lockConflict.runningJob && (
            <span className="meta-text">
              运行中任务：{lockConflict.runningJob.job_id}（
              {lockConflict.runningJob.domain_name || lockConflict.runningJob.domain_id} ·{' '}
              {lockConflict.runningJob.stage_label || lockConflict.runningJob.stage}）
            </span>
          )}
        </div>
      </div>
    )}

    {errorBanner && (
      <div className="surface-toolbar banner-error" role="alert">
        <span>{errorBanner}</span>
        <ChromeIconButton
          size="sm"
          label="关闭错误提示"
          icon={<CloseModalIcon size={15} />}
          onClick={onDismissError}
        />
      </div>
    )}

    {uploadNotice && (
      <div
        className="surface-toolbar banner-success"
        data-testid="builder-upload-notice"
        role="status"
      >
        <span>{uploadNotice}</span>
        <ChromeIconButton
          size="sm"
          label="关闭上传提示"
          icon={<CloseModalIcon size={15} />}
          onClick={onDismissUploadNotice}
        />
      </div>
    )}
  </>
);
