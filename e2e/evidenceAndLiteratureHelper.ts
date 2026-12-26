import { expect, type Page } from '@playwright/test';
import { expectAtlasValue, selectAtlasOption } from './atlasSelectHelper';

export async function runEvidenceQuoteKindAndG09E2E(page: Page) {
  await page.goto('/');
  await page.getByTestId('nav-atlas').click();

  // 1. Verbatim quote display on LFP 1.0.0+import.13 (喷雾干燥 E28ec1092f3)
  await selectAtlasOption(page, page.getByTestId('domain-selector'), 'lfp');
  await selectAtlasOption(page, page.getByTestId('version-selector'), '1.0.0+import.13');
  await page.getByTestId('atlas-search-input').fill('喷雾干燥');
  await page.getByTestId('atlas-tree').getByText('喷雾干燥', { exact: true }).first().click();

  const evidenceSection = page.getByTestId('atlas-evidence-section');
  await expect(evidenceSection.getByTestId('badge-verbatim-quote')).toHaveText('原文引句');
  await expect(evidenceSection.getByTestId('evidence-location')).toContainText('LFP preparation ¶1');
  await expect(evidenceSection.getByTestId('evidence-modeling-reason')).toBeVisible();
  const verbatimText = await evidenceSection.getByTestId('evidence-verbatim-quote').innerText();
  expect(verbatimText.trim().startsWith('“')).toBe(true);
  expect(verbatimText.trim().endsWith('”')).toBe(true);
  expect(verbatimText).toContain('the slurry was spray dried to obtain the precursor');

  // 2. Source summary display on LFP (喷雾干燥粉 Eedf8db47ab) and Steel 0.4 (材料批次 MaterialBatch)
  await page.getByTestId('atlas-tree').getByText('喷雾干燥粉', { exact: true }).first().click();
  await expect(evidenceSection.getByTestId('badge-source-summary')).toHaveText('来源摘要');
  await expect(evidenceSection.getByTestId('evidence-verbatim-quote')).toHaveCount(0);
  const lfpSummaryText = await evidenceSection.getByTestId('evidence-summary-text').innerText();
  expect(lfpSummaryText.trim().startsWith('“')).toBe(false);
  expect(lfpSummaryText.trim().endsWith('”')).toBe(false);

  await selectAtlasOption(page, page.getByTestId('domain-selector'), 'steel');
  await expectAtlasValue(page.getByTestId('version-selector'), '0.4');
  await page.getByTestId('atlas-search-input').fill('材料批次');
  await page.getByTestId('atlas-tree').getByText('材料批次', { exact: true }).first().click();
  await expect(evidenceSection.getByTestId('badge-source-summary').first()).toHaveText('来源摘要');
  await expect(evidenceSection.getByTestId('evidence-verbatim-quote')).toHaveCount(0);
  const steelSummaryText = await evidenceSection
    .getByTestId('evidence-summary-text')
    .first()
    .innerText();
  expect(steelSummaryText.trim().startsWith('“')).toBe(false);
  expect(steelSummaryText.trim().endsWith('”')).toBe(false);
  await page.getByTestId('atlas-search-input').fill('');

  // 3. Split gap counts on Aluminum 1.0.0+import.15
  await selectAtlasOption(page, page.getByTestId('domain-selector'), 'alu');
  await expectAtlasValue(page.getByTestId('version-selector'), '1.0.0+import.15');
  await expect(page.getByTestId('gap-actionable-badge')).toHaveText('25');
  await page.getByTestId('btn-gap-drawer').click();
  const aluDrawer = page.getByTestId('gap-drawer');
  await expect(aluDrawer).toBeVisible();
  await expect(page.getByTestId('gap-split-summary')).toContainText(
    '待专家审定 19 条 · 已入图，缺证据锚点 55 条',
  );
  await expect(page.getByTestId('gap-filter-pending_expert_review')).toContainText('19');
  await expect(page.getByTestId('gap-filter-in_graph_missing_anchor')).toContainText('55');
  await page.getByTestId('gap-filter-in_graph_missing_anchor').click();
  await expect(aluDrawer).toContainText('已入图正式词项');
  await aluDrawer.getByRole('button', { name: '关闭' }).click();

  // 4. G09 verbatim gate auto-downgrades an unverified formal term in a new draft to 设计候选
  await selectAtlasOption(page, page.getByTestId('domain-selector'), 'lfp');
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
          parent: 'Ef53cd7b679',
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

  const gateReport = page.getByTestId('structural-gate-report');
  await expect(gateReport).toContainText('门禁通过');
  await expect(gateReport).toContainText('已自动降级为候选（待专家审定）');
  await expect(gateReport).toContainText('EsummaryOnly01');
  await expect(gateReport).toContainText('G09');
}

export async function runLiteratureCitationDrawerE2E(page: Page) {
  await page.goto('/');
  await page.getByTestId('nav-chat').click();
  await selectAtlasOption(page, page.getByTestId('domain-selector'), 'lfp');
  await selectAtlasOption(page, page.getByTestId('version-selector'), '1.0.0+import.13');
  await page.getByTestId('btn-new-session').click();

  await page.getByTestId('agent-chat-input').fill('喷雾干燥的定义与制备参数原文依据是什么？');
  await page.getByTestId('btn-agent-send').click();

  await expect(page.locator('button.btn-primary')).toHaveCount(1);
  const citationsCol = page.getByTestId('chat-evidence-sidebar');
  await expect(citationsCol.getByTestId('qa-badge-verbatim-quote').first()).toHaveText('原文引句');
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

  await selectAtlasOption(page, page.getByTestId('domain-selector'), 'steel');
  await page.getByTestId('btn-new-session').click();
  await page.getByTestId('agent-chat-input').fill('请说明 材料批次 的定义与来源依据');
  await page.getByTestId('btn-agent-send').click();

  await expect(citationsCol.getByTestId('qa-badge-source-summary').first()).toHaveText('来源摘要');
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
