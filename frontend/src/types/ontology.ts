export type ProcessStageId = 'recipe' | 'process' | 'characterize' | 'quality';
export type StageFilterId = 'all' | ProcessStageId;
export type TermKind = 'entity' | 'relation' | 'attribute' | 'parameter';
export type LifecycleStatus = 'active' | 'deprecated';

export interface DomainInfo {
  id: string;
  display_name: string;
  owner: string;
  head_version: string;
  release_versions: string[];
}

export interface ActorInfo {
  id?: string;
  name: string;
  email?: string;
  role?: string;
}

export interface WorkbenchContextResponse {
  actor: ActorInfo | string;
  data_dir_name: string;
  domains: DomainInfo[];
}

export interface SourceRecord {
  id: string;
  name: string;
  title?: string | null;
  kind?: string;
  doi?: string | null;
  url?: string | null;
  local_file?: string | null;
  reading_status?: string;
}

export type QuoteKind = 'verbatim_quote' | 'source_summary';

export interface EvidenceAnchor {
  source_id: string;
  location: string;
  quote: string;
  modeling_reason?: string;
  role?: string;
  quote_kind?: QuoteKind;
  doi?: string | null;
}

export interface BaseOntologyTerm {
  code: string;
  name: string;
  definition: string;
  iri: string;
  source_note: string;
  adoption_status: string;
  audit_status?: string;
  upstream_refs: string[];
  module?: string | null;
  why_needed: string;
  evidence: EvidenceAnchor[];
  emmo_refs: string[];
  extensions?: unknown;
  display_id?: string | null;
  lifecycle_status: LifecycleStatus;
  replaced_by?: string | null;
}

export interface EntityType extends BaseOntologyTerm {
  parent?: string | null;
}

export interface RelationType extends BaseOntologyTerm {
  source: string[];
  target: string[];
}

export interface PropertyDef extends BaseOntologyTerm {
  owners: string[];
  datatype: string;
}

export interface ParameterDef extends BaseOntologyTerm {
  units: string[];
  owners: string[];
}

export interface OntologyBundle {
  bundle_format?: string;
  domain_id: string;
  domain_name: string;
  version: string;
  sha256: string;
  root_code?: string | null;
  entity_types: EntityType[];
  relation_types: RelationType[];
  properties: PropertyDef[];
  parameter_catalog: ParameterDef[];
  sources: SourceRecord[];
  emmo?: Record<string, unknown>;
  domain_rules: string;
  metadata?: Record<string, unknown>;
}

export interface BundleResponse {
  bundle: OntologyBundle;
  stage_assignments: Record<string, string[]>;
  stage_counts: Record<string, number>;
}

export interface DomainRulesResponse {
  domain_id: string;
  version: string;
  domain_rules: string;
  prompt_preview: string;
}

export interface MaturityCell {
  domain_id: string;
  stage: ProcessStageId;
  level: 0 | 1 | 2 | 3 | null;
  source_kind: 'seed_demo' | 'rule_derived' | 'owner_confirmed';
  note: string;
  evidence_refs: string[];
  updated_by: string;
  updated_at: string;
}

export interface MaturityMatrixResponse {
  rows: Array<{ id: string; label: string; head_version?: string; owner?: string; counts?: Record<string, number> }>;
  cols: Array<{ id: ProcessStageId; label: string }>;
  levels: Record<string, string>;
  cells: Record<string, Record<string, MaturityCell>>;
  empty_demo_note: string;
}

export type GapType =
  | 'pending_expert_review'
  | 'in_graph_missing_anchor'
  | 'missing_source_file'
  | 'historical_unconfirmed'
  | 'owner_registered';

export type GapConfirmationState =
  | 'unconfirmed'
  | 'owner_confirmed'
  | 'dismissed'
  | 'linked_proposal';

export interface GapCandidate {
  gap_id: string;
  domain_id: string;
  gap_type: GapType;
  stage?: ProcessStageId | null;
  target_code?: string | null;
  target_name?: string;
  summary: string;
  evidence_detail?: string;
  confirmation_state: GapConfirmationState;
  linked_proposal_id?: string | null;
}

