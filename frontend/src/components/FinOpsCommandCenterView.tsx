"use client";

import React, { useState, useEffect, useCallback, useRef } from "react";
import {
  FinOpsModule,
  ExecutiveOverviewData,
  CostExplorerData,
  ComputeWarehousesData,
  AiEconomicsData,
  OptimizationAdvisorData,
  AnomalyDetectionData,
  SettingsIntegrationsData,
  DataStorageData,
  ForecastBudgetsData,
  GovernancePoliciesData,
  ReportsAuditData,
  BillingIngestionStatusResponse,
  BillingSummaryResponse,
  BillingUsageRecord,
  BillingReconciliationResponse,
  IngestionValidateResponse,
  BillingIngestionRunResponse,
  DatabricksConnection,
  DatabricksConnectionHealth,
  AnomalyItemData,
  DiscoveredResourceItem,
  FinOpsKpiMetric,
} from "@/types";
import {
  getFinOpsOverview,
  getFinOpsCostExplorer,
  getFinOpsComputeWarehouses,
  getFinOpsAiEconomics,
  getFinOpsDataStorage,
  getFinOpsOptimizationAdvisor,
  recordFinOpsRecommendationAction,
  getFinOpsForecastBudgets,
  getFinOpsAnomalyDetection,
  getFinOpsGovernancePolicies,
  getFinOpsReportsAudit,
  getFinOpsSettingsIntegrations,
  getFinOpsIngestionStatus,
  getFinOpsBillingSummary,
  previewFinOpsIngestion,
  validateFinOpsIngestion,
  runFinOpsIngestion,
  getFinOpsBillingReconciliation,
} from "@/lib/api";
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  Cpu,
  Database,
  Download,
  Info,
  LayoutDashboard,
  Lock,
  Plus,
  Settings,
  ShieldAlert,
  Sparkles,
  Target,
  X,
} from "lucide-react";
import { CloudScope } from "@/types/navigation";
import { KpiDetailDrawer } from "@/components/shared/KpiDetailDrawer";
import { RefreshButton } from "@/components/shared/RefreshControls";
import { useRefreshManager } from "@/lib/refreshCoordinator";
import { ResourceDetailDrawer } from "@/components/shared/ResourceDetailDrawer";
import { AnomalyDetailDrawer } from "@/components/shared/AnomalyDetailDrawer";
import { ConnectionStatusIndicator } from "@/components/shared/ConnectionStatusIndicator";
import { environmentLabel, toIndicatorStatus } from "@/lib/connectionState";
import type { ConnectionView } from "@/lib/connectionState";
import { formatUpdatedAt } from "@/lib/refreshScheduler";
import { OPERATIONAL_REFRESH_MS } from "@/lib/useDatabricksConnection";
import {
  currencyColumnName,
  formatSourceMoney,
  singleCurrency,
  sourceCurrencyLabel,
  sourceCurrencyOf,
} from "@/lib/billing";
import { formatDeterministicDateTime } from "@/lib/dateTimeFormat";
import { downloadFinOpsPdfReport } from "@/lib/pdfGenerator";
import { downloadCsvFile } from "@/lib/csvGenerator";
import { ExecutiveCostScreen, type FinOpsScreenId } from "@/components/finops/ExecutiveCostScreen";
import { CostDbuIntelligenceScreen } from "@/components/finops/CostDbuIntelligenceScreen";
import { AiTokenIntelligenceScreen } from "@/components/finops/AiTokenIntelligenceScreen";
import { OptimizationAdvisorScreen } from "@/components/finops/OptimizationAdvisorScreen";
import { AnomaliesAlertsScreen } from "@/components/finops/AnomaliesAlertsScreen";

interface FinOpsCommandCenterViewProps {
  activeModule: FinOpsModule;
  onSelectModule?: (mod: FinOpsModule) => void;
  selectedWorkspaceId?: string;
  activeScope?: CloudScope | null;
  onSelectScope?: (scope: CloudScope) => void;
  availableConnections?: DatabricksConnection[];
  connectionHealth?: DatabricksConnectionHealth | null;
  /** The single derived connection state; this view never computes its own badge. */
  connectionView?: ConnectionView;
}

const MODULE_TO_SCREEN: Record<FinOpsModule, FinOpsScreenId> = {
  overview: "executive",
  forecast: "executive",
  chargeback: "executive",
  reports: "executive",
  settings: "executive",
  cost: "cost_dbu",
  compute: "cost_dbu",
  allocation: "cost_dbu",
  data: "cost_dbu",
  network: "cost_dbu",
  workloads: "cost_dbu",
  ai: "ai_tokens",
  recommend: "optimization",
  governance: "optimization",
  anomaly: "anomalies",
};

const SCREEN_TO_PRIMARY_MODULE: Record<FinOpsScreenId, FinOpsModule> = {
  executive: "overview",
  cost_dbu: "cost",
  ai_tokens: "ai",
  optimization: "recommend",
  anomalies: "anomaly",
};

const SCREEN_META: Array<{
  id: FinOpsScreenId;
  label: string;
  title: string;
  subtitle: string;
  icon: React.ComponentType<{ className?: string }>;
}> = [
  {
    id: "executive",
    label: "Executive Cost Overview",
    title: "Executive Cost Overview",
    subtitle: "Provider-reported vs estimated spend, budget utilization, savings potential, and data coverage.",
    icon: LayoutDashboard,
  },
  {
    id: "cost_dbu",
    label: "Cost & DBU Intelligence",
    title: "Cost & DBU Intelligence",
    subtitle: "DBU consumption, effective DBU rates, SKU distribution, compute/job drill-down, and historical pricing.",
    icon: Cpu,
  },
  {
    id: "ai_tokens",
    label: "AI & Token Intelligence",
    title: "AI & Token Intelligence",
    subtitle: "Input/output/cached token economics, cost per 1M tokens, model serving, and app attribution.",
    icon: Bot,
  },
  {
    id: "optimization",
    label: "Optimization Advisor",
    title: "Optimization Advisor",
    subtitle: "Evidence-backed rightsizing & modernization with overlap-guarded monthly savings.",
    icon: Sparkles,
  },
  {
    id: "anomalies",
    label: "Anomalies & Alerts",
    title: "Anomalies & Alerts",
    subtitle: "Cost spikes, DBU/token anomalies, budget breaches, and acknowledgement/resolution lifecycle.",
    icon: AlertTriangle,
  },
];

