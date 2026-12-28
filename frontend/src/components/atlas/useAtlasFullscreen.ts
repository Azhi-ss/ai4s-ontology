import { useCallback, useEffect, useRef, useState } from 'react';

export interface UseAtlasFullscreenOptions {
  enabled?: boolean;
  showAllLabels: boolean;
  onShowAllLabelsChange: (checked: boolean) => void;
  onRequestFitView?: () => void;
  hasOpenSubLayer?: boolean;
  onAfterEnter?: () => void;
  onAfterExit?: () => void;
}

export interface AtlasFullscreenController {
  isFullscreen: boolean;
  enterFullscreen: () => void;
  exitFullscreen: () => void;
  toggleFullscreen: () => void;
  handleShowAllLabelsChange: (checked: boolean) => void;
}

function hasActiveFloatingOverlay(): boolean {
  if (typeof document === 'undefined') return false;
  return Boolean(
    document.querySelector('[data-atlas-select-portal="true"]') ||
      document.querySelector('.drawer-backdrop') ||
      document.querySelector('.pano-drawer-backdrop') ||
      document.querySelector('.builder-switch-modal-backdrop') ||
      document.querySelector('.modal-backdrop:not(.builder-wide-modal-backdrop)'),
  );
}

/**
 * Shared fullscreen controller for AntV G6 Atlas stages.
 * - Locks document/body scroll while fullscreen is active.
 * - Auto-enables `showAllLabels` on enter and restores the prior value on exit
 *   unless the user explicitly toggled the checkbox during fullscreen.
 * - Handles Escape while yielding to higher-priority sub-drawers / dropdown portals.
 */
export function useAtlasFullscreen({
  enabled = true,
  showAllLabels,
  onShowAllLabelsChange,
  onRequestFitView,
  hasOpenSubLayer = false,
  onAfterEnter,
  onAfterExit,
}: UseAtlasFullscreenOptions): AtlasFullscreenController {
  const [isFullscreen, setIsFullscreen] = useState(false);

  const isFullscreenRef = useRef(isFullscreen);
  isFullscreenRef.current = isFullscreen;

  const showAllLabelsRef = useRef(showAllLabels);
  showAllLabelsRef.current = showAllLabels;

  const preFullscreenLabelsRef = useRef<boolean>(false);
  const labelsManuallyChangedRef = useRef<boolean>(false);
  const fitRaf1Ref = useRef<number | null>(null);
  const fitRaf2Ref = useRef<number | null>(null);
  const fitTimerRef = useRef<number | null>(null);

  const cancelFitTimers = useCallback(() => {
    if (typeof window === 'undefined') return;
    if (fitRaf1Ref.current !== null) {
      window.cancelAnimationFrame(fitRaf1Ref.current);
      fitRaf1Ref.current = null;
    }
    if (fitRaf2Ref.current !== null) {
      window.cancelAnimationFrame(fitRaf2Ref.current);
      fitRaf2Ref.current = null;
    }
    if (fitTimerRef.current !== null) {
      window.clearTimeout(fitTimerRef.current);
      fitTimerRef.current = null;
    }
  }, []);

  const scheduleFitView = useCallback(() => {
    if (!onRequestFitView || typeof window === 'undefined') return;
    cancelFitTimers();
    // Wait two frames so CSS grid/fixed geometry settles cleanly before refitting
    fitRaf1Ref.current = window.requestAnimationFrame(() => {
      fitRaf1Ref.current = null;
      fitRaf2Ref.current = window.requestAnimationFrame(() => {
        fitRaf2Ref.current = null;
        onRequestFitView();
        fitTimerRef.current = window.setTimeout(() => {
          fitTimerRef.current = null;
          onRequestFitView();
        }, 120);
      });
    });
  }, [cancelFitTimers, onRequestFitView]);

  useEffect(() => cancelFitTimers, [cancelFitTimers]);

  const enterFullscreen = useCallback(() => {
    if (!enabled || isFullscreenRef.current) return;
    preFullscreenLabelsRef.current = showAllLabelsRef.current;
    labelsManuallyChangedRef.current = false;
    isFullscreenRef.current = true;
    setIsFullscreen(true);
    if (!showAllLabelsRef.current) {
      onShowAllLabelsChange(true);
    }
    onAfterEnter?.();
    scheduleFitView();
  }, [enabled, onAfterEnter, onShowAllLabelsChange, scheduleFitView]);

  const exitFullscreen = useCallback(() => {
    if (!isFullscreenRef.current) return;
    isFullscreenRef.current = false;
    setIsFullscreen(false);
    if (!labelsManuallyChangedRef.current) {
      onShowAllLabelsChange(preFullscreenLabelsRef.current);
    }
    labelsManuallyChangedRef.current = false;
    onAfterExit?.();
    scheduleFitView();
  }, [onAfterExit, onShowAllLabelsChange, scheduleFitView]);

  const toggleFullscreen = useCallback(() => {
    if (isFullscreenRef.current) {
      exitFullscreen();
    } else {
      enterFullscreen();
    }
  }, [enterFullscreen, exitFullscreen]);

  const handleShowAllLabelsChange = useCallback(
    (checked: boolean) => {
      if (isFullscreenRef.current) {
        labelsManuallyChangedRef.current = true;
      }
      onShowAllLabelsChange(checked);
    },
    [onShowAllLabelsChange],
  );

  useEffect(() => {
    if (!enabled && isFullscreenRef.current) {
      exitFullscreen();
    }
  }, [enabled, exitFullscreen]);

  useEffect(() => {
    if (!isFullscreen || typeof document === 'undefined') return undefined;
    const prevBodyOverflow = document.body.style.overflow;
    const prevHtmlOverflow = document.documentElement.style.overflow;
    document.body.style.overflow = 'hidden';
    document.documentElement.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = prevBodyOverflow;
      document.documentElement.style.overflow = prevHtmlOverflow;
    };
  }, [isFullscreen]);

  useEffect(() => {
    if (!isFullscreen || typeof window === 'undefined') return undefined;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.defaultPrevented) return;
      if (hasOpenSubLayer || hasActiveFloatingOverlay()) return;
      e.preventDefault();
      e.stopPropagation();
      exitFullscreen();
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [exitFullscreen, hasOpenSubLayer, isFullscreen]);

  return {
    isFullscreen,
    enterFullscreen,
    exitFullscreen,
    toggleFullscreen,
    handleShowAllLabelsChange,
  };
}
