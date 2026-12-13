import type {
  AgentBashStep,
  AgentCitation,
  AgentConfigStatus,
  AgentScope,
  AgentSessionDetail,
  AgentSessionSummary,
  AgentTurnMetrics,
  BundleResponse,
  ChangeProposal,
  DomainRulesResponse,
  DraftDetailResponse,
  DraftSummary,
  ExtractionJobMetrics,
  ExtractionMode,
  ExtractionSessionDetail,
  ExtractionSessionMaterial,
  ExtractionSessionMessage,
  ExtractionSessionSubmitResponse,
  ExtractionSessionTurnResponse,
  ExtractionSessionsListResponse,
  GapCandidate,
  GapConfirmationState,
  LiteratureDetailResponse,
  LiteratureUploadResponse,
  ProcessStageId,
  QaAskResponse,
  QaPathResult,
  QaSearchHit,
  RebaseResponse,
  ReleaseResponse,
  ReleasesResponse,
} from '../types/ontology';

const API_BASE = '/api/v1';

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(message: string, status: number, detail?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  if (!response.ok) {
    let detail: unknown = null;
    try {
      detail = await response.json();
    } catch {
      detail = await response.text().catch(() => null);
    }
    let detailMsg = `请求失败 (${response.status})`;
    if (typeof detail === 'object' && detail !== null && 'detail' in detail) {
      const inner = (detail as { detail: unknown }).detail;
      if (typeof inner === 'object' && inner !== null && 'message' in inner) {
        detailMsg = String((inner as { message: unknown }).message);
      } else {
        detailMsg = String(inner);
      }
    } else if (typeof detail === 'string' && detail) {
      detailMsg = detail;
    }
    throw new ApiError(detailMsg, response.status, detail);
  }
  return (await response.json()) as T;
}

export function getExportHtmlUrl(domainId: string, version: string): string {
  return `${API_BASE}/domains/${encodeURIComponent(domainId)}/export-html?version=${encodeURIComponent(version)}`;
}

export function getExportDraftHtmlUrl(domainId: string, draftId: string): string {
  return `${API_BASE}/domains/${encodeURIComponent(domainId)}/export-html?draft_id=${encodeURIComponent(draftId)}`;
}

export function getLiteraturePdfUrl(
  domainId: string,
  sourceId: string,
  options?: { sessionId?: string | null; page?: number | null },
): string {
  const qs = new URLSearchParams();
  if (options?.sessionId) {
    qs.set('session_id', options.sessionId);
  }
  const queryPart = qs.toString() ? `?${qs.toString()}` : '';
  const pageNum =
    typeof options?.page === 'number' && Number.isFinite(options.page) && options.page >= 1
      ? Math.floor(options.page)
      : null;
  const hashPart = pageNum ? `#page=${pageNum}` : '';
  return `${API_BASE}/domains/${encodeURIComponent(domainId)}/literature/${encodeURIComponent(sourceId)}/pdf${queryPart}${hashPart}`;
}

