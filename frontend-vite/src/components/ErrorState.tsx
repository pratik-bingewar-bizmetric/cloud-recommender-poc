interface ErrorStateProps {
  title?: string;
  message?: string;
  onRetry?: () => void;
}

/** Inline error panel with an optional retry action. */
export function ErrorState({
  title = "Unable to load",
  message = "Please try again.",
  onRetry,
}: ErrorStateProps) {
  return (
    <div
      role="alert"
      className="mx-auto flex max-w-md flex-col items-center gap-3 rounded-2xl border border-accent-rose/20 bg-surface p-8 text-center shadow-card"
    >
      <h2 className="text-base font-semibold text-navy-900">{title}</h2>
      <p className="text-sm text-navy-500">{message}</p>
      {onRetry ? (
        <button
          type="button"
          onClick={onRetry}
          className="mt-1 rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-brand-700"
        >
          Try again
        </button>
      ) : null}
    </div>
  );
}
