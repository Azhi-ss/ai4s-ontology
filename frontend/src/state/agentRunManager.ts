import { useSyncExternalStore } from 'react';
import {
  ApiError,
  apiClient,
  streamAgentChat,
  streamExtractionSessionMessage,
} from '../api/client';
import type {
  AgentChatMessage,
  AgentScope,
  ExtractionJobMetrics,
  ExtractionSessionDetail,
  RunningJobConflictSummary,
} from '../types/ontology';

export interface QaRunState {
  runKey: string;
  sessionId: string | null;
  streaming: boolean;
  abortController: AbortController;
  messages: AgentChatMessage[];
  scopes: AgentScope[];
  scopeLocked: boolean;
  webSearchEnabled: boolean;
  title: string;
}

export interface QaViewState {
  activeRunKey: string | null;
  activeSessionId: string | null;
  showSessionCol: boolean;
}

export interface BuilderRunState {
  sessionId: string;
  runningTurn: boolean;
  abortController: AbortController;
  liveStageLabel: string;
  liveLogs: string[];
  liveMetrics: ExtractionJobMetrics | null;
  sessionSnapshot: ExtractionSessionDetail | null;
  errorBanner: string | null;
  lockConflict: {
    message: string;
    runningJob: RunningJobConflictSummary | null;
  } | null;
}

export interface BuilderViewState {
  activeSessionId: string | null;
  showSessionCol: boolean;
}

export interface AgentRunSnapshot {
  qaRuns: Record<string, QaRunState>;
  qaSessionToRunKey: Record<string, string>;
  qaView: QaViewState;
  builderRuns: Record<string, BuilderRunState>;
  builderView: BuilderViewState;
}

const listeners = new Set<() => void>();

let state: AgentRunSnapshot = {
  qaRuns: {},
  qaSessionToRunKey: {},
  qaView: {
    activeRunKey: null,
    activeSessionId: null,
    showSessionCol: true,
  },
  builderRuns: {},
  builderView: {
    activeSessionId: null,
    showSessionCol: true,
  },
};

function emitChange(): void {
  for (const listener of listeners) {
    listener();
  }
}

function updateState(updater: (prev: AgentRunSnapshot) => AgentRunSnapshot): void {
  state = updater(state);
  emitChange();
}

