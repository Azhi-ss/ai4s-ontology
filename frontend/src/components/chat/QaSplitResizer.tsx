import React, { useCallback, useEffect, useRef, useState } from 'react';
import { scopedStorageKey } from '../../state/sessionStorageScope';

const DEFAULT_SPLIT_PCT = 52;
const MIN_SPLIT_PCT = 26;
const MAX_SPLIT_PCT = 76;
const STORAGE_KEY = 'qa-split-left-pct';

function clampPct(value: number, min = MIN_SPLIT_PCT, max = MAX_SPLIT_PCT): number {
  if (!Number.isFinite(value)) return DEFAULT_SPLIT_PCT;
  return Math.round(Math.min(max, Math.max(min, value)) * 10) / 10;
}

function readStoredPct(storageKey: string, defaultPct: number): number {
  try {
    const raw = window.localStorage.getItem(scopedStorageKey(storageKey));
    if (!raw) return defaultPct;
    const parsed = Number.parseFloat(raw);
    return Number.isFinite(parsed) ? clampPct(parsed) : defaultPct;
  } catch {
    return defaultPct;
  }
}

export function useSplitPaneRatio(opts?: { storageKey?: string; defaultPct?: number }) {
  const storageKey = opts?.storageKey ?? STORAGE_KEY;
  const defaultPct = opts?.defaultPct ?? DEFAULT_SPLIT_PCT;
  const [leftPct, setLeftPct] = useState<number>(() =>
    readStoredPct(storageKey, defaultPct),
  );
  const [isDragging, setIsDragging] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const cleanupRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    try {
      window.localStorage.setItem(scopedStorageKey(storageKey), String(leftPct));
    } catch {
      // Ignore storage quota / privacy mode errors
    }
  }, [leftPct, storageKey]);

  useEffect(() => {
    return () => {
      cleanupRef.current?.();
    };
  }, []);

  const resetRatio = useCallback(() => {
    setLeftPct(defaultPct);
  }, [defaultPct]);

  const cancelDrag = useCallback(() => {
    cleanupRef.current?.();
  }, []);

  const handlePointerDown = useCallback((e: React.PointerEvent<HTMLDivElement>) => {
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    const host = containerRef.current;
    if (!host) return;
    e.preventDefault();

    cleanupRef.current?.();
    const captureTarget = e.currentTarget;
    const pointerId = e.pointerId;
    try {
      captureTarget.setPointerCapture(pointerId);
    } catch {
      // Ignore unsupported synthetic pointer capture
    }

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
      window.removeEventListener('blur', cleanup);
      try {
        if (captureTarget.hasPointerCapture(pointerId)) {
          captureTarget.releasePointerCapture(pointerId);
        }
      } catch {
        // Ignore already-released pointer capture
      }
      document.body.style.userSelect = prevUserSelect;
      document.body.style.cursor = prevCursor;
      setIsDragging(false);
      cleanupRef.current = null;
    };

    cleanupRef.current = cleanup;
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', cleanup);
    window.addEventListener('pointercancel', cleanup);
    window.addEventListener('blur', cleanup);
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
    cancelDrag,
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
  onUnmount?: () => void;
  testId?: string;
  ariaLabel?: string;
}

export const QaSplitResizer: React.FC<QaSplitResizerProps> = ({
  leftPct,
  isDragging,
  onPointerDown,
  onKeyDown,
  onReset,
  onUnmount,
  testId = 'qa-split-resizer',
  ariaLabel = '调整左右阅读区与科研画板宽度比例',
}) => {
  useEffect(() => {
    return () => {
      onUnmount?.();
    };
  }, [onUnmount]);
  const rightPct = Math.round((100 - leftPct) * 10) / 10;
  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={ariaLabel}
      aria-valuenow={Math.round(leftPct)}
      aria-valuemin={MIN_SPLIT_PCT}
      aria-valuemax={MAX_SPLIT_PCT}
      tabIndex={0}
      data-testid={testId}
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
