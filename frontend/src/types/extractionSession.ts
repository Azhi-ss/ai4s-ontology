import type { AtlasModuleId } from './atlasV1';
import type {
  AutoReviewReport,
  GateReport,
  OntologyBundle,
  OntologyPatch,
  TopicDraftBundle,
} from './ontology';

export type ExtractionMode = 'incremental' | 'cold_start';

export type ExtractionSessionStatus =
  | 'idle'
  | 'searching'
  | 'awaiting_selection'
  | 'extracting'
  | 'draft_ready'
  | 'submitted'
  | 'failed';

export interface ExtractionJobMetrics {
  turns: number;
  bash_calls: number;
  input_tokens: number;
  cached_tokens: number;
  cache_hit_rate_pct: number;
  output_tokens: number;
  elapsed_sec: number;
  cost_usd: number;
  model: string;
}

export interface RunningJobConflictSummary {
  job_id: string;
  session_id?: string;
  domain_id: string;
  domain_name?: string;
  mode?: ExtractionMode;
  topic?: string;
  stage?: string;
  stage_label?: string;
  proposed_by?: string;
  created_at?: string;
  started_at?: string;
}

export interface ExtractionSessionCandidatePaper {
  candidate_id: string;
  source_kind: 'search' | 'uploaded' | 'domain';
  source_id?: string | null;
  title: string;
  authors: string[];
  year?: number | string | null;
  venue?: string;
  journal?: string;
  doi?: string | null;
  pmcid?: string | null;
  arxiv_id?: string | null;
  oa_url?: string | null;
  oa_pdf_url?: string | null;
  is_oa_fulltext?: boolean;
  fetchable_via_whitelist?: boolean;
  source?: string;
  sources_hit: string[];
  abstract?: string;
  is_oa: boolean;
  has_jats_xml: boolean;
  selected: boolean;
  relevance_reason?: string;
  recommendation_reason: string;
  oa_status_label: string;
}

export interface ExtractionSessionMaterial {
  source_id: string;
  title: string;
  doi?: string | null;
  pmcid?: string | null;
  format: string;
  block_count: number;
  byte_size?: number;
  preview_snippet?: string;
  has_pdf: boolean;
  readable: boolean;
  origin: 'uploaded' | 'fetched' | 'domain';
  status_label: string;
}

export interface OntologyTreeSummary {
  root_count: number;
  roots: Array<{ code: string; name: string }>;
  depth_distribution: Array<{ depth: number; count: number }>;
  max_depth: number;
  avg_depth: number;
  entity_count: number;
  relation_count: number;
  property_count: number;
  parameter_count: number;
  added_count: number;
  modified_count: number;
}

export interface ExtractionSessionPrivateDraft {
  draft: TopicDraftBundle;
  patch: OntologyPatch;
  gate_report: GateReport;
  merged_bundle: OntologyBundle;
  auto_review?: AutoReviewReport | null;
  tree_summary: OntologyTreeSummary;
  added_count: number;
  updated_at: string;
}

export interface ExtractionSessionMessage {
  message_id: string;
  session_id: string;
  seq: number;
  role: 'user' | 'assistant';
  turn_kind:
    | 'user'
    | 'paper_selection'
    | 'draft_build'
    | 'draft_refine'
    | 'discussion'
    | 'system_notice';
  content: string;
  candidate_papers?: ExtractionSessionCandidatePaper[] | null;
  attachments?: Array<Record<string, unknown>>;
  progress_logs?: string[];
  metrics?: ExtractionJobMetrics | null;
  draft_summary?: Record<string, unknown> | null;
  created_at: string;
}

export interface ExtractionSessionSummary {
  session_id: string;
  title: string;
  is_default_title: boolean;
  pinned?: boolean;
  mode: ExtractionMode;
  target_locked: boolean;
  target_module_id?: AtlasModuleId | '';
  target_module_ids?: AtlasModuleId[];
  domain_id: string;
  domain_name: string;
  baseline_version: string;
  status: ExtractionSessionStatus;
  stage: string;
  stage_label: string;
  topic_summary: string;
  scope_boundary: string;
  candidate_papers_count: number;
  materials_count: number;
  has_private_draft: boolean;
  added_terms_count: number;
  excluded_codes: string[];
  submitted_draft_id?: string | null;
  submitted_at?: string | null;
  metrics: ExtractionJobMetrics;
  last_error?: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
  message_count?: number;
}

export interface ExtractionSessionDetail extends ExtractionSessionSummary {
  candidate_papers: ExtractionSessionCandidatePaper[];
  materials: ExtractionSessionMaterial[];
  private_draft?: ExtractionSessionPrivateDraft | null;
  messages: ExtractionSessionMessage[];
}

export interface ExtractionSessionsListResponse {
  active_job?: RunningJobConflictSummary | null;
  sessions: ExtractionSessionSummary[];
}

export interface ExtractionSessionTurnResponse {
  user_message: ExtractionSessionMessage;
  turn_kind: ExtractionSessionMessage['turn_kind'];
  assistant_message: ExtractionSessionMessage;
  session: ExtractionSessionDetail;
}

export interface ExtractionSessionSubmitResponse {
  session: ExtractionSessionDetail;
  draft: TopicDraftBundle;
  patch: OntologyPatch;
  gate_report: GateReport;
  archived_papers_count: number;
}
