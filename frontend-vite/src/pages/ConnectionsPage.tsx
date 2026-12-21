import { useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { ConnectCloudView } from "../components/ConnectCloudView";
import { useActiveCloudContext } from "../context/ActiveCloudContext";
import type { CloudConnection, DatabricksConnection } from "../types";

export function ConnectionsPage() {
  const navigate = useNavigate();
  const { activeConnection, activeCloudScope, switchConnection, updateCloudScope } =
    useActiveCloudContext();

  const handleConnectionSelected = useCallback(
    async (conn: CloudConnection) => {
      await switchConnection(conn);
      navigate("/configuration");
    },
    [switchConnection, navigate],
  );

  const handleDatabricksSelected = useCallback(
    (ws: DatabricksConnection) => {
      updateCloudScope({
        ...activeCloudScope,
        workspace_id: ws.workspace_id,
        workspace_name: ws.workspace_name,
        workspace_url: ws.workspace_url,
      });
      navigate("/finops");
    },
    [activeCloudScope, updateCloudScope, navigate],
  );

  return (
    <ConnectCloudView
      currentActiveConnectionId={activeConnection?.id ?? ""}
      onConnectionSelected={handleConnectionSelected}
      onDatabricksSelected={handleDatabricksSelected}
      onCancel={() => navigate("/configuration")}
    />
  );
}
