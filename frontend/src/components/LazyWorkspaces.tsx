import React, { Suspense } from 'react';

// Keep one import promise so route prefetching and the lazy boundary share the
// same network request and module evaluation.
let atlasCanvasImport: Promise<typeof import('./AtlasCanvas')> | null = null;
const loadAtlasCanvas = () => {
  atlasCanvasImport ??= import('./AtlasCanvas');
  return atlasCanvasImport;
};

export const LazyAtlasCanvas = React.lazy(() =>
  loadAtlasCanvas().then((m) => ({ default: m.AtlasCanvas })),
);

export const preloadAtlasCanvas = (): void => {
  const pending = loadAtlasCanvas();
  void pending.catch(() => {
    // A transient chunk failure must not poison the shared promise forever.
    // Keep a newer successful/retried import intact if one has already begun.
    if (atlasCanvasImport === pending) atlasCanvasImport = null;
  });
};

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

interface LazyChunkErrorBoundaryProps {
  resetKey?: string;
  children: React.ReactNode;
}

interface LazyChunkErrorBoundaryState {
  hasError: boolean;
}

export class LazyChunkErrorBoundary extends React.Component<
  LazyChunkErrorBoundaryProps,
  LazyChunkErrorBoundaryState
> {
  state: LazyChunkErrorBoundaryState = { hasError: false };

  static getDerivedStateFromError(): LazyChunkErrorBoundaryState {
    return { hasError: true };
  }

  componentDidUpdate(prevProps: LazyChunkErrorBoundaryProps): void {
    if (this.state.hasError && prevProps.resetKey !== this.props.resetKey) {
      this.setState({ hasError: false });
    }
  }

  render(): React.ReactNode {
    if (this.state.hasError) {
      return (
        <div
          className="lazy-view-error"
          role="alert"
          data-testid="lazy-chunk-error"
        >
          <strong className="lazy-view-error-title">
            版本已更新，页面模块加载失败
          </strong>
          <p className="lazy-view-error-desc">
            检测到应用资源已发布新版本或网络暂时中断，请刷新页面以加载最新资源。
          </p>
          <button
            type="button"
            className="btn-primary"
            onClick={() => window.location.reload()}
          >
            版本已更新，点击刷新页面
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}

export const LazyWorkspaceBoundary: React.FC<{
  label?: string;
  resetKey?: string;
  fallback?: React.ReactNode;
  children: React.ReactNode;
}> = ({ label, resetKey, fallback, children }) => (
  <LazyChunkErrorBoundary resetKey={resetKey}>
    <Suspense
      fallback={
        fallback !== undefined ? fallback : <LazyViewFallback label={label} />
      }
    >
      {children}
    </Suspense>
  </LazyChunkErrorBoundary>
);
