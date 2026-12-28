import { expect, type APIRequestContext } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';

export interface EvidenceAnchorLite {
  source_id?: string;
  location?: string;
  quote?: string;
  quote_kind?: string;
  modeling_reason?: string;
  doi?: string | null;
}

export interface TermLite {
  code: string;
  name: string;
  parent?: string | null;
  lifecycle_status?: string;
  audit_status?: string;
  adoption_status?: string;
  evidence?: EvidenceAnchorLite[];
}

export interface BundleLite {
  domain_id: string;
  version: string;
  entity_types: TermLite[];
  relation_types?: TermLite[];
  properties?: TermLite[];
  parameter_catalog?: TermLite[];
}

export interface DomainBundleInfo {
  head_version: string;
  recommended_next_version: string;
  bundle: BundleLite;
}

export interface IndependentDiskGapCounts {
  formalCount: number;
  candidateCount: number;
  pendingExpertReview: number;
  inGraphMissingAnchor: number;
  historicalUnconfirmed: number;
  actionableCount: number;
}

export interface PickedEvidenceEntity {
  code: string;
  name: string;
  sourceId: string;
  location: string;
  quote: string;
  quoteKind: 'verbatim_quote' | 'source_summary';
}

export async function fetchActiveDataDir(
  request: APIRequestContext,
  fallbackDir?: string,
): Promise<string> {
  const resp = await request.get('/api/v1/health');
  expect(resp.status(), 'GET /api/v1/health should succeed').toBe(200);
  const data = (await resp.json()) as { data_dir?: string };
  const resolved = (data.data_dir || fallbackDir || process.env.ONTOLOGY_E2E_DATA_DIR || '').trim();
  expect(resolved.length, 'Active backend data_dir must be resolvable on disk').toBeGreaterThan(0);
  expect(fs.existsSync(resolved), `Active backend data_dir must exist: ${resolved}`).toBe(true);
  return resolved;
}

export async function fetchDomainHeads(
  request: APIRequestContext,
): Promise<Record<string, string>> {
  const resp = await request.get('/api/v1/context');
  expect(resp.status(), 'GET /api/v1/context should succeed').toBe(200);
  const data = (await resp.json()) as {
    domains?: Array<{ id: string; head_version?: string }>;
  };
  const heads: Record<string, string> = {};
  for (const d of data.domains || []) {
    if (d.id && d.head_version) {
      heads[d.id] = d.head_version;
    }
  }
  return heads;
}

export async function fetchDomainBundleInfo(
  request: APIRequestContext,
  domainId: string,
  version?: string,
): Promise<DomainBundleInfo> {
  const query = version ? `?version=${encodeURIComponent(version)}` : '';
  const resp = await request.get(`/api/v1/domains/${encodeURIComponent(domainId)}/bundle${query}`);
  expect(resp.status(), `GET /api/v1/domains/${domainId}/bundle${query} should succeed`).toBe(200);
  return (await resp.json()) as DomainBundleInfo;
}

function classifyTermAdoptionIndependent(term: TermLite): 'formal' | 'skeleton' | 'candidate' | 'deprecated' {
  if (term.lifecycle_status === 'deprecated') return 'deprecated';
  const primary = (term.audit_status || term.adoption_status || '').trim();
  if (!primary) return 'candidate';
  const low = primary.toLowerCase();
  if (low === 'deprecated' || primary.includes('废弃')) return 'deprecated';
  if (
    low === 'candidate' ||
    low === 'pending_expert_review' ||
    low === 'draft' ||
    low.includes('candidate') ||
    ['候选', '未声明', '待审', '待专家审定'].some((m) => primary.includes(m))
  ) {
    return 'candidate';
  }
  if (
    low === 'skeleton' ||
    low === 'shared_skeleton' ||
    low.includes('skeleton') ||
    ['项目公共语义骨架', '项目设计', '共性骨架'].some((m) => primary.includes(m))
  ) {
    return 'skeleton';
  }
  return 'formal';
}

function loadEvidenceAnnotationMap(
  dataDir: string,
  domainId: string,
  version: string,
): Map<string, 'verbatim_quote' | 'source_summary'> {
  const map = new Map<string, 'verbatim_quote' | 'source_summary'>();
  const annPath = path.join(dataDir, 'domains', domainId, 'evidence-annotations', `${version}.json`);
  if (!fs.existsSync(annPath)) return map;
  const parsed = JSON.parse(fs.readFileSync(annPath, 'utf-8')) as {
    anchors?: Array<{ term_code?: string; source_id?: string; quote?: string; quote_kind?: string }>;
  };
  for (const row of parsed.anchors || []) {
    if (!row || !row.term_code) continue;
    const key = `${row.term_code}\u0000${row.source_id || ''}\u0000${row.quote || ''}`;
    map.set(key, row.quote_kind === 'verbatim_quote' ? 'verbatim_quote' : 'source_summary');
  }
  return map;
}

