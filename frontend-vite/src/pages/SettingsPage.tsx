import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { SettingsView } from "../components/SettingsView";
import { checkBackendHealth } from "../lib/api";

export function SettingsPage() {
  const navigate = useNavigate();
  const [backendStatus, setBackendStatus] = useState<
    "checking" | "online" | "offline"
  >("checking");

  useEffect(() => {
    let active = true;
    checkBackendHealth()
      .then((r) => active && setBackendStatus(r.status ? "online" : "offline"))
      .catch(() => active && setBackendStatus("offline"));
    return () => {
      active = false;
    };
  }, []);

  const handleOpenPushNotifications = useCallback(() => {
    navigate("/monitoring");
  }, [navigate]);

  return (
    <SettingsView
      backendStatus={backendStatus}
      targetRegion="eastus"
      onOpenPushNotifications={handleOpenPushNotifications}
    />
  );
}
