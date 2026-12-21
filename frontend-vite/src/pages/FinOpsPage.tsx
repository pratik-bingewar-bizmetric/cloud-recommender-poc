import { useCallback, useMemo } from "react";
import { useNavigate, useLocation, useSearchParams } from "react-router-dom";
import { FinOpsCommandCenterView } from "../components/FinOpsCommandCenterView";
import { useActiveCloudContext } from "../context/ActiveCloudContext";
import { useDatabricksConnection } from "../lib/useDatabricksConnection";
import type { CloudScope } from "../types/navigation";
import type { FinOpsModule } from "../types";

const VALID_FINOPS_MODULES: FinOpsModule[] = [
  "overview",
  "cost",
  "compute",
  "allocation",
  "chargeback",
  "data",
  "network",
  "workloads",
  "ai",
  "recommend",
  "forecast",
  "anomaly",
  "governance",
  "reports",
  "settings",
];

export function FinOpsPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();
  const { activeCloudScope, updateCloudScope } = useActiveCloudContext();

  const dbx = useDatabricksConnection(activeCloudScope.workspace_id, true);

  const activeModule = useMemo<FinOpsModule>(() => {
    const param = (searchParams.get("module") ??
      searchParams.get("tab") ??
      (location.state as { module?: FinOpsModule } | null)?.module) as
      | FinOpsModule
      | null
      | undefined;
    return param && VALID_FINOPS_MODULES.includes(param) ? param : "overview";
  }, [searchParams, location.state]);

  const handleSelectModule = useCallback(
    (mod: FinOpsModule) => {
      const opsModules = [
        "clusters",
        "warehouses",
        "jobs",
        "pipelines",
        "serving",
        "catalog",
        "apps",
        "system_tables",
        "query_history",
        "audit",
      ];
      if (opsModules.includes(mod)) {
        navigate(`/databricks?module=${encodeURIComponent(mod)}`);
      } else {
        setSearchParams({ module: mod });
      }
    },
    [navigate, setSearchParams],
  );

  const handleSelectScope = useCallback(
    (scope: CloudScope) => {
      updateCloudScope(scope);
      dbx.refresh(true);
    },
    [updateCloudScope, dbx],
  );

  return (
    <FinOpsCommandCenterView
      activeModule={activeModule}
      onSelectModule={handleSelectModule}
      selectedWorkspaceId={
        dbx.view.workspaceId ?? activeCloudScope.workspace_id ?? ""
      }
      activeScope={activeCloudScope}
      availableConnections={dbx.connections}
      connectionHealth={dbx.health}
      connectionView={dbx.view}
      onSelectScope={handleSelectScope}
    />
  );
}
