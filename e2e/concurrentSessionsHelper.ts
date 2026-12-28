import { expect, type Page } from '@playwright/test';

export async function runConcurrentIsolatedSessionsE2E(page: Page): Promise<void> {
  // Inject a deterministic controllable SSE stream for QA concurrent session testing
  // while keeping all other API routes (Builder, domains, etc.) hitting the real backend.
  await page.addInitScript(() => {
    const originalFetch = window.fetch.bind(window);
    const mockSessions: Array<Record<string, unknown>> = [];
    const controls: {
      abortedA: boolean;
      releaseA: (() => void) | null;
    } = {
      abortedA: false,
      releaseA: null,
    };
    (window as unknown as Record<string, unknown>).__qaConcurrencyControls = controls;

    const sseLine = (ev: string, data: Record<string, unknown>) =>
      `event: ${ev}\ndata: ${JSON.stringify(data)}\n\n`;

    window.fetch = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      const method = (init?.method || 'GET').toUpperCase();

      if (url.endsWith('/api/v1/agent/sessions') && method === 'GET') {
        return new Response(
          JSON.stringify({
            sessions: mockSessions.map(({ messages: _m, ...rest }) => rest),
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }

      const sessMatch = url.match(/\/api\/v1\/agent\/sessions\/([^/?]+)$/);
      if (sessMatch && method === 'GET') {
        const sid = decodeURIComponent(sessMatch[1]);
        const found = mockSessions.find((s) => s.session_id === sid);
        if (found) {
          return new Response(JSON.stringify({ session: found }), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          });
        }
      }

      if (url.endsWith('/api/v1/agent/chat') && method === 'POST') {
        const body = JSON.parse(String(init?.body || '{}')) as {
          messages?: Array<{ role: string; content: string }>;
          scopes?: Array<{ domain_id: string; version: string }>;
          session_id?: string;
        };
        const prompt = body.messages?.[body.messages.length - 1]?.content || '';
        const scopes = body.scopes || [{ domain_id: 'lfp', version: '1.0.0+import.13' }];
        const isSessionA = prompt.includes('并发会话A');
        const sid = body.session_id || (isSessionA ? 'e2e_qa_sess_a' : 'e2e_qa_sess_b');
        const now = new Date().toISOString();

        if (!mockSessions.some((s) => s.session_id === sid)) {
          mockSessions.unshift({
            session_id: sid,
            title: prompt.slice(0, 20),
            domain_id: scopes[0].domain_id,
            version: scopes[0].version,
            scopes,
            scope_locked: true,
            web_search_enabled: true,
            created_at: now,
            updated_at: now,
            last_context_pct: 4.0,
            message_count: 2,
            messages: [
              { id: `u_${sid}`, role: 'user', content: prompt },
              {
                id: `a_${sid}`,
                role: 'assistant',
                content: isSessionA ? '会话A第一段流式输出…' : '会话B独立回答完成。',
                citations: [],
                tools: [],
              },
            ],
          });
        }

        const enc = new TextEncoder();
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            controller.enqueue(
              enc.encode(
                sseLine('meta', {
                  session_id: sid,
                  scopes,
                  scope_locked: true,
                  web_search_enabled: true,
                  model: 'offline-test',
                }),
              ),
            );
            if (isSessionA) {
              controller.enqueue(
                enc.encode(sseLine('delta', { text: '会话A第一段流式输出…' })),
              );
              const onAbort = () => {
                controls.abortedA = true;
                try {
                  controller.close();
                } catch {
                  // already closed
                }
              };
              init?.signal?.addEventListener('abort', onAbort, { once: true });
              controls.releaseA = () => {
                try {
                  controller.enqueue(
                    enc.encode(
                      sseLine('done', { session_id: sid, mode: 'test', refused: false }),
                    ),
                  );
                  controller.close();
                } catch {
                  // already closed
                }
              };
            } else {
              controller.enqueue(
                enc.encode(sseLine('delta', { text: '会话B独立回答完成。' })),
              );
              controller.enqueue(
                enc.encode(sseLine('citations', { citations: [], draft_files: [] })),
              );
              controller.enqueue(
                enc.encode(sseLine('done', { session_id: sid, mode: 'test', refused: false })),
              );
              controller.close();
            }
          },
        });

        return new Response(stream, {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream; charset=utf-8' },
        });
      }

      return originalFetch(input, init);
    };
  });

  await page.goto('/');
  await page.getByTestId('nav-chat').click();
  const qaCard = page.getByTestId('agent-card-qa');
  await qaCard.or(page.getByTestId('agent-chat-input')).first().waitFor({ state: 'visible' });
  if (await qaCard.isVisible()) {
    await qaCard.click();
  }
  await expect(page.getByTestId('agent-chat-input')).toBeVisible();

  // 1. Start QA Session A (stays streaming mid-flight)
  await page.getByTestId('agent-chat-input').fill('并发会话A：磷酸铁锂烧结温度范围？');
  await page.getByTestId('btn-agent-send').click();

  await expect(page.getByTestId('btn-agent-stop')).toBeVisible();
  await expect(page.getByText('会话A第一段流式输出…')).toBeVisible();

  // 2. While Session A is streaming:
  //    - 新建对话切换知识库 MUST NOT be disabled
  //    - 历史会话 drawer button MUST NOT be disabled
  await expect(page.getByTestId('btn-new-chat-switch-scope')).toBeEnabled();
  await expect(page.getByTestId('btn-toggle-session-col')).toBeEnabled();

  // Ensure 历史会话 sidebar is open & verify 新建对话, 建本体 tab, and Session A running indicator
  if ((await page.getByTestId('btn-toggle-session-col').getAttribute('aria-expanded')) !== 'true') {
    await page.getByTestId('btn-toggle-session-col').click();
  }
  await expect(page.getByTestId('btn-new-session')).toBeEnabled();
  await expect(page.getByTestId('btn-back-to-agents')).toBeEnabled();
  await expect(page.getByTestId('qa-session-running-e2e_qa_sess_a')).toBeVisible();
  await expect(page.getByTestId('qa-session-running-e2e_qa_sess_a')).toContainText('回答中');

  // 3. Switch to 建本体 while QA Session A is still streaming, then switch back to 知识问答
  await page.getByTestId('btn-back-to-agents').click();
  await page.getByTestId('agent-card-builder').click();
  await expect(page.getByTestId('ontology-builder-workspace')).toBeVisible();
  await expect(page.getByTestId('btn-back-to-agents')).toBeEnabled();
  await page.getByTestId('btn-back-to-agents').click();
  await page.getByTestId('agent-card-qa').click();

  // Session A must still be streaming and retain its live output
  await expect(page.getByTestId('btn-agent-stop')).toBeVisible();
  await expect(page.getByText('会话A第一段流式输出…')).toBeVisible();

  // 4. Click 新建对话切换知识库 to start Session B concurrently
  await page.getByTestId('btn-new-chat-switch-scope').click();
  await expect(page.getByTestId('agent-chat-input')).toBeEnabled();
  if ((await page.getByTestId('btn-toggle-session-col').getAttribute('aria-expanded')) !== 'true') {
    await page.getByTestId('btn-toggle-session-col').click();
  }
  await expect(page.getByTestId('qa-session-running-e2e_qa_sess_a')).toBeVisible();

  await page.getByTestId('agent-chat-input').fill('并发会话B：铝合金挤压温度？');
  await page.getByTestId('btn-agent-send').click();
  await expect(page.getByText('会话B独立回答完成。')).toBeVisible();

  // 5. Session A must STILL be running in background; switch back to Session A
  if ((await page.getByTestId('btn-toggle-session-col').getAttribute('aria-expanded')) !== 'true') {
    await page.getByTestId('btn-toggle-session-col').click();
  }
  await expect(page.getByTestId('qa-session-running-e2e_qa_sess_a')).toBeVisible();
  await page.getByTestId('chat-session-item-e2e_qa_sess_a').locator('button.chat-session-select-btn').click();
  await expect(page.getByText('会话A第一段流式输出…')).toBeVisible();
  await expect(page.getByTestId('btn-agent-stop')).toBeVisible();

  // 6. Stop Session A only; verify Session B's answer remains intact
  await page.getByTestId('btn-agent-stop').click();
  await expect(page.getByTestId('btn-agent-stop')).toHaveCount(0);
  const abortedA = await page.evaluate(
    () => (window as unknown as { __qaConcurrencyControls?: { abortedA: boolean } }).__qaConcurrencyControls?.abortedA,
  );
  expect(abortedA).toBe(true);

  if ((await page.getByTestId('btn-toggle-session-col').getAttribute('aria-expanded')) !== 'true') {
    await page.getByTestId('btn-toggle-session-col').click();
  }
  await expect(page.getByTestId('qa-session-running-e2e_qa_sess_a')).toHaveCount(0);
  await page.getByTestId('chat-session-item-e2e_qa_sess_b').locator('button.chat-session-select-btn').click();
  await expect(page.getByText('会话B独立回答完成。')).toBeVisible();

  // 7. Verify Builder mode buttons are also non-blocking across sessions
  await page.getByTestId('btn-back-to-agents').click();
  await page.getByTestId('agent-card-builder').click();
  await expect(page.getByTestId('btn-new-builder-session')).toBeEnabled();
  await expect(page.getByTestId('btn-back-to-agents')).toBeEnabled();
}
