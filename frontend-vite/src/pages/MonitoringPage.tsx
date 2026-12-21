import { useCallback, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  SectionCentralizedMonitoring,
  type MonitoringSubTab,
} from "../components/SectionCentralizedMonitoring";
import { useActiveCloudContext } from "../context/ActiveCloudContext";

const VALID_TABS: MonitoringSubTab[] = [
  "overview",
  "resources",
  "health",
  "alerts",
  "hierarchy",
  "logs",
  "tokens",
  "cost_waste",
];

export function MonitoringPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { activeConnection } = useActiveCloudContext();

  const tabParam = searchParams.get("tab") as MonitoringSubTab | null;
  const initialTab =
    tabParam && VALID_TABS.includes(tabParam) ? tabParam : "overview";
  const [activeTab, setActiveTab] = useState<MonitoringSubTab>(initialTab);

  const handleTabChange = useCallback(
    (tab: MonitoringSubTab) => {
      setActiveTab(tab);
      setSearchParams({ tab }, { replace: true });
    },
    [setSearchParams],
  );

  return (
    <SectionCentralizedMonitoring
      initialConnection={activeConnection}
      activeTab={activeTab}
      onTabChange={handleTabChange}
      onSwitchConnection={() => navigate("/connections")}
    />
  );
}
