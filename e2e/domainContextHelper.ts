import { expect, type APIRequestContext } from '@playwright/test';

export interface EvidenceAnchorLite {
  source_id?: string;
  location?: string;
  quote?: string;
  quote_kind?: string;
  modeling_reason?: string;
  doi?: string | null;
}

export interface EntityTypeLite {
  code: string;
  name: string;
  parent?: string | null;
  lifecycle_status?: string;
  evidence?: EvidenceAnchorLite[];
}

export interface BundleLite {
  domain_id: string;
  version: string;
  entity_types: EntityTypeLite[];
  relation_types?: Array<{ code: string; source?: string[]; target?: string[]; lifecycle_status?: string }>;
}

export interface DomainBundleInfo {
  head_version: string;
  recommended_next_version: string;
  bundle: BundleLite;
}

export interface DomainGapsSummary {
  domain_id: string;
  version: string;
  total: number;
  actionable_count: number;
  counts_by_type: Record<string, number>;
  gaps: Array<{ gap_id: string; gap_type: string; summary: string }>;
}

export interface PickedEvidenceEntity {
  code: string;
  name: string;
  sourceId: string;
  location: string;
  quote: string;
  quoteKind: string;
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
  expect(resp.status(), `GET /api/v1/domains/${domainId}/bundle should succeed`).toBe(200);
  const data = (await resp.json()) as DomainBundleInfo;
  return data;
}

export async function fetchDomainGapsSummary(
  request: APIRequestContext,
  domainId: string,
  version?: string,
): Promise<DomainGapsSummary> {
  const query = version ? `?version=${encodeURIComponent(version)}` : '';
  const resp = await request.get(`/api/v1/domains/${encodeURIComponent(domainId)}/gaps${query}`);
  expect(resp.status(), `GET /api/v1/domains/${domainId}/gaps should succeed`).toBe(200);
  return (await resp.json()) as DomainGapsSummary;
}

export function pickFirstActiveEntity(
  bundle: BundleLite,
  preferredName?: string,
): EntityTypeLite {
  const active = (bundle.entity_types || []).filter((e) => e.lifecycle_status !== 'deprecated');
  if (preferredName) {
    const exact = active.find((e) => e.name === preferredName);
    if (exact) return exact;
  }
  expect(active.length, `Domain ${bundle.domain_id} should have at least 1 active entity`).toBeGreaterThan(0);
  return active[0];
}

export function pickEntityWithEvidence(
  bundle: BundleLite,
  opts?: { preferredQuoteKind?: 'verbatim_quote' | 'source_summary'; preferredName?: string },
): PickedEvidenceEntity {
  const active = (bundle.entity_types || []).filter((e) => e.lifecycle_status !== 'deprecated');
  const candidates: PickedEvidenceEntity[] = [];

  for (const ent of active) {
    for (const ev of ent.evidence || []) {
      const sid = (ev.source_id || '').trim();
      const quote = (ev.quote || '').trim();
      if (!sid || sid === 'S0' || !quote) continue;
      candidates.push({
        code: ent.code,
        name: ent.name,
        sourceId: sid,
        location: (ev.location || '').trim(),
        quote,
        quoteKind: ev.quote_kind || 'verbatim_quote',
      });
    }
  }

  expect(
    candidates.length,
    `Domain ${bundle.domain_id}@${bundle.version} should have at least 1 entity with non-S0 evidence`,
  ).toBeGreaterThan(0);

  if (opts?.preferredName && opts?.preferredQuoteKind) {
    const exactBoth = candidates.find(
      (c) => c.name === opts.preferredName && c.quoteKind === opts.preferredQuoteKind,
    );
    if (exactBoth) return exactBoth;
  }
  if (opts?.preferredName) {
    const exactName = candidates.find((c) => c.name === opts.preferredName);
    if (exactName) return exactName;
  }
  if (opts?.preferredQuoteKind) {
    const exactKind = candidates.find((c) => c.quoteKind === opts.preferredQuoteKind);
    if (exactKind) return exactKind;
  }
  return candidates[0];
}
