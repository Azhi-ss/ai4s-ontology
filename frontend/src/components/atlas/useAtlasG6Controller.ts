import { useCallback, useEffect, useRef } from 'react';
import { Graph, type IElementEvent } from '@antv/g6';
import type { UnifiedTermItem } from '../../types/ontology';
import type { AtlasG6GraphResult } from '../atlasG6GraphBuilder';
import { renderAtlasTooltipHtml } from './atlasTooltipHtml';

interface UseAtlasG6ControllerParams {
  isG6Lens: boolean;
  g6Graph: AtlasG6GraphResult;
  fitTriggerKey: string;
  termByCode: ReadonlyMap<string, UnifiedTermItem>;
  onSelectCode: (code: string) => void;
  onToggleCollapse: (nodeId: string) => void;
  prevNodePositionsRef: React.MutableRefObject<Map<string, { x: number; y: number }>>;
  pendingExpandOriginsRef: React.MutableRefObject<Map<string, { x: number; y: number }>>;
  draggedPositionsRef: React.MutableRefObject<Map<string, { x: number; y: number }>>;
  onDraggedPositionsChanged: () => void;
}

export interface AtlasG6ControllerHandle {
  chartHostRef: React.RefObject<HTMLDivElement>;
  handleZoomIn: () => void;
  handleZoomOut: () => void;
}