export interface ChangeProposal {
  proposal_id: string;
  domain_id: string;
  baseline_version: string;
  target_code?: string | null;
  stage?: ProcessStageId | null;
  gap_id?: string | null;
  title: string;
  rationale: string;
  proposed_change: Record<string, unknown>;
  status: 'open' | 'linked_draft' | 'resolved' | 'rejected';
  proposed_by: string;
  created_at: string;
  review_comment: string;
}

export interface PatchEntry {
  kind: TermKind;
  op: 'add' | 'modify' | 'deprecate' | 'delete';
  code: string;
  before?: Record<string, unknown> | null;
  after?: Record<string, unknown> | null;
  changed_fields: string[];
}

export interface OntologyPatch {
  domain_id: string;
  baseline_version: string;
  import_mode: 'subgraph_upsert' | 'full_snapshot';
  entries: PatchEntry[];
  added_sources: SourceRecord[];
  updated_domain_rules?: string | null;
  pending_deprecations: string[];
  unmatched_baseline_codes?: string[];
}

export interface GateIssue {
  rule_id: string;
  severity: 'error' | 'warning';
  code?: string | null;
  message: string;
  details?: Record<string, unknown>;
}

export interface GateReport {
  passed: boolean;
  checked_at: string;
  baseline_version: string;
  error_count: number;
  warning_count: number;
  errors: GateIssue[];
  warnings: GateIssue[];
}

export interface TextToGraphSample {
  doi: string;
  location: string;
  quote: string;
  triples: string[][];
  parameters?: string[];
}

export type DraftStatus =
  | 'draft_for_audit'
  | 'approved_released'
  | 'rejected'
  | 'needs_rebase';

export interface AutoReviewReport {
  reviewer_id?: string;
  approved: boolean;
  state?: string;
  llm_review_round?: number;
  advisory_converged_after_max_rounds?: boolean;
  issues: string[];
  reviewed_codes: string[];
  reason: string;
  latency_s?: number;
}

export interface TopicDraftBundle {
  draft_id: string;
  domain_id: string;
  title: string;
  topic_description: string;
  baseline_version: string;
  baseline_sha256?: string;
  draft_label: string;
  status: DraftStatus;
  generation_mode: 'imported_bundle' | 'existing_asset' | 'manual_patch' | 'online_extraction';
  import_mode: 'subgraph_upsert' | 'full_snapshot';
  degradation_notice: string;
  proposed_by: string;
  created_at: string;
  upserts: Record<string, Array<Record<string, unknown>>>;
  deprecate: Array<Record<string, string | null>>;
  deprecation_decisions?: Record<string, 'deprecate' | 'retain'>;
  explicit_deletes: string[];
  excluded_codes?: string[];
  sources: SourceRecord[];
  text_samples: TextToGraphSample[];
  domain_rules?: string | null;
  modeling_notes?: {
    scope?: string;
    competency_questions?: string[];
    open_questions?: string[];
    assumptions?: string[];
    auto_review?: AutoReviewReport | null;
    [key: string]: unknown;
  } | null;
  auto_review?: AutoReviewReport | null;
  source_session_id?: string | null;
  review_comment: string;
  reviewed_by?: string | null;
  reviewed_at?: string | null;
  released_version?: string | null;
}

export interface DraftSummary {
  draft_id: string;
  domain_id: string;
  title: string;
  topic_description?: string;
  baseline_version: string;
  draft_label: string;
  status: DraftStatus;
  generation_mode: 'imported_bundle' | 'existing_asset' | 'manual_patch' | 'online_extraction';
  import_mode: 'subgraph_upsert' | 'full_snapshot';
  degradation_notice?: string;
  created_at?: string;
  released_version?: string | null;
  source_session_id?: string | null;
  gate_passed?: boolean;
  error_count?: number;
  warning_count?: number;
}

