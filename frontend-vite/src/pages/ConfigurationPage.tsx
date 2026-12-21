import { useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { ConfigurationView } from "../components/ConfigurationView";
import { useActiveCloudContext } from "../context/ActiveCloudContext";
import { useDatabricksConnection } from "../lib/useDatabricksConnection";
import type { CloudScope } from "../types/navigation";
import type { DatabricksModuleId } from "../types/navigation";

export function ConfigurationPage() {
  const navigate = useNavigate();
  const { activeConnection, activeCloudScope, updateCloudScope, isRestoring } =
    useActiveCloudContext();

  const dbx = useDatabricksConnection(
    activeCloudScope.workspace_id,
    true,
  );

  const handleSelectScope = useCallback(
    (scope: CloudScope) => {
      updateCloudScope(scope);
      if (scope.provider === "databricks") {
        navigate("/databricks");
      } else {
        navigate("/monitoring");
      }
    },
    [updateCloudScope, navigate],
  );

  const handleNavigateToDatabricksModule = useCallback(
    (mod: DatabricksModuleId) => {
      navigate("/databricks", { state: { moduleId: mod } });
    },
    [navigate],
  );

  if (isRestoring) return null;

  return (
    <ConfigurationView
      activeScope={activeCloudScope}
      activeConnection={activeConnection}
      databricksConnections={dbx.connections}
      onRefreshDatabricks={() => dbx.refresh(true)}
      onContinueToMonitoring={() => navigate("/monitoring")}
      onSelectScope={handleSelectScope}
      onNavigateToDatabricksModule={handleNavigateToDatabricksModule}
    />
  );
}