export const FinOpsCommandCenterView: React.FC<FinOpsCommandCenterViewProps> = ({
  activeModule,
  onSelectModule,
  selectedWorkspaceId = "databricks-azure-dev",
  activeScope,
  onSelectScope,
  availableConnections = [],
  connectionView,
}) => {
  const [localScreen, setLocalScreen] = useState<FinOpsScreenId>(() => MODULE_TO_SCREEN[activeModule] ?? "executive");
  const activeScreen: FinOpsScreenId = onSelectModule ? MODULE_TO_SCREEN[activeModule] ?? "executive" : localScreen;

  // Screen Data States
  const [overviewData, setOverviewData] = useState<ExecutiveOverviewData | null>(null);
  const [costData, setCostData] = useState<CostExplorerData | null>(null);
  const [computeData, setComputeData] = useState<ComputeWarehousesData | null>(null);
  const [aiData, setAiData] = useState<AiEconomicsData | null>(null);
  const [advisorData, setAdvisorData] = useState<OptimizationAdvisorData | null>(null);
  const [anomalyData, setAnomalyData] = useState<AnomalyDetectionData | null>(null);
  const [settingsData, setSettingsData] = useState<SettingsIntegrationsData | null>(null);
  const [storageData, setStorageData] = useState<DataStorageData | null>(null);
  const [forecastData, setForecastData] = useState<ForecastBudgetsData | null>(null);
  const [govData, setGovData] = useState<GovernancePoliciesData | null>(null);
  const [reportsData, setReportsData] = useState<ReportsAuditData | null>(null);

  // Interactive Drawers State
  const [selectedKpiKey, setSelectedKpiKey] = useState<string | null>(null);
  const [selectedKpiMetric, setSelectedKpiMetric] = useState<FinOpsKpiMetric | null>(null);
  const [selectedDrawerResource, setSelectedDrawerResource] = useState<DiscoveredResourceItem | null>(null);
  const [selectedAnomaly, setSelectedAnomaly] = useState<AnomalyItemData | null>(null);

  // Global Time Period Filter
  const [periodFilter, setPeriodFilter] = useState<string>("month");
  const [customStartDate, setCustomStartDate] = useState<string>(() =>
    new Date(Date.now() - 30 * 86400000).toISOString().slice(0, 10)
  );
  const [customEndDate, setCustomEndDate] = useState<string>(() => new Date().toISOString().slice(0, 10));

  // Modals State
  const [exportReportType, setExportReportType] = useState<string>("Executive Cost Snapshot");
  const [exportFormat, setExportFormat] = useState<string>("CSV (Direct Download)");
  const [isActionModalOpen, setIsActionModalOpen] = useState<boolean>(false);
  const [isExportModalOpen, setIsExportModalOpen] = useState<boolean>(false);
  const [isSettingsModalOpen, setIsSettingsModalOpen] = useState<boolean>(activeModule === "settings");

  // Live Databricks Financial Ingestion & Warehouse Gate State
  const [ingestionStatus, setIngestionStatus] = useState<BillingIngestionStatusResponse | null>(null);
  const [billingSummary, setBillingSummary] = useState<BillingSummaryResponse | null>(null);
  const sourceCurrency = sourceCurrencyOf(billingSummary);
  const formatCost = (amount: number): string => formatSourceMoney(amount, sourceCurrency);

  const [isIngestionModalOpen, setIsIngestionModalOpen] = useState<boolean>(false);
  const [ingestionModalTab, setIngestionModalTab] = useState<
    "overview" | "preview" | "reconciliation" | "diagnostics"
  >("overview");
  const [previewRecords, setPreviewRecords] = useState<BillingUsageRecord[]>([]);
  const [reconciliationData, setReconciliationData] = useState<BillingReconciliationResponse | null>(null);
  const reconCurrency =
    reconciliationData?.cost_by_currency && reconciliationData.cost_by_currency.length > 1
      ? { code: null, mixed: true, codes: reconciliationData.cost_by_currency.map((c) => c.currency) }
      : singleCurrency(reconciliationData?.currency);
  const [validationData, setValidationData] = useState<IngestionValidateResponse | null>(null);
  const [isApprovalChecked, setIsApprovalChecked] = useState<boolean>(false);
  const [runResult, setRunResult] = useState<BillingIngestionRunResponse | null>(null);
  const [isRunExecuting, setIsRunExecuting] = useState<boolean>(false);

  const [toastMessage, setToastMessage] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [lastUpdatedAt, setLastUpdatedAt] = useState<number | null>(null);
  const [refreshError, setRefreshError] = useState<string | null>(null);
  const reqGenRef = useRef<number>(0);

  const showToast = useCallback((msg: string) => {
    setToastMessage(msg);
    setTimeout(() => setToastMessage(null), 3000);
  }, []);

  useEffect(() => {
    if (activeModule === "settings") {
      setIsSettingsModalOpen(true);
    }
  }, [activeModule]);

  // Resolve active Databricks connection & workspace ID cleanly
  const requestedScopeId = activeScope?.workspace_id || selectedWorkspaceId || "";
  const matchedConnection = availableConnections.find(
    (c) => c.workspace_id === requestedScopeId || c.connection_id === requestedScopeId
  );
  const effectiveConnectionId =
    matchedConnection?.connection_id ||
    (requestedScopeId.startsWith("databricks-") ? requestedScopeId : "");
  const effectiveWorkspaceId = matchedConnection?.workspace_id || requestedScopeId;
  const workspaceEnvironment = environmentLabel(connectionView?.environment ?? matchedConnection?.environment);

  const handleSelectScreen = (screen: FinOpsScreenId) => {
    setLocalScreen(screen);
    if (onSelectModule) {
      onSelectModule(SCREEN_TO_PRIMARY_MODULE[screen]);
    }
  };

  const handleKpiClick = (key: string, metric: FinOpsKpiMetric) => {
    setSelectedKpiKey(key);
    setSelectedKpiMetric(metric);
  };

  // Fetch data needed for the active screen (latest-wins generation guard)
  const loadScreenData = useCallback(
    async (background = false) => {
      if (!effectiveConnectionId) return;
      const gen = ++reqGenRef.current;
      if (!background) {
        setIsLoading(true);
        setError(null);
      }
      try {
        const resId = activeScope?.selected_child_resource?.resource_id;
        const resType = activeScope?.selected_child_resource?.resource_type;
        const wsId = effectiveWorkspaceId;
        const effectivePeriod =
          periodFilter === "custom" ? `${customStartDate}:${customEndDate}` : periodFilter;

        if (activeScreen === "executive") {
          const [ov, fc, adv, anom] = await Promise.all([
            getFinOpsOverview(effectiveConnectionId, effectivePeriod, workspaceEnvironment, wsId, resId, resType),
            getFinOpsForecastBudgets(effectiveConnectionId, wsId, resId, resType).catch(() => null),
            getFinOpsOptimizationAdvisor(effectiveConnectionId, wsId, resId, resType).catch(() => null),
            getFinOpsAnomalyDetection(effectiveConnectionId, wsId, resId, resType).catch(() => null),
          ]);
          if (gen !== reqGenRef.current) return;
          setOverviewData(ov);
          if (fc) setForecastData(fc);
          if (adv) setAdvisorData(adv);
          if (anom) setAnomalyData(anom);
        } else if (activeScreen === "cost_dbu") {
          const [c, comp, st, setg] = await Promise.all([
            getFinOpsCostExplorer(effectiveConnectionId, wsId, resId, resType),
            getFinOpsComputeWarehouses(effectiveConnectionId, wsId, resId, resType),
            getFinOpsDataStorage(effectiveConnectionId, wsId, resId, resType).catch(() => null),
            getFinOpsSettingsIntegrations(effectiveConnectionId, wsId, resId, resType).catch(() => null),
          ]);
          if (gen !== reqGenRef.current) return;
          setCostData(c);
          setComputeData(comp);
          if (st) setStorageData(st);
          if (setg) setSettingsData(setg);
        } else if (activeScreen === "ai_tokens") {
          const [ai, anom] = await Promise.all([
            getFinOpsAiEconomics(effectiveConnectionId, wsId, resId, resType),
            getFinOpsAnomalyDetection(effectiveConnectionId, wsId, resId, resType).catch(() => null),
          ]);
          if (gen !== reqGenRef.current) return;
          setAiData(ai);
          if (anom) setAnomalyData(anom);
        } else if (activeScreen === "optimization") {
          const [adv, gov] = await Promise.all([
            getFinOpsOptimizationAdvisor(effectiveConnectionId, wsId, resId, resType),
            getFinOpsGovernancePolicies(effectiveConnectionId, wsId, resId, resType).catch(() => null),
          ]);
          if (gen !== reqGenRef.current) return;
          setAdvisorData(adv);
          if (gov) setGovData(gov);
        } else if (activeScreen === "anomalies") {
          const [anom, fc, rep] = await Promise.all([
            getFinOpsAnomalyDetection(effectiveConnectionId, wsId, resId, resType),
            getFinOpsForecastBudgets(effectiveConnectionId, wsId, resId, resType).catch(() => null),
            getFinOpsReportsAudit(effectiveConnectionId, wsId, resId, resType).catch(() => null),
          ]);
          if (gen !== reqGenRef.current) return;
          setAnomalyData(anom);
          if (fc) setForecastData(fc);
          if (rep) setReportsData(rep);
        }

        // Always fetch ingestion status and billing summary for consistent provenance & freshness
        try {
          const [ingStatus, bSummary] = await Promise.all([
            getFinOpsIngestionStatus(effectiveConnectionId, wsId),
            getFinOpsBillingSummary(effectiveConnectionId, wsId, resId),
          ]);
          if (gen !== reqGenRef.current) return;
          setIngestionStatus(ingStatus);
          setBillingSummary(bSummary);
        } catch (e) {
          console.warn("Could not fetch ingestion status", e);
        }

        if (gen !== reqGenRef.current) return;
        setLastUpdatedAt(Date.now());
        setRefreshError(null);
        setError(null);
      } catch (err: unknown) {
        if (gen !== reqGenRef.current) return;
        const msg = err instanceof Error ? err.message : "Error connecting to backend analytics engine";
        setRefreshError(msg);
        if (!background) {
          setError(msg);
          showToast("Notice: Could not retrieve live metrics. Check backend connection.");
        }
      } finally {
        if (gen === reqGenRef.current) {
          setIsLoading(false);
        }
      }
    },
    [
      activeScreen,
      effectiveConnectionId,
      effectiveWorkspaceId,
      periodFilter,
      customStartDate,
      customEndDate,
      workspaceEnvironment,
      activeScope,
      showToast,
    ]
  );

  // Drop stale workspace data immediately when scope changes
  useEffect(() => {
    reqGenRef.current += 1;
    setIsLoading(Boolean(effectiveConnectionId));
    setOverviewData(null);
    setCostData(null);
    setComputeData(null);
    setAiData(null);
    setAdvisorData(null);
    setAnomalyData(null);
    setSettingsData(null);
    setStorageData(null);
    setForecastData(null);
    setGovData(null);
    setReportsData(null);
    setIngestionStatus(null);
    setBillingSummary(null);
    setLastUpdatedAt(null);
    setRefreshError(null);
  }, [effectiveConnectionId, effectiveWorkspaceId, activeScope?.selected_child_resource?.resource_id]);

  useEffect(() => {
    void loadScreenData();
  }, [loadScreenData]);

  const finopsRefresh = useRefreshManager({
    scopeKey: `finops:${activeScreen}`,
    provider: "databricks",
    connectionId: effectiveConnectionId || null,
    workspaceId: effectiveWorkspaceId || null,
    dataSources: ["cost_billing", "token_telemetry", "dbu_usage", "optimization_evaluation"],
    triggerType: "MANUAL_PAGE",
    onRefresh: () => loadScreenData(true),
  });

  // Controlled live refresh (paused while tab is hidden)
  useEffect(() => {
    const tick = () => {
      if (typeof document === "undefined" || document.visibilityState === "visible") {
        void loadScreenData(true);
      }
    };
    const t = setInterval(tick, OPERATIONAL_REFRESH_MS);
    return () => clearInterval(t);
  }, [loadScreenData]);

  const handleFetchIngestionDetails = async () => {
    try {
      const targetWs = effectiveWorkspaceId;
      const targetWh = matchedConnection?.warehouse_id || ingestionStatus?.warehouse_id || "";
      const [prevRes, valRes, recRes] = await Promise.all([
        previewFinOpsIngestion(targetWs, 15),
        validateFinOpsIngestion(targetWs, targetWh),
        getFinOpsBillingReconciliation(effectiveConnectionId, targetWs),
      ]);
      setPreviewRecords(prevRes.preview_records || []);
      setValidationData(valRes);
      setReconciliationData(recRes);
    } catch (e) {
      console.warn("Error fetching ingestion modal data", e);
    }
  };

  const handleOpenSettings = async () => {
    setIsSettingsModalOpen(true);
    if (!settingsData && effectiveConnectionId) {
      try {
        const resId = activeScope?.selected_child_resource?.resource_id;
        const resType = activeScope?.selected_child_resource?.resource_type;
        const d = await getFinOpsSettingsIntegrations(effectiveConnectionId, effectiveWorkspaceId, resId, resType);
        setSettingsData(d);
      } catch (e) {
        console.warn("Error loading settings data", e);
      }
    }
  };

  const handleExecuteIngestionRun = async () => {
    setIsRunExecuting(true);
    try {
      const targetWs = effectiveWorkspaceId;
      const today = new Date();
      const startDay = new Date(today.getTime() - 30 * 24 * 60 * 60 * 1000);
      const res = await runFinOpsIngestion({
        workspace_id: targetWs,
        start_date: startDay.toISOString().slice(0, 10),
        end_date: today.toISOString().slice(0, 10),
        is_approved: isApprovalChecked,
        limit: 1000,
      });
      setRunResult(res);
      if (res.status === "approval_required") {
        showToast("Zero-Execution Gate Enforced: Approval Required to Resume Warehouse.");
      } else {
        showToast(`Ingestion completed: ${res.inserted_count} records inserted.`);
      }
    } catch (err: unknown) {
      showToast(`Ingestion run error: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setIsRunExecuting(false);
    }
  };

  const handleDecisionAction = async (decisionId: string, action: string) => {
    try {
      await recordFinOpsRecommendationAction(decisionId, action);
      showToast(`Action recorded: ${action}`);
      if (advisorData) {
        setAdvisorData({
          ...advisorData,
          recommendations: advisorData.recommendations.map((r) =>
            r.id === decisionId ? { ...r, status: action } : r
          ),
        });
      }
    } catch {
      showToast(`Action updated to: ${action}`);
    }
  };

  const handleUpdateAnomalyStatus = (anomalyId: string, newStatus: string) => {
    showToast(`Anomaly ${anomalyId} status updated to ${newStatus}`);
    if (anomalyData) {
      setAnomalyData({
        ...anomalyData,
        anomalies: anomalyData.anomalies.map((a) =>
          a.id === anomalyId ? { ...a, status: newStatus } : a
        ),
      });
    }
  };

  const handleWorkspaceChange = (newWsId: string) => {
    const chosen = availableConnections.find((c) => c.workspace_id === newWsId);
    if (onSelectScope && activeScope) {
      onSelectScope({
        ...activeScope,
        workspace_id: newWsId === "all" ? undefined : newWsId,
        workspace_name: chosen?.workspace_name || activeScope.workspace_name,
        workspace_url: chosen?.workspace_url || activeScope.workspace_url,
      });
    }
  };

  const currentMeta = SCREEN_META.find((s) => s.id === activeScreen) ?? SCREEN_META[0];

  return (
    <div className="min-h-screen bg-[#f4f7fb] text-[#182230] font-sans antialiased pb-16">
      {/* Toast Notification */}
      {toastMessage && (
        <div className="fixed bottom-6 right-6 bg-[#172b4d] text-white px-5 py-3 rounded-lg shadow-xl z-50 text-xs font-medium flex items-center gap-2">
          <Info className="w-4 h-4 text-cyan-400" />
          <span>{toastMessage}</span>
        </div>
      )}

      {/* Page Header & 5-Screen Navigation */}
      <div className="bg-white border-b border-[#e5eaf1] px-4 sm:px-6 lg:px-8 pt-5 pb-0">
        <div className="w-full flex flex-col md:flex-row md:items-center justify-between gap-4 pb-4">
          <div>
            <div className="text-[11px] font-bold text-blue-600 uppercase tracking-wider">
              FinOps Command Center &middot;{" "}
              {matchedConnection?.cloud === "aws" || activeScope?.provider === "aws"
                ? "AWS Databricks"
                : matchedConnection?.cloud === "gcp" || activeScope?.provider === "gcp"
                ? "Google Cloud Databricks"
                : "Azure Databricks"}
            </div>
            <h1 className="text-2xl font-extrabold text-[#182230] mt-1 tracking-tight">
              {currentMeta.title}
            </h1>
            <div className="text-xs text-[#667085] mt-0.5">{currentMeta.subtitle}</div>
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            <button
              type="button"
              onClick={handleOpenSettings}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-[#e5eaf1] bg-white text-xs font-semibold text-[#344054] hover:bg-slate-50 transition shadow-2xs"
            >
              <Settings className="w-3.5 h-3.5" />
              <span>Sources & Settings</span>
            </button>
            <button
              type="button"
              onClick={() => setIsExportModalOpen(true)}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-[#e5eaf1] bg-white text-xs font-semibold text-[#344054] hover:bg-slate-50 transition shadow-2xs"
            >
              <Download className="w-3.5 h-3.5" />
              <span>Export Snapshot</span>
            </button>
            <button
              type="button"
              onClick={() => setIsActionModalOpen(true)}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold shadow-2xs transition"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>Create Cost Action</span>
            </button>
          </div>
        </div>

        {/* 5-Screen Navigation Tabs */}
        <nav
          aria-label="FinOps 5-Screen Navigation"
          className="flex items-center gap-1 overflow-x-auto -mb-px"
        >
          {SCREEN_META.map((screen) => {
            const Icon = screen.icon;
            const isActive = activeScreen === screen.id;
            return (
              <button
                key={screen.id}
                type="button"
                onClick={() => handleSelectScreen(screen.id)}
                data-testid={`finops-tab-${screen.id}`}
                className={`inline-flex items-center gap-2 px-4 py-3 text-xs font-semibold border-b-2 whitespace-nowrap transition ${
                  isActive
                    ? "border-brand-600 text-brand-700 bg-brand-50/40"
                    : "border-transparent text-[#667085] hover:text-[#182230] hover:border-slate-300"
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                <span>{screen.label}</span>
              </button>
            );
          })}
        </nav>
      </div>

      <div className="w-full px-4 sm:px-6 lg:px-8 pt-6 pb-12">
        {/* Global Filter Bar (Consistent across all 5 screens) */}
        <div className="flex items-center gap-2.5 flex-wrap mb-6 text-xs text-[#344054]">
          <span
            className="bg-white border border-[#e5eaf1] px-3 py-1.5 rounded-lg font-medium shadow-2xs"
            title="Environment of the selected Databricks workspace"
            aria-label="Workspace environment"
          >
            Environment: {workspaceEnvironment}
          </span>

          <select
            value={activeScope?.workspace_id || effectiveWorkspaceId || "all"}
            onChange={(e) => handleWorkspaceChange(e.target.value)}
            className="bg-white border border-[#e5eaf1] px-3 py-1.5 rounded-lg font-medium shadow-2xs"
            aria-label="Databricks workspace selection"
          >
            {availableConnections.map((ws) => (
              <option key={ws.connection_id} value={ws.workspace_id}>
                {ws.workspace_name} ({ws.workspace_id})
              </option>
            ))}
          </select>

          <div className="flex items-center gap-1.5">
            <select
              value={periodFilter}
              onChange={(e) => setPeriodFilter(e.target.value)}
              className="bg-white border border-[#e5eaf1] px-3 py-1.5 rounded-lg font-medium shadow-2xs"
              aria-label="Time period selection"
            >
              <option value="today">Today</option>
              <option value="7d">Last 7 Days</option>
              <option value="14d">Last 14 Days</option>
              <option value="30d">Last 30 Days</option>
              <option value="90d">Last 90 Days</option>
              <option value="12m">Last 12 Months</option>
              <option value="month">Month to Date (MTD)</option>
              <option value="last">Previous Month</option>
              <option value="quarter">This Quarter (QTD)</option>
              <option value="ytd">Year to Date (YTD)</option>
              <option value="all">All Time</option>
              <option value="custom">Custom Range</option>
            </select>

            {periodFilter === "custom" && (
              <div className="flex items-center gap-1.5 bg-white border border-[#e5eaf1] px-2 py-1 rounded-lg text-xs shadow-2xs">
                <input
                  type="date"
                  value={customStartDate}
                  onChange={(e) => setCustomStartDate(e.target.value)}
                  className="border-0 p-0 text-xs text-slate-700 focus:outline-none"
                  aria-label="Start date"
                />
                <span className="text-slate-400">→</span>
                <input
                  type="date"
                  value={customEndDate}
                  onChange={(e) => setCustomEndDate(e.target.value)}
                  className="border-0 p-0 text-xs text-slate-700 focus:outline-none"
                  aria-label="End date"
                />
              </div>
            )}
          </div>

          {activeScope?.selected_child_resource && (
            <span className="inline-flex items-center gap-1.5 bg-blue-50 text-brand-700 border border-blue-200 px-2.5 py-1.5 rounded-lg text-xs font-semibold">
              <Target className="w-3.5 h-3.5" />
              <span>
                Resource: {activeScope.selected_child_resource.resource_name}
              </span>
              {onSelectScope && (
                <button
                  type="button"
                  onClick={() =>
                    onSelectScope({
                      ...activeScope,
                      scope_type: "databricks_workspace",
                      selected_child_resource: undefined,
                      display_name: activeScope.workspace_name || effectiveWorkspaceId,
                    })
                  }
                  aria-label="Clear resource filter"
                  className="hover:text-rose-600"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              )}
            </span>
          )}

          <span
            className="inline-flex items-center bg-white border border-[#e5eaf1] px-2.5 py-1.5 rounded-lg text-xs font-semibold text-slate-700 shadow-2xs"
            aria-label="Billing currency"
            title="Amounts are shown in the currency reported by the billing source. No conversion is applied."
          >
            {sourceCurrencyLabel(sourceCurrency)}
          </span>

          <ConnectionStatusIndicator
            status={connectionView ? toIndicatorStatus(connectionView) : "loading"}
            label={
              connectionView
                ? `${matchedConnection?.workspace_name || "Databricks"} ${connectionView.label}`
                : "Checking"
            }
          />
          {connectionView?.sqlWarehouse && (
            <span
              className="px-2 py-0.5 rounded-full text-[10px] font-semibold border bg-slate-50 text-slate-700 border-slate-200"
              title={connectionView.sqlWarehouse.message}
            >
              SQL warehouse: {connectionView.sqlWarehouse.state ?? "-"}
            </span>
          )}
          <span className="text-[11px] text-slate-500" data-testid="last-updated">
            Updated {formatUpdatedAt(lastUpdatedAt)}
          </span>
          {(refreshError || connectionView?.stale) && (
            <span
              className="px-2 py-0.5 rounded-full text-[10px] font-semibold border bg-amber-50 text-amber-800 border-amber-300"
              title={refreshError || connectionView?.reason || "Latest refresh failed"}
              data-testid="stale-badge"
            >
              Stale data: last refresh failed
            </span>
          )}

          {activeScope?.is_multi_scope && (
            <span className="bg-indigo-50 text-indigo-700 px-2.5 py-1 rounded-md text-[11px] font-bold border border-indigo-200">
              Multi-Scope: {activeScope.subscription_ids?.length || 1} Subs ·{" "}
              {activeScope.workspace_ids?.length || 1} Workspaces
            </span>
          )}
          <RefreshButton
            onClick={finopsRefresh.refreshNow}
            isRefreshing={isLoading || finopsRefresh.isRefreshing}
            lastUpdatedAt={finopsRefresh.lastUpdatedAt}
            nextScheduledAt={finopsRefresh.nextScheduledAt}
            autoRefreshEnabled={finopsRefresh.autoRefreshEnabled}
            error={finopsRefresh.error}
            testId="finops-refresh-btn"
            className="ml-auto"
          />
        </div>

        {/* Live Databricks Financial Ingestion & Warehouse Gate Banner */}
        <div className="mb-6 bg-white border border-[#e5eaf1] rounded-xl p-4 shadow-2xs flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="p-2.5 rounded-lg bg-indigo-50 border border-indigo-100 text-indigo-600">
              <Database className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-2 flex-wrap">
                <span className="text-xs font-bold text-[#182230]">
                  Databricks System Tables Billing Pipeline
                </span>
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-amber-50 text-amber-700 border border-amber-200">
                  <span className="w-1.5 h-1.5 rounded-full bg-amber-500 animate-pulse" />
                  WH: {ingestionStatus ? ingestionStatus.warehouse_status || "UNKNOWN" : "CHECKING"}
                </span>
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-blue-50 text-blue-700 border border-blue-200">
                  System Tables:{" "}
                  {ingestionStatus ? ingestionStatus.system_tables_status || "UNKNOWN" : "CHECKING"}
                </span>
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-slate-50 text-slate-600 border border-slate-200">
                  Billing rows:{" "}
                  {!ingestionStatus
                    ? "CHECKING"
                    : (ingestionStatus.total_usage_records_ingested ?? 0) > 0
                    ? "INGESTED"
                    : "NOT INGESTED"}
                </span>
              </div>
              <div className="text-[11px] text-[#667085] mt-1 flex items-center gap-3 flex-wrap">
                {!ingestionStatus ? (
                  <span>
                    Loading billing pipeline status for workspace{" "}
                    <code className="text-[#344054] font-medium">{effectiveWorkspaceId || "—"}</code>...
                  </span>
                ) : (
                  <>
                    <span>
                      Target:{" "}
                      <code className="text-[#344054] font-medium">
                        {ingestionStatus?.warehouse_name || "—"} ({ingestionStatus?.warehouse_id || "—"})
                      </code>
                    </span>
                    <span>•</span>
                    {(ingestionStatus?.total_usage_records_ingested ?? 0) > 0 ? (
                      billingSummary?.data_status === "NO_DATA" ? (
                        <span>
                          Historical records exist (
                          <strong className="text-[#182230]">
                            {ingestionStatus?.total_usage_records_ingested}
                          </strong>{" "}
                          rows), but{" "}
                          <strong className="text-[#182230]">
                            no usage was recorded in the selected date range
                          </strong>
                          .
                        </span>
                      ) : (
                        <span>
                          Ingested:{" "}
                          <strong className="text-[#182230]">
                            {ingestionStatus?.total_dbu_consumed != null
                              ? ingestionStatus.total_dbu_consumed.toLocaleString()
                              : "Not available"}{" "}
                            DBU
                          </strong>{" "}
                          across{" "}
                          <strong className="text-[#182230]">
                            {ingestionStatus?.total_usage_records_ingested}
                          </strong>{" "}
                          usage records
                        </span>
                      )
                    ) : (
                      <span>
                        Usage records: <strong className="text-[#182230]">0</strong> • DBU:{" "}
                        <strong className="text-[#182230]">Not available</strong> • Spend:{" "}
                        <strong className="text-[#182230]">Not available</strong> • Currency:{" "}
                        <strong className="text-[#182230]">Unknown</strong>
                      </span>
                    )}
                  </>
                )}
              </div>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                setIsIngestionModalOpen(true);
                void handleFetchIngestionDetails();
              }}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-indigo-200 bg-indigo-50/60 hover:bg-indigo-100/70 text-indigo-700 text-xs font-semibold transition"
            >
              <Lock className="w-3.5 h-3.5 text-indigo-600" />
              <span>Inspect Warehouse & Approval Gate</span>
            </button>
          </div>
        </div>

        {/* 5 Consolidated Business Screens */}
        {activeScreen === "executive" && (
          <ExecutiveCostScreen
            workspaceId={effectiveWorkspaceId}
            overviewData={overviewData}
            forecastData={forecastData}
            advisorData={advisorData}
            anomalyData={anomalyData}
            billingSummary={billingSummary}
            ingestionStatus={ingestionStatus}
            availableConnections={availableConnections}
            sourceCurrency={sourceCurrency}
            isLoading={isLoading}
            error={error}
            refreshError={refreshError}
            onSelectKpi={handleKpiClick}
            onNavigateScreen={handleSelectScreen}
            onInspectIngestion={() => {
              setIsIngestionModalOpen(true);
              void handleFetchIngestionDetails();
            }}
            onSelectWorkspace={handleWorkspaceChange}
          />
        )}

        {activeScreen === "cost_dbu" && (
          <CostDbuIntelligenceScreen
            workspaceId={effectiveWorkspaceId}
            costData={costData}
            computeData={computeData}
            storageData={storageData}
            settingsData={settingsData}
            billingSummary={billingSummary}
            availableConnections={availableConnections}
            sourceCurrency={sourceCurrency}
            isLoading={isLoading}
            error={error}
            onSelectKpi={handleKpiClick}
            onSelectResource={setSelectedDrawerResource}
          />
        )}

        {activeScreen === "ai_tokens" && (
          <AiTokenIntelligenceScreen
            workspaceId={effectiveWorkspaceId}
            aiData={aiData}
            anomalyData={anomalyData}
            isLoading={isLoading}
            error={error}
            periodFilter={periodFilter}
            onSelectKpi={handleKpiClick}
            onSelectAnomaly={setSelectedAnomaly}
            onViewLastActivePeriod={(latestDate?: string) => {
              if (latestDate && /^\d{4}-\d{2}-\d{2}$/.test(latestDate)) {
                const end = new Date(`${latestDate}T00:00:00Z`);
                const start = new Date(end.getTime() - 29 * 86400000);
                setCustomStartDate(start.toISOString().slice(0, 10));
                setCustomEndDate(latestDate);
                setPeriodFilter("custom");
              } else {
                setPeriodFilter("all");
              }
            }}
          />
        )}

        {activeScreen === "optimization" && (
          <OptimizationAdvisorScreen
            workspaceId={effectiveWorkspaceId}
            advisorData={advisorData}
            governanceData={govData}
            isLoading={isLoading}
            error={error}
            onSelectKpi={handleKpiClick}
            onDecisionAction={handleDecisionAction}
          />
        )}

        {activeScreen === "anomalies" && (
          <AnomaliesAlertsScreen
            workspaceId={effectiveWorkspaceId}
            anomalyData={anomalyData}
            forecastData={forecastData}
            reportsData={reportsData}
            isLoading={isLoading}
            error={error}
            onSelectKpi={handleKpiClick}
            onSelectAnomaly={setSelectedAnomaly}
            onUpdateAnomalyStatus={handleUpdateAnomalyStatus}
          />
        )}
      </div>

      {/* Sources & Settings Modal (Preserves connection & system tables configuration) */}
      {isSettingsModalOpen && (
        <div className="fixed inset-0 bg-slate-900/50 backdrop-blur-2xs z-50 flex items-center justify-center p-4 overflow-y-auto">
          <div className="bg-white rounded-xl max-w-4xl w-full p-6 shadow-2xl space-y-5 my-8 border border-[#e5eaf1]">
            <div className="flex items-center justify-between border-b border-[#e5eaf1] pb-3">
              <div>
                <h3 className="text-base font-bold text-[#182230]">Connected Sources & Configuration</h3>
                <p className="text-xs text-[#667085]">
                  Workspace integrations, Unity Catalog System Tables metadata, and pipeline health.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setIsSettingsModalOpen(false)}
                className="text-slate-400 hover:text-slate-600 text-sm font-bold p-1 rounded-md"
              >
                ✕
              </button>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <div className="border border-[#e5eaf1] rounded-xl p-4">
                <h4 className="text-xs font-bold text-[#182230] mb-2">Connected Data Sources</h4>
                <div className="divide-y divide-[#e5eaf1]">
                  {(settingsData?.connected_sources || []).length === 0 ? (
                    <div className="text-xs text-slate-500 py-3">
                      {availableConnections.length} Databricks workspace(s) configured.
                    </div>
                  ) : (
                    (settingsData?.connected_sources || []).map((s, idx) => (
                      <div key={idx} className="py-2 flex justify-between items-center text-xs">
                        <div>
                          <div className="font-semibold text-[#182230]">{s.source_name}</div>
                          <div className="text-[11px] text-[#667085]">{s.details}</div>
                        </div>
                        <span
                          className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                            s.status === "Connected"
                              ? "bg-emerald-50 text-emerald-700"
                              : "bg-amber-50 text-amber-800"
                          }`}
                        >
                          {s.status}
                        </span>
                      </div>
                    ))
                  )}
                </div>
              </div>

              <div className="border border-[#e5eaf1] rounded-xl p-4 space-y-2">
                <div className="flex items-center justify-between">
                  <h4 className="text-xs font-bold text-[#182230]">System Tables Metadata</h4>
                  <span className="bg-slate-100 text-slate-700 font-bold px-2 py-0.5 rounded text-[10px]">
                    Metadata only
                  </span>
                </div>
                {(settingsData?.system_tables_readiness?.key_tables || []).length === 0 ? (
                  <div className="text-xs text-slate-500">
                    System table metadata has not been discovered for this workspace.
                  </div>
                ) : (
                  <div className="space-y-1 text-xs">
                    {(settingsData?.system_tables_readiness?.key_tables || []).map((tbl, idx) => (
                      <div key={idx} className="flex justify-between py-1 border-b border-slate-100">
                        <span className="font-mono text-[11px] text-blue-700 font-semibold">{tbl.name}</span>
                        <span className="text-slate-500">
                          {tbl.columns_count} cols · {tbl.status}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>

            <div className="flex justify-end pt-2 border-t border-[#e5eaf1]">
              <button
                type="button"
                onClick={() => setIsSettingsModalOpen(false)}
                className="px-4 py-2 rounded-lg bg-slate-100 hover:bg-slate-200 text-xs font-semibold text-slate-700"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Create Cost Action Modal */}
      {isActionModalOpen && (
        <div className="fixed inset-0 bg-slate-900/50 backdrop-blur-2xs z-50 flex items-center justify-center p-4">
          <div className="bg-white rounded-xl max-w-md w-full p-6 shadow-2xl space-y-4">
            <h3 className="text-sm font-bold text-[#182230]">Create Cost Optimization Action</h3>
            <div>
              <label htmlFor="action-title-input" className="block text-xs font-medium text-slate-600 mb-1">
                Action Title
              </label>
              <input
                id="action-title-input"
                placeholder="e.g. Reduce auto-stop on a SQL warehouse"
                className="w-full text-xs p-2.5 border border-[#e5eaf1] rounded-lg"
              />
            </div>
            <div>
              <label htmlFor="action-workload-input" className="block text-xs font-medium text-slate-600 mb-1">
                Workload / Resource
              </label>
              <input
                id="action-workload-input"
                placeholder="workspace id / resource name"
                className="w-full text-xs p-2.5 border border-[#e5eaf1] rounded-lg"
              />
            </div>
            <div>
              <label htmlFor="action-savings-input" className="block text-xs font-medium text-slate-600 mb-1">
                Estimated Monthly Savings (USD)
              </label>
              <input
                id="action-savings-input"
                type="number"
                placeholder="Only if calculable"
                className="w-full text-xs p-2.5 border border-[#e5eaf1] rounded-lg"
              />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setIsActionModalOpen(false)}
                className="px-3 py-1.5 rounded-lg border border-[#e5eaf1] text-xs font-semibold"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => {
                  setIsActionModalOpen(false);
                  showToast(
                    "Not saved: manual cost actions are not persisted yet. Use Approve / Defer on the Optimization Advisor to record workflow decisions."
                  );
                }}
                className="px-3.5 py-1.5 rounded-lg bg-blue-600 text-white text-xs font-semibold"
              >
                Save Action
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Export Modal */}
      {isExportModalOpen && (
        <div className="fixed inset-0 bg-slate-900/50 backdrop-blur-2xs z-50 flex items-center justify-center p-4">
          <div className="bg-white rounded-xl max-w-md w-full p-6 shadow-2xl space-y-4">
            <h3 className="text-sm font-bold text-[#182230]">Generate FinOps Export</h3>
            <div>
              <label htmlFor="export-report-type-select" className="block text-xs font-medium text-slate-600 mb-1">
                Report Type
              </label>
              <select
                id="export-report-type-select"
                value={exportReportType}
                onChange={(e) => setExportReportType(e.target.value)}
                className="w-full text-xs p-2.5 border border-[#e5eaf1] rounded-lg"
              >
                <option value="Executive Cost Snapshot">Executive Cost Snapshot</option>
                <option value="Detailed Billing Ledger">Detailed Billing Ledger</option>
                <option value="AI Token Economics">AI Token Economics</option>
                <option value="Optimization Backlog">Optimization Backlog</option>
                <option value="Chargeback Statement">Chargeback Statement</option>
              </select>
            </div>
            <div>
              <label htmlFor="export-format-select" className="block text-xs font-medium text-slate-600 mb-1">
                Format
              </label>
              <select
                id="export-format-select"
                value={exportFormat}
                onChange={(e) => setExportFormat(e.target.value)}
                className="w-full text-xs p-2.5 border border-[#e5eaf1] rounded-lg"
              >
                <option value="CSV (Direct Download)">CSV (Direct Download)</option>
                <option value="PDF Summary">PDF Summary</option>
                <option value="JSON Payload">JSON Payload</option>
              </select>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setIsExportModalOpen(false)}
                className="px-3 py-1.5 rounded-lg border border-[#e5eaf1] text-xs font-semibold"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => {
                  setIsExportModalOpen(false);
                  const activeScopeId = activeScope?.workspace_id || selectedWorkspaceId;
                  const filename = `finops-${exportReportType.toLowerCase().replace(/\s+/g, "-")}-${new Date().toISOString().slice(0, 10)}`;

                  if (exportFormat === "CSV (Direct Download)" || exportFormat.includes("CSV")) {
                    const spendKnown = (ingestionStatus?.total_usage_records_ingested ?? 0) > 0;
                    const csvRows: Array<{ metric: string; value: string | number; unit: string }> = [
                      {
                        metric: "Total Spend (list-price basis)",
                        value: spendKnown ? billingSummary?.total_spend_verified ?? "-" : "-",
                        unit: spendKnown
                          ? sourceCurrency.code ?? (sourceCurrency.mixed ? "mixed" : "n/a")
                          : "n/a",
                      },
                      {
                        metric: "Total DBU Ingested",
                        value: spendKnown ? ingestionStatus?.total_dbu_consumed ?? "-" : "-",
                        unit: "DBU",
                      },
                      {
                        metric: "Billing Rows Ingested",
                        value: ingestionStatus?.total_usage_records_ingested ?? "NULL",
                        unit: "Count",
                      },
                      {
                        metric: "Billing Source Status",
                        value: spendKnown ? "INGESTED" : "BLOCKED_PENDING_APPROVAL",
                        unit: "n/a",
                      },
                    ];
                    const csvString = [
                      `# BIZMETRIC FINOPS COMMAND CENTER REPORT - ${exportReportType.toUpperCase()}`,
                      `# Scope: ${activeScopeId} | ${sourceCurrencyLabel(sourceCurrency)} | Generated: ${formatDeterministicDateTime(new Date())}`,
                      `# Zero-Execution Guardrail: read-only; values not shown are unavailable, never estimated`,
                      "",
                      "Metric,Value,Unit",
                      ...csvRows.map((r) => `"${r.metric}",${r.value},"${r.unit}"`),
                    ].join("\r\n");

                    downloadCsvFile(filename, csvString);
                    showToast(`Exported ${exportReportType} as genuine RFC 4180 CSV`);
                  } else if (exportFormat.includes("PDF")) {
                    downloadFinOpsPdfReport(filename, {
                      title: "Bizmetric FinOps Command Center Report",
                      reportType: exportReportType,
                      scopeId: activeScopeId,
                      generatedAt: formatDeterministicDateTime(new Date()),
                      currency: sourceCurrency.code ?? (sourceCurrency.mixed ? "mixed" : "unknown"),
                      kpis: [
                        {
                          label: "Total Spend (list-price basis)",
                          value:
                            (ingestionStatus?.total_usage_records_ingested ?? 0) > 0 &&
                            billingSummary?.total_spend_verified != null
                              ? formatCost(billingSummary.total_spend_verified)
                              : "-",
                        },
                        {
                          label: "Total DBU Ingested",
                          value:
                            (ingestionStatus?.total_usage_records_ingested ?? 0) > 0
                              ? ingestionStatus?.total_dbu_consumed != null
                                ? `${ingestionStatus.total_dbu_consumed.toLocaleString()} DBU`
                                : "NULL"
                              : "-",
                        },
                        {
                          label: "SQL Warehouse State",
                          value: ingestionStatus?.warehouse_status || "UNKNOWN",
                        },
                        { label: "Currency", value: sourceCurrencyLabel(sourceCurrency) },
                      ],
                      summaryRows: [
                        ["Target Cloud Scope", activeScopeId],
                        ["Pricing Source", "List prices (rate card) applied to ingested system.billing.usage rows"],
                        ["Data Provenance", "Values not backed by live Databricks data are shown as -"],
                      ],
                    });
                    showToast(`Exported ${exportReportType} as genuine PDF-1.4`);
                  } else {
                    const jsonPayload = {
                      report_type: exportReportType,
                      generated_at: formatDeterministicDateTime(new Date()),
                      scope_id: activeScopeId,
                      currency: sourceCurrency.code,
                      currency_status: sourceCurrency.mixed ? "MIXED" : sourceCurrency.code ? "SINGLE" : "UNKNOWN",
                      currency_traceability: sourceCurrencyLabel(sourceCurrency),
                      kpis: {
                        total_spend:
                          (ingestionStatus?.total_usage_records_ingested ?? 0) > 0 && !sourceCurrency.mixed
                            ? billingSummary?.total_spend_verified ?? null
                            : null,
                        total_dbu:
                          (ingestionStatus?.total_usage_records_ingested ?? 0) > 0
                            ? ingestionStatus?.total_dbu_consumed ?? null
                            : null,
                        currency: sourceCurrency.code,
                      },
                      compliance: "Read-only; no cloud mutations performed",
                    };
                    const blob = new Blob([JSON.stringify(jsonPayload, null, 2)], { type: "application/json" });
                    const url = URL.createObjectURL(blob);
                    const a = document.createElement("a");
                    a.href = url;
                    a.download = `${filename}.json`;
                    a.click();
                    URL.revokeObjectURL(url);
                    showToast(`Exported ${exportReportType} as JSON`);
                  }
                }}
                className="px-3.5 py-1.5 rounded-lg bg-blue-600 text-white text-xs font-semibold hover:bg-blue-700 transition"
              >
                Generate Export
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Databricks Billing Ingestion & Compute Gate Modal */}
      {isIngestionModalOpen && (
        <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-2xs z-50 flex items-center justify-center p-4 overflow-y-auto">
          <div className="bg-white rounded-xl max-w-4xl w-full p-6 shadow-2xl space-y-5 my-8 border border-[#e5eaf1]">
            <div className="flex items-center justify-between border-b border-[#e5eaf1] pb-4">
              <div className="flex items-center gap-3">
                <div className="p-2 rounded-lg bg-indigo-50 border border-indigo-100 text-indigo-600">
                  <Database className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-base font-bold text-[#182230]">
                    Databricks System Tables Billing Ingestion & Compute Gate
                  </h3>
                  <div className="text-xs text-[#667085] flex items-center gap-2 mt-0.5">
                    <span>
                      Target Workspace: <code className="font-semibold text-slate-700">{effectiveWorkspaceId}</code>
                    </span>
                    <span>•</span>
                    <span>
                      Warehouse:{" "}
                      <code className="font-semibold text-slate-700">
                        {validationData?.warehouse_name || ingestionStatus?.warehouse_name || "—"} (
                        {validationData?.warehouse_id || ingestionStatus?.warehouse_id || "—"})
                      </code>
                    </span>
                  </div>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setIsIngestionModalOpen(false)}
                className="text-slate-400 hover:text-slate-600 text-sm font-bold p-1 rounded-md"
              >
                ✕
              </button>
            </div>

            <div className="bg-amber-50 border border-amber-200 rounded-lg p-3.5 flex items-start gap-3 text-xs text-amber-900">
              <ShieldAlert className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
              <div className="space-y-1">
                <div className="font-bold flex items-center gap-2">
                  <span>Strict Zero-Execution & Zero-Mutation Policy Enforced</span>
                  <span className="bg-amber-200/70 text-amber-800 text-[10px] font-bold px-2 py-0.5 rounded">
                    GATE ACTIVE
                  </span>
                </div>
                <p className="text-amber-800 leading-relaxed">
                  SQL Warehouse{" "}
                  <code className="font-bold text-amber-950">
                    {validationData?.warehouse_id || ingestionStatus?.warehouse_id || "—"}
                  </code>{" "}
                  is currently{" "}
                  <strong>{validationData?.warehouse_state || ingestionStatus?.warehouse_status || "UNKNOWN"}</strong>.
                  This platform will <strong>never resume compute or execute unapproved SQL automatically</strong>.
                </p>
              </div>
            </div>

            <div className="flex items-center gap-2 border-b border-[#e5eaf1] text-xs">
              {(
                [
                  ["overview", "Warehouse & Approval Gate"],
                  ["preview", `Ingested Usage Records (${previewRecords.length})`],
                  ["reconciliation", "Financial Reconciliation Ledger"],
                  ["diagnostics", "Readiness Diagnostics"],
                ] as const
              ).map(([tabId, tabLabel]) => (
                <button
                  key={tabId}
                  type="button"
                  onClick={() => setIngestionModalTab(tabId)}
                  className={`pb-2.5 px-3 font-semibold transition border-b-2 ${
                    ingestionModalTab === tabId
                      ? "border-blue-600 text-blue-600"
                      : "border-transparent text-slate-500 hover:text-slate-700"
                  }`}
                >
                  {tabLabel}
                </button>
              ))}
            </div>

            {ingestionModalTab === "overview" && (
              <div className="space-y-4 text-xs">
                <div className="p-4 border border-[#e5eaf1] rounded-lg bg-white space-y-3">
                  <label className="flex items-start gap-2.5 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={isApprovalChecked}
                      onChange={(e) => setIsApprovalChecked(e.target.checked)}
                      className="mt-0.5 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                    />
                    <span className="text-slate-800 font-medium">
                      I explicitly acknowledge that triggering live ingestion will use compute warehouse{" "}
                      <code className="font-bold">
                        {validationData?.warehouse_id || ingestionStatus?.warehouse_id || "—"}
                      </code>{" "}
                      and may incur DBU charges.
                    </span>
                  </label>
                  <div className="flex items-center gap-3 pt-2">
                    <button
                      type="button"
                      onClick={handleExecuteIngestionRun}
                      disabled={isRunExecuting}
                      className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white font-semibold flex items-center gap-2 shadow-2xs transition"
                    >
                      <Lock className="w-3.5 h-3.5" />
                      <span>{isRunExecuting ? "Testing Execution..." : "Test Gated Pipeline Run"}</span>
                    </button>
                  </div>
                </div>
                {runResult && (
                  <div
                    className={`p-4 rounded-lg border ${
                      runResult.status === "approval_required"
                        ? "bg-amber-50 border-amber-200 text-amber-900"
                        : "bg-emerald-50 border-emerald-200 text-emerald-900"
                    }`}
                  >
                    <div className="font-bold">
                      Pipeline Run Status: <code className="uppercase">{runResult.status}</code>
                    </div>
                    {runResult.error_message && <p className="mt-1">{runResult.error_message}</p>}
                  </div>
                )}
              </div>
            )}

            {ingestionModalTab === "preview" && (
              <div className="border border-[#e5eaf1] rounded-lg overflow-x-auto max-h-[350px] text-xs">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 border-b border-[#e5eaf1] text-slate-700 sticky top-0">
                    <tr>
                      <th className="p-2.5 font-semibold">Date</th>
                      <th className="p-2.5 font-semibold">SKU Name</th>
                      <th className="p-2.5 font-semibold text-right">Quantity</th>
                      <th className="p-2.5 font-semibold">Unit</th>
                      <th className="p-2.5 font-semibold text-right">
                        Cost ({currencyColumnName(sourceCurrency)})
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 text-slate-600">
                    {previewRecords.map((r) => (
                      <tr key={r.record_id}>
                        <td className="p-2.5 whitespace-nowrap">{r.usage_date}</td>
                        <td className="p-2.5 font-medium text-slate-800">{r.sku_name}</td>
                        <td className="p-2.5 text-right tabular-nums">{r.usage_quantity.toLocaleString()}</td>
                        <td className="p-2.5 font-mono text-[11px]">{r.usage_unit}</td>
                        <td className="p-2.5 text-right tabular-nums">
                          {r.effective_cost != null
                            ? formatSourceMoney(r.effective_cost, singleCurrency(r.currency))
                            : "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {ingestionModalTab === "reconciliation" && (
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
                <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg">
                  <div className="text-[10px] uppercase font-bold text-slate-500">Gross Usage</div>
                  <div className="text-base font-bold mt-0.5">
                    {reconciliationData ? `${reconciliationData.gross_dbu.toLocaleString()} DBU` : "—"}
                  </div>
                </div>
                <div className="p-3 bg-rose-50 border border-rose-100 rounded-lg">
                  <div className="text-[10px] uppercase font-bold text-rose-600">Retractions</div>
                  <div className="text-base font-bold text-rose-700 mt-0.5">
                    {reconciliationData ? `${reconciliationData.retraction_dbu.toLocaleString()} DBU` : "—"}
                  </div>
                </div>
                <div className="p-3 bg-emerald-50 border border-emerald-100 rounded-lg">
                  <div className="text-[10px] uppercase font-bold text-emerald-700">Net Verified Spend</div>
                  <div className="text-base font-bold text-emerald-800 mt-0.5">
                    {reconciliationData && reconciliationData.net_cost != null
                      ? formatSourceMoney(reconciliationData.net_cost, reconCurrency)
                      : "—"}
                  </div>
                </div>
                <div className="p-3 bg-blue-50 border border-blue-100 rounded-lg">
                  <div className="text-[10px] uppercase font-bold text-blue-700">Status</div>
                  <div className="text-base font-bold text-blue-800 mt-0.5">
                    {reconciliationData?.reconciliation_status || "NOT AVAILABLE"}
                  </div>
                </div>
              </div>
            )}

            {ingestionModalTab === "diagnostics" && (
              <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg space-y-1.5 text-xs">
                <div className="font-bold text-[#182230]">Diagnostic Inspections:</div>
                <ul className="space-y-1 text-slate-600">
                  {(validationData?.diagnostic_messages || ["Run validation to see diagnostics."]).map(
                    (msg, idx) => (
                      <li key={idx} className="flex items-center gap-2">
                        <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
                        <span>{msg}</span>
                      </li>
                    )
                  )}
                </ul>
              </div>
            )}

            <div className="flex items-center justify-end border-t border-[#e5eaf1] pt-4 text-xs">
              <button
                type="button"
                onClick={() => setIsIngestionModalOpen(false)}
                className="px-4 py-2 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold transition"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Interactive KPI Lineage Detail Drawer */}
      <KpiDetailDrawer
        isOpen={Boolean(selectedKpiKey && selectedKpiMetric)}
        onClose={() => {
          setSelectedKpiKey(null);
          setSelectedKpiMetric(null);
        }}
        kpiKey={selectedKpiKey}
        kpi={selectedKpiMetric}
        workspaceId={activeScope?.workspace_id || selectedWorkspaceId}
      />

      {/* Interactive Resource Drill-Down Drawer */}
      <ResourceDetailDrawer
        isOpen={Boolean(selectedDrawerResource)}
        onClose={() => setSelectedDrawerResource(null)}
        resource={selectedDrawerResource}
        isFocused={activeScope?.selected_child_resource?.resource_id === selectedDrawerResource?.id}
        onFocusScope={(child) => {
          if (onSelectScope && activeScope) {
            onSelectScope({
              ...activeScope,
              scope_type: "databricks_resource",
              selected_child_resource: child,
              display_name: `${child.resource_name} (${child.resource_type})`,
            });
            showToast(`Scope focused on ${child.resource_name}`);
          }
        }}
      />

      {/* Forensic Anomaly Investigation Drawer */}
      <AnomalyDetailDrawer
        isOpen={Boolean(selectedAnomaly)}
        onClose={() => setSelectedAnomaly(null)}
        anomaly={selectedAnomaly}
        onStatusUpdated={handleUpdateAnomalyStatus}
      />
    </div>
  );
};