export interface DraftDetailResponse {
  draft: TopicDraftBundle;
  patch: OntologyPatch;
  gate_report: GateReport;
  is_stale_baseline: boolean;
  recommended_versions: string[];
  merged_bundle: OntologyBundle;
}

export interface RebaseConflict {
  code: string;
  field: string;
  base_value?: unknown;
  head_value?: unknown;
  draft_value?: unknown;
  reason?: string;
}

export interface RebaseResponse {
  success: boolean;
  conflicts?: RebaseConflict[];
  updated_draft?: TopicDraftBundle;
  patch?: OntologyPatch;
  gate_report?: GateReport;
  detail?: DraftDetailResponse;
}

export interface ReleaseResponse {
  version: string;
  git_commit?: string;
  git_tag?: string;
  excluded_codes?: string[];
  manifest?: Record<string, unknown>;
}

export interface ExcludedDependencyItem {
  code: string;
  rule_id?: string;
  field?: string | null;
  depends_on?: string | null;
  message: string;
}

export interface DomainLiteratureEntry {
  source_id: string;
  code_number: string;
  doi?: string | null;
  title: string;
  kind: string;
  inclusion_status: 'included' | 'excluded_pending_review';
  exclusion_reason?: string | null;
  upload_status: 'included' | 'excluded_pending_review' | 'unreadable_scan';
  readable: boolean;
  unreadable_reason?: string | null;
  source_format: 'XML' | 'PDF' | 'HTML' | 'OTHER';
  has_pdf: boolean;
  has_parsed_text: boolean;
  is_uploaded: boolean;
  reading_status: string;
  sha256: string;
}

export interface DomainLiteratureListResponse {
  domain_id: string;
  baseline_version: string;
  summary: Record<string, number>;
  entries: DomainLiteratureEntry[];
}

export interface LiteratureUploadResponse {
  ok: boolean;
  deduplicated: boolean;
  upload_status: 'included' | 'unreadable_scan';
  readable: boolean;
  warning?: string | null;
  block_count: number;
  entry: DomainLiteratureEntry;
}

export interface AcademicSearchCandidate {
  doi?: string | null;
  pmcid?: string | null;
  arxiv_id?: string | null;
  title: string;
  authors: string[];
  year?: number | null;
  journal?: string;
  abstract?: string;
  is_oa: boolean;
  has_jats_xml: boolean;
  oa_pdf_url?: string | null;
  sources_hit: string[];
  already_in_manifest: boolean;
  manifest_inclusion_status?: string | null;
  manifest_source_id?: string | null;
  fetchable_via_whitelist: boolean;
}

export interface AcademicSearchResponse {
  query: string;
  stub_mode?: boolean;
  total_raw_hits: number;
  deduplicated_count: number;
  elapsed_ms: number;
  source_status: Record<string, { status: string; count: number; latency_ms: number; error?: string }>;
  results: AcademicSearchCandidate[];
}

export type ExtractionMode = 'incremental' | 'cold_start';
export type ExtractionJobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';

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

export interface ExtractionFetchedPaper {
  source_id: string;
  title?: string;
  doi?: string | null;
  pmcid?: string | null;
  format?: string;
  block_count?: number;
  archived_to_domain?: boolean;
}

export interface ExtractionReviewRound {
  round: number;
  stage?: string;
  convergence_mode?: string;
  added_count: number;
  deterministic_passed: boolean;
  auto_review_approved: boolean;
  issues_count: number;
  reason?: string;
}

export interface ExtractionJob {
  job_id: string;
  mode: ExtractionMode;
  stub_mode?: boolean;
  domain_id: string;
  domain_name: string;
  baseline_version: string;
  draft_label: string;
  topic: string;
  scope_boundary?: string;
  allow_auto_search: boolean;
  selected_source_ids: string[];
  proposed_by: string;
  status: ExtractionJobStatus;
  stage: string;
  stage_label: string;
  progress_logs: string[];
  searched_queries: Array<Record<string, unknown>>;
  fetched_papers: ExtractionFetchedPaper[];
  review_rounds: ExtractionReviewRound[];
  metrics: ExtractionJobMetrics;
  draft_id?: string | null;
  added_terms_count: number;
  error?: string | null;
  created_at: string;
  started_at?: string;
  finished_at?: string | null;
}

