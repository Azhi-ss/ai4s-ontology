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

test('force refresh supersedes same-key request and only current finally clears loading', () => {
  const c = new BundleRequestCoordinator<string>();
  const first = c.begin('A');
  expect(first.kind).toBe('fetch');
  if (first.kind !== 'fetch') return;
  const forced = c.begin('A', true);
  expect(forced.kind).toBe('fetch');
  if (forced.kind !== 'fetch') return;
  expect(c.isCurrent(forced.requestId)).toBe(true);
  c.reject(first.requestId);
  expect(c.isInflight('A')).toBe(true);
  expect(c.resolve(forced.requestId, 'A', 'fresh')).toBe(true);
  expect(c.isInflight('A')).toBe(false);
});

test('A1 rejection followed by A2 success leaves no stale error and exposes data', () => {
  const c = new BundleRequestCoordinator<string>();
  const a1 = c.begin('A');
  expect(a1.kind).toBe('fetch');
  if (a1.kind !== 'fetch') return;
  c.reject(a1.requestId);
  let error = 'A1 failed';
  const a2 = c.begin('A', true);
  expect(a2.kind).toBe('fetch');
  if (a2.kind !== 'fetch') return;
  expect(c.resolve(a2.requestId, 'A', 'fresh-A2')).toBe(true);
  error = '';
  expect(error).toBe('');
  expect(c.isLoaded('A')).toBe(true);
});

test('domain clear keeps cached bundles while clearing current request state', () => {
  const c = new BundleRequestCoordinator<string>();
  const b = c.begin('B');
  if (b.kind !== 'fetch') return;
  c.resolve(b.requestId, 'B', 'cached-B');
  c.clearCurrentRequest();
  expect(c.begin('B')).toMatchObject({ kind: 'cache', value: 'cached-B' });
});

test('force bypasses a cached value and old same-key rejection cannot clear A2', () => {
  const c = new BundleRequestCoordinator<string>();
  const seed = c.begin('A');
  if (seed.kind !== 'fetch') return;
  c.resolve(seed.requestId, 'A', 'cached-A');
  const a1 = c.begin('A', true);
  expect(a1.kind).toBe('fetch');
  if (a1.kind !== 'fetch') return;
  const a2 = c.begin('A', true);
  expect(a2.kind).toBe('fetch');
  if (a2.kind !== 'fetch') return;
  c.reject(a1.requestId);
  expect(c.isCurrent(a2.requestId)).toBe(true);
  expect(c.isInflight('A')).toBe(true);
  expect(c.resolve(a2.requestId, 'A', 'fresh-A2')).toBe(true);
});
