/**
 * Stale-response protection, cancellation and de-duplication for dashboard requests (U6.2).
 * Pure (no React) so it is unit-testable; useGuardedRequest wraps it for components.
 */
export type GuardStatus = "idle" | "loading" | "success" | "error" | "timeout" | "cancelled";

export interface GuardedResult<T> {
  /** False when a newer request superseded this one; the caller must ignore the data. */
  current: boolean;
  status: GuardStatus;
  data: T | null;
  error: Error | null;
}

export class TimeoutError extends Error {
  constructor(public readonly ms: number) {
    super(`Request timed out after ${ms} ms`);
    this.name = "TimeoutError";
  }
}

export class RequestGuard {
  private seq = 0;
  private controller: AbortController | null = null;
  private inflight = new Map<string, Promise<unknown>>();

  /** Aborts the previous request (if any) and returns the new request's signal and id. */
  begin(): { id: number; signal: AbortSignal } {
    this.controller?.abort();
    this.controller = new AbortController();
    this.seq += 1;
    return { id: this.seq, signal: this.controller.signal };
  }

  isCurrent(id: number): boolean {
    return id === this.seq;
  }

  cancel(): void {
    this.controller?.abort();
    this.seq += 1;
  }

  /** Concurrent callers with the same key share one in-flight request. */
  dedupe<T>(key: string, factory: () => Promise<T>): Promise<T> {
    const existing = this.inflight.get(key);
    if (existing) return existing as Promise<T>;
    const p = factory().finally(() => {
      if (this.inflight.get(key) === p) this.inflight.delete(key);
    });
    this.inflight.set(key, p);
    return p;
  }

  async run<T>(
    key: string,
    fetcher: (signal: AbortSignal) => Promise<T>,
    timeoutMs = 60_000
  ): Promise<GuardedResult<T>> {
    const { id, signal } = this.begin();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const timeout = new Promise<never>((_, reject) => {
      timer = setTimeout(() => reject(new TimeoutError(timeoutMs)), timeoutMs);
    });
    try {
      const data = await Promise.race([this.dedupe(key, () => fetcher(signal)), timeout]);
      return { current: this.isCurrent(id), status: "success", data, error: null };
    } catch (e) {
      const err = e instanceof Error ? e : new Error(String(e));
      const status: GuardStatus =
        err instanceof TimeoutError ? "timeout" : signal.aborted || err.name === "AbortError" ? "cancelled" : "error";
      return { current: this.isCurrent(id), status, data: null, error: err };
    } finally {
      if (timer) clearTimeout(timer);
    }
  }
}
