# Universal Manual Refresh & Auto-Sync Coverage Matrix (Phase 05.8-G)

| Page / Module | Component | Manual Refresh Trigger | Auto-Sync Hook | Data Sources Refreshed |
| :--- | :--- | :--- | :--- | :--- |
| Executive Cost Overview | `FinOpsCommandCenterView` -> `ExecutiveCostScreen` | `MANUAL_PAGE` (`finops-refresh-btn`) | `useRefreshManager` | `cost_billing`, `token_telemetry`, `dbu_usage`, `optimization_evaluation` |
| Cost & DBU Intelligence | `FinOpsCommandCenterView` -> `CostDbuIntelligenceScreen` | `MANUAL_PAGE` (`finops-refresh-btn`) | `useRefreshManager` | `cost_billing`, `dbu_usage` |
| AI & Token Intelligence | `FinOpsCommandCenterView` -> `AiTokenIntelligenceScreen` | `MANUAL_PAGE` (`finops-refresh-btn`) | `useRefreshManager` | `token_telemetry`, `cost_billing` |
| Optimization Advisor | `FinOpsCommandCenterView` -> `OptimizationAdvisorScreen` | `MANUAL_PAGE` (`finops-refresh-btn`) | `useRefreshManager` | `optimization_evaluation`, `cost_billing` |
| Anomalies & Alerts | `FinOpsCommandCenterView` -> `AnomaliesAlertsScreen` | `MANUAL_PAGE` (`finops-refresh-btn`) | `useRefreshManager` | `cost_billing`, `token_telemetry`, `dbu_usage` |
| Connection Manager | `ConnectCloudView` | `MANUAL_PAGE` (`connections-refresh-btn`) | `useRefreshManager` | `resource_inventory`, `workspace_discovery` |
| Configuration & Discovery | `ConfigurationView` | `MANUAL_PAGE` (`configuration-refresh-btn`) | `useRefreshManager` | `resource_inventory`, `workspace_discovery` |
| Centralized Monitoring (All Sub-Tabs) | `SectionCentralizedMonitoring` | `MANUAL_TAB` (`monitoring-refresh-btn` + `monitoring-resource-tab-refresh`) | `useRefreshManager` | `resource_inventory`, `performance_metrics`, `token_telemetry` |
| Cost & Waste Tab | `SectionCostWaste` | `MANUAL_TAB` (`cost-waste-refresh-btn`) | `useRefreshManager` | `cost_billing`, `optimization_evaluation` |
| Token Economics Tab | `SectionTokenEconomics` | `MANUAL_TAB` (`token-economics-refresh-btn`) | — (`fetchTokenData`) | `token_telemetry` |
| Azure Historical Billing | `AzureHistoricalBillingPanel` | `MANUAL_TAB` (`azure-billing-refresh-btn`) | `useRefreshManager` | `cost_billing` |
| Azure Token Economics | `AzureTokenEconomicsPanel` | `MANUAL_TAB` (`azure-token-refresh-btn`) | `useRefreshManager` | `token_telemetry` |
| AWS Discovery & All 7 Tabs | `AwsResourceDiscoveryView` | `MANUAL_PAGE` (`aws-page-refresh-btn`) + `MANUAL_TAB` (`aws-tab-refresh-*`) | `useRefreshManager` | Scoped per active tab (`cost_billing`, `performance_metrics`, `resource_inventory`, `optimization_evaluation`) |
| Databricks Workspace Detail | `DatabricksWorkspaceDetailView` | `MANUAL_PAGE` (`databricks-workspace-refresh-btn`) | `useRefreshManager` | `resource_inventory`, `workspace_discovery`, `cost_billing` |
| Executive Cloud Dashboard | `DashboardView` | `MANUAL_PAGE` (`dashboard-refresh-btn`) | `useRefreshManager` | `cost_billing`, `optimization_evaluation` |
| Settings -> Data Refresh & Sync | `SettingsView` -> `RefreshSettingsPanel` & `RefreshHistoryTable` | `MANUAL_TAB` (`refresh-history-btn`) | Immediate broadcast | `customer_refresh_settings`, `finops_refresh_history` |
