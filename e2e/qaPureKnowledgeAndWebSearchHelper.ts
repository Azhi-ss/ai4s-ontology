import { expect, type Page } from '@playwright/test';

export async function runPureKnowledgeQaWebSearchAndMultiPageE2E(page: Page) {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await page.getByTestId('nav-chat').click();
  const qaCard = page.getByTestId('agent-card-qa');
  await qaCard.or(page.getByTestId('agent-chat-input')).first().waitFor({ state: 'visible' });
  if (await qaCard.isVisible()) {
    await qaCard.click();
  }
  await page.getByTestId('btn-new-session').click();
  await page.getByTestId('qa-scope-option-steel').click();

  // 1. Verify clean pure-knowledge QA composer: scope selector + Web Search toggle ON by default + zero upload/slash clutter
  const webToggle = page.getByTestId('qa-web-search-toggle');
  await expect(webToggle).toBeVisible();
  await expect(webToggle).toHaveAttribute('aria-pressed', 'true');
  await expect(webToggle).toContainText('联网补充');
  await expect(page.getByTestId('qa-slash-menu')).toHaveCount(0);
  await expect(page.getByTestId('builder-upload-input')).toHaveCount(0);

  // Typing `/` in QA does NOT pop up a modeling slash menu
  await page.getByTestId('agent-chat-input').fill('/');
  await expect(page.getByTestId('qa-slash-menu')).toHaveCount(0);

  // 2. Unindexed domain question with Web Search OFF -> strict library-only refusal & empty citation sidebar
  await webToggle.click();
  await expect(webToggle).toHaveAttribute('aria-pressed', 'false');
  await expect(webToggle).toContainText('仅查馆藏');

  await page
    .getByTestId('agent-chat-input')
    .fill('22MnB5 热冲压奥氏体化保温区间与抗氢致开裂机制是什么？');
  await page.getByTestId('btn-agent-send').click();

  await expect(page.getByTestId('agent-answer-body').last()).toContainText('入库文献未涉及');
  await expect(page.getByTestId('btn-import-session-draft')).toHaveCount(0);
  await expect(page.getByTestId('btn-bridge-to-builder')).toHaveCount(0);
  if ((await page.getByTestId('btn-toggle-qa-canvas').getAttribute('aria-expanded')) !== 'true') {
    await page.getByTestId('btn-toggle-qa-canvas').click();
  }
  await expect(page.getByTestId('chat-evidence-sidebar')).toContainText('本轮引用 (0)');
  await expect(page.getByTestId('qa-citations-empty-state')).toBeVisible();

  // 3. Toggle Web Search ON on the same locked session -> retrieves external academic/web cards & clickable `[1]` external link
  await webToggle.click();
  await expect(webToggle).toHaveAttribute('aria-pressed', 'true');
  await expect(webToggle).toContainText('联网补充');

  await page
    .getByTestId('agent-chat-input')
    .fill('22MnB5 热冲压奥氏体化保温区间与抗氢致开裂机制是什么？');
  await page.getByTestId('btn-agent-send').click();

  const citationsCol = page.getByTestId('chat-evidence-sidebar');
  const webCard = citationsCol.getByTestId('qa-citation-item-web').first();
  await expect(webCard).toBeVisible();
  await expect(webCard.getByTestId('qa-badge-web-source')).toHaveText('外部网页 / 学术检索');
  const extLink = webCard.getByTestId('qa-web-citation-link');
  await expect(extLink).toHaveAttribute('target', '_blank');
  await expect(extLink).toHaveAttribute('href', /^https?:\/\//);

  const inlineRef1 = page.getByTestId('agent-answer-body').last().getByTestId('qa-inline-ref-1');
  await expect(inlineRef1).toBeVisible();
  await expect(inlineRef1).toHaveAttribute('href', /^https?:\/\//);
  await expect(inlineRef1).toHaveAttribute('target', '_blank');

  // 4. Same library paper (`STEEL_N08`) cited at TWO different physical pages (`[1]` page 49 vs `[2]` page 53) + 1 `[3]` external web card
  // Verify clicking `[1]` opens page 49, and clicking `[2]` opens page 53 (never jumping back to page 49!)
  await page.getByTestId('btn-new-session').click();
  await page.route('**/api/v1/agent/chat', async (route) => {
    const answerProse =
      '板坯连铸后可通过直接热装或步进梁式加热炉衔接热连轧 [1]，而薄板坯连铸连轧则采用隧道均热炉保持铸坯温度均匀 [2]；车用热冲压镀层外部技术资料参见 [3]。';
    const mockCitations = [
      {
        ref: 1,
        source_type: 'library',
        citation_type: 'literature',
        code: '',
        name: 'Iron and Steel Production BREF',
        title: 'Iron and Steel Production BREF',
        source_title: 'Iron and Steel Production BREF',
        domain_id: 'steel',
        version: '0.4',
        source_id: 'STEEL_N08',
        canonical_source_id: 'STEEL_N08',
        location: '物理第49页 ¶2',
        pdf_page: 49,
        quote: '步进梁式加热炉板坯再加热工艺参数要点。',
        quote_kind: 'source_summary',
        has_pdf: true,
        has_parsed_text: true,
        source_format: 'PDF',
      },
      {
        ref: 2,
        source_type: 'library',
        citation_type: 'literature',
        code: '',
        name: 'Iron and Steel Production BREF',
        title: 'Iron and Steel Production BREF',
        source_title: 'Iron and Steel Production BREF',
        domain_id: 'steel',
        version: '0.4',
        source_id: 'STEEL_N08',
        canonical_source_id: 'STEEL_N08',
        location: '物理第53页 ¶4',
        pdf_page: 53,
        quote: '薄板坯连铸隧道均热炉衔接热轧机组温度控制。',
        quote_kind: 'source_summary',
        has_pdf: true,
        has_parsed_text: true,
        source_format: 'PDF',
      },
      {
        ref: 3,
        source_type: 'web',
        citation_type: 'web',
        code: '',
        name: 'Effect of Al-Si Coating on 22MnB5 Hot Stamping',
        title: 'Effect of Al-Si Coating on 22MnB5 Hot Stamping',
        url: 'https://doi.org/10.1007/s11665-018-3259-0',
        snippet: 'Al-10wt%Si coating suppresses surface decarburization during 920 °C austenitization.',
        source_label: 'Crossref · 2018',
      },
    ];
    const sseBody = [
      `event: meta\ndata: ${JSON.stringify({ session_id: 'mock-multipage-sess', scopes: [{ domain_id: 'steel', version: '0.4' }], scope_locked: true, web_search_enabled: true, model: 'mock-pure-qa' })}\n\n`,
      `event: delta\ndata: ${JSON.stringify({ text: answerProse })}\n\n`,
      `event: citations\ndata: ${JSON.stringify({ citations: mockCitations, draft_files: [] })}\n\n`,
      `event: metrics\ndata: ${JSON.stringify({ tokens_in: 300, tokens_out: 95, context_used_pct: 1.5, context_window: 128000, elapsed_sec: 0.8, bash_calls: 2 })}\n\n`,
      `event: done\ndata: ${JSON.stringify({ session_id: 'mock-multipage-sess', scopes: [{ domain_id: 'steel', version: '0.4' }], scope_locked: true, web_search_enabled: true, mode: 'online_freehand_bash', refused: false, model: 'mock-pure-qa' })}\n\n`,
    ].join('');
    await route.fulfill({
      status: 200,
      contentType: 'text/event-stream; charset=utf-8',
      body: sseBody,
    });
  });

  await page.getByTestId('agent-chat-input').fill('连铸板坯如何经加热炉衔接热连轧？');
  await page.getByTestId('btn-agent-send').click();
  await page.unroute('**/api/v1/agent/chat');

  // Verify both library cards and external web card render side-by-side with zero ontology concept cards
  await expect(page.getByTestId('agent-turn-metrics').last()).toBeVisible();
  if ((await page.getByTestId('btn-toggle-qa-canvas').getAttribute('aria-expanded')) !== 'true') {
    await page.getByTestId('btn-toggle-qa-canvas').click();
  }
  await expect(citationsCol.getByTestId('qa-badge-library-source')).toHaveCount(2);
  await expect(citationsCol.getByTestId('qa-badge-web-source')).toHaveCount(1);
  await expect(citationsCol.locator('[data-testid^="btn-locate-in-atlas-"]')).toHaveCount(0);

  const ansBody = page.getByTestId('agent-answer-body').last();
  await ansBody.getByTestId('qa-inline-ref-1').click();
  const drawer = page.getByTestId('literature-reader-drawer');
  await expect(drawer).toBeVisible();
  await expect(drawer.getByTestId('lit-drawer-location')).toContainText('物理第49页');
  await expect(drawer.getByTestId('lit-drawer-location')).toContainText('物理第 49 页');
  await drawer.getByTestId('btn-close-lit-drawer').click();
  await expect(drawer).toBeHidden();

  // Now click `[2]` (same paper `STEEL_N08`, page 53!) -> MUST land on physical page 53, NOT page 49!
  await ansBody.getByTestId('qa-inline-ref-2').click();
  await expect(drawer).toBeVisible();
  await expect(drawer.getByTestId('lit-drawer-location')).toContainText('物理第53页');
  await expect(drawer.getByTestId('lit-drawer-location')).toContainText('物理第 53 页');

  // Also verify windowed payload size on real `STEEL_N08` API is < 150 KB
  const rawN08 = await page.request.get(
    '/api/v1/domains/steel/literature/STEEL_N08?location=%E7%89%A9%E7%90%86%E7%AC%AC53%E9%A1%B5%20%C2%B64',
  );
  expect(rawN08.status()).toBe(200);
  const rawBytes = (await rawN08.body()).byteLength;
  expect(rawBytes).toBeLessThan(150 * 1024);

  await drawer.getByTestId('btn-close-lit-drawer').click();

  // 5. Desktop & mobile zero horizontal overflow check
  for (const [w, h] of [
    [1440, 900],
    [768, 1024],
    [390, 844],
  ]) {
    await page.setViewportSize({ width: w, height: h });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(overflow, `Expected zero horizontal overflow in QA workspace at ${w}x${h}`).toBe(false);
  }
  await page.setViewportSize({ width: 1440, height: 900 });
}
