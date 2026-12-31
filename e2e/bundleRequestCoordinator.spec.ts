import { test, expect } from '@playwright/test';
import { BundleRequestCoordinator } from '../frontend/src/hooks/bundleRequestCoordinator';

test('bundle coordinator drops late A1 and applies A2 after cached B supersedes it', async () => {
  const c = new BundleRequestCoordinator<string>();
  const b = c.begin('B');
  expect(b.kind).toBe('fetch');
  if (b.kind !== 'fetch') return;
  expect(c.resolve(b.requestId, 'B', 'bundle-B')).toBe(true);
  const a1 = c.begin('A');
  expect(a1.kind).toBe('fetch');
  if (a1.kind !== 'fetch') return;
  const cachedB = c.begin('B');
  expect(cachedB).toMatchObject({ kind: 'cache', value: 'bundle-B' });
  const a2 = c.begin('A');
  expect(a2.kind).toBe('fetch');
  if (a2.kind !== 'fetch') return;
  expect(c.resolve(a1.requestId, 'A', 'stale-A1')).toBe(false);
  expect(c.resolve(a2.requestId, 'A', 'bundle-A2')).toBe(true);
});
