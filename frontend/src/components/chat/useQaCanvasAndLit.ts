import { useCallback, useMemo, useState } from 'react';
import type {
  AgentChatMessage,
  AgentCitation,
  AgentScope,
  LiteratureOpenRequest,
} from '../../types/ontology';
import { resolveDefaultCanvasTab } from './QaResearchCanvas';
import {
  buildCitationLiteratureRequest,
  buildInlineLiteratureRequest,
} from './qaScopeHelpers';
import {
  parseAssistantRichBlocks,
  type ParsedAssistantRichAnswer,
  type ResearchCanvasTabId,
} from './qaRichBlocksParser';

const EMPTY_PARSED_RICH: ParsedAssistantRichAnswer = {
  proseBlocks: [],
  flowFigures: [],
  charts: [],
  tables: [],
};

interface UseQaCanvasAndLitArgs {
  displayMessages: AgentChatMessage[];
  displayScopes: AgentScope[];
  domainId: string;
  effectiveSessionId: string | null;
  setShowCanvas: (v: boolean) => void;
}

export function useQaCanvasAndLit({
  displayMessages,
  displayScopes,
  domainId,
  effectiveSessionId,
  setShowCanvas,
}: UseQaCanvasAndLitArgs) {
  const [boundMessageId, setBoundMessageId] = useState<string | null>(null);
  const [manualTabByMsgId, setManualTabByMsgId] = useState<Record<string, ResearchCanvasTabId>>({});
  const [focusedFigureId, setFocusedFigureId] = useState<string | null>(null);
  const [highlightedRef, setHighlightedRef] = useState<number | null>(null);
  const [litRequest, setLitRequest] = useState<LiteratureOpenRequest | null>(null);

  const parsedByMsgId = useMemo(() => {
    const map = new Map<string, ParsedAssistantRichAnswer>();
    for (const msg of displayMessages) {
      if (msg.role === 'assistant') {
        map.set(msg.id, parseAssistantRichBlocks(msg.content, msg.id));
      }
    }
    return map;
  }, [displayMessages]);

  const assistantTurns = useMemo(
    () => displayMessages.filter((m) => m.role === 'assistant'),
    [displayMessages],
  );
  const latestAssistantMsg =
    assistantTurns.length > 0 ? assistantTurns[assistantTurns.length - 1] : null;

  const activeAssistantMsg = useMemo<AgentChatMessage | null>(() => {
    if (boundMessageId) {
      const found = assistantTurns.find((m) => m.id === boundMessageId);
      if (found) return found;
    }
    return latestAssistantMsg;
  }, [assistantTurns, boundMessageId, latestAssistantMsg]);

  const activeParsedRich = useMemo<ParsedAssistantRichAnswer>(() => {
    if (!activeAssistantMsg) return EMPTY_PARSED_RICH;
    return parsedByMsgId.get(activeAssistantMsg.id) ?? EMPTY_PARSED_RICH;
  }, [activeAssistantMsg, parsedByMsgId]);

  const activeCitations = useMemo<AgentCitation[]>(
    () => activeAssistantMsg?.citations ?? [],
    [activeAssistantMsg],
  );

  const activeCanvasTab: ResearchCanvasTabId = useMemo(() => {
    if (!activeAssistantMsg) return 'citations';
    const override = manualTabByMsgId[activeAssistantMsg.id];
    if (override) return override;
    return resolveDefaultCanvasTab(activeParsedRich);
  }, [activeAssistantMsg, manualTabByMsgId, activeParsedRich]);

  const boundTurnLabel = useMemo<string | null>(() => {
    if (!activeAssistantMsg || !latestAssistantMsg) return null;
    if (activeAssistantMsg.id === latestAssistantMsg.id) return null;
    const idx = assistantTurns.findIndex((m) => m.id === activeAssistantMsg.id);
    return idx >= 0 ? `正在查看第 ${idx + 1}/${assistantTurns.length} 轮` : null;
  }, [activeAssistantMsg, latestAssistantMsg, assistantTurns]);

  const resetCanvasFocus = useCallback(() => {
    setBoundMessageId(null);
    setFocusedFigureId(null);
    setHighlightedRef(null);
  }, []);

  const handleSelectCanvasTab = useCallback(
    (tab: ResearchCanvasTabId) => {
      if (!activeAssistantMsg) return;
      setManualTabByMsgId((prev) => ({ ...prev, [activeAssistantMsg.id]: tab }));
    },
    [activeAssistantMsg],
  );

  const handleSelectFigureAnchor = useCallback(
    (messageId: string, targetTab: ResearchCanvasTabId, figureId: string) => {
      setShowCanvas(true);
      setBoundMessageId(messageId);
      setFocusedFigureId(figureId);
      setManualTabByMsgId((prev) => ({ ...prev, [messageId]: targetTab }));
      window.setTimeout(() => {
        document
          .getElementById(`qa-canvas-figure-${figureId}`)
          ?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      }, 40);
    },
    [setShowCanvas],
  );

  const handleBindTurnToCanvas = useCallback(
    (messageId: string) => {
      setShowCanvas(true);
      setBoundMessageId(messageId);
      setFocusedFigureId(null);
      setHighlightedRef(null);
    },
    [setShowCanvas],
  );

  const handleOpenCitationLiterature = useCallback(
    (cite: AgentCitation, initialTab: 'text' | 'pdf') => {
      const built = buildCitationLiteratureRequest({
        cite,
        fallbackDomainId: displayScopes[0]?.domain_id || domainId,
        sessionId: effectiveSessionId,
        initialTab,
      });
      if (built) setLitRequest(built);
    },
    [displayScopes, domainId, effectiveSessionId],
  );

  const handleHighlightCitationRef = useCallback(
    (refNum: number, messageId?: string) => {
      setShowCanvas(true);
      const targetMsgId = messageId ?? activeAssistantMsg?.id ?? null;
      if (targetMsgId) {
        setBoundMessageId(targetMsgId);
        setManualTabByMsgId((prev) => ({ ...prev, [targetMsgId]: 'citations' }));
      }
      setHighlightedRef(refNum);
      window.setTimeout(() => {
        document
          .getElementById(`qa-citation-card-${refNum}`)
          ?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      }, 40);
    },
    [activeAssistantMsg, setShowCanvas],
  );

  const handleOpenInlineLiterature = useCallback(
    (req: { domainId?: string; sourceId: string; location?: string }) => {
      const built = buildInlineLiteratureRequest({
        req,
        fallbackDomainId: displayScopes[0]?.domain_id || domainId,
        sessionId: effectiveSessionId,
        activeCitations,
      });
      if (built) setLitRequest(built);
    },
    [displayScopes, domainId, effectiveSessionId, activeCitations],
  );

  return {
    litRequest,
    setLitRequest,
    parsedByMsgId,
    activeAssistantMsg,
    activeParsedRich,
    activeCitations,
    activeCanvasTab,
    focusedFigureId,
    highlightedRef,
    boundTurnLabel,
    resetCanvasFocus,
    handleSelectCanvasTab,
    handleSelectFigureAnchor,
    handleBindTurnToCanvas,
    handleResetToLatestTurn: () => {
      setBoundMessageId(null);
      setFocusedFigureId(null);
    },
    handleOpenCitationLiterature,
    handleHighlightCitationRef,
    handleOpenInlineLiterature,
  };
}
