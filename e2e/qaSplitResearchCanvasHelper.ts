import { expect, type Page } from '@playwright/test';

export async function runSplitResearchCanvasVariantBE2E(page: Page) {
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

  // 1. Empty Home Screen: centered guided welcome screen, no empty right canvas void
  await expect(page.getByTestId('qa-home-host')).toBeVisible();
  await expect(page.getByTestId('qa-research-canvas')).toHaveCount(0);
  await expect(page.getByTestId('qa-scope-selector')).toBeVisible();
  await expect(page.getByTestId('agent-starter-prompt')).toHaveCount(3);
  // SA-19: left session sidebar defaults collapsed on entry
  await expect(page.getByTestId('chat-session-sidebar')).toHaveCount(0);

  // 2. Turn 1: Rich scientific answer (core thesis + KaTeX formulas + qa-flow + mermaid + qa-chart + wide table + citations)
  await page.route('**/api/v1/agent/chat', async (route) => {
    const firstChunk = [
      '> **核心论断**：高炉—转炉—精炼—连铸—热轧全流程通过铁水罐批次与炉次衔接，一罐到底温降控制在 $\\le 80\\,^\\circ\\text{C}$，脱碳自由能判据为 $\\Delta G < 0$ [1]。\n\n',
      '### 一、工序衔接与碳氧反应机理\n\n',
      '转炉吹炼核心脱碳与磷酸铁锂参考化学式 $\\text{LiFePO}_4$ 及固态电解质 $\\text{Li}_6\\text{PS}_5\\text{Cl}$ 反应式如下（含非标容错测试 $\\invalidcmd{x} + <img src=x onerror="window.__xss_katex=true">$）：\n\n',
      '$$\n\\text{[C]} + \\frac{1}{2}\\text{O}_2\\text{(g)} \\xrightarrow{1620-1680\\,^\\circ\\text{C}} \\text{CO}\\uparrow\n$$\n\n',
      '```qa-flow\n{\n  "title": "铁—钢—精炼—连铸—热轧五段衔接总图",\n  "steps": [\n    {\n      "stage": "工序 I",',
    ].join('');

    const secondChunk = [
      '\n      "window": "1460–1510 °C",\n      "title": "高炉炼铁与一罐到底 (MaterialBatch)",\n      "summary": "铁水罐批次直兑转炉",\n      "inputs": "烧结矿、球团矿、冶金焦炭",\n      "equipment": "高炉与鱼雷混铁车",\n      "control": "出铁温度 1480–1510 °C，[S] ≤ 0.030%",\n      "outputs": "低硫铁水批次",\n      "cite_refs": [1]\n    },\n',
      '    {\n      "stage": "工序 II",\n      "window": "1620–1680 °C",\n      "title": "顶底复吹转炉炼钢",\n      "summary": "脱碳脱磷 → 钢水炉次",\n      "inputs": "低硫铁水 + 废钢",\n      "equipment": "300 t 顶底复吹转炉",\n      "control": "终点碳 0.03%–0.06%，出钢温度 1650 °C",\n      "outputs": "初炼钢水包炉次",\n      "cite_refs": [1, 2]\n    },\n',
      '    {\n      "stage": "工序 III",\n      "window": "1560–1600 °C",\n      "title": "LF/RH 炉外精炼与连铸热轧",\n      "summary": "真空脱气 → 板坯热装轧制",\n      "inputs": "初炼钢水",\n      "equipment": "RH 真空精炼炉 + 板坯连铸机",\n      "control": "[H] ≤ 1.5 ppm，过热度 15–25 °C",\n      "outputs": "洁净连铸板坯与热轧钢卷",\n      "cite_refs": [2]\n    }\n  ],\n',
      '  "kpis": [\n    { "label": "一罐到底铁水温降", "value": "≤ 80 °C", "note": "高炉出铁直兑转炉", "cite_ref": 1 },\n    { "label": "RH 精炼终点氢含量", "value": "≤ 1.5 ppm", "note": "深脱气洁净度指标", "cite_ref": 2 }\n  ]\n}\n```\n\n',
      '```mermaid\nflowchart LR\n  A[铁水预处理] -->|脱硫扒渣| B[转炉顶底复吹]\n  B -->|真空脱气| C[板坯连铸热装]\n```\n\n',
      '### 二、不同烧结与热装温度梯度定量对比\n\n',
      '| 工况梯度 | 热装入炉温度 (°C) | 燃耗指标 (GJ/t) | 板坯氧化烧损 (%) |\n',
      '| --- | --- | --- | --- |\n',
      '| 冷装基准 | 25 | 1.62 [1] | 1.35 |\n',
      '| 温装衔接 | 450 | 1.18 [1] | 0.92 |\n',
      '| 直接热装 | 750 | 0.74 [2] | 0.55 |\n\n',
      '```qa-chart\n{\n  "title": "板坯入炉温度梯度对加热炉燃耗与氧化烧损的定量影响",\n  "subtitle": "双轴对比：左轴单位燃耗 (GJ/t)，右轴氧化烧损率 (%)",\n  "x_axis": ["冷装 25°C", "温装 450°C", "热装 650°C", "直轧 850°C"],\n  "y_label": "单位燃耗 (GJ/t)",\n  "y2_label": "氧化烧损 (%)",\n  "series": [\n    { "name": "加热炉燃耗", "type": "bar", "axis": 0, "unit": "GJ/t", "data": [1.62, 1.18, 0.86, 0.52] },\n    { "name": "氧化烧损率", "type": "line", "axis": 1, "unit": "%", "data": [1.35, 0.92, 0.68, 0.44] }\n  ],\n  "cite_refs": [1, 2]\n}\n```\n',
    ].join('');

    const mockCitations = [
      {
        ref: 1,
        source_type: 'library',
        citation_type: 'literature',
        name: 'Iron and Steel Production BREF',
        title: 'Iron and Steel Production BREF',
        domain_id: 'steel',
        version: '0.4',
        source_id: 'STEEL_N08',
        canonical_source_id: 'STEEL_N08',
        location: '物理第49页 ¶2',
        pdf_page: 49,
        quote: 'Walking beam furnace slab reheating energy consumption profile.',
        quote_kind: 'verbatim_quote',
        has_pdf: true,
        has_parsed_text: true,
      },
      {
        ref: 2,
        source_type: 'web',
        citation_type: 'web',
        name: 'Hot Direct Rolling Thermal Integration Study',
        title: 'Hot Direct Rolling Thermal Integration Study',
        url: 'https://doi.org/10.1007/s11665-020-04811-2',
        doi: '10.1007/s11665-020-04811-2',
        snippet: 'Direct hot charging at 750 °C cuts reheating fuel demand below 0.80 GJ/t.',
        source_label: 'Metallurgical Transactions · 2020',
      },
    ];

    const trace1 = {
      step: 1,
      kind: '馆藏目录',
      command_summary: '查阅已锁定领域馆藏文献目录 (CATALOG.md)',
      duration_ms: 8,
      library_hits: [],
    };
    const trace2 = {
      step: 2,
      kind: '馆藏检索',
      command_summary: 'rg -n "转炉|热装" domains/steel/parsed/*.md',
      duration_ms: 21,
      library_hits: ['STEEL_N08'],
    };
    const trace3 = {
      step: 3,
      kind: '联网检索',
      command_summary: '检索外部学术与技术文献：hot direct rolling slab reheating GJ/t',
      duration_ms: 318,
      library_hits: [],
      web_query: 'hot direct rolling slab reheating GJ/t',
    };

    const sseBody = [
      `event: meta\ndata: ${JSON.stringify({ session_id: 'mock-split-b-sess', scopes: [{ domain_id: 'steel', version: '0.4' }], scope_locked: true, web_search_enabled: true, model: 'mock-split-b' })}\n\n`,
      `event: tool_start\ndata: ${JSON.stringify({ id: 'tc1', tool: 'bash', command: 'cat CATALOG.md', description: '读取钢铁馆藏目录', trace_step: trace1 })}\n\n`,
      `event: tool_end\ndata: ${JSON.stringify({ id: 'tc1', tool: 'bash', command: 'cat CATALOG.md', description: '读取钢铁馆藏目录', exit_code: 0, output: 'ok', duration_ms: 8, trace_step: trace1 })}\n\n`,
      `event: tool_start\ndata: ${JSON.stringify({ id: 'tc2', tool: 'bash', command: 'rg -n "转炉|热装" domains/steel/parsed/*.md', description: '批量检索工序衔接原文', trace_step: trace2 })}\n\n`,
      `event: tool_end\ndata: ${JSON.stringify({ id: 'tc2', tool: 'bash', command: 'rg -n "转炉|热装" domains/steel/parsed/*.md', description: '批量检索工序衔接原文', exit_code: 0, output: 'STEEL_N08', duration_ms: 21, trace_step: trace2 })}\n\n`,
      `event: tool_start\ndata: ${JSON.stringify({ id: 'tc3', tool: 'bash', command: 'python3 qa_search.py search "hot direct rolling slab reheating GJ/t"', description: '检索热装燃耗定量曲线', trace_step: trace3 })}\n\n`,
      `event: tool_end\ndata: ${JSON.stringify({ id: 'tc3', tool: 'bash', command: 'python3 qa_search.py search "hot direct rolling slab reheating GJ/t"', description: '检索热装燃耗定量曲线', exit_code: 0, output: '{}', duration_ms: 318, trace_step: trace3 })}\n\n`,
      `event: delta\ndata: ${JSON.stringify({ text: firstChunk })}\n\n`,
      `event: delta\ndata: ${JSON.stringify({ text: secondChunk })}\n\n`,
      `event: citations\ndata: ${JSON.stringify({ citations: mockCitations, draft_files: [] })}\n\n`,
      `event: metrics\ndata: ${JSON.stringify({ tokens_in: 1420, tokens_out: 680, context_used_pct: 2.1, context_window: 128000, elapsed_sec: 3.4, bash_calls: 3 })}\n\n`,
      `event: done\ndata: ${JSON.stringify({ session_id: 'mock-split-b-sess', scopes: [{ domain_id: 'steel', version: '0.4' }], scope_locked: true, web_search_enabled: true, mode: 'online_freehand_bash', refused: false, model: 'mock-split-b', trace_steps: [trace1, trace2, trace3] })}\n\n`,
    ].join('');

    await route.fulfill({
      status: 200,
      contentType: 'text/event-stream; charset=utf-8',
      body: sseBody,
    });
  });

  await page
    .getByTestId('agent-chat-input')
    .fill('从炼铁、转炉炼钢、炉外精炼到连铸热轧，工艺路线如何衔接原料批次与设备条件？');
  await page.getByTestId('btn-agent-send').click();

  // SA-19: sidebars remain collapsed until toggled on-demand via top toolbar icons
  await expect(page.getByTestId('qa-dual-stage')).toBeVisible();
  await expect(page.getByTestId('qa-research-canvas')).toHaveCount(0);
  await expect(page.getByTestId('chat-session-sidebar')).toHaveCount(0);
  await expect(page.getByTestId('agent-turn-metrics').first()).toBeVisible();
  await page.unroute('**/api/v1/agent/chat');

  // Expand & verify history session sidebar & right research canvas
  await page.getByTestId('btn-toggle-session-col').click();
  await expect(page.getByTestId('chat-session-sidebar')).toBeVisible();
  await page.getByTestId('btn-toggle-session-col').click();
  await expect(page.getByTestId('chat-session-sidebar')).toHaveCount(0);
  await page.getByTestId('btn-toggle-qa-canvas').click();
  await expect(page.getByTestId('qa-research-canvas')).toBeVisible();

  // 3. Verify Archival Trace Bar collapsed capsule & expanded trace steps
  const traceBar = page.getByTestId('agent-tool-trace').first();
  await expect(traceBar).toBeVisible();
  await expect(traceBar).toContainText('已查阅 1 篇文献 · 核验 2 处引文 · 联网补充 1 条');
  await traceBar.getByTestId('qa-trace-toggle').click();
  await expect(traceBar.getByTestId('qa-trace-step-kind')).toHaveText([
    '文献目录',
    '文献检索',
    '外部检索',
  ]);

  // 4. Verify Core Thesis block, KaTeX math & chemical formulas, and zero XSS / zero raw JSON in prose
  const ansBody = page.getByTestId('agent-answer-body').first();
  await expect(ansBody.getByTestId('qa-core-thesis')).toContainText('一罐到底温降控制');
  await expect(ansBody.getByTestId('qa-math-inline').first().locator('.katex')).toBeVisible();
  await expect(ansBody.getByTestId('qa-math-block').first().locator('.katex')).toBeVisible();
  const katexXss = await page.evaluate(
    () => (window as unknown as { __xss_katex?: boolean }).__xss_katex,
  );
  expect(katexXss).toBeUndefined();
  await expect(ansBody).not.toContainText('"steps":');
  await expect(ansBody).not.toContainText('"x_axis":');

  // 5. Verify Pure Domain Rule: `(MaterialBatch)` stripped from flow node & zero ontology concept chips!
  const canvas = page.getByTestId('qa-research-canvas');
  await expect(canvas).not.toContainText('MaterialBatch');
  await expect(page.getByTestId('qa-dual-stage')).not.toContainText('MaterialBatch');

  // 6. Verify Intelligent Default Tab (N=2 > 0 -> lands on `工艺与机理图解`), process node click updates 4-grid + KPIs + Mermaid
  await expect(page.getByTestId('qa-canvas-tab-figures')).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByTestId('qa-canvas-count-figures')).toHaveText('2');
  await expect(page.getByTestId('qa-canvas-count-charts')).toHaveText('2');
  await expect(page.getByTestId('qa-canvas-count-citations')).toHaveText('2');

  await expect(canvas.getByTestId('qa-flow-inspector')).toContainText('高炉与鱼雷混铁车');
  await canvas.getByTestId('qa-flow-node-1').click();
  await expect(canvas.getByTestId('qa-flow-node-1')).toHaveAttribute('aria-selected', 'true');
  await expect(canvas.getByTestId('qa-flow-inspector')).toContainText('300 t 顶底复吹转炉');
  await expect(canvas.getByTestId('qa-flow-inspector')).toContainText('终点碳 0.03%–0.06%');
  await expect(canvas.getByTestId('qa-kpi-card')).toHaveCount(2);
  await expect(canvas.getByTestId('qa-mermaid-rendered')).toContainText('转炉顶底复吹');

  // 7. Click left Figure Anchor Card `[图 3 · 定量对比]` -> switches right canvas to Tab 2 (`定量指标对比`) with real ECharts canvas + mirrored table
  const anchorCards = ansBody.getByTestId('qa-figure-anchor-card');
  await expect(anchorCards).toHaveCount(3);
  await anchorCards.nth(2).click();
  await expect(page.getByTestId('qa-canvas-tab-charts')).toHaveAttribute('aria-selected', 'true');

  const echartsCanvas = canvas.getByTestId('qa-echarts-canvas').locator('canvas').first();
  await expect(echartsCanvas).toBeVisible();
  const canvasBox = await echartsCanvas.boundingBox();
  expect(canvasBox && canvasBox.width > 200 && canvasBox.height > 150).toBe(true);
  await expect(canvas.getByTestId('qa-canvas-mirrored-table')).toContainText('直接热装');

  // 8. Hover `[1]` inline citation badge -> ivory Hover Popover appears & opens LiteratureReaderDrawer at exact physical page 49
  const ref1Badge = ansBody.getByTestId('qa-inline-ref-1').first();
  await ref1Badge.hover();
  const popover1 = ansBody.getByTestId('qa-cite-popover-1').first();
  await expect(popover1).toBeVisible();
  await expect(popover1).toContainText('本地文献');
  await expect(popover1).toContainText('Iron and Steel Production BREF');
  await popover1.getByTestId('qa-popover-open-text-1').click();

  const litDrawer = page.getByTestId('literature-reader-drawer');
  await expect(litDrawer).toBeVisible();
  await expect(litDrawer.getByTestId('lit-drawer-location')).toContainText('物理第49页');
  await litDrawer.getByTestId('btn-close-lit-drawer').click();
  await expect(litDrawer).toBeHidden();

  // 9. Turn 2: Short conceptual follow-up with NO figures and NO charts -> Intelligent Default Tab lands on `文献与外网证据`, plus multi-turn canvas binding!
  await page.route('**/api/v1/agent/chat', async (route) => {
    const shortSse = [
      `event: meta\ndata: ${JSON.stringify({ session_id: 'mock-split-b-sess', scopes: [{ domain_id: 'steel', version: '0.4' }], scope_locked: true, web_search_enabled: true, model: 'mock-split-b' })}\n\n`,
      `event: delta\ndata: ${JSON.stringify({ text: '铁水包一罐到底模式省去了混铁炉倒罐环节，因此可显著降低铁水散热与烟尘无组织排放 [1]。' })}\n\n`,
      `event: citations\ndata: ${JSON.stringify({ citations: [{ ref: 1, source_type: 'library', citation_type: 'literature', name: 'Iron and Steel Production BREF', title: 'Iron and Steel Production BREF', domain_id: 'steel', version: '0.4', source_id: 'STEEL_N08', canonical_source_id: 'STEEL_N08', location: '物理第49页 ¶2', pdf_page: 49, quote: 'Torpedo ladle direct charging.', quote_kind: 'source_summary', has_pdf: true, has_parsed_text: true }], draft_files: [] })}\n\n`,
      `event: metrics\ndata: ${JSON.stringify({ tokens_in: 420, tokens_out: 64, context_used_pct: 2.3, context_window: 128000, elapsed_sec: 0.6, bash_calls: 1 })}\n\n`,
      `event: done\ndata: ${JSON.stringify({ session_id: 'mock-split-b-sess', scopes: [{ domain_id: 'steel', version: '0.4' }], scope_locked: true, web_search_enabled: true, mode: 'online_freehand_bash', refused: false, model: 'mock-split-b', trace_steps: [] })}\n\n`,
    ].join('');
    await route.fulfill({
      status: 200,
      contentType: 'text/event-stream; charset=utf-8',
      body: shortSse,
    });
  });

  await page.getByTestId('agent-chat-input').fill('一罐到底相比传统混铁炉省去了什么环节？');
  await page.getByTestId('btn-agent-send').click();
  await expect(page.getByTestId('agent-msg-assistant')).toHaveCount(2);
  await expect(page.getByTestId('agent-turn-metrics')).toHaveCount(2);
  await page.unroute('**/api/v1/agent/chat');

  // Default tab for Turn 2 (N=0, M=0) MUST automatically land on Tab 3 `文献与外网证据`!
  await expect(page.getByTestId('qa-canvas-tab-citations')).toHaveAttribute(
    'aria-selected',
    'true',
  );
  await expect(page.getByTestId('qa-canvas-count-figures')).toHaveText('0');
  await expect(page.getByTestId('qa-canvas-count-charts')).toHaveText('0');

  // Manually clicking empty `工艺与机理图解` shows calm empty explanation card (zero blank dead zone)
  await page.getByTestId('qa-canvas-tab-figures').click();
  await expect(canvas.getByTestId('qa-canvas-empty-figures')).toBeVisible();

  // Multi-turn binding: clicking Turn 1's `在画板查看本轮图解与证据` switches right canvas back to Turn 1's figures!
  await page.getByTestId('btn-bind-turn-canvas').first().click();
  await expect(page.getByTestId('qa-canvas-count-figures')).toHaveText('2');
  await expect(page.getByTestId('btn-canvas-return-latest')).toBeVisible();
  await page.getByTestId('btn-canvas-return-latest').click();
  await expect(page.getByTestId('qa-canvas-count-figures')).toHaveText('0');

  // 9b. Draggable split resizer between reading pane and research canvas
  const resizer = page.getByTestId('qa-split-resizer');
  await expect(resizer).toBeVisible();
  const resizerBox = await resizer.boundingBox();
  expect(resizerBox).not.toBeNull();
  const readingPane = page.getByTestId('chat-main-stream');
  const beforeReadingBox = await readingPane.boundingBox();
  expect(beforeReadingBox).not.toBeNull();

  if (resizerBox && beforeReadingBox) {
    const startX = resizerBox.x + resizerBox.width / 2;
    const startY = resizerBox.y + resizerBox.height / 2;
    await page.mouse.move(startX, startY);
    await page.mouse.down();
    await page.mouse.move(startX + 120, startY, { steps: 6 });
    await page.mouse.up();

    const afterDragBox = await readingPane.boundingBox();
    expect(afterDragBox).not.toBeNull();
    expect((afterDragBox?.width ?? 0) - beforeReadingBox.width).toBeGreaterThan(80);

    // Double-click resets back to default 48% / 52%
    await resizer.dblclick();
    const afterResetBox = await readingPane.boundingBox();
    expect(Math.abs((afterResetBox?.width ?? 0) - beforeReadingBox.width)).toBeLessThan(10);
  }

  // 10. Streaming unclosed JSON test: verify zero leaked JSON while `qa-flow` fence is open mid-stream
  await page.getByTestId('btn-new-session').click();
  await page.route('**/api/v1/agent/chat', async (route) => {
    // Deliberately end stream with an unclosed ```qa-flow block to verify skeleton resilience
    const unclosedSse = [
      `event: meta\ndata: ${JSON.stringify({ session_id: 'mock-unclosed-sess', scopes: [{ domain_id: 'steel', version: '0.4' }], scope_locked: true, model: 'mock-split-b' })}\n\n`,
      `event: delta\ndata: ${JSON.stringify({ text: '前段文字说明。\n\n```qa-flow\n{"title": "半截未闭合JSON", "steps": [{"stage": "工序I"' })}\n\n`,
      `event: done\ndata: ${JSON.stringify({ session_id: 'mock-unclosed-sess', scopes: [{ domain_id: 'steel', version: '0.4' }], scope_locked: true, mode: 'online_freehand_bash_interrupted', refused: false, model: 'mock-split-b' })}\n\n`,
    ].join('');
    await route.fulfill({
      status: 200,
      contentType: 'text/event-stream; charset=utf-8',
      body: unclosedSse,
    });
  });

  await page.getByTestId('agent-chat-input').fill('测试流式未闭合代码块保护');
  await page.getByTestId('btn-agent-send').click();
  const unclosedBody = page.getByTestId('agent-answer-body').last();
  await expect(unclosedBody.getByTestId('qa-figure-skeleton-flow')).toContainText(
    '正在构建工艺与机理图解',
  );
  await expect(unclosedBody).not.toContainText('半截未闭合JSON');
  await page.unroute('**/api/v1/agent/chat');

  // 11. 1440 / 768 / 390 three-viewport zero horizontal overflow check
  for (const [w, h] of [
    [1440, 900],
    [768, 1024],
    [390, 844],
  ]) {
    await page.setViewportSize({ width: w, height: h });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(overflow, `Expected zero horizontal overflow in Split Research Canvas at ${w}x${h}`).toBe(
      false,
    );
  }
  await page.setViewportSize({ width: 1440, height: 900 });
}
