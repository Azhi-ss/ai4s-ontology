import type {
  BundleResponse,
  ChangeProposal,
  DomainRulesResponse,
  DraftDetailResponse,
  DraftSummary,
  GapCandidate,
  GapConfirmationState,
  MaturityMatrixResponse,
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

export function getOriginalHtmlUrl(domainId: string): string {
  return `${API_BASE}/domains/${encodeURIComponent(domainId)}/original-html`;
}

export function getExportHtmlUrl(domainId: string, version: string): string {
  return `${API_BASE}/domains/${encodeURIComponent(domainId)}/export-html?version=${encodeURIComponent(version)}`;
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

  getMaturityMatrix() {
    return requestJson<MaturityMatrixResponse>(`${API_BASE}/maturity-matrix`);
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

  updateMaturity(
    domainId: string,
    stage: ProcessStageId,
    payload: { level: 0 | 1 | 2 | 3 | null; note: string; evidence_refs: string[] },
  ) {
    return requestJson<Record<string, unknown>>(
      `${API_BASE}/domains/${encodeURIComponent(domainId)}/maturity/${encodeURIComponent(stage)}`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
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
    payload: { new_version: string; release_notes: string },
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
};
