import React, { useCallback, useEffect, useRef, useState } from 'react';

const DEFAULT_SPLIT_PCT = 48;
const MIN_SPLIT_PCT = 28;
const MAX_SPLIT_PCT = 72;
const STORAGE_KEY = 'qa-split-left-pct';

function clampPct(value: number, min = MIN_SPLIT_PCT, max = MAX_SPLIT_PCT): number {
  if (!Number.isFinite(value)) return DEFAULT_SPLIT_PCT;
  return Math.round(Math.min(max, Math.max(min, value)) * 10) / 10;
}

function readStoredPct(): number {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return DEFAULT_SPLIT_PCT;
    const parsed = Number.parseFloat(raw);
    return Number.isFinite(parsed) ? clampPct(parsed) : DEFAULT_SPLIT_PCT;
  } catch {
    return DEFAULT_SPLIT_PCT;
  }
}

export function useSplitPaneRatio() {
  const [leftPct, setLeftPct] = useState<number>(() => readStoredPct());
  const [isDragging, setIsDragging] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const cleanupRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    try {
      window.localStorage.setItem(STORAGE_KEY, String(leftPct));
    } catch {
      // Ignore storage quota / privacy mode errors
    }
  }, [leftPct]);

  useEffect(() => {
    return () => {
      cleanupRef.current?.();
    };
  }, []);

  const resetRatio = useCallback(() => {
    setLeftPct(DEFAULT_SPLIT_PCT);
  }, []);

  const handlePointerDown = useCallback((e: React.PointerEvent<HTMLDivElement>) => {
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    const host = containerRef.current;
    if (!host) return;
    e.preventDefault();

    cleanupRef.current?.();
    setIsDragging(true);
    const prevUserSelect = document.body.style.userSelect;
    const prevCursor = document.body.style.cursor;
    document.body.style.userSelect = 'none';
    document.body.style.cursor = 'col-resize';

    const updateFromClientX = (clientX: number) => {
      const rect = host.getBoundingClientRect();
      if (rect.width <= 0) return;
      const pct = ((clientX - rect.left) / rect.width) * 100;
      setLeftPct(clampPct(pct));
    };

    const onMove = (ev: PointerEvent) => {
      updateFromClientX(ev.clientX);
    };

    const cleanup = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', cleanup);
      window.removeEventListener('pointercancel', cleanup);
      document.body.style.userSelect = prevUserSelect;
      document.body.style.cursor = prevCursor;
      setIsDragging(false);
      cleanupRef.current = null;
    };

    cleanupRef.current = cleanup;
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', cleanup);
    window.addEventListener('pointercancel', cleanup);
  }, []);

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent<HTMLDivElement>) => {
      if (e.key === 'ArrowLeft') {
        e.preventDefault();
        setLeftPct((prev) => clampPct(prev - 2));
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        setLeftPct((prev) => clampPct(prev + 2));
      } else if (e.key === 'Home') {
        e.preventDefault();
        setLeftPct(MIN_SPLIT_PCT);
      } else if (e.key === 'End') {
        e.preventDefault();
        setLeftPct(MAX_SPLIT_PCT);
      } else if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        resetRatio();
      }
    },
    [resetRatio],
  );

  return {
    leftPct,
    isDragging,
    containerRef,
    resetRatio,
    handlePointerDown,
    handleKeyDown,
  };
}

interface QaSplitResizerProps {
  leftPct: number;
  isDragging: boolean;
  onPointerDown: (e: React.PointerEvent<HTMLDivElement>) => void;
  onKeyDown: (e: React.KeyboardEvent<HTMLDivElement>) => void;
  onReset: () => void;
}

export const QaSplitResizer: React.FC<QaSplitResizerProps> = ({
  leftPct,
  isDragging,
  onPointerDown,
  onKeyDown,
  onReset,
}) => {
  const rightPct = Math.round((100 - leftPct) * 10) / 10;
  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label="调整左右阅读区与科研画板宽度比例"
      aria-valuenow={Math.round(leftPct)}
      aria-valuemin={MIN_SPLIT_PCT}
      aria-valuemax={MAX_SPLIT_PCT}
      tabIndex={0}
      data-testid="qa-split-resizer"
      className={`qa-split-resizer ${isDragging ? 'is-dragging' : ''}`}
      title={`当前比例 ${Math.round(leftPct)}% / ${Math.round(rightPct)}%（左右拖拽调整，双击恢复默认）`}
      onPointerDown={onPointerDown}
      onKeyDown={onKeyDown}
      onDoubleClick={onReset}
    >
      <span className="qa-split-resizer-grip" aria-hidden="true" />
    </div>
  );
};
