import React from 'react';

export const LazyAtlasCanvas = React.lazy(() =>
  import('./AtlasCanvas').then((m) => ({ default: m.AtlasCanvas })),
);

export const LazyAgentHubWorkspace = React.lazy(() =>
  import('./AgentHubWorkspace').then((m) => ({ default: m.AgentHubWorkspace })),
);

export const LazyReviewReleaseCenter = React.lazy(() =>
  import('./ReviewReleaseCenter').then((m) => ({
    default: m.ReviewReleaseCenter,
  })),
);

export const LazyGapDrawer = React.lazy(() =>
  import('./GapDrawer').then((m) => ({ default: m.GapDrawer })),
);

export const LazyViewFallback: React.FC<{ label?: string }> = ({
  label = '正在加载工作区模块…',
}) => (
  <div
    className="lazy-view-fallback"
    role="status"
    aria-live="polite"
    data-testid="lazy-view-fallback"
  >
    <span className="lazy-view-spinner" aria-hidden="true" />
    <span>{label}</span>
  </div>
);
