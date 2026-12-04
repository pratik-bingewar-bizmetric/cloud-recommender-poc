"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { RequestGuard, GuardStatus } from "./requestGuard";

export interface GuardedState<T> {
  status: GuardStatus;
  data: T | null;
  error: Error | null;
  /** Key of the filters the current data belongs to. Compare with the active key before rendering. */
  dataKey: string | null;
  reload: () => void;
}

/**
 * Fetch when `key` changes. Older responses are ignored, the previous request is aborted, identical
 * concurrent requests are shared, and a timeout ends the loading state with an error (never endless).
 * Data from another key is cleared immediately so old scope data can never look current.
 */
export function useGuardedRequest<T>(
  key: string | null,
  fetcher: (signal: AbortSignal) => Promise<T>,
  options: { timeoutMs?: number } = {}
): GuardedState<T> {
  const guardRef = useRef<RequestGuard>(new RequestGuard());
  const fetcherRef = useRef(fetcher);
  fetcherRef.current = fetcher;
  const [state, setState] = useState<{
    status: GuardStatus;
    data: T | null;
    error: Error | null;
    dataKey: string | null;
  }>({
    status: key ? "loading" : "idle",
    data: null,
    error: null,
    dataKey: null,
  });
  const [nonce, setNonce] = useState(0);
  const timeoutMs = options.timeoutMs ?? 60_000;

  useEffect(() => {
    const guard = guardRef.current;
    if (!key) {
      guard.cancel();
      setState({ status: "idle", data: null, error: null, dataKey: null });
      return;
    }
    setState({ status: "loading", data: null, error: null, dataKey: key });
    let alive = true;
    void guard.run(`${key}#${nonce}`, (s) => fetcherRef.current(s), timeoutMs).then((r) => {
      if (!alive || !r.current || r.status === "cancelled") return;
      setState({ status: r.status, data: r.data, error: r.error, dataKey: key });
    });
    return () => {
      alive = false;
      guard.cancel();
    };
  }, [key, nonce, timeoutMs]);

  const reload = useCallback(() => setNonce((n) => n + 1), []);
  return { ...state, reload };
}
