import { useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { DashboardView } from "../components/DashboardView";

export function HomePage() {
  const navigate = useNavigate();

  const handleNavigate = useCallback(
    (view: "architect" | "inventory" | "monitoring" | "compare") => {
      navigate(`/${view}`);
    },
    [navigate],
  );

  return <DashboardView onNavigate={handleNavigate} />;
}
