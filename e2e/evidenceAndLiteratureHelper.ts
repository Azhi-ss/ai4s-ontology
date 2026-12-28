import { expect, type Page } from '@playwright/test';
import { expectAtlasValue, selectAtlasOption } from './atlasSelectHelper';
import {
  computeIndependentDiskGapCounts,
  fetchActiveDataDir,
  fetchDomainBundleInfo,
  fetchDomainHeads,
  hasReleaseVersionOnDisk,
  pickFirstActiveEntity,
  requireEntityWithEvidence,
} from './domainContextHelper';

export async function runEvidenceQuoteKindAndG09E2E(page: Page) {
  const activeDataDir = await fetchActiveDataDir(page.request);
  const heads = await fetchDomainHeads(page.request);
  // 1. Live LFP HEAD MUST carry a real verbatim_quote entity (strict assertion; fails if absent)
  const lfpHeadInfo = await fetchDomainBundleInfo(page.request, 'lfp');
  const lfpVerbatim = requireEntityWithEvidence(lfpHeadInfo.bundle, {
    quoteKind: 'verbatim_quote',
    preferredName: '喷雾干燥',
  });
  expect(lfpVerbatim.location.length, 'Verbatim evidence anchor must carry location').toBeGreaterThan(0);

  // 2. Preserved historical snapshots (steel@0.4, alu@1.0.0+import.15, and lfp@1.0.0+import.13 when present)
  //    MUST carry source_summary entities and independently reconciled disk gap counts
  const hasLegacyLfp13 = hasReleaseVersionOnDisk(activeDataDir, 'lfp', '1.0.0+import.13');
  const lfpSummary = hasLegacyLfp13
    ? requireEntityWithEvidence(
        (await fetchDomainBundleInfo(page.request, 'lfp', '1.0.0+import.13')).bundle,
        {
          quoteKind: 'source_summary',
          preferredName: '喷雾干燥粉',
        },
      )
    : null;

  const steel04Info = await fetchDomainBundleInfo(page.request, 'steel', '0.4');
  const steelSummary = requireEntityWithEvidence(steel04Info.bundle, {
    quoteKind: 'source_summary',
    preferredName: '材料批次',
  });

  const aluExpected = computeIndependentDiskGapCounts(activeDataDir, 'alu', '1.0.0+import.15');
  expect(aluExpected.pendingExpertReview).toBe(19);
  expect(aluExpected.inGraphMissingAnchor).toBeGreaterThanOrEqual(55);
  expect(aluExpected.historicalUnconfirmed).toBe(6);
  expect(aluExpected.actionableCount).toBe(25);
  const aluGapsApi = await (
    await page.request.get(`/api/v1/domains/alu/gaps?version=${encodeURIComponent('1.0.0+import.15')}`)
  ).json();
  expect(aluGapsApi.counts_by_type.pending_expert_review).toBe(aluExpected.pendingExpertReview);
  expect(aluGapsApi.counts_by_type.in_graph_missing_anchor).toBe(aluExpected.inGraphMissingAnchor);
  expect(aluGapsApi.counts_by_type.historical_unconfirmed).toBe(aluExpected.historicalUnconfirmed);
  expect(aluGapsApi.actionable_count).toBe(aluExpected.actionableCount);

  const lfpParent = pickFirstActiveEntity(lfpHeadInfo.bundle, '一次颗粒');

  await page.goto('/');
  await page.getByTestId('nav-atlas').click();

  // 1. Unconditional verbatim quote display on LFP current HEAD
  await selectAtlasOption(page, page.getByTestId('domain-selector'), 'lfp');
  await expectAtlasValue(page.getByTestId('version-selector'), heads.lfp);
  await page.getByTestId('atlas-search-input').fill(lfpVerbatim.name);
  await page.getByTestId('atlas-tree').getByText(lfpVerbatim.name, { exact: true }).first().click();

  const evidenceSection = page.getByTestId('atlas-evidence-section');
  await expect(evidenceSection.getByTestId('badge-verbatim-quote').first()).toHaveText('原文引句');
  await expect(evidenceSection.getByTestId('evidence-location').first()).toContainText(lfpVerbatim.location);
  await expect(evidenceSection.getByTestId('evidence-modeling-reason').first()).toBeVisible();
  const verbatimText = await evidenceSection.getByTestId('evidence-verbatim-quote').first().innerText();
  expect(verbatimText.trim().startsWith('“')).toBe(true);
  expect(verbatimText.trim().endsWith('”')).toBe(true);
  expect(verbatimText).toContain(lfpVerbatim.quote.slice(0, 32));

  // 2. Unconditional source summary display on preserved snapshots (lfp@1.0.0+import.13 if present & steel@0.4)
  if (hasLegacyLfp13 && lfpSummary) {
    await selectAtlasOption(page, page.getByTestId('version-selector'), '1.0.0+import.13');
    await expectAtlasValue(page.getByTestId('version-selector'), '1.0.0+import.13');
    await page.getByTestId('atlas-search-input').fill(lfpSummary.name);
    await page.getByTestId('atlas-tree').getByText(lfpSummary.name, { exact: true }).first().click();
    await expect(evidenceSection.getByTestId('badge-source-summary').first()).toHaveText('来源摘要');
    await expect(evidenceSection.getByTestId('evidence-verbatim-quote')).toHaveCount(0);
    const lfpSummaryText = await evidenceSection.getByTestId('evidence-summary-text').first().innerText();
    expect(lfpSummaryText.trim().startsWith('“')).toBe(false);
    expect(lfpSummaryText.trim().endsWith('”')).toBe(false);
  }

  await selectAtlasOption(page, page.getByTestId('domain-selector'), 'steel');
  await selectAtlasOption(page, page.getByTestId('version-selector'), '0.4');
  await expectAtlasValue(page.getByTestId('version-selector'), '0.4');
  await page.getByTestId('atlas-search-input').fill(steelSummary.name);
  await page.getByTestId('atlas-tree').getByText(steelSummary.name, { exact: true }).first().click();
  await expect(evidenceSection.getByTestId('badge-source-summary').first()).toHaveText('来源摘要');
  await expect(evidenceSection.getByTestId('evidence-verbatim-quote')).toHaveCount(0);
  const steelSummaryText = await evidenceSection
    .getByTestId('evidence-summary-text')
    .first()
    .innerText();
  expect(steelSummaryText.trim().startsWith('“')).toBe(false);
  expect(steelSummaryText.trim().endsWith('”')).toBe(false);
  await page.getByTestId('atlas-search-input').fill('');

  // 3. Unconditional split gap counts on Aluminum 1.0.0+import.15 (independently reconciled from raw bundle)
  await selectAtlasOption(page, page.getByTestId('domain-selector'), 'alu');
  await selectAtlasOption(page, page.getByTestId('version-selector'), '1.0.0+import.15');
  await expectAtlasValue(page.getByTestId('version-selector'), '1.0.0+import.15');
  await expect(page.getByTestId('gap-actionable-badge')).toHaveText('25');
  await page.getByTestId('btn-gap-drawer').click();
  const aluDrawer = page.getByTestId('gap-drawer');
  await expect(aluDrawer).toBeVisible();
  await expect(page.getByTestId('gap-split-summary')).toContainText(
    `待专家审定 ${aluExpected.pendingExpertReview} 条 · 已入图，缺证据锚点 ${aluExpected.inGraphMissingAnchor} 条`,
  );
  await expect(page.getByTestId('gap-filter-pending_expert_review')).toContainText(
    String(aluExpected.pendingExpertReview),
  );
  await expect(page.getByTestId('gap-filter-in_graph_missing_anchor')).toContainText(
    String(aluExpected.inGraphMissingAnchor),
  );
  await page.getByTestId('gap-filter-in_graph_missing_anchor').click();
  await expect(aluDrawer).toContainText('已入图正式词项');
  await aluDrawer.getByRole('button', { name: '关闭' }).click();

  // 4. G09 verbatim gate auto-downgrades an unverified formal term in a new draft to 设计候选
  await selectAtlasOption(page, page.getByTestId('domain-selector'), 'lfp');
  await selectAtlasOption(page, page.getByTestId('version-selector'), heads.lfp);
  await page.getByTestId('nav-releases').click();
  await page.getByTestId('btn-open-import-modal').click();
  const summaryDraftPayload = {
    draft_id: 'e2e-g09-downgrade',
    title: 'G09 非逐字引句自动降为候选验证',
    draft_label: 'V0.3-g09',
    upserts: {
      entity_types: [
        {
          code: 'EsummaryOnly01',
          name: '前驱体球形团聚颗粒',
          definition: '喷雾干燥形成的一次纳米颗粒球形团聚中间产物，用于验证 G09 非逐字摘要自动降级。',
          parent: lfpParent.code,
          module: '材料',
          audit_status: '正式采用；草稿初始拟定为正式词项',
          evidence: [
            {
              source_id: 'LFPP_0107c08b61',
              location: '3.1',
              quote: '中文概括摘要：LFP 一次纳米颗粒呈现随机团聚现象（非原文逐字引句）',
              modeling_reason: '区分喷雾干燥前驱体球形团聚颗粒与纳米一次晶粒',
              doi: '10.3390/ma12060842',
            },
          ],
        },
      ],
    },
  };
  await page.getByTestId('import-mode-subgraph_upsert').click();
  await page.getByTestId('draft-json-input').fill(JSON.stringify(summaryDraftPayload, null, 2));
  await page.getByTestId('btn-import-draft-json').click();
  await expect(page.getByTestId('draft-import-modal')).toBeHidden();

  await page.getByRole('tab', { name: '来源与门禁详情' }).click();
  const gateReport = page.getByTestId('structural-gate-report');
  await expect(gateReport).toBeVisible();
  await expect(gateReport).toContainText('门禁通过');
  await expect(gateReport).toContainText('已自动降级为候选（待专家审定）');
  await expect(gateReport).toContainText('EsummaryOnly01');
  await expect(gateReport).toContainText('G09');
}