export function useAtlasG6Controller({
  isG6Lens,
  g6Graph,
  fitTriggerKey,
  termByCode,
  onSelectCode,
  onToggleCollapse,
  prevNodePositionsRef,
  pendingExpandOriginsRef,
  draggedPositionsRef,
  onDraggedPositionsChanged,
}: UseAtlasG6ControllerParams): AtlasG6ControllerHandle {
  const chartHostRef = useRef<HTMLDivElement | null>(null);
  const g6Ref = useRef<Graph | null>(null);
  const drawChainRef = useRef<Promise<void>>(Promise.resolve());
  const lastAppliedFitKeyRef = useRef<string>('');
  const latestGraphRef = useRef<AtlasG6GraphResult | null>(g6Graph);
  const lastClickRef = useRef<{ id: string; time: number }>({ id: '', time: 0 });

  latestGraphRef.current = g6Graph;

  const handleSelectRef = useRef(onSelectCode);
  handleSelectRef.current = onSelectCode;
  const toggleCollapseRef = useRef(onToggleCollapse);
  toggleCollapseRef.current = onToggleCollapse;
  const termByCodeRef = useRef(termByCode);
  termByCodeRef.current = termByCode;
  const onDraggedRef = useRef(onDraggedPositionsChanged);
  onDraggedRef.current = onDraggedPositionsChanged;

  const fitGraphToBounds = useCallback(
    async (
      graph: Graph,
      mode: 'connections' | 'entity',
      bounds: { minX: number; maxX: number; minY: number; maxY: number },
    ) => {
      if ((graph.getData().nodes?.length ?? 0) === 0) return;
      if (mode === 'connections') {
        await graph.fitView(undefined, false);
        const z = graph.getZoom();
        if (z > 1.15) {
          await graph.zoomTo(1.15, false);
          await graph.fitCenter(false);
        }
        return;
      }
      const [vw, vh] = graph.getSize();
      if (!vw || !vh) return;
      const worldW = Math.max(240, bounds.maxX - bounds.minX);
      const worldH = Math.max(180, bounds.maxY - bounds.minY);
      const targetZoom = Math.max(
        0.25,
        Math.min(1.05, Math.min((vw - 52) / worldW, (vh - 52) / worldH)),
      );
      await graph.zoomTo(targetZoom, false);
      const vpMid = graph.getViewportByCanvas([
        (bounds.minX + bounds.maxX) / 2,
        (bounds.minY + bounds.maxY) / 2,
      ]);
      await graph.translateBy([vw / 2 - vpMid[0], vh / 2 - vpMid[1]], false);
    },
    [],
  );

  useEffect(() => {
    if (!isG6Lens) return;
    const host = chartHostRef.current;
    if (!host) return;

    lastAppliedFitKeyRef.current = '';

    const graph = new Graph({
      container: host,
      devicePixelRatio: typeof window !== 'undefined' ? window.devicePixelRatio || 1 : 1,
      animation: false,
      zoomRange: [0.18, 4.2],
      padding: [24, 24, 24, 24],
      node: {
        state: {
          active: {
            halo: true,
            haloLineWidth: 6,
            haloStrokeOpacity: 0.22,
          },
          inactive: {
            opacity: 0.28,
          },
        },
      },
      edge: {
        state: {
          active: {
            lineWidth: 2.3,
            strokeOpacity: 0.96,
          },
          inactive: {
            opacity: 0.15,
          },
        },
      },
      behaviors: [
        {
          key: 'zoom-canvas',
          type: 'zoom-canvas',
          sensitivity: 1.1,
        },
        {
          key: 'drag-canvas',
          type: 'drag-canvas',
        },
        {
          key: 'drag-element',
          type: 'drag-element',
        },
        {
          key: 'hover-activate',
          type: 'hover-activate',
          degree: 1,
          direction: 'both',
        },
      ],
      plugins: [
        {
          key: 'tooltip',
          type: 'tooltip',
          trigger: 'hover',
          offset: [12, 12],
          enable: (event: { targetType?: string; target?: { id?: string } }) => {
            if (event.targetType === 'node') return true;
            if (event.targetType === 'edge') {
              const id = String(event.target?.id ?? '');
              const meta = latestGraphRef.current?.edgeMetaById.get(id);
              return Boolean(meta?.label);
            }
            return false;
          },
          getContent: (
            _event: unknown,
            items: Array<{ id?: string }> | undefined,
          ) => {
            const firstId = String(items?.[0]?.id ?? '');
            return renderAtlasTooltipHtml(
              firstId,
              latestGraphRef.current,
              termByCodeRef.current,
            );
          },
        },
      ],
    });

    const clearHoverStates = () => {
      try {
        const data = graph.getData();
        const reset: Record<string, string[]> = {};
        let hasState = false;
        for (const n of data.nodes ?? []) {
          if (n.id && graph.getElementState(n.id).length > 0) {
            reset[n.id] = [];
            hasState = true;
          }
        }
        for (const e of data.edges ?? []) {
          if (e.id && graph.getElementState(e.id).length > 0) {
            reset[e.id] = [];
            hasState = true;
          }
        }
        if (hasState) {
          void graph.setElementState(reset, false);
        }
      } catch {
        // ignore after unmount
      }
    };

    graph.on('canvas:click', clearHoverStates);
    host.addEventListener('mouseleave', clearHoverStates);

    graph.on('node:click', (event: IElementEvent) => {
      const nodeId = String(event?.target?.id ?? '');
      if (!nodeId) return;
      const cur = latestGraphRef.current;
      const meta = cur?.nodeMetaById.get(nodeId);
      const now = performance.now();
      const isRapidSecondClick =
        lastClickRef.current.id === nodeId && now - lastClickRef.current.time < 320;
      lastClickRef.current = { id: nodeId, time: now };

      if (meta?.isVirtualModule) {
        if (isRapidSecondClick) {
          toggleCollapseRef.current(nodeId);
        }
        return;
      }

      if (isRapidSecondClick && cur?.mode === 'entity' && meta?.hasFoldableChildren) {
        toggleCollapseRef.current(nodeId);
        return;
      }

      handleSelectRef.current(nodeId);
    });

    graph.on('node:dblclick', (event: IElementEvent) => {
      const nodeId = String(event?.target?.id ?? '');
      if (!nodeId) return;
      const cur = latestGraphRef.current;
      if (cur?.mode !== 'entity') return;
      const meta = cur.nodeMetaById.get(nodeId);
      if (meta && (meta.isVirtualModule || meta.hasFoldableChildren)) {
        toggleCollapseRef.current(nodeId);
      }
    });

    let dragAnchor: {
      id: string;
      lastX: number;
      lastY: number;
      followers: Array<{ id: string; weight: number }>;
    } | null = null;

    graph.on('node:dragstart', (event: IElementEvent) => {
      const nodeId = String(event?.target?.id ?? '');
      const cur = latestGraphRef.current;
      if (!nodeId || cur?.mode !== 'entity') {
        dragAnchor = null;
        return;
      }
      try {
        const [x, y] = graph.getElementPosition(nodeId);
        const followers: Array<{ id: string; weight: number }> = [];
        for (const edge of cur.data.edges ?? []) {
          const s = String(edge.source);
          const t = String(edge.target);
          if (s === nodeId && t !== nodeId) followers.push({ id: t, weight: 0.45 });
          else if (t === nodeId && s !== nodeId) followers.push({ id: s, weight: 0.18 });
        }
        dragAnchor = { id: nodeId, lastX: x, lastY: y, followers };
      } catch {
        dragAnchor = null;
      }
    });

    graph.on('node:drag', (event: IElementEvent) => {
      if (!dragAnchor) return;
      const nodeId = String(event?.target?.id ?? '');
      if (nodeId !== dragAnchor.id) return;
      try {
        const [nx, ny] = graph.getElementPosition(nodeId);
        const dx = nx - dragAnchor.lastX;
        const dy = ny - dragAnchor.lastY;
        dragAnchor.lastX = nx;
        dragAnchor.lastY = ny;
        if (Math.abs(dx) < 0.05 && Math.abs(dy) < 0.05) return;
        const deltaMap: Record<string, [number, number]> = {};
        for (const f of dragAnchor.followers) {
          deltaMap[f.id] = [dx * f.weight, dy * f.weight];
        }
        if (Object.keys(deltaMap).length > 0) {
          void graph.translateElementBy(deltaMap, false);
        }
      } catch {
        // ignore transient drag frame
      }
    });

    graph.on('node:dragend', (event: IElementEvent) => {
      const nodeId = String(event?.target?.id ?? '');
      const cur = latestGraphRef.current;
      if (!nodeId || cur?.mode !== 'entity') {
        dragAnchor = null;
        return;
      }
      try {
        const [x, y] = graph.getElementPosition(nodeId);
        if (Number.isFinite(x) && Number.isFinite(y)) {
          draggedPositionsRef.current.set(nodeId, { x, y });
        }
        if (dragAnchor && dragAnchor.id === nodeId) {
          for (const f of dragAnchor.followers) {
            const [fx, fy] = graph.getElementPosition(f.id);
            if (Number.isFinite(fx) && Number.isFinite(fy)) {
              draggedPositionsRef.current.set(f.id, { x: fx, y: fy });
            }
          }
        }
        onDraggedRef.current();
      } catch {
        // ignore
      }
      dragAnchor = null;
    });

    let lastSize = {
      w: Math.round(host.clientWidth),
      h: Math.round(host.clientHeight),
    };
    let resizeTimer: number | null = null;

    const ro = new ResizeObserver((entries) => {
      const rect = entries[0]?.contentRect;
      if (!rect) return;
      const nextW = Math.round(rect.width);
      const nextH = Math.round(rect.height);
      if (nextW <= 0 || nextH <= 0) return;
      if (Math.abs(nextW - lastSize.w) < 2 && Math.abs(nextH - lastSize.h) < 2) {
        return;
      }
      lastSize = { w: nextW, h: nextH };
      if (resizeTimer !== null) {
        window.clearTimeout(resizeTimer);
      }
      resizeTimer = window.setTimeout(() => {
        resizeTimer = null;
        drawChainRef.current = drawChainRef.current
          .then(async () => {
            if (g6Ref.current !== graph) return;
            const cur = latestGraphRef.current;
            if (!cur || !graph.rendered) return;
            graph.setSize(nextW, nextH);
            await graph.draw();
            await fitGraphToBounds(graph, cur.mode, cur.masterBounds);
          })
          .catch(() => {
            // guard against unmount mid-resize
          });
      }, 95);
    });
    ro.observe(host);

    g6Ref.current = graph;

    return () => {
      if (resizeTimer !== null) {
        window.clearTimeout(resizeTimer);
      }
      host.removeEventListener('mouseleave', clearHoverStates);
      ro.disconnect();
      g6Ref.current = null;
      graph.destroy();
    };
  }, [draggedPositionsRef, fitGraphToBounds, isG6Lens]);

  useEffect(() => {
    if (!isG6Lens) return;
    const graph = g6Ref.current;
    if (!graph) return;

    const shouldAutoFit = lastAppliedFitKeyRef.current !== fitTriggerKey;
    const targetPosById = new Map<string, { x: number; y: number }>();
    const bloomTargets: Array<{ id: string; x: number; y: number }> = [];

    const drawNodes = (g6Graph.data.nodes ?? []).map((n) => {
      const id = String(n.id);
      const tx = Number(n.style?.x ?? 0);
      const ty = Number(n.style?.y ?? 0);
      targetPosById.set(id, { x: tx, y: ty });

      const origin = pendingExpandOriginsRef.current.get(id);
      if (
        !shouldAutoFit &&
        g6Graph.mode === 'entity' &&
        origin &&
        !prevNodePositionsRef.current.has(id)
      ) {
        bloomTargets.push({ id, x: tx, y: ty });
        const jitter = ((id.charCodeAt(0) % 7) - 3) * 1.4;
        return {
          ...n,
          style: {
            ...n.style,
            x: origin.x + jitter,
            y: origin.y + jitter,
          },
        };
      }
      return n;
    });

    pendingExpandOriginsRef.current.clear();

    drawChainRef.current = drawChainRef.current
      .then(async () => {
        if (g6Ref.current !== graph) return;
        const isFirstRender = !graph.rendered;

        graph.setData({
          nodes: drawNodes,
          edges: g6Graph.data.edges ?? [],
        });

        if (isFirstRender) {
          const hostEl = chartHostRef.current;
          if (hostEl) {
            const cw = Math.round(hostEl.clientWidth);
            const ch = Math.round(hostEl.clientHeight);
            if (cw > 0 && ch > 0) {
              graph.setSize(cw, ch);
            }
          }
          await graph.render();
        } else {
          await graph.draw();
        }

        if (shouldAutoFit) {
          lastAppliedFitKeyRef.current = fitTriggerKey;
          await fitGraphToBounds(graph, g6Graph.mode, g6Graph.masterBounds);
        } else if (bloomTargets.length > 0) {
          const durationMs = 230;
          const startPos = new Map<string, { x: number; y: number }>();
          for (const bt of bloomTargets) {
            try {
              const [sx, sy] = graph.getElementPosition(bt.id);
              startPos.set(bt.id, { x: sx, y: sy });
            } catch {
              startPos.set(bt.id, { x: bt.x, y: bt.y });
            }
          }
          const t0 = performance.now();
          await new Promise<void>((resolve) => {
            const tick = (now: number) => {
              if (g6Ref.current !== graph) {
                resolve();
                return;
              }
              const raw = Math.min(1, (now - t0) / durationMs);
              const ease = 1 - Math.pow(1 - raw, 3);
              const posMap: Record<string, [number, number]> = {};
              for (const bt of bloomTargets) {
                const sp = startPos.get(bt.id) ?? bt;
                posMap[bt.id] = [
                  sp.x + (bt.x - sp.x) * ease,
                  sp.y + (bt.y - sp.y) * ease,
                ];
              }
              void graph.translateElementTo(posMap, false);
              if (raw < 1) {
                requestAnimationFrame(tick);
              } else {
                resolve();
              }
            };
            requestAnimationFrame(tick);
          });
        }

        prevNodePositionsRef.current = targetPosById;
      })
      .catch(() => {
        // guard against unmount mid-draw
      });
  }, [
    fitGraphToBounds,
    fitTriggerKey,
    g6Graph,
    isG6Lens,
    pendingExpandOriginsRef,
    prevNodePositionsRef,
  ]);

  const zoomByFactor = useCallback((factor: number) => {
    const graph = g6Ref.current;
    if (!graph) return;
    drawChainRef.current = drawChainRef.current
      .then(async () => {
        if (g6Ref.current !== graph) return;
        const cur = graph.getZoom() || 1;
        const next = Math.max(0.25, Math.min(3.2, Math.round(cur * factor * 100) / 100));
        await graph.zoomTo(next, false);
      })
      .catch(() => undefined);
  }, []);

  const handleZoomIn = useCallback(() => zoomByFactor(1.2), [zoomByFactor]);
  const handleZoomOut = useCallback(() => zoomByFactor(1 / 1.2), [zoomByFactor]);

  return { chartHostRef, handleZoomIn, handleZoomOut };
}
