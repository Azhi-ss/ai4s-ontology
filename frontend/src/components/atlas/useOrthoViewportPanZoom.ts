import { useCallback, useEffect, useRef, useState } from 'react';
import type React from 'react';

export interface OrthoCameraState {
  zoom: number;
  panX: number;
  panY: number;
}

export interface OrthoBoundsBox {
  width: number;
  height: number;
}

export interface OrthoFocusAnchor {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface FitBoundsOptions {
  minZoom?: number;
  maxZoom?: number;
  focusAnchor?: OrthoFocusAnchor | null;
}

export const ORTHO_ZOOM_MIN = 0.25;
export const ORTHO_ZOOM_MAX = 2.4;
const DRAG_THRESHOLD_PX = 5;

function clampZoom(val: number, minZ = ORTHO_ZOOM_MIN, maxZ = ORTHO_ZOOM_MAX): number {
  return Math.max(minZ, Math.min(maxZ, Math.round(val * 1000) / 1000));
}

function isFormInputTarget(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false;
  return Boolean(target.closest('input, select, textarea'));
}

/**
 * Infinite-canvas viewport controller for Lens 1 (`继承与属性树`):
 * - Cursor-anchored trackpad pinch (`ctrlKey`) & wheel zoom (`{ passive: false }`)
 * - Smooth pointer drag panning (`> 5px` threshold) that never swallows short clicks
 * - Readable camera framing and idempotent fit-to-viewport helpers
 */
export function useOrthoViewportPanZoom(
  viewportRef: React.RefObject<HTMLDivElement | null>,
) {
  const [camera, setCamera] = useState<OrthoCameraState>({
    zoom: 1,
    panX: 0,
    panY: 0,
  });
  const [isDragging, setIsDragging] = useState(false);

  const cameraRef = useRef<OrthoCameraState>({ zoom: 1, panX: 0, panY: 0 });
  const dragRef = useRef<{
    pointerId: number;
    startClientX: number;
    startClientY: number;
    startPanX: number;
    startPanY: number;
    moved: boolean;
  } | null>(null);
  const suppressNextClickRef = useRef<boolean>(false);
  const suppressTimerRef = useRef<number | null>(null);

  const commitCamera = useCallback((next: OrthoCameraState) => {
    const normalized: OrthoCameraState = {
      zoom: Math.round(next.zoom * 1000) / 1000,
      panX: Math.round(next.panX * 10) / 10,
      panY: Math.round(next.panY * 10) / 10,
    };
    cameraRef.current = normalized;
    setCamera(normalized);
  }, []);

  const zoomAtPoint = useCallback(
    (clientX: number, clientY: number, nextZoomRaw: number, minZ = ORTHO_ZOOM_MIN) => {
      const host = viewportRef.current;
      if (!host) return;
      const rect = host.getBoundingClientRect();
      const mx = clientX - rect.left;
      const my = clientY - rect.top;
      const prev = cameraRef.current;
      const nextZoom = clampZoom(nextZoomRaw, minZ, ORTHO_ZOOM_MAX);
      if (Math.abs(nextZoom - prev.zoom) < 0.0005) return;
      const worldX = (mx - prev.panX) / prev.zoom;
      const worldY = (my - prev.panY) / prev.zoom;
      commitCamera({
        zoom: nextZoom,
        panX: mx - worldX * nextZoom,
        panY: my - worldY * nextZoom,
      });
    },
    [commitCamera, viewportRef],
  );

  const zoomAtCenter = useCallback(
    (nextZoomRaw: number) => {
      const host = viewportRef.current;
      if (!host) return;
      const rect = host.getBoundingClientRect();
      zoomAtPoint(rect.left + rect.width / 2, rect.top + rect.height / 2, nextZoomRaw);
    },
    [viewportRef, zoomAtPoint],
  );

  const zoomStep = useCallback(
    (delta: number) => {
      const prev = cameraRef.current;
      const target = Math.round((prev.zoom + delta) * 100) / 100;
      zoomAtCenter(target);
    },
    [zoomAtCenter],
  );

  const fitBounds = useCallback(
    (bounds: OrthoBoundsBox, options?: FitBoundsOptions) => {
      const host = viewportRef.current;
      if (!host) return;
      const vw = host.clientWidth;
      const vh = host.clientHeight;
      if (vw <= 0 || vh <= 0) return;

      const minZ = options?.minZoom ?? 0.2;
      const maxZ = options?.maxZoom ?? 1.0;
      const pad = 20;
      const rawZoom = Math.min(
        (vw - pad * 2) / Math.max(bounds.width, 180),
        (vh - pad * 2) / Math.max(bounds.height, 140),
      );
      const nextZoom = clampZoom(rawZoom, minZ, maxZ);
      const scaledW = bounds.width * nextZoom;
      const scaledH = bounds.height * nextZoom;

      const fitsHorizontally = scaledW <= vw - pad;
      const fitsVertically = scaledH <= vh - pad;

      if (fitsHorizontally && fitsVertically) {
        commitCamera({
          zoom: nextZoom,
          panX: (vw - scaledW) / 2,
          panY: Math.max(16, (vh - scaledH) / 2),
        });
        return;
      }

      const anchor = options?.focusAnchor ?? null;
      if (anchor) {
        const anchorCenterX = anchor.x + anchor.width / 2;
        const desiredTop = anchor.y <= 56 ? 24 : Math.max(24, Math.min(110, vh * 0.2));
        const panX = fitsHorizontally
          ? (vw - scaledW) / 2
          : vw / 2 - anchorCenterX * nextZoom;
        const panY = fitsVertically
          ? Math.max(16, (vh - scaledH) / 2)
          : desiredTop - anchor.y * nextZoom;
        commitCamera({ zoom: nextZoom, panX, panY });
        return;
      }

      commitCamera({
        zoom: nextZoom,
        panX: fitsHorizontally ? (vw - scaledW) / 2 : pad,
        panY: fitsVertically ? Math.max(16, (vh - scaledH) / 2) : pad,
      });
    },
    [commitCamera, viewportRef],
  );

  useEffect(() => {
    const host = viewportRef.current;
    if (!host) return undefined;

    const handleWheel = (ev: WheelEvent) => {
      ev.preventDefault();
      ev.stopPropagation();

      let dy = ev.deltaY;
      if (ev.deltaMode === 1) dy *= 16;
      else if (ev.deltaMode === 2) dy *= 240;
      if (Math.abs(dy) < 0.01) return;

      const sensitivity = ev.ctrlKey ? 0.01 : 0.0028;
      const factor = Math.max(0.75, Math.min(1.35, Math.exp(-dy * sensitivity)));
      const prev = cameraRef.current;
      zoomAtPoint(ev.clientX, ev.clientY, prev.zoom * factor, ORTHO_ZOOM_MIN);
    };

    const handleCaptureClick = (ev: MouseEvent) => {
      if (suppressNextClickRef.current) {
        suppressNextClickRef.current = false;
        if (suppressTimerRef.current !== null) {
          window.clearTimeout(suppressTimerRef.current);
          suppressTimerRef.current = null;
        }
        ev.preventDefault();
        ev.stopPropagation();
      }
    };

    host.addEventListener('wheel', handleWheel, { passive: false });
    host.addEventListener('click', handleCaptureClick, true);
    return () => {
      host.removeEventListener('wheel', handleWheel);
      host.removeEventListener('click', handleCaptureClick, true);
      if (suppressTimerRef.current !== null) {
        window.clearTimeout(suppressTimerRef.current);
        suppressTimerRef.current = null;
      }
    };
  }, [viewportRef, zoomAtPoint]);

  const handlePointerDown = useCallback((ev: React.PointerEvent<HTMLDivElement>) => {
    if (ev.button !== 0) return;
    if (isFormInputTarget(ev.target)) return;
    dragRef.current = {
      pointerId: ev.pointerId,
      startClientX: ev.clientX,
      startClientY: ev.clientY,
      startPanX: cameraRef.current.panX,
      startPanY: cameraRef.current.panY,
      moved: false,
    };
  }, []);

  const handlePointerMove = useCallback(
    (ev: React.PointerEvent<HTMLDivElement>) => {
      const drag = dragRef.current;
      if (!drag || drag.pointerId !== ev.pointerId) return;
      const dx = ev.clientX - drag.startClientX;
      const dy = ev.clientY - drag.startClientY;
      if (!drag.moved) {
        if (Math.hypot(dx, dy) <= DRAG_THRESHOLD_PX) return;
        drag.moved = true;
        setIsDragging(true);
        try {
          ev.currentTarget.setPointerCapture(ev.pointerId);
        } catch {
          // ignore synthetic events without active pointer
        }
      }
      commitCamera({
        zoom: cameraRef.current.zoom,
        panX: drag.startPanX + dx,
        panY: drag.startPanY + dy,
      });
    },
    [commitCamera],
  );

  const finishDrag = useCallback((ev: React.PointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== ev.pointerId) return;
    if (drag.moved) {
      suppressNextClickRef.current = true;
      if (suppressTimerRef.current !== null) {
        window.clearTimeout(suppressTimerRef.current);
      }
      suppressTimerRef.current = window.setTimeout(() => {
        suppressNextClickRef.current = false;
        suppressTimerRef.current = null;
      }, 40);
      setIsDragging(false);
      try {
        if (ev.currentTarget.hasPointerCapture(ev.pointerId)) {
          ev.currentTarget.releasePointerCapture(ev.pointerId);
        }
      } catch {
        // ignore
      }
    }
    dragRef.current = null;
  }, []);

  const wasRecentDrag = useCallback(() => suppressNextClickRef.current, []);

  return {
    camera,
    isDragging,
    fitBounds,
    zoomStep,
    zoomAtCenter,
    handlePointerDown,
    handlePointerMove,
    handlePointerUp: finishDrag,
    handlePointerCancel: finishDrag,
    wasRecentDrag,
  };
}