export async function runLiteratureCitationDrawerE2E(page: Page) {
  const heads = await fetchDomainHeads(page.request);
  await page.goto('/');
  await page.getByTestId('nav-chat').click();
  const qaCard = page.getByTestId('agent-card-qa');
  await qaCard.or(page.getByTestId('agent-chat-input')).first().waitFor({ state: 'visible' });
  if (await qaCard.isVisible()) {
    await qaCard.click();
  }
  await page.getByTestId('btn-new-session').click();
  await page.getByTestId('qa-scope-option-lfp').click();
  await selectAtlasOption(page, page.getByTestId('qa-scope-version-lfp'), heads.lfp);

  await page.getByTestId('agent-chat-input').fill('喷雾干燥的定义与制备参数原文依据是什么？');
  await page.getByTestId('btn-agent-send').click();

  expect(await page.locator('button.btn-primary').count()).toBeLessThanOrEqual(1);
  await expect(page.getByTestId('agent-turn-metrics').last()).toBeVisible();
  if ((await page.getByTestId('btn-toggle-qa-canvas').getAttribute('aria-expanded')) !== 'true') {
    await page.getByTestId('btn-toggle-qa-canvas').click();
  }
  const citationsCol = page.getByTestId('chat-evidence-sidebar');
  await expect(citationsCol.getByTestId('qa-badge-verbatim-quote').first()).toHaveText('原文实证');
  await expect(citationsCol.getByTestId('qa-citation-location').first()).toContainText(
    'LFP preparation ¶1',
  );
  await expect(citationsCol.getByTestId('qa-citation-verbatim-quote').first()).toContainText(
    'the slurry was spray dried to obtain the precursor',
  );

  const viewTextBtn = citationsCol.getByTestId('btn-view-paper-text-LFPP_6326ba4a7a').first();
  const viewPdfBtn = citationsCol.getByTestId('btn-view-paper-pdf-LFPP_6326ba4a7a').first();
  await expect(viewTextBtn).toBeVisible();
  await expect(viewPdfBtn).toBeEnabled();

  await viewTextBtn.click();
  const drawer = page.getByTestId('literature-reader-drawer');
  await expect(drawer).toBeVisible();
  await expect(drawer.getByTestId('lit-drawer-title')).toContainText(
    'Effect of impurities in FePO4 raw materials',
  );
  await expect(drawer.getByTestId('lit-drawer-doi')).toContainText('10.1038/s41598-025-99729-8');
  await expect(drawer.getByTestId('lit-drawer-location')).toContainText('LFP preparation ¶1');
  const highlightedBlock = drawer.getByTestId('lit-block-highlighted');
  await expect(highlightedBlock).toBeVisible();
  await expect(highlightedBlock.getByTestId('lit-target-badge')).toHaveText('命中段落');
  await expect(highlightedBlock.getByTestId('lit-quote-highlight')).toContainText(
    'the slurry was spray dried to obtain the precursor',
  );

  for (const [w, h] of [
    [1440, 900],
    [768, 1024],
    [390, 844],
  ]) {
    await page.setViewportSize({ width: w, height: h });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(overflow, `Expected no overflow in parsed text drawer at ${w}px`).toBe(false);
  }
  await page.setViewportSize({ width: 1440, height: 900 });

  await drawer.getByTestId('btn-lit-tab-pdf').click();
  const pdfIframe = drawer.getByTestId('lit-pdf-iframe');
  await expect(pdfIframe).toBeVisible();
  const iframeSrc = await pdfIframe.getAttribute('src');
  expect(iframeSrc).toContain('/api/v1/domains/lfp/literature/LFPP_6326ba4a7a/pdf');
  await expect(drawer.getByTestId('link-open-pdf-new-tab')).toHaveAttribute(
    'href',
    /\/api\/v1\/domains\/lfp\/literature\/LFPP_6326ba4a7a\/pdf/,
  );

  for (const [w, h] of [
    [1440, 900],
    [768, 1024],
    [390, 844],
  ]) {
    await page.setViewportSize({ width: w, height: h });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(overflow, `Expected no overflow in PDF preview drawer at ${w}px`).toBe(false);
  }
  await page.setViewportSize({ width: 1440, height: 900 });

  const sidMatch = (iframeSrc || '').match(/session_id=([^&#]+)/);
  const lfpLockedSessionId = sidMatch ? decodeURIComponent(sidMatch[1]) : '';
  expect(lfpLockedSessionId.length).toBeGreaterThan(4);

  await drawer.getByTestId('btn-close-lit-drawer').click();
  await expect(drawer).toBeHidden();

  await page.getByTestId('btn-new-session').click();
  await page.getByTestId('qa-scope-option-steel').click();
  await selectAtlasOption(page, page.getByTestId('qa-scope-version-steel'), '0.4');
  await page.getByTestId('agent-chat-input').fill('请说明 材料批次 的定义与来源依据');
  await page.getByTestId('btn-agent-send').click();
  await expect(page.getByTestId('agent-turn-metrics').last()).toBeVisible();
  if ((await page.getByTestId('btn-toggle-qa-canvas').getAttribute('aria-expanded')) !== 'true') {
    await page.getByTestId('btn-toggle-qa-canvas').click();
  }

  await expect(citationsCol.getByTestId('qa-badge-source-summary').first()).toHaveText('页码定位');
  const steelSummaryCardText = await citationsCol
    .getByTestId('qa-citation-summary-text')
    .first()
    .innerText();
  expect(steelSummaryCardText.trim().startsWith('“')).toBe(false);
  expect(steelSummaryCardText.trim().endsWith('”')).toBe(false);
  const steelAnswerBody = await page.getByTestId('agent-answer-body').last().innerText();
  expect(steelAnswerBody).toContain('来源摘要');
  expect(steelAnswerBody).not.toContain('“试验钢熔炼');

  const pdfResp = await page.request.get('/api/v1/domains/lfp/literature/LFPP_6326ba4a7a/pdf');
  expect(pdfResp.status()).toBe(200);
  expect(pdfResp.headers()['content-type']).toContain('application/pdf');
  expect(pdfResp.headers()['content-disposition']).toContain('inline');
  expect((await pdfResp.body()).subarray(0, 5).toString('utf-8')).toBe('%PDF-');

  expect(
    (await page.request.get('/api/v1/domains/lfp/literature/LFPP_c62a767f1a')).status(),
  ).toBe(403);
  expect(
    (await page.request.get('/api/v1/domains/lfp/literature/LFPP_c62a767f1a/pdf')).status(),
  ).toBe(403);
  expect(
    (
      await page.request.get(
        `/api/v1/domains/steel/literature/E10?session_id=${encodeURIComponent(lfpLockedSessionId)}`,
      )
    ).status(),
  ).toBe(403);
  expect(
    (
      await page.request.get(
        `/api/v1/domains/steel/literature/E10/pdf?session_id=${encodeURIComponent(lfpLockedSessionId)}`,
      )
    ).status(),
  ).toBe(403);

  const noPdfDetail = await page.request.get(
    '/api/v1/domains/alu/literature/BONNELL_EXTRUSION_PROCESS',
  );
  expect(noPdfDetail.status()).toBe(200);
  expect((await noPdfDetail.json()).has_pdf).toBe(false);
  expect(
    (await page.request.get('/api/v1/domains/alu/literature/BONNELL_EXTRUSION_PROCESS/pdf')).status(),
  ).toBe(404);
}
