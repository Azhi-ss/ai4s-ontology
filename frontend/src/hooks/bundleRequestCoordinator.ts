export type BundleRequestDecision<T> =
  | { kind: 'cache'; value: T; requestId: number }
  | { kind: 'fetch'; requestId: number; key: string }
  | { kind: 'skip' };

export class BundleRequestCoordinator<T> {
  private readonly cache = new Map<string, T>();
  private requestId = 0;
  private inflightKey: string | null = null;
  private loadedKey: string | null = null;

  reset(): void {
    this.clearCurrentRequest();
    this.cache.clear();
  }

  clearCurrentRequest(): void {
    this.requestId += 1;
    this.inflightKey = null;
    this.loadedKey = null;
  }

  isLoaded(key: string): boolean { return this.loadedKey === key; }
  isInflight(key: string): boolean { return this.inflightKey === key; }
  isCurrent(requestId: number): boolean { return this.requestId === requestId; }

  begin(key: string, force = false): BundleRequestDecision<T> {
    const requestId = ++this.requestId;
    const cached = this.cache.get(key);
    if (!force && cached !== undefined) {
      this.inflightKey = null;
      this.loadedKey = key;
      return { kind: 'cache', value: cached, requestId };
    }
    if (!force && this.inflightKey === key) return { kind: 'skip' };
    this.inflightKey = key;
    return { kind: 'fetch', requestId, key };
  }

  resolve(requestId: number, key: string, value: T): boolean {
    if (requestId !== this.requestId) return false;
    this.cache.set(key, value);
    this.loadedKey = key;
    this.inflightKey = null;
    return true;
  }

  reject(requestId: number): void {
    if (requestId === this.requestId) this.inflightKey = null;
  }
}
