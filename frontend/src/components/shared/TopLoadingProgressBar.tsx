"use client";

import React, { useEffect, useState } from "react";
import { globalLoadingManager, GlobalLoadingState } from "@/lib/loadingManager";

/**
 * Global request activity indicator. It is deliberately indeterminate: the application does not
 * know how far a request is, so no completion percentage is simulated (U6.2). Page-level and
 * widget-level loading uses skeletons; this bar only signals that something is in flight.
 */
export const TopLoadingProgressBar: React.FC = () => {
  const [state, setState] = useState<GlobalLoadingState>(() => globalLoadingManager.getState());

  useEffect(() => globalLoadingManager.subscribe(setState), []);

  if (!state.isLoading && !state.isError) return null;

  return (
    <div
      className="fixed top-0 left-0 right-0 z-50 h-[3px] pointer-events-none overflow-hidden"
      role="progressbar"
      aria-busy={state.isLoading}
      aria-label={state.isError ? "Request failed" : state.stageMessage ?? "Loading"}
      data-testid="top-loading-bar"
    >
      {state.isError ? (
        <div className="h-full w-full bg-rose-500" />
      ) : (
        <div className="bm-indeterminate h-full w-full bg-brand-100" />
      )}
    </div>
  );
};
