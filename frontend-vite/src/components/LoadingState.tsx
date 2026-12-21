interface LoadingStateProps {
  label?: string;
}

/** Accessible, reduced-motion-aware loading indicator using the Bizmetric shimmer utility. */
export function LoadingState({ label = "Loading…" }: LoadingStateProps) {
  return (
    <div
      role="status"
      aria-live="polite"
      className="flex min-h-40 flex-col items-center justify-center gap-3 p-8 text-navy-500"
    >
      <div className="bm-indeterminate h-1 w-40 rounded-full bg-navy-100" />
      <span className="text-sm font-medium">{label}</span>
    </div>
  );
}
