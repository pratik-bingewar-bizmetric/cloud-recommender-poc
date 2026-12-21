import { useCallback, useState } from "react";
import { useNavigate, useLocation } from "react-router-dom";
import { FinOpsCommandCenterView } from "../components/FinOpsCommandCenterView";
import { useActiveCloudContext } from "../context/ActiveCloudContext";
import { useDatabricksConnection } from "../lib/useDatabricksConnection";
import type { CloudScope, DatabricksModuleId } from "../types/navigation";
import type { FinOpsModule } from "../types";

export function FinOpsPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { activeCloudScope, updateCloudScope } = useActiveCloudContext();

  const dbx = useDatabricksConnection(activeCloudScope.workspace_id, true);

  const initialModule =
    (location.state as { module?: FinOpsModule } | null)?.module ?? "overview";
  const [activeModule, setActiveModule] = useState<FinOpsModule>(initialModule);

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
        navigate("/databricks", {
          state: { moduleId: mod as DatabricksModuleId },
        });
      } else {
        setActiveModule(mod);
      }
    },
    [navigate],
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
