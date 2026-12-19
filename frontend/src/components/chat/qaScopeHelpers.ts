import {
  ATLAS_V1_MODULE_MAP,
  type AgentChatMessage,
  type AgentCitation,
  type AgentScope,
  type AgentSessionSummary,
  type AtlasModuleId,
  type DomainInfo,
  type LiteratureOpenRequest,
} from '../../types/ontology';

export function isAtlasModuleId(value: string | null | undefined): value is AtlasModuleId {
  if (!value) return false;
  return value in ATLAS_V1_MODULE_MAP;
}

export function formatModuleBadgeText(moduleId: AtlasModuleId | '' | undefined): string {
  if (!moduleId || !isAtlasModuleId(moduleId)) return '全部模块';
  const meta = ATLAS_V1_MODULE_MAP[moduleId];
  return `${meta.id} ${meta.name}`;
}

export function formatLockedScopeBadge(
  domainLabel: string,
  moduleId: AtlasModuleId | '' | undefined,
): string {
  const cleanDomain = domainLabel.trim() || '当前材料';
  if (!moduleId || !isAtlasModuleId(moduleId)) {
    return `${cleanDomain} · 全部模块`;
  }
  return `${cleanDomain} · ${formatModuleBadgeText(moduleId)}`;
}

export function attachModuleToScopes(
  scopes: AgentScope[],
  moduleId: AtlasModuleId | '',
): AgentScope[] {
  return scopes.map((s) =>
    moduleId ? { domain_id: s.domain_id, version: s.version, module_id: moduleId } : { domain_id: s.domain_id, version: s.version },
  );
}

export function findMatchingQaSession(
  sessions: AgentSessionSummary[],
  domainId: string,
  moduleId: AtlasModuleId | '' | undefined,
): AgentSessionSummary | null {
  const targetMod = (moduleId || '').trim();
  for (const s of sessions) {
    const primaryScope = Array.isArray(s.scopes) && s.scopes.length > 0 ? s.scopes[0] : null;
    const sDom = (primaryScope?.domain_id || s.domain_id || '').trim();
    const sMod = (primaryScope?.module_id || '').trim();
    if (sDom === domainId && sMod === targetMod) {
      return s;
    }
  }
  return null;
}

export function buildPrefilledScopes(
  domainId: string,
  moduleId: AtlasModuleId | '' | undefined,
  domains: DomainInfo[],
  fallbackVersion: string,
): AgentScope[] {
  const dom = domains.find((d) => d.id === domainId);
  const ver = dom?.head_version || fallbackVersion || '';
  const mod = moduleId && isAtlasModuleId(moduleId) ? moduleId : undefined;
  return [mod ? { domain_id: domainId, version: ver, module_id: mod } : { domain_id: domainId, version: ver }];
}

export function buildInlineLiteratureRequest(opts: {
  req: { domainId?: string; sourceId: string; location?: string };
  fallbackDomainId: string;
  sessionId: string | null;
  activeCitations: AgentCitation[];
}): LiteratureOpenRequest | null {
  const { req, fallbackDomainId, sessionId, activeCitations } = opts;
  const targetDomain = req.domainId || fallbackDomainId;
  if (!targetDomain || !req.sourceId) return null;
  const exactLocCite = req.location
    ? activeCitations.find(
        (c) =>
          (c.canonical_source_id === req.sourceId || c.source_id === req.sourceId) &&
          (!req.domainId || c.domain_id === req.domainId) &&
          c.location === req.location,
      )
    : undefined;
  const fallbackMetaCite = activeCitations.find(
    (c) =>
      (c.canonical_source_id === req.sourceId || c.source_id === req.sourceId) &&
      (!req.domainId || c.domain_id === req.domainId),
  );
  return {
    domainId: targetDomain,
    sourceId: req.sourceId,
    sessionId,
    location: req.location ?? exactLocCite?.location ?? fallbackMetaCite?.location,
    quote: req.location ? exactLocCite?.quote : fallbackMetaCite?.quote,
    quoteKind: req.location ? exactLocCite?.quote_kind : fallbackMetaCite?.quote_kind,
    pdfPage: req.location
      ? (exactLocCite?.pdf_page ?? null)
      : (fallbackMetaCite?.pdf_page ?? null),
    initialTab: 'text',
    fallbackTitle:
      fallbackMetaCite?.title ??
      fallbackMetaCite?.source_title ??
      fallbackMetaCite?.name ??
      null,
    fallbackDoi: fallbackMetaCite?.doi ?? null,
  };
}

export function buildCitationLiteratureRequest(opts: {
  cite: AgentCitation;
  fallbackDomainId: string;
  sessionId: string | null;
  initialTab: 'text' | 'pdf';
}): LiteratureOpenRequest | null {
  const { cite, fallbackDomainId, sessionId, initialTab } = opts;
  const targetDomain = cite.domain_id || fallbackDomainId;
  const targetSourceId = (cite.canonical_source_id || cite.source_id || '').trim();
  if (!targetDomain || !targetSourceId) return null;
  return {
    domainId: targetDomain,
    sourceId: targetSourceId,
    sessionId,
    location: cite.location,
    quote: cite.quote,
    quoteKind: cite.quote_kind,
    pdfPage: cite.pdf_page ?? null,
    initialTab,
    fallbackTitle: cite.title ?? cite.source_title ?? cite.name,
    fallbackDoi: cite.doi ?? null,
  };
}

export function createQaTurnMessages(
  text: string,
  webSearchEnabled: boolean,
): { userMsg: AgentChatMessage; assistantMsg: AgentChatMessage; assistantId: string } {
  const now = Date.now();
  const assistantId = `a_${now}_${Math.random().toString(36).slice(2, 6)}`;
  return {
    assistantId,
    userMsg: { id: `u_${now}`, role: 'user', content: text, tools: [], citations: [] },
    assistantMsg: {
      id: assistantId,
      role: 'assistant',
      content: '',
      tools: [],
      trace_steps: [],
      citations: [],
      metrics: null,
      web_search_enabled: webSearchEnabled,
      streaming: true,
    },
  };
}

export function formatCompactScopeLabels(
  scopesList: AgentScope[],
  getDomainDisplayName: (did: string) => string,
): string {
  if (scopesList.length === 0) return '未选知识库';
  const labels = scopesList.map((s) => {
    const domName = getDomainDisplayName(s.domain_id);
    if (s.module_id && isAtlasModuleId(s.module_id)) {
      return `${domName} · ${s.module_id} ${ATLAS_V1_MODULE_MAP[s.module_id].name}`;
    }
    return domName;
  });
  if (labels.length === 1) return labels[0];
  if (labels.length <= 2) return `${labels[0]} + ${labels[1]}`;
  return `${labels[0]} + ${labels[1]} 等${labels.length}个`;
}
