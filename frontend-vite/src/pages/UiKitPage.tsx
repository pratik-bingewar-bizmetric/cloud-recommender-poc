import { env } from "../lib/env";
import { NotFoundPage } from "./NotFoundPage";

/** Development-only UI kit (ported from frontend/src/app/ui-kit). Gated by VITE_UI_KIT; renders the
 *  not-found page otherwise (replacing Next.js notFound()). Components are populated in Phase 06.2+. */
export function UiKitPage() {
  if (!env.uiKitEnabled) return <NotFoundPage />;
  return (
    <section className="flex flex-col gap-4">
      <h1 className="text-xl font-semibold text-navy-900">UI Kit</h1>
      <p className="text-sm text-navy-500">
        Development-only component gallery. Populated during Phase 06.2 component migration.
      </p>
    </section>
  );
}
