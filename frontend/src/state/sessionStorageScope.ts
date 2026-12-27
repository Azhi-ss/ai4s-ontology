/** Account-scoped browser storage namespace & full cleanup helpers (SA-22, SA-23). */

const PREFIX = 'ai4s:u:';
let currentOwnerKey = 'local';

function normalizeOwner(username?: string | null): string {
  const clean = (username ?? '').trim().toLowerCase().replace(/[^a-z0-9._-]/g, '_');
  return clean || 'local';
}

export function setActiveStorageOwner(username?: string | null): void {
  currentOwnerKey = normalizeOwner(username);
}

export function getActiveStorageOwner(): string {
  return currentOwnerKey;
}

export function scopedStorageKey(baseKey: string, ownerOverride?: string): string {
  const owner = ownerOverride ? normalizeOwner(ownerOverride) : currentOwnerKey;
  return `${PREFIX}${owner}:${baseKey}`;
}

export function readScopedStorage(baseKey: string): string | null {
  if (typeof window === 'undefined') return null;
  try {
    return window.localStorage.getItem(scopedStorageKey(baseKey));
  } catch {
    return null;
  }
}

export function writeScopedStorage(baseKey: string, value: string | null): void {
  if (typeof window === 'undefined') return;
  try {
    const key = scopedStorageKey(baseKey);
    if (value === null || value === '') {
      window.localStorage.removeItem(key);
    } else {
      window.localStorage.setItem(key, value);
    }
  } catch {
    // Ignore quota or storage restriction errors
  }
}

export function saveLastSessionId(kind: 'builder' | 'qa', sessionId: string | null): void {
  writeScopedStorage(`${kind}:last_session_id`, sessionId);
}

export function loadLastSessionId(kind: 'builder' | 'qa'): string | null {
  return readScopedStorage(`${kind}:last_session_id`);
}

export function saveSessionDraftInput(
  kind: 'builder' | 'qa',
  sessionId: string | null,
  text: string,
): void {
  const suffix = sessionId ? `${kind}:draft:${sessionId}` : `${kind}:draft:new`;
  writeScopedStorage(suffix, text.trim() ? text : null);
}

export function loadSessionDraftInput(
  kind: 'builder' | 'qa',
  sessionId: string | null,
): string {
  const suffix = sessionId ? `${kind}:draft:${sessionId}` : `${kind}:draft:new`;
  return readScopedStorage(suffix) ?? '';
}

/**
 * Remove every localStorage & sessionStorage entry referencing `sessionId` for the active account
 * (plus any legacy unscoped keys referencing the same sessionId).
 */
export function clearSessionLocalKeys(kind: 'builder' | 'qa', sessionId: string): void {
  if (typeof window === 'undefined' || !sessionId) return;
  const lastKey = scopedStorageKey(`${kind}:last_session_id`);
  const draftKey = scopedStorageKey(`${kind}:draft:${sessionId}`);
  for (const store of [window.localStorage, window.sessionStorage]) {
    try {
      if (store.getItem(lastKey) === sessionId) {
        store.removeItem(lastKey);
      }
      store.removeItem(draftKey);
      const keysToRemove: string[] = [];
      for (let i = 0; i < store.length; i += 1) {
        const k = store.key(i);
        if (!k) continue;
        if (k.includes(sessionId)) {
          keysToRemove.push(k);
        }
      }
      for (const k of keysToRemove) {
        store.removeItem(k);
      }
    } catch {
      // Ignore storage errors
    }
  }
}