export interface RunningJobConflictSummary {
  job_id: string;
  domain_id: string;
  domain_name?: string;
  mode?: ExtractionMode;
  topic?: string;
  stage?: string;
  stage_label?: string;
  started_at?: string;
}

export interface ExtractionJobsListResponse {
  active_job?: RunningJobConflictSummary | null;
  jobs: ExtractionJob[];
}

export interface ReleasesResponse {
  releases: Array<Record<string, unknown>>;
  review_events: Array<Record<string, unknown>>;
  git_tags: Array<string | Record<string, unknown>>;
}

export interface QaSearchHit {
  kind: string;
  code: string;
  name: string;
  definition?: string;
  module?: string | null;
  snippet?: string;
  evidence_quotes?: string[];
  dois?: string[];
  units?: string[];
  score?: number;
}

export interface QaPathStep {
  from_code: string;
  from_name?: string;
  relation_code: string;
  relation_name?: string;
  to_code: string;
  to_name?: string;
}

export interface QaPathResult {
  nodes: Array<{ code: string; name?: string; module?: string | null }>;
  edges?: QaPathStep[];
  steps?: QaPathStep[];
  summary?: string;
}

export interface QaAskResponse {
  refused: boolean;
  answer: string;
  mode: string;
  citations: Array<{
    code?: string;
    name?: string;
    version?: string;
    source_id?: string;
    doi?: string;
    location?: string;
    quote?: string;
  }>;
  subgraph?: {
    nodes?: Array<Record<string, unknown>>;
    edges?: Array<Record<string, unknown>>;
  };
}

export interface SandboxStatus {
  available: boolean;
  backend: string;
  label: string;
}

export interface AgentCandidateModel {
  id: string;
  provider_id: string;
  provider_name: string;
  model: string;
  label: string;
  base_url: string;
  context_window?: number;
  pricing_known?: boolean;
}

export interface AgentConfigStatus {
  online: boolean;
  mode: string;
  source: string;
  provider_id?: string | null;
  base_url?: string | null;
  model: string;
  has_api_key?: boolean;
  context_window?: number;
  pricing_known?: boolean;
  sandbox?: SandboxStatus;
  candidate_models: AgentCandidateModel[];
}

export interface AgentBashStep {
  id: string;
  tool: string;
  command: string;
  description?: string;
  status: 'running' | 'done';
  exit_code?: number;
  output?: string;
  truncated?: boolean;
  duration_ms?: number;
}

export interface AgentCitation {
  citation_type?: 'ontology_term' | 'literature';
  code: string;
  linked_code?: string | null;
  concept_name?: string | null;
  name: string;
  title?: string | null;
  kind?: string;
  domain_id?: string;
  version: string;
  definition?: string;
  source_id?: string;
  canonical_source_id?: string;
  source_title?: string | null;
  doi?: string | null;
  location?: string;
  quote?: string;
  quote_kind?: QuoteKind;
  source_note?: string;
  source_format?: 'XML' | 'PDF' | 'HTML' | 'OTHER' | null;
  has_pdf?: boolean | null;
  pdf_page?: number | null;
  has_parsed_text?: boolean | null;
  pdf_unavailable_reason?: string | null;
  unreadable_reason?: string | null;
}

export interface LiteratureSectionToc {
  section_title: string;
  block_count: number;
  para_range: string;
  pdf_page?: number | null;
  start_block: number;
  end_block: number;
}

export interface LiteratureBlock {
  block_index: number;
  section_title: string;
  para_label: string;
  para_no?: number | null;
  location: string;
  pdf_page?: number | null;
  page_marker?: string | null;
  text: string;
  quote_kind?: QuoteKind;
  is_target?: boolean;
  highlight_quote?: string | null;
}

