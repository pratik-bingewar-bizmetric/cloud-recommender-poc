import { Link } from "react-router-dom";

export function NotFoundPage() {
  return (
    <section className="flex flex-col items-center gap-3 py-16 text-center">
      <span className="text-5xl font-semibold text-navy-200">404</span>
      <h1 className="text-lg font-semibold text-navy-900">Page not found</h1>
      <Link to="/" className="text-sm font-medium text-brand-600 hover:text-brand-700">
        Back to home
      </Link>
    </section>
  );
}
