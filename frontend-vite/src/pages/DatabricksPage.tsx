import { useCallback, useMemo } from "react";
import { useNavigate, useLocation, useSearchParams } from "react-router-dom";
import { DatabricksWorkspaceDetailView } from "../components/DatabricksWorkspaceDetailView";
import { useActiveCloudContext } from "../context/ActiveCloudContext";
import { useDatabricksConnection } from "../lib/useDatabricksConnection";
import type { CloudScope, DatabricksModuleId, ChildResourceScope } from "../types/navigation";
import type { DatabricksConnection, FinOpsModule } from "../types";

const VALID_DATABRICKS_MODULES: DatabricksModuleId[] = [
  "overview",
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

export function DatabricksPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();
  const { activeCloudScope, updateCloudScope } = useActiveCloudContext();

  const dbx = useDatabricksConnection(activeCloudScope.workspace_id, true);

  const activeModuleId = useMemo<DatabricksModuleId>(() => {
    const param = (searchParams.get("module") ??
      (location.state as { moduleId?: DatabricksModuleId } | null)?.moduleId) as
      | DatabricksModuleId
      | null
      | undefined;
    return param && VALID_DATABRICKS_MODULES.includes(param) ? param : "overview";
  }, [searchParams, location.state]);

  const matchedConn =
    dbx.connections.find((c) => c.connection_id === dbx.connectionId) ??
    dbx.connections[0];

  const handleSelectModule = useCallback(
    (mod: DatabricksModuleId) => {
      const finopsMap: Record<string, FinOpsModule> = {
        exec_overview: "overview",
        cost_explorer: "cost",
        cost: "cost",
        cost_allocation: "allocation",
        allocation: "allocation",
        cost_billing: "chargeback",
        chargeback: "chargeback",
        billing: "chargeback",
        forecast: "forecast",
        anomaly: "anomaly",
        recommend: "recommend",
        ai_economics: "ai",
        ai: "ai",
        governance: "governance",
        reports: "reports",
      };
      if (mod in finopsMap) {
        navigate(`/finops?module=${encodeURIComponent(finopsMap[mod])}`);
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

  const handleFocusScope = useCallback(
    (child: ChildResourceScope) => {
      updateCloudScope({
        ...activeCloudScope,
        scope_type: "databricks_resource",
        selected_child_resource: child,
        display_name: `${activeCloudScope.workspace_name || "Databricks"} > ${child.resource_name}`,
      });
    },
    [activeCloudScope, updateCloudScope],
  );

  if (!matchedConn) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-600">
        <div className="mb-1 font-bold text-navy-900">{dbx.view.label}</div>
        <div>
          {dbx.view.reason ||
            "No Databricks workspace connection is available."}
        </div>
      </div>
    );
  }

  const effectiveConnection: DatabricksConnection = {
    ...matchedConn,
    last_error: dbx.view.reason ?? matchedConn.last_error,
  };

  return (
    <DatabricksWorkspaceDetailView
      connection={effectiveConnection}
      connectionHealth={dbx.health}
      connectionView={dbx.view}
      lastRefreshedAt={dbx.lastSuccessAt}
      availableConnections={dbx.connections}
      discovery={dbx.discovery}
      activeModuleId={activeModuleId}
      onSelectModule={handleSelectModule}
      isLoading={dbx.isRefreshing}
      onBack={() => navigate("/configuration")}
      onRefresh={() => dbx.refresh(true)}
      activeScope={activeCloudScope}
      onSelectScope={handleSelectScope}
      onFocusScope={handleFocusScope}
    />
  );
}