export const apiClient = {
  getContext() {
    return requestJson<{
      actor: { id?: string; name: string; email?: string; role?: string } | string;
      data_dir_name: string;
      domains: Array<{
        id: string;
        display_name: string;
        owner: string;
        head_version: string;
        release_versions: string[];
      }>;
    }>(`${API_BASE}/context`);
  },

  getDomainBundle(domainId: string, version: string) {
    return requestJson<BundleResponse>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/bundle?version=${encodeURIComponent(version)}`,
    );
  },

  getDomainRules(domainId: string, version: string) {
    return requestJson<DomainRulesResponse>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/domain-rules?version=${encodeURIComponent(version)}`,
    );
  },

  getGaps(domainId: string) {
    return requestJson<{ gaps: GapCandidate[] }>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/gaps`,
    );
  },

  createGap(
    domainId: string,
    payload: {
      gap_type?: string;
      stage?: ProcessStageId | null;
      target_code?: string | null;
      target_name?: string;
      summary: string;
      evidence_detail?: string;
    },
  ) {
    return requestJson<{ gap: GapCandidate } | GapCandidate>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/gaps`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    );
  },

  patchGap(domainId: string, gapId: string, confirmation_state: GapConfirmationState) {
    return requestJson<{ gap: GapCandidate } | GapCandidate>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/gaps/${encodeURIComponent(gapId)}`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ confirmation_state }),
      },
    );
  },

  getProposals(domainId: string) {
    return requestJson<{ proposals: ChangeProposal[] }>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/proposals`,
    );
  },

  createProposal(
    domainId: string,
    payload: {
      target_code?: string | null;
      stage?: ProcessStageId | null;
      gap_id?: string | null;
      title: string;
      rationale: string;
      proposed_change: Record<string, unknown>;
    },
  ) {
    return requestJson<{ proposal: ChangeProposal } | ChangeProposal>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/proposals`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    );
  },

  getDrafts(domainId: string) {
    return requestJson<{ drafts: DraftSummary[] }>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/drafts`,
    );
  },

  getDraftDetail(domainId: string, draftId: string) {
    return requestJson<DraftDetailResponse>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/drafts/${encodeURIComponent(draftId)}`,
    );
  },

  importDraftJson(
    domainId: string,
    payload: {
      draft_id?: string;
      title: string;
      topic_description: string;
      baseline_version: string;
      draft_label: string;
      import_mode: 'subgraph_upsert' | 'full_snapshot';
      upserts: Record<string, Array<Record<string, unknown>>>;
      deprecate: Array<Record<string, string | null>>;
      explicit_deletes: string[];
      sources: Array<Record<string, unknown>>;
      domain_rules?: string | null;
    },
  ) {
    return requestJson<DraftDetailResponse>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/drafts/import-json`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    );
  },

  importDraftArchive(
    domainId: string,
    formData: FormData,
  ) {
    return requestJson<DraftDetailResponse>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/drafts/import-archive`,
      {
        method: 'POST',
        body: formData,
      },
    );
  },

  rebaseDraft(domainId: string, draftId: string) {
    return requestJson<RebaseResponse>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/drafts/${encodeURIComponent(draftId)}/rebase`,
      {
        method: 'POST',
      },
    );
  },

  updateDraftDeprecations(
    domainId: string,
    draftId: string,
    decisions: Record<string, 'deprecate' | 'retain'>,
  ) {
    return requestJson<DraftDetailResponse>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/drafts/${encodeURIComponent(draftId)}/deprecations`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ decisions }),
      },
    );
  },

  rejectDraft(domainId: string, draftId: string, comment: string) {
    return requestJson<Record<string, unknown>>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/drafts/${encodeURIComponent(draftId)}/reject`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ comment }),
      },
    );
  },

  releaseDraft(
    domainId: string,
    draftId: string,
    payload: { new_version: string; release_notes: string; excluded_codes?: string[] },
  ) {
    return requestJson<ReleaseResponse>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/drafts/${encodeURIComponent(draftId)}/release`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    );
  },

  listExtractionSessions(domainId?: string | null) {
    const qs = domainId ? `?domain_id=${encodeURIComponent(domainId)}` : '';
    return requestJson<ExtractionSessionsListResponse>(`${API_BASE}/extraction/sessions${qs}`);
  },

  createExtractionSession(payload: {
    mode: ExtractionMode;
    domain_id?: string | null;
    domain_name?: string | null;
    baseline_version?: string | null;
    title?: string | null;
  }) {
    return requestJson<{ session: ExtractionSessionDetail }>(`${API_BASE}/extraction/sessions`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  getExtractionSession(sessionId: string) {
    return requestJson<{ session: ExtractionSessionDetail }>(
      `${API_BASE}/extraction/sessions/${encodeURIComponent(sessionId)}`,
    );
  },

  patchExtractionSession(
    sessionId: string,
    payload: {
      mode?: ExtractionMode;
      domain_id?: string;
      domain_name?: string;
      baseline_version?: string;
      title?: string;
      selected_candidate_ids?: string[];
      excluded_codes?: string[];
    },
  ) {
    return requestJson<{ session: ExtractionSessionDetail }>(
      `${API_BASE}/extraction/sessions/${encodeURIComponent(sessionId)}`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    );
  },

  deleteExtractionSession(sessionId: string) {
    return requestJson<{ ok: boolean; session_id: string }>(
      `${API_BASE}/extraction/sessions/${encodeURIComponent(sessionId)}`,
      { method: 'DELETE' },
    );
  },

  uploadExtractionSessionLiterature(sessionId: string, formData: FormData) {
    return requestJson<
      LiteratureUploadResponse & {
        material: ExtractionSessionMaterial;
        session: ExtractionSessionDetail;
      }
    >(`${API_BASE}/extraction/sessions/${encodeURIComponent(sessionId)}/upload`, {
      method: 'POST',
      body: formData,
    });
  },

  submitExtractionSessionDraft(
    sessionId: string,
    payload: {
      excluded_codes?: string[];
      title?: string;
      draft_label?: string;
    },
  ) {
    return requestJson<ExtractionSessionSubmitResponse>(
      `${API_BASE}/extraction/sessions/${encodeURIComponent(sessionId)}/submit`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    );
  },

  getReleases(domainId: string) {
    return requestJson<ReleasesResponse>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/releases`,
    );
  },

  qaSearch(domainId: string, q: string, version: string) {
    return requestJson<{ query: string; results: QaSearchHit[] }>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/qa/search?q=${encodeURIComponent(q)}&version=${encodeURIComponent(version)}`,
    );
  },

  qaPaths(
    domainId: string,
    params: {
      start_code: string;
      target_code?: string;
      target_stage?: string;
      max_hops?: number;
      version: string;
    },
  ) {
    const qs = new URLSearchParams();
    qs.set('start_code', params.start_code);
    if (params.target_code) qs.set('target_code', params.target_code);
    if (params.target_stage) qs.set('target_stage', params.target_stage);
    qs.set('max_hops', String(params.max_hops ?? 5));
    qs.set('version', params.version);
    return requestJson<{ paths: QaPathResult[] }>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/qa/paths?${qs.toString()}`,
    );
  },

  qaAsk(domainId: string, question: string, version: string) {
    return requestJson<QaAskResponse>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/qa/ask`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question, version }),
      },
    );
  },

  getAgentConfig() {
    return requestJson<AgentConfigStatus>(`${API_BASE}/agent/config`);
  },

  updateAgentConfig(payload: {
    mode: string;
    provider_id?: string | null;
    model?: string | null;
    base_url?: string | null;
    api_key?: string | null;
  }) {
    return requestJson<AgentConfigStatus>(`${API_BASE}/agent/config`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  listAgentSessions(domainId?: string) {
    const qs = domainId ? `?domain_id=${encodeURIComponent(domainId)}` : '';
    return requestJson<{ sessions: AgentSessionSummary[] }>(`${API_BASE}/agent/sessions${qs}`);
  },

  createAgentSession(payload: {
    domain_id?: string;
    version?: string;
    scopes?: AgentScope[];
    title?: string;
  }) {
    return requestJson<{ session: AgentSessionDetail }>(`${API_BASE}/agent/sessions`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  patchAgentSession(
    sessionId: string,
    payload: { scopes?: AgentScope[]; title?: string },
  ) {
    return requestJson<{ session: AgentSessionDetail }>(
      `${API_BASE}/agent/sessions/${encodeURIComponent(sessionId)}`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    );
  },

  getAgentSession(sessionId: string) {
    return requestJson<{ session: AgentSessionDetail }>(
      `${API_BASE}/agent/sessions/${encodeURIComponent(sessionId)}`,
    );
  },

  deleteAgentSession(sessionId: string) {
    return requestJson<{ deleted: boolean; session_id: string }>(
      `${API_BASE}/agent/sessions/${encodeURIComponent(sessionId)}`,
      { method: 'DELETE' },
    );
  },

  importSessionDraft(
    sessionId: string,
    payload: { domain_id: string; filename: string; import_mode?: string; title?: string },
  ) {
    return requestJson<DraftDetailResponse>(
      `${API_BASE}/agent/sessions/${encodeURIComponent(sessionId)}/import-draft`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    );
  },

  getLiteratureDetail(
    domainId: string,
    sourceId: string,
    params?: { location?: string; quote?: string; sessionId?: string | null },
  ) {
    const qs = new URLSearchParams();
    if (params?.location && params.location.trim()) {
      qs.set('location', params.location.trim());
    }
    if (params?.quote && params.quote.trim()) {
      qs.set('quote', params.quote.trim());
    }
    if (params?.sessionId && params.sessionId.trim()) {
      qs.set('session_id', params.sessionId.trim());
    }
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return requestJson<LiteratureDetailResponse>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/literature/${encodeURIComponent(sourceId)}${suffix}`,
    );
  },
};

