import type {
  AgentBashStep,
  AgentCitation,
  AgentScope,
  AgentTraceStep,
  AgentTurnMetrics,
  ExtractionJobMetrics,
  ExtractionSessionDetail,
  ExtractionSessionMaterial,
  ExtractionSessionMessage,
  ExtractionSessionTurnResponse,
} from '../types/ontology';
import {
  API_BASE,
  jsonInit,
  maybeNotifyUnauthorized,
  parseErrorResponse,
} from './client';

async function consumeSseStream(
  response: Response,
  onEvent: (eventType: string, parsed: Record<string, unknown>) => void,
): Promise<void> {
  const reader = response.body!.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';

  const dispatchBlock = (block: string) => {
    const lines = block.split(/\r?\n/);
    let eventType = 'message';
    const dataParts: string[] = [];
    for (const line of lines) {
      if (line.startsWith('event:')) {
        eventType = line.slice(6).trim();
      } else if (line.startsWith('data:')) {
        dataParts.push(line.slice(5).trim());
      }
    }
    if (dataParts.length === 0) return;
    try {
      const parsed = JSON.parse(dataParts.join('\n')) as Record<string, unknown>;
      onEvent(eventType, parsed);
    } catch {
      // Ignore malformed heartbeat/frame
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (value) {
      buffer += decoder.decode(value, { stream: true });
      const blocks = buffer.split(/\n\n/);
      buffer = blocks.pop() ?? '';
      for (const blk of blocks) {
        if (blk.trim()) dispatchBlock(blk);
      }
    }
    if (done) {
      if (buffer.trim()) dispatchBlock(buffer);
      break;
    }
  }
}

export interface AgentStreamCallbacks {
  onMeta?: (meta: Record<string, unknown>) => void;
  onToolStart?: (step: AgentBashStep) => void;
  onToolEnd?: (step: AgentBashStep) => void;
  onReset?: (info: { reason?: string; issues?: string[] }) => void;
  onDelta?: (text: string) => void;
  onCitations?: (citations: AgentCitation[], draftFiles: string[]) => void;
  onMetrics?: (metrics: AgentTurnMetrics) => void;
  onDone?: (done: {
    session_id?: string;
    scopes?: AgentScope[];
    scope_locked?: boolean;
    web_search_enabled?: boolean;
    mode?: string;
    refused?: boolean;
    model?: string;
    trace_steps?: AgentTraceStep[];
  }) => void;
}

export async function streamAgentChat(
  payload: {
    messages: Array<{ role: 'user' | 'assistant'; content: string }>;
    scopes?: AgentScope[];
    session_id?: string;
    attachment_session_id?: string;
    model_id?: string;
    web_search_enabled?: boolean;
    force_offline?: boolean;
  },
  callbacks: AgentStreamCallbacks,
  signal?: AbortSignal,
): Promise<void> {
  const url = `${API_BASE}/agent/chat`;
  const response = await fetch(url, {
    credentials: 'include',
    ...jsonInit('POST', payload),
    signal,
  });
  if (!response.ok || !response.body) {
    maybeNotifyUnauthorized(url, response.status);
    throw await parseErrorResponse(response, 'Agent 流式请求失败');
  }

  await consumeSseStream(response, (eventType, parsed) => {
    const cleanDescription =
      typeof parsed.description === 'string' && parsed.description.trim()
        ? parsed.description.trim()
        : undefined;
    if (eventType === 'meta') {
      callbacks.onMeta?.(parsed);
    } else if (eventType === 'tool_start') {
      const traceStep =
        typeof parsed.trace_step === 'object' && parsed.trace_step !== null
          ? (parsed.trace_step as AgentTraceStep)
          : undefined;
      callbacks.onToolStart?.({
        id: String(parsed.id ?? ''),
        tool: String(parsed.tool ?? 'bash'),
        command: String(parsed.command ?? ''),
        description: cleanDescription,
        status: 'running',
        trace_step: traceStep,
      });
    } else if (eventType === 'tool_end') {
      const traceStep =
        typeof parsed.trace_step === 'object' && parsed.trace_step !== null
          ? (parsed.trace_step as AgentTraceStep)
          : undefined;
      callbacks.onToolEnd?.({
        id: String(parsed.id ?? ''),
        tool: String(parsed.tool ?? 'bash'),
        command: String(parsed.command ?? ''),
        description: cleanDescription,
        status: 'done',
        exit_code:
          typeof parsed.exit_code === 'number'
            ? parsed.exit_code
            : Number(parsed.exit_code ?? 0),
        output: String(parsed.output ?? ''),
        truncated: Boolean(parsed.truncated),
        duration_ms: typeof parsed.duration_ms === 'number' ? parsed.duration_ms : undefined,
        trace_step: traceStep,
      });
    } else if (eventType === 'reset') {
      callbacks.onReset?.({
        reason: typeof parsed.reason === 'string' ? parsed.reason : undefined,
        issues: Array.isArray(parsed.issues)
          ? parsed.issues.map((item) => String(item))
          : undefined,
      });
    } else if (eventType === 'delta') {
      callbacks.onDelta?.(String(parsed.text ?? ''));
    } else if (eventType === 'citations') {
      callbacks.onCitations?.(
        Array.isArray(parsed.citations) ? (parsed.citations as AgentCitation[]) : [],
        Array.isArray(parsed.draft_files) ? (parsed.draft_files as string[]) : [],
      );
    } else if (eventType === 'metrics') {
      callbacks.onMetrics?.(parsed as unknown as AgentTurnMetrics);
    } else if (eventType === 'done') {
      callbacks.onDone?.({
        session_id: typeof parsed.session_id === 'string' ? parsed.session_id : undefined,
        scopes: Array.isArray(parsed.scopes) ? (parsed.scopes as AgentScope[]) : undefined,
        scope_locked:
          typeof parsed.scope_locked === 'boolean' ? parsed.scope_locked : undefined,
        web_search_enabled:
          typeof parsed.web_search_enabled === 'boolean'
            ? parsed.web_search_enabled
            : undefined,
        mode: typeof parsed.mode === 'string' ? parsed.mode : undefined,
        refused: Boolean(parsed.refused),
        model: typeof parsed.model === 'string' ? parsed.model : undefined,
        trace_steps: Array.isArray(parsed.trace_steps)
          ? (parsed.trace_steps as AgentTraceStep[])
          : undefined,
      });
    }
  });
}

export interface ExtractionSessionStreamCallbacks {
  onUserMessage?: (msg: ExtractionSessionMessage) => void;
  onStage?: (info: { stage: string; stage_label: string; log?: string | null }) => void;
  onLog?: (info: { log: string; paper?: ExtractionSessionMaterial }) => void;
  onMetrics?: (metrics: ExtractionJobMetrics) => void;
  onDone?: (res: ExtractionSessionTurnResponse) => void;
  onError?: (err: {
    status?: number;
    code?: string;
    message: string;
    running_job?: Record<string, unknown>;
    session?: ExtractionSessionDetail | null;
  }) => void;
}

export async function streamExtractionSessionMessage(
  sessionId: string,
  payload: {
    content: string;
    action?: 'auto' | 'search_only' | 'start_extraction' | 'refine';
    selected_candidate_ids?: string[];
    model_id?: string;
    direct_bypass?: boolean;
    stub_mode?: boolean;
    stub_delay_ms?: number;
  },
  callbacks: ExtractionSessionStreamCallbacks,
  signal?: AbortSignal,
): Promise<void> {
  const url = `${API_BASE}/extraction/sessions/${encodeURIComponent(sessionId)}/messages/stream`;
  const response = await fetch(url, {
    credentials: 'include',
    ...jsonInit('POST', payload),
    signal,
  });
  if (!response.ok || !response.body) {
    maybeNotifyUnauthorized(url, response.status);
    throw await parseErrorResponse(response, '建本体请求失败');
  }

  await consumeSseStream(response, (eventType, parsed) => {
    if (eventType === 'user_message' && parsed.message) {
      callbacks.onUserMessage?.(parsed.message as ExtractionSessionMessage);
    } else if (eventType === 'stage') {
      callbacks.onStage?.({
        stage: String(parsed.stage ?? ''),
        stage_label: String(parsed.stage_label ?? ''),
        log: typeof parsed.log === 'string' ? parsed.log : null,
      });
    } else if (eventType === 'log') {
      callbacks.onLog?.({
        log: String(parsed.log ?? ''),
        paper: parsed.paper as ExtractionSessionMaterial | undefined,
      });
    } else if (eventType === 'metrics') {
      callbacks.onMetrics?.(parsed as unknown as ExtractionJobMetrics);
    } else if (eventType === 'done') {
      callbacks.onDone?.(parsed as unknown as ExtractionSessionTurnResponse);
    } else if (eventType === 'error') {
      callbacks.onError?.({
        status: typeof parsed.status === 'number' ? parsed.status : undefined,
        code: typeof parsed.code === 'string' ? parsed.code : undefined,
        message: String(parsed.message ?? '执行出错'),
        running_job:
          typeof parsed.running_job === 'object' && parsed.running_job !== null
            ? (parsed.running_job as Record<string, unknown>)
            : undefined,
        session: (parsed.session as ExtractionSessionDetail | null | undefined) ?? null,
      });
    }
  });
}
