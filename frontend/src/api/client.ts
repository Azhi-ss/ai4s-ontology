import type {
  QaAttachmentItem,
  QaAttachmentUploadResponse,
} from '../types/agentSession';
import type {
  AgentConfigStatus,
  AgentScope,
  AgentSessionDetail,
  AgentSessionSummary,
  AuthMeResponse,
  AuthUser,
  BundleResponse,
  ChangeProposal,
  DomainRulesResponse,
  DraftDetailResponse,
  DraftSummary,
  ExtractionMode,
  ExtractionSessionDetail,
  ExtractionSessionMaterial,
  ExtractionSessionSubmitResponse,
  ExtractionSessionsListResponse,
  GapCandidate,
  GapConfirmationState,
  LiteratureDetailResponse,
  LiteratureUploadResponse,
  PanoramaCoverageResponse,
  ProcessStageId,
  RebaseResponse,
  ReleaseResponse,
  ReleasesResponse,
  WorkbenchContextResponse,
} from '../types/ontology';

export const API_BASE = '/api/v1';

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

export async function parseErrorResponse(
  response: Response,
  fallbackPrefix: string,
): Promise<ApiError> {
  let detail: unknown = null;
  try {
    detail = await response.json();
  } catch {
    detail = await response.text().catch(() => null);
  }
  let detailMsg = `${fallbackPrefix} (${response.status})`;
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
  return new ApiError(detailMsg, response.status, detail);
}

export function jsonInit(method: 'POST' | 'PUT' | 'PATCH', payload: unknown): RequestInit {
  return {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  };
}

let unauthorizedHandler: (() => void) | null = null;

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler;
}