export interface AgentStreamCallbacks {
  onMeta?: (meta: Record<string, unknown>) => void;
  onToolStart?: (step: AgentBashStep) => void;
  onToolEnd?: (step: AgentBashStep) => void;
  onDelta?: (text: string) => void;
  onCitations?: (citations: AgentCitation[], draftFiles: string[]) => void;
  onMetrics?: (metrics: AgentTurnMetrics) => void;
  onDone?: (done: {
    session_id?: string;
    scopes?: AgentScope[];
    scope_locked?: boolean;
    mode?: string;
    refused?: boolean;
    model?: string;
  }) => void;
}

export async function streamAgentChat(
  payload: {
    messages: Array<{ role: 'user' | 'assistant'; content: string }>;
    scopes?: AgentScope[];
    session_id?: string;
    force_offline?: boolean;
  },
  callbacks: AgentStreamCallbacks,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(`${API_BASE}/agent/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    signal,
  });
  if (!response.ok || !response.body) {
    const errText = await response.text().catch(() => '');
    throw new Error(errText || `Agent 流式请求失败 (${response.status})`);
  }

  const reader = response.body.getReader();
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
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(dataParts.join('\n')) as Record<string, unknown>;
    } catch {
      return;
    }

    if (eventType === 'meta') {
      callbacks.onMeta?.(parsed);
    } else if (eventType === 'tool_start') {
      callbacks.onToolStart?.({
        id: String(parsed.id ?? ''),
        tool: String(parsed.tool ?? 'bash'),
        command: String(parsed.command ?? ''),
        description:
          typeof parsed.description === 'string' && parsed.description.trim()
            ? parsed.description.trim()
            : undefined,
        status: 'running',
      });
    } else if (eventType === 'tool_end') {
      callbacks.onToolEnd?.({
        id: String(parsed.id ?? ''),
        tool: String(parsed.tool ?? 'bash'),
        command: String(parsed.command ?? ''),
        description:
          typeof parsed.description === 'string' && parsed.description.trim()
            ? parsed.description.trim()
            : undefined,
        status: 'done',
        exit_code: typeof parsed.exit_code === 'number' ? parsed.exit_code : Number(parsed.exit_code ?? 0),
        output: String(parsed.output ?? ''),
        truncated: Boolean(parsed.truncated),
        duration_ms: typeof parsed.duration_ms === 'number' ? parsed.duration_ms : undefined,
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
        mode: typeof parsed.mode === 'string' ? parsed.mode : undefined,
        refused: Boolean(parsed.refused),
        model: typeof parsed.model === 'string' ? parsed.model : undefined,
      });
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
    direct_bypass?: boolean;
    stub_mode?: boolean;
    stub_delay_ms?: number;
  },
  callbacks: ExtractionSessionStreamCallbacks,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(
    `${API_BASE}/extraction/sessions/${encodeURIComponent(sessionId)}/messages/stream`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal,
    },
  );
  if (!response.ok || !response.body) {
    let detail: unknown = null;
    try {
      detail = await response.json();
    } catch {
      detail = await response.text().catch(() => null);
    }
    let msg = `建本体请求失败 (${response.status})`;
    if (typeof detail === 'object' && detail !== null && 'detail' in detail) {
      const inner = (detail as { detail: unknown }).detail;
      if (typeof inner === 'object' && inner !== null && 'message' in inner) {
        msg = String((inner as { message: unknown }).message);
      } else {
        msg = String(inner);
      }
    } else if (typeof detail === 'string' && detail) {
      msg = detail;
    }
    throw new ApiError(msg, response.status, detail);
  }

  const reader = response.body.getReader();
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
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(dataParts.join('\n')) as Record<string, unknown>;
    } catch {
      return;
    }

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