export function subscribeAgentRunManager(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function getAgentRunSnapshot(): AgentRunSnapshot {
  return state;
}

export function useAgentRunSnapshot(): AgentRunSnapshot {
  return useSyncExternalStore(
    subscribeAgentRunManager,
    getAgentRunSnapshot,
    getAgentRunSnapshot,
  );
}

export function resolveQaRun(
  snap: AgentRunSnapshot,
  runKeyOrSessionId: string | null,
): QaRunState | null {
  if (!runKeyOrSessionId) return null;
  if (snap.qaRuns[runKeyOrSessionId]) return snap.qaRuns[runKeyOrSessionId];
  const mappedKey = snap.qaSessionToRunKey[runKeyOrSessionId];
  return mappedKey ? snap.qaRuns[mappedKey] ?? null : null;
}

export function getStreamingQaSessionIds(snap: AgentRunSnapshot): Set<string> {
  const out = new Set<string>();
  for (const run of Object.values(snap.qaRuns)) {
    if (run.streaming) {
      out.add(run.runKey);
      if (run.sessionId) out.add(run.sessionId);
    }
  }
  return out;
}

export function getRunningBuilderSessionIds(snap: AgentRunSnapshot): Set<string> {
  const out = new Set<string>();
  for (const run of Object.values(snap.builderRuns)) {
    if (run.runningTurn) {
      out.add(run.sessionId);
    }
  }
  return out;
}

export function setQaViewState(patch: Partial<QaViewState>): void {
  updateState((prev) => ({
    ...prev,
    qaView: { ...prev.qaView, ...patch },
  }));
}

export function setBuilderViewState(patch: Partial<BuilderViewState>): void {
  updateState((prev) => ({
    ...prev,
    builderView: { ...prev.builderView, ...patch },
  }));
}

export function clearQaRun(sessionIdOrKey: string): void {
  updateState((prev) => {
    const target = resolveQaRun(prev, sessionIdOrKey);
    if (!target) return prev;
    const nextRuns = { ...prev.qaRuns };
    delete nextRuns[target.runKey];
    const nextMap = { ...prev.qaSessionToRunKey };
    if (target.sessionId) delete nextMap[target.sessionId];
    return {
      ...prev,
      qaRuns: nextRuns,
      qaSessionToRunKey: nextMap,
    };
  });
}

export function setQaRunWebSearch(
  runKeyOrSessionId: string,
  webSearchEnabled: boolean,
): void {
  const target = resolveQaRun(state, runKeyOrSessionId);
  if (!target) return;
  mutateQaRun(target.runKey, (run) => ({
    ...run,
    webSearchEnabled,
  }));
}

export function clearBuilderRun(sessionId: string): void {
  updateState((prev) => {
    if (!prev.builderRuns[sessionId]) return prev;
    const nextRuns = { ...prev.builderRuns };
    delete nextRuns[sessionId];
    return { ...prev, builderRuns: nextRuns };
  });
}

export function syncBuilderSessionSnapshot(sess: ExtractionSessionDetail): void {
  updateState((prev) => {
    const cur = prev.builderRuns[sess.session_id];
    if (!cur) return prev;
    return {
      ...prev,
      builderRuns: {
        ...prev.builderRuns,
        [sess.session_id]: { ...cur, sessionSnapshot: sess },
      },
    };
  });
}

export function stopQaRun(runKeyOrSessionId: string): void {
  const run = resolveQaRun(state, runKeyOrSessionId);
  if (run && run.streaming) {
    if (run.sessionId) {
      void apiClient.cancelAgentSession(run.sessionId).catch(() => {
        // Best-effort server cancellation; client abort still runs below.
      });
    }
    run.abortController.abort();
  }
}

export function stopBuilderRun(sessionId: string): void {
  const run = state.builderRuns[sessionId];
  if (run && run.runningTurn) {
    run.abortController.abort();
  }
}

function mutateQaRun(
  runKey: string,
  updater: (run: QaRunState) => QaRunState,
): void {
  updateState((prev) => {
    const cur = prev.qaRuns[runKey];
    if (!cur) return prev;
    const nextRun = updater(cur);
    const nextMap =
      nextRun.sessionId && prev.qaSessionToRunKey[nextRun.sessionId] !== runKey
        ? { ...prev.qaSessionToRunKey, [nextRun.sessionId]: runKey }
        : prev.qaSessionToRunKey;
    return {
      ...prev,
      qaRuns: { ...prev.qaRuns, [runKey]: nextRun },
      qaSessionToRunKey: nextMap,
    };
  });
}

export async function startQaRun(args: {
  runKey: string;
  sessionId: string | null;
  initialMessages: AgentChatMessage[];
  historyPayload: Array<{ role: 'user' | 'assistant'; content: string }>;
  scopes: AgentScope[];
  webSearchEnabled: boolean;
  assistantMsgId: string;
  title: string;
  onSessionsRefresh?: (sid: string | null) => Promise<void>;
}): Promise<void> {
  const {
    runKey,
    sessionId,
    initialMessages,
    historyPayload,
    scopes,
    webSearchEnabled,
    assistantMsgId,
    title,
    onSessionsRefresh,
  } = args;

  const existing = resolveQaRun(state, sessionId ?? runKey);
  if (existing?.streaming) {
    return;
  }

  const controller = new AbortController();
  const initialRun: QaRunState = {
    runKey,
    sessionId,
    streaming: true,
    abortController: controller,
    messages: initialMessages,
    scopes,
    scopeLocked: true,
    webSearchEnabled,
    title,
  };

  updateState((prev) => ({
    ...prev,
    qaRuns: { ...prev.qaRuns, [runKey]: initialRun },
    qaSessionToRunKey: sessionId
      ? { ...prev.qaSessionToRunKey, [sessionId]: runKey }
      : prev.qaSessionToRunKey,
    qaView: {
      ...prev.qaView,
      activeRunKey: runKey,
      activeSessionId: sessionId,
    },
  }));

  let resolvedSid = sessionId;

  const patchAsst = (fn: (m: AgentChatMessage) => AgentChatMessage) => {
    mutateQaRun(runKey, (run) => ({
      ...run,
      messages: run.messages.map((m) => (m.id === assistantMsgId ? fn(m) : m)),
    }));
  };

  try {
    await streamAgentChat(
      {
        messages: historyPayload,
        scopes,
        session_id: sessionId ?? undefined,
        web_search_enabled: webSearchEnabled,
      },
      {
        onMeta: (meta) => {
          const metaSid =
            typeof meta.session_id === 'string' && meta.session_id
              ? meta.session_id
              : null;
          if (metaSid) {
            resolvedSid = metaSid;
          }
          mutateQaRun(runKey, (run) => {
            const mName = typeof meta.model === 'string' ? meta.model : undefined;
            return {
              ...run,
              sessionId: metaSid ?? run.sessionId,
              scopes:
                Array.isArray(meta.scopes) && meta.scopes.length > 0
                  ? (meta.scopes as AgentScope[])
                  : run.scopes,
              scopeLocked: meta.scope_locked === true ? true : run.scopeLocked,
              webSearchEnabled:
                typeof meta.web_search_enabled === 'boolean'
                  ? meta.web_search_enabled
                  : run.webSearchEnabled,
              messages: mName
                ? run.messages.map((m) =>
                    m.id === assistantMsgId ? { ...m, model: mName } : m,
                  )
                : run.messages,
            };
          });
          if (metaSid && state.qaView.activeRunKey === runKey) {
            setQaViewState({ activeSessionId: metaSid });
          }
          if (metaSid && onSessionsRefresh) {
            void onSessionsRefresh(metaSid);
          }
        },
        onToolStart: (step) => {
          patchAsst((m) => ({
            ...m,
            content: '',
            tools: [...(m.tools ?? []), step],
          }));
        },
        onToolEnd: (step) => {
          patchAsst((m) => {
            const prevTools = m.tools ?? [];
            const found = prevTools.some((t) => t.id === step.id);
            const nextTools = found
              ? prevTools.map((t) =>
                  t.id === step.id
                    ? {
                        ...step,
                        description: step.description ?? t.description,
                        trace_step: step.trace_step ?? t.trace_step,
                        status: 'done' as const,
                      }
                    : t,
                )
              : [...prevTools, { ...step, status: 'done' as const }];
            const nextTraces = nextTools
              .map((t) => t.trace_step)
              .filter((ts): ts is NonNullable<typeof ts> => Boolean(ts));
            return {
              ...m,
              tools: nextTools,
              trace_steps: nextTraces.length > 0 ? nextTraces : m.trace_steps,
            };
          });
        },
        onDelta: (deltaText) => {
          patchAsst((m) => ({ ...m, content: m.content + deltaText }));
        },
        onCitations: (citations) => {
          patchAsst((m) => ({ ...m, citations }));
        },
        onMetrics: (metrics) => {
          patchAsst((m) => ({ ...m, metrics }));
        },
        onDone: (doneInfo) => {
          if (doneInfo.session_id) resolvedSid = doneInfo.session_id;
          mutateQaRun(runKey, (run) => ({
            ...run,
            sessionId: doneInfo.session_id || run.sessionId,
            scopes:
              doneInfo.scopes && doneInfo.scopes.length > 0
                ? doneInfo.scopes
                : run.scopes,
            scopeLocked: true,
            messages: run.messages.map((m) =>
              m.id === assistantMsgId
                ? {
                    ...m,
                    streaming: false,
                    mode: doneInfo.mode,
                    refused: doneInfo.refused,
                    model: doneInfo.model ?? m.model,
                    trace_steps: doneInfo.trace_steps ?? m.trace_steps,
                  }
                : m,
            ),
          }));
        },
      },
      controller.signal,
    );
    if (onSessionsRefresh) {
      await onSessionsRefresh(resolvedSid);
    }
  } catch (err) {
    const isAbort = (err as { name?: string })?.name === 'AbortError';
    const errMsg = err instanceof Error ? err.message : '对话请求中断';
    patchAsst((m) => {
      const nextTools = isAbort
        ? (m.tools ?? []).map((t) =>
            t.status === 'running' ? { ...t, status: 'aborted' as const } : t,
          )
        : m.tools;
      const stopNotice = '本轮知识问答已停止生成。';
      const nextContent = isAbort
        ? m.content.trim()
          ? m.content.includes(stopNotice)
            ? m.content
            : `${m.content.trim()}\n\n${stopNotice}`
          : stopNotice
        : m.content;
      return {
        ...m,
        streaming: false,
        content: nextContent,
        tools: nextTools,
        ...(isAbort ? { mode: 'aborted' } : { error: errMsg }),
      };
    });
  } finally {
    mutateQaRun(runKey, (run) => ({
      ...run,
      streaming: false,
      messages: run.messages.map((m) =>
        m.id === assistantMsgId
          ? {
              ...m,
              streaming: false,
              tools: (m.tools ?? []).map((t) =>
                t.status === 'running' ? { ...t, status: 'aborted' as const } : t,
              ),
            }
          : m,
      ),
    }));
    if (onSessionsRefresh) {
      void onSessionsRefresh(resolvedSid);
    }
  }
}

function mutateBuilderRun(
  sessionId: string,
  updater: (run: BuilderRunState) => BuilderRunState,
): void {
  updateState((prev) => {
    const cur = prev.builderRuns[sessionId];
    if (!cur) return prev;
    return {
      ...prev,
      builderRuns: { ...prev.builderRuns, [sessionId]: updater(cur) },
    };
  });
}

export async function startBuilderRun(args: {
  sessionId: string;
  initialSession: ExtractionSessionDetail;
  payload: {
    content: string;
    action?: 'auto' | 'search_only' | 'start_extraction' | 'refine';
    selected_candidate_ids?: string[];
  };
  onSessionDone?: (sess: ExtractionSessionDetail, turnKind?: string) => void;
  onSessionsRefresh?: () => Promise<void>;
}): Promise<void> {
  const { sessionId, initialSession, payload, onSessionDone, onSessionsRefresh } = args;
  if (state.builderRuns[sessionId]?.runningTurn) {
    return;
  }

  const controller = new AbortController();
  const initialRun: BuilderRunState = {
    sessionId,
    runningTurn: true,
    abortController: controller,
    liveStageLabel: '正在连接建本体会话…',
    liveLogs: [],
    liveMetrics: null,
    sessionSnapshot: initialSession,
    errorBanner: null,
    lockConflict: null,
  };

  updateState((prev) => ({
    ...prev,
    builderRuns: { ...prev.builderRuns, [sessionId]: initialRun },
  }));

  try {
    await streamExtractionSessionMessage(
      sessionId,
      payload,
      {
        onUserMessage: (uMsg) => {
          mutateBuilderRun(sessionId, (run) => ({
            ...run,
            sessionSnapshot: run.sessionSnapshot
              ? {
                  ...run.sessionSnapshot,
                  target_locked: true,
                  messages: [...(run.sessionSnapshot.messages ?? []), uMsg],
                }
              : run.sessionSnapshot,
          }));
        },
        onStage: (st) => {
          mutateBuilderRun(sessionId, (run) => ({
            ...run,
            liveStageLabel: st.stage_label || st.stage,
            liveLogs: st.log ? [...run.liveLogs.slice(-14), st.log] : run.liveLogs,
          }));
        },
        onLog: (lg) => {
          if (!lg.log) return;
          mutateBuilderRun(sessionId, (run) => ({
            ...run,
            liveLogs: [...run.liveLogs.slice(-14), lg.log],
          }));
        },
        onMetrics: (m) => {
          mutateBuilderRun(sessionId, (run) => ({ ...run, liveMetrics: m }));
        },
        onDone: (doneRes) => {
          mutateBuilderRun(sessionId, (run) => ({
            ...run,
            sessionSnapshot: doneRes.session,
          }));
          onSessionDone?.(doneRes.session, doneRes.turn_kind);
        },
        onError: (errEvt) => {
          mutateBuilderRun(sessionId, (run) => ({
            ...run,
            sessionSnapshot: errEvt.session ?? run.sessionSnapshot,
            lockConflict:
              errEvt.status === 409 || errEvt.code === 'extraction_lock_busy'
                ? {
                    message: errEvt.message,
                    runningJob:
                      (errEvt.running_job as RunningJobConflictSummary | undefined) ?? null,
                  }
                : run.lockConflict,
            errorBanner:
              errEvt.status === 409 || errEvt.code === 'extraction_lock_busy'
                ? run.errorBanner
                : errEvt.message,
          }));
        },
      },
      controller.signal,
    );
    if (onSessionsRefresh) {
      await onSessionsRefresh();
    }
  } catch (err) {
    const isAbort = (err as { name?: string })?.name === 'AbortError';
    if (isAbort) {
      try {
        const refreshed = await apiClient.getExtractionSession(sessionId);
        mutateBuilderRun(sessionId, (run) => ({
          ...run,
          sessionSnapshot: refreshed.session,
        }));
      } catch {
        // Ignore refresh failure after abort
      }
    } else if (err instanceof ApiError && err.status === 409) {
      let runningJob: RunningJobConflictSummary | null = null;
      if (typeof err.detail === 'object' && err.detail !== null && 'detail' in err.detail) {
        const inner = (err.detail as { detail: Record<string, unknown> }).detail;
        if (inner && typeof inner.running_job === 'object' && inner.running_job !== null) {
          runningJob = inner.running_job as RunningJobConflictSummary;
        }
      }
      mutateBuilderRun(sessionId, (run) => ({
        ...run,
        lockConflict: { message: err.message, runningJob },
      }));
    } else {
      mutateBuilderRun(sessionId, (run) => ({
        ...run,
        errorBanner: err instanceof Error ? err.message : '建本体对话轮次执行失败',
      }));
    }
  } finally {
    mutateBuilderRun(sessionId, (run) => ({
      ...run,
      runningTurn: false,
      liveStageLabel: '',
    }));
    if (onSessionsRefresh) {
      void onSessionsRefresh();
    }
  }
}