export function maybeNotifyUnauthorized(url: string, status: number): void {
  if (status === 401 && unauthorizedHandler && !url.includes('/auth/')) {
    unauthorizedHandler();
  }
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, { credentials: 'include', ...init });
  if (!response.ok) {
    maybeNotifyUnauthorized(url, response.status);
    throw await parseErrorResponse(response, '请求失败');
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
  getAuthMe() {
    return requestJson<AuthMeResponse>(`${API_BASE}/auth/me`);
  },

  login(payload: { username: string; password: string }) {
    return requestJson<{ authenticated: boolean; user: AuthUser }>(
      `${API_BASE}/auth/login`,
      jsonInit('POST', payload),
    );
  },

  register(payload: {
    username: string;
    display_name: string;
    password: string;
    invite_code?: string;
  }) {
    return requestJson<{ authenticated: boolean; user: AuthUser }>(
      `${API_BASE}/auth/register`,
      jsonInit('POST', payload),
    );
  },

  logout() {
    return requestJson<{ ok: boolean }>(`${API_BASE}/auth/logout`, { method: 'POST' });
  },

  changePassword(payload: { old_password: string; new_password: string }) {
    return requestJson<{ ok: boolean }>(`${API_BASE}/auth/password`, jsonInit('POST', payload));
  },

  listUsers() {
    return requestJson<{ users: AuthUser[] }>(`${API_BASE}/auth/users`);
  },

  createUser(payload: {
    username: string;
    display_name: string;
    password: string;
    role: 'admin' | 'member';
  }) {
    return requestJson<{ user: AuthUser }>(`${API_BASE}/auth/users`, jsonInit('POST', payload));
  },

  updateUser(
    userId: string,
    payload: {
      display_name?: string;
      role?: 'admin' | 'member';
      is_active?: boolean;
      reset_password?: string;
    },
  ) {
    return requestJson<{ user: AuthUser }>(
      `${API_BASE}/auth/users/${encodeURIComponent(userId)}`,
      jsonInit('PATCH', payload),
    );
  },

  getContext() {
    return requestJson<WorkbenchContextResponse>(`${API_BASE}/context`);
  },

  getPanoramaCoverage() {
    return requestJson<PanoramaCoverageResponse>(`${API_BASE}/panorama/coverage`);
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
      module_id?: string | null;
      target_code?: string | null;
      target_name?: string;
      summary: string;
      evidence_detail?: string;
    },
  ) {
    return requestJson<{ gap: GapCandidate } | GapCandidate>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/gaps`,
      jsonInit('POST', payload),
    );
  },

  patchGap(
    domainId: string,
    gapId: string,
    confirmation_state: GapConfirmationState,
    opts?: { cascade_close_proposal?: boolean },
  ) {
    return requestJson<{ gap: GapCandidate } | GapCandidate>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/gaps/${encodeURIComponent(gapId)}`,
      jsonInit('PATCH', {
        confirmation_state,
        ...(opts?.cascade_close_proposal ? { cascade_close_proposal: true } : {}),
      }),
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
      module_id?: string | null;
      gap_id?: string | null;
      title: string;
      rationale: string;
      proposed_change: Record<string, unknown>;
    },
  ) {
    return requestJson<{ proposal: ChangeProposal } | ChangeProposal>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/proposals`,
      jsonInit('POST', payload),
    );
  },

  updateProposal(
    domainId: string,
    proposalId: string,
    payload: {
      status?: ChangeProposal['status'];
      review_comment?: string;
    },
  ) {
    return requestJson<{ proposal: ChangeProposal }>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/proposals/${encodeURIComponent(proposalId)}`,
      jsonInit('PATCH', payload),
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
      jsonInit('POST', payload),
    );
  },

  importDraftArchive(domainId: string, formData: FormData) {
    return requestJson<DraftDetailResponse>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/drafts/import-archive`,
      { method: 'POST', body: formData },
    );
  },

  rebaseDraft(domainId: string, draftId: string) {
    return requestJson<RebaseResponse>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/drafts/${encodeURIComponent(draftId)}/rebase`,
      { method: 'POST' },
    );
  },

  updateDraftDeprecations(
    domainId: string,
    draftId: string,
    decisions: Record<string, 'deprecate' | 'retain'>,
  ) {
    return requestJson<DraftDetailResponse>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/drafts/${encodeURIComponent(draftId)}/deprecations`,
      jsonInit('PATCH', { decisions }),
    );
  },

  updateDraftModuleReview(
    domainId: string,
    draftId: string,
    moduleId: string,
    payload: { status: 'pending' | 'approved' | 'changes_requested'; comment?: string },
  ) {
    return requestJson<DraftDetailResponse>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/drafts/${encodeURIComponent(draftId)}/module-reviews/${encodeURIComponent(moduleId)}`,
      jsonInit('PATCH', payload),
    );
  },

  getDomainModuleMaturity(domainId: string, version?: string) {
    const qs = version ? `?version=${encodeURIComponent(version)}` : '';
    return requestJson<{
      domain_id: string;
      version: string;
      cross_module_edge_count: number;
      modules: import('../types/atlasV1').ModuleMaturityItem[];
    }>(`${API_BASE}/domains/${encodeURIComponent(domainId)}/module-maturity${qs}`);
  },

  rejectDraft(domainId: string, draftId: string, comment: string) {
    return requestJson<Record<string, unknown>>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/drafts/${encodeURIComponent(draftId)}/reject`,
      jsonInit('POST', { comment }),
    );
  },

  releaseDraft(
    domainId: string,
    draftId: string,
    payload: { new_version: string; release_notes: string; excluded_codes?: string[] },
  ) {
    return requestJson<ReleaseResponse>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/drafts/${encodeURIComponent(draftId)}/release`,
      jsonInit('POST', payload),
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
    target_module_id?: string | null;
    target_module_ids?: string[] | null;
    title?: string | null;
  }) {
    return requestJson<{ session: ExtractionSessionDetail }>(
      `${API_BASE}/extraction/sessions`,
      jsonInit('POST', payload),
    );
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
      target_module_id?: string;
      target_module_ids?: string[];
      title?: string;
      pinned?: boolean;
      selected_candidate_ids?: string[];
      excluded_codes?: string[];
    },
  ) {
    return requestJson<{ session: ExtractionSessionDetail }>(
      `${API_BASE}/extraction/sessions/${encodeURIComponent(sessionId)}`,
      jsonInit('PATCH', payload),
    );
  },

  deleteExtractionSession(sessionId: string) {
    return requestJson<{ ok: boolean; session_id: string }>(
      `${API_BASE}/extraction/sessions/${encodeURIComponent(sessionId)}`,
      { method: 'DELETE' },
    );
  },

  stopExtractionSession(sessionId: string) {
    return requestJson<{
      stopped: boolean;
      was_running: boolean;
      session_id: string;
      session: ExtractionSessionDetail;
    }>(`${API_BASE}/extraction/sessions/${encodeURIComponent(sessionId)}/stop`, {
      method: 'POST',
    });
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
      jsonInit('POST', payload),
    );
  },

  getReleases(domainId: string) {
    return requestJson<ReleasesResponse>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/releases`,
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
    return requestJson<AgentConfigStatus>(
      `${API_BASE}/agent/config`,
      jsonInit('PUT', payload),
    );
  },

  listAgentSessions(domainId?: string) {
    const qs = domainId ? `?domain_id=${encodeURIComponent(domainId)}` : '';
    return requestJson<{ sessions: AgentSessionSummary[] }>(`${API_BASE}/agent/sessions${qs}`);
  },

  patchAgentSession(
    sessionId: string,
    payload: { scopes?: AgentScope[]; title?: string; pinned?: boolean; web_search_enabled?: boolean },
  ) {
    return requestJson<{ session: AgentSessionDetail }>(
      `${API_BASE}/agent/sessions/${encodeURIComponent(sessionId)}`,
      jsonInit('PATCH', payload),
    );
  },

  uploadQaAttachment(formData: FormData) {
    return requestJson<QaAttachmentUploadResponse>(`${API_BASE}/agent/attachments`, {
      method: 'POST',
      body: formData,
    });
  },

  listQaAttachments(qaSessionId: string) {
    return requestJson<{ qa_session_id: string; attachments: QaAttachmentItem[] }>(
      `${API_BASE}/agent/attachments/${encodeURIComponent(qaSessionId)}`,
    );
  },

  deleteQaAttachments(qaSessionId: string) {
    return requestJson<{ ok: boolean; qa_session_id: string; removed: boolean }>(
      `${API_BASE}/agent/attachments/${encodeURIComponent(qaSessionId)}`,
      { method: 'DELETE' },
    );
  },

  deleteSingleQaAttachment(qaSessionId: string, attachmentId: string) {
    return requestJson<{
      ok: boolean;
      qa_session_id: string;
      attachment_id: string;
      attachments: QaAttachmentItem[];
    }>(
      `${API_BASE}/agent/attachments/${encodeURIComponent(qaSessionId)}/${encodeURIComponent(attachmentId)}`,
      { method: 'DELETE' },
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

  cancelAgentSession(sessionId: string) {
    return requestJson<{ cancelled: boolean; session_id: string }>(
      `${API_BASE}/agent/sessions/${encodeURIComponent(sessionId)}/cancel`,
      { method: 'POST' },
    );
  },

  importSessionDraft(
    sessionId: string,
    payload: { domain_id: string; filename: string; import_mode?: string; title?: string },
  ) {
    return requestJson<DraftDetailResponse>(
      `${API_BASE}/agent/sessions/${encodeURIComponent(sessionId)}/import-draft`,
      jsonInit('POST', payload),
    );
  },

  getLiteratureDetail(
    domainId: string,
    sourceId: string,
    params?: {
      location?: string;
      quote?: string;
      quoteKind?: string;
      sessionId?: string | null;
      centerBlock?: number | null;
      offset?: number | null;
      limit?: number | null;
      window?: number | null;
    },
  ) {
    const qs = new URLSearchParams();
    if (params?.location?.trim()) {
      qs.set('location', params.location.trim());
    }
    if (params?.quote?.trim()) {
      qs.set('quote', params.quote.trim());
    }
    if (params?.quoteKind?.trim()) {
      qs.set('quote_kind', params.quoteKind.trim());
    }
    if (params?.sessionId?.trim()) {
      qs.set('session_id', params.sessionId.trim());
    }
    if (typeof params?.centerBlock === 'number' && params.centerBlock >= 0) {
      qs.set('center_block', String(Math.floor(params.centerBlock)));
    }
    if (typeof params?.offset === 'number' && params.offset >= 0) {
      qs.set('offset', String(Math.floor(params.offset)));
    }
    if (typeof params?.limit === 'number' && params.limit >= 1) {
      qs.set('limit', String(Math.floor(params.limit)));
    }
    if (typeof params?.window === 'number' && params.window >= 1) {
      qs.set('window', String(Math.floor(params.window)));
    }
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return requestJson<LiteratureDetailResponse>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/literature/${encodeURIComponent(sourceId)}${suffix}`,
    );
  },
};

export {
  streamAgentChat,
  streamExtractionSessionMessage,
  type AgentStreamCallbacks,
  type ExtractionSessionStreamCallbacks,
} from './sseStreams';
