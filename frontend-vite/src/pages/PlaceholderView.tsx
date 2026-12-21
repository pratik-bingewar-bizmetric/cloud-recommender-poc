interface PlaceholderViewProps {
  title: string;
  description?: string;
}

// Honest placeholder for a business module not yet migrated. It NEVER renders fabricated financial
// data — it only states that the module arrives in a later phase.
export function PlaceholderView({ title, description }: PlaceholderViewProps) {
  return (
    <section className="flex flex-col gap-4">
      <header className="flex flex-col gap-1">
        <span className="text-xs font-semibold uppercase tracking-wide text-bm-orange">Module</span>
        <h1 className="text-xl font-semibold text-navy-900">{title}</h1>
      </header>
      <div className="rounded-2xl border border-dashed border-navy-200 bg-surface-subtle p-8 text-sm text-navy-500">
        {description ??
          "This module is being migrated to the React + Vite frontend in a later phase (06.3+). No data is shown here yet; the frozen Next.js app remains the reference until cutover."}
      </div>
    </section>
  );
}