/** Independently count historical_unconfirmed gap items directly from domain history-audits/*.json on disk. */
export function countHistoricalAuditGapsFromDisk(dataDir: string, domainId: string): number {
  const auditsDir = path.join(dataDir, 'domains', domainId, 'history-audits');
  if (!fs.existsSync(auditsDir)) return 0;
  let count = 0;
  for (const name of fs.readdirSync(auditsDir).sort()) {
    if (!name.endsWith('.json') || name.toLowerCase().startsWith('v')) continue;
    const parsed = JSON.parse(fs.readFileSync(path.join(auditsDir, name), 'utf-8')) as {
      remaining?: unknown[];
    };
    if (Array.isArray(parsed.remaining)) {
      count += parsed.remaining.filter((item) => String(item || '').trim().length > 0).length;
    }
  }
  return count;
}

/** Return true when a specific domain release bundle exists on disk. */
export function hasReleaseVersionOnDisk(
  dataDir: string,
  domainId: string,
  version: string,
): boolean {
  return fs.existsSync(
    path.join(dataDir, 'domains', domainId, 'releases', version, 'bundle.json'),
  );
}

/** Independently compute gap counts directly from disk releases/<ver>/bundle.json + evidence-annotations/<ver>.json + history-audits (zero API echo). */
export function computeIndependentDiskGapCounts(
  dataDir: string,
  domainId: string,
  version: string,
): IndependentDiskGapCounts {
  const bundlePath = path.join(dataDir, 'domains', domainId, 'releases', version, 'bundle.json');
  expect(fs.existsSync(bundlePath), `Expected release bundle on disk: ${bundlePath}`).toBe(true);
  const bundle = JSON.parse(fs.readFileSync(bundlePath, 'utf-8')) as BundleLite;
  const annMap = loadEvidenceAnnotationMap(dataDir, domainId, version);

  const allTerms: TermLite[] = [
    ...(bundle.entity_types || []),
    ...(bundle.relation_types || []),
    ...(bundle.properties || []),
    ...(bundle.parameter_catalog || []),
  ];

  let formalCount = 0;
  let candidateCount = 0;
  let formalMissingAnchor = 0;

  for (const term of allTerms) {
    if (term.lifecycle_status === 'deprecated') continue;
    const category = classifyTermAdoptionIndependent(term);
    if (category === 'formal') {
      formalCount += 1;
      const hasVerbatim = (term.evidence || []).some((ev) => {
        const sid = (ev.source_id || '').trim();
        const quote = (ev.quote || '').trim();
        if (!quote || sid === 'S0') return false;
        const annKey = `${term.code}\u0000${ev.source_id || ''}\u0000${ev.quote || ''}`;
        const effKind = annMap.has(annKey)
          ? annMap.get(annKey)
          : ev.quote_kind || 'verbatim_quote';
        return effKind === 'verbatim_quote';
      });
      if (!hasVerbatim) {
        formalMissingAnchor += 1;
      }
    } else if (category === 'candidate') {
      candidateCount += 1;
    }
  }

  const historicalUnconfirmed = countHistoricalAuditGapsFromDisk(dataDir, domainId);
  const pendingExpertReview = formalCount === 0 && candidateCount > 0 ? 1 : candidateCount;
  const inGraphMissingAnchor = formalCount === 0 ? 0 : formalMissingAnchor;

  return {
    formalCount,
    candidateCount,
    pendingExpertReview,
    inGraphMissingAnchor,
    historicalUnconfirmed,
    actionableCount: pendingExpertReview + historicalUnconfirmed,
  };
}

export function pickFirstActiveEntity(bundle: BundleLite, preferredName?: string): TermLite {
  const active = (bundle.entity_types || []).filter((e) => e.lifecycle_status !== 'deprecated');
  if (preferredName) {
    const exact = active.find((e) => e.name === preferredName);
    if (exact) return exact;
  }
  expect(active.length, `Domain ${bundle.domain_id} should have at least 1 active entity`).toBeGreaterThan(0);
  return active[0];
}

/** Strictly require an active entity carrying a non-S0 evidence anchor of the exact requested quoteKind (no fallback). */
export function requireEntityWithEvidence(
  bundle: BundleLite,
  opts: { quoteKind: 'verbatim_quote' | 'source_summary'; preferredName?: string },
): PickedEvidenceEntity {
  const active = (bundle.entity_types || []).filter((e) => e.lifecycle_status !== 'deprecated');
  const matches: PickedEvidenceEntity[] = [];

  for (const ent of active) {
    for (const ev of ent.evidence || []) {
      const sid = (ev.source_id || '').trim();
      const quote = (ev.quote || '').trim();
      const kind = ev.quote_kind || 'verbatim_quote';
      if (!sid || sid === 'S0' || !quote) continue;
      if (kind !== opts.quoteKind) continue;
      matches.push({
        code: ent.code,
        name: ent.name,
        sourceId: sid,
        location: (ev.location || '').trim(),
        quote,
        quoteKind: opts.quoteKind,
      });
    }
  }

  const chosen = opts.preferredName
    ? matches.find((m) => m.name === opts.preferredName) || matches[0]
    : matches[0];

  expect(
    chosen,
    `Expected at least 1 active entity in ${bundle.domain_id}@${bundle.version} with quote_kind=${opts.quoteKind}`,
  ).toBeDefined();
  return chosen!;
}