export interface LiteratureDetailResponse {
  domain_id: string;
  version: string;
  source_id: string;
  code_number: string;
  alias_source_ids?: string[];
  title: string;
  doi?: string | null;
  kind: string;
  reading_status: string;
  inclusion_status: 'included';
  source_format: 'XML' | 'PDF' | 'HTML' | 'OTHER';
  has_pdf: boolean;
  pdf_url?: string | null;
  pdf_page_count?: number | null;
  pdf_unavailable_reason?: string | null;
  readable: boolean;
  has_parsed_text: boolean;
  unreadable_reason?: string | null;
  availability_note?: string | null;
  total_blocks: number;
  returned_blocks?: number;
  target_block_index?: number | null;
  target_pdf_page?: number | null;
  matched_location?: string | null;
  highlight_quote?: string | null;
  toc: LiteratureSectionToc[];
  sections: LiteratureSectionToc[];
  blocks: LiteratureBlock[];
}

export interface LiteratureOpenRequest {
  domainId: string;
  sourceId: string;
  sessionId?: string | null;
  location?: string;
  quote?: string;
  quoteKind?: QuoteKind;
  pdfPage?: number | null;
  initialTab?: 'text' | 'pdf';
  fallbackTitle?: string | null;
  fallbackDoi?: string | null;
}

export interface AgentTurnMetrics {
  tokens_in: number;
  tokens_out: number;
  context_used_pct: number;
  context_window: number;
  elapsed_sec: number;
  bash_calls: number;
  graph_calls?: number;
  estimated_cost_usd?: number | null;
}

export interface AgentChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  tools?: AgentBashStep[];
  citations?: AgentCitation[];
  metrics?: AgentTurnMetrics | null;
  draft_files?: string[];
  refused?: boolean;
  mode?: string;
  model?: string;
  streaming?: boolean;
  error?: string;
}

export interface AgentScope {
  domain_id: string;
  version: string;
}

export interface AgentSessionSummary {
  session_id: string;
  title: string;
  domain_id: string;
  version: string;
  scopes?: AgentScope[];
  scope_locked?: boolean;
  created_at: string;
  updated_at: string;
  last_context_pct?: number;
  message_count?: number;
  draft_files?: string[];
}

export interface AgentSessionDetail extends AgentSessionSummary {
  messages: AgentChatMessage[];
  notes?: string;
}

export type UnifiedTermItem =
  | ({ kind: 'entity' } & EntityType)
  | ({ kind: 'relation' } & RelationType)
  | ({ kind: 'attribute' } & PropertyDef)
  | ({ kind: 'parameter' } & ParameterDef);

export type AgentModeId = 'qa' | 'builder';

export type ExtractionSessionStatus =
  | 'idle'
  | 'searching'
  | 'awaiting_selection'
  | 'extracting'
  | 'draft_ready'
  | 'submitted'
  | 'failed';

export interface ExtractionSessionCandidatePaper {
  candidate_id: string;
  source_kind: 'search' | 'uploaded' | 'domain';
  source_id?: string | null;
  title: string;
  authors: string[];
  year?: number | null;
  journal?: string;
  doi?: string | null;
  pmcid?: string | null;
  arxiv_id?: string | null;
  oa_pdf_url?: string | null;
  sources_hit: string[];
  is_oa: boolean;
  has_jats_xml: boolean;
  fetchable_via_whitelist: boolean;
  oa_status_label: string;
  recommendation_reason: string;
  selected: boolean;
}

export interface ExtractionSessionMaterial {
  source_id: string;
  title: string;
  doi?: string | null;
  pmcid?: string | null;
  format: string;
  block_count: number;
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
  turn_kind: 'user' | 'paper_selection' | 'draft_build' | 'draft_refine' | 'system_notice';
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
  mode: ExtractionMode;
  target_locked: boolean;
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
