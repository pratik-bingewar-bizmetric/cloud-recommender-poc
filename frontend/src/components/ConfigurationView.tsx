"use client";

import React, { useState, useMemo, useEffect } from "react";
import {
  AlertTriangle,
  Server,
  FolderTree,
  CheckCircle2,
  Layers,
  ExternalLink,
  Database,
  Cloud,
  ArrowRight,
  Sparkles,
} from "lucide-react";
import {
  CloudScope,
  DatabricksModuleId,
} from "@/types/navigation";
import { getCloudTerminology } from "@/lib/terminology";
import { CloudConnection, CloudProvider, DatabricksConnection } from "@/types";
import {
  AzureDiscoveryStatus,
  AzureResourceItem,
  getAwsResources,
  listAzureResourceGroups,
  listAzureResources,
  listAzureSubscriptions,
} from "@/lib/api";
import type { AwsDiscoveryResponse } from "@/types";
import { GlobalLoadingIndicator, GlobalLoadingState } from "./shared/GlobalLoadingIndicator";
import { CloudProviderIcon } from "./shared/CloudProviderIcon";
import { ResourceStatusIndicator, toResourceStatus } from "./shared/ResourceStatusIndicator";
import { DataAvailabilityIndicator } from "./shared/DataAvailabilityIndicator";
import { ConfigurationSummary } from "./ConfigurationSummary";
import { RefreshButton } from "@/components/shared/RefreshControls";
import { useRefreshManager } from "@/lib/refreshCoordinator";
import { discoveryState, resourceComposition } from "@/lib/configurationSummary";
import { NULL_LABEL } from "@/lib/availability";

interface DiscoveredSubscriptionItem {
  id: string;
  name: string;
  subscription_id: string;
  tenant_id: string;
  status: "Enabled" | "Disabled" | "Warned";
  resource_groups: DiscoveredRgItem[];
  resource_count: number | null;
  /** ARM discovery outcome for this subscription (undefined until the RG call returns). */
  discovery?: { status: AzureDiscoveryStatus; message: string; stale: boolean; retrievedAt: string | null };
}

interface DiscoveredRgItem {
  name: string;
  subscription_id: string;
  region: string;
  resource_count: number | null;
  workspaces: DiscoveredWorkspaceItem[];
  other_resources: Array<{ id: string; name: string; type: string }>;
}

interface DiscoveredWorkspaceItem {
  workspace_id: string;
  name: string;
  azure_resource_id: string;
  subscription_id: string;
  resource_group: string;
  region: string;
  workspace_url: string;
  pricing_tier: string;
  provisioning_status: string;
  auth_status: "verified" | "service_principal" | "standby";
  discovery_status: "connected" | "standby" | "permission_denied";
}

interface DiscoveredFabricWorkspaceItem {
  id: string;
  name: string;
  capacity_id: string;
  capacity_name: string;
  region: string;
  status: "active" | "provisioning" | "standby";
  auth_status: "authorized" | "standby" | "unconfigured";
  lakehouse_count: number;
}

interface DiscoveredFabricCapacityItem {
  id: string;
  name: string;
  sku: string;
  region: string;
  state: "Active" | "Paused";
}

interface ConfigurationViewProps {
  activeScope?: CloudScope | null;
  activeConnection?: CloudConnection | null;
  onSelectScope?: (scope: CloudScope) => void;
  onNavigateToDatabricksModule?: (moduleId: DatabricksModuleId) => void;
  onSwitchAccount?: () => void;
  onContinueToMonitoring?: () => void;
  onContinueToDashboard?: () => void;
  /** Real Databricks workspace registry from the backend (single source of workspaces). */
  databricksConnections?: DatabricksConnection[];
  onRefreshDatabricks?: () => Promise<void>;
}

export const ConfigurationView: React.FC<ConfigurationViewProps> = ({
  activeScope,
  activeConnection,
  onSelectScope,
  onSwitchAccount,
  onContinueToMonitoring,
  onContinueToDashboard,
  databricksConnections = [],
  onRefreshDatabricks,
}) => {
  // Navigation active tab within Configuration (Structured multi-section or single-page layout)
  const [activeSection, setActiveSection] = useState<"all" | "subscriptions" | "rgs" | "databricks" | "fabric" | "other">("all");

  // Multi-Selection State for Azure Infrastructure
  const [selectedSubIds, setSelectedSubIds] = useState<string[]>(() => {
    if (activeScope?.subscription_ids?.length) return activeScope.subscription_ids;
    if (activeScope?.subscription_id) return [activeScope.subscription_id];
    return [];
  });

  const [selectedRgNames, setSelectedRgNames] = useState<string[]>(() => {
    if (activeScope?.resource_groups?.length) return activeScope.resource_groups;
    if (activeScope?.resource_group) return [activeScope.resource_group];
    return [];
  });

  const [selectedWorkspaceIds, setSelectedWorkspaceIds] = useState<string[]>(() => {
    if (activeScope?.workspace_ids?.length) return activeScope.workspace_ids;
    if (activeScope?.workspace_id) return [activeScope.workspace_id];
    return [];
  });

  const [selectedFabricWorkspaceIds, setSelectedFabricWorkspaceIds] = useState<string[]>(() => {
    if (activeScope?.fabric_workspace_ids?.length) return activeScope.fabric_workspace_ids;
    return [];
  });

  const [selectedOtherResources, setSelectedOtherResources] = useState<string[]>([]);

  // Confirmation Modals
  const [isClearConfirmOpen, setIsClearConfirmOpen] = useState<boolean>(false);
  const [saveSuccessMessage, setSaveSuccessMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // Loading / Discovery State
  const [loadingState, setLoadingState] = useState<GlobalLoadingState>({
    isLoading: false,
    stageMessage: "",
    progressPct: null,
  });

  // Azure subscriptions come from the backend (live ARM when authenticated). Resource-group,
  // Fabric and VM-level inventory are not exposed by any backend endpoint yet, so they stay empty.
  const [subscriptionsData, setSubscriptionsData] = useState<DiscoveredSubscriptionItem[]>([]);
  const [awsDiscovery, setAwsDiscovery] = useState<AwsDiscoveryResponse | null>(null);
  const [awsDiscoveryLoading, setAwsDiscoveryLoading] = useState<boolean>(false);
  const [awsDiscoveryFailed, setAwsDiscoveryFailed] = useState<boolean>(false);
  const [subscriptionsLoading, setSubscriptionsLoading] = useState<boolean>(false);

  useEffect(() => {
    if (activeConnection?.provider !== "aws" || !activeConnection.id) {
      setAwsDiscovery(null);
      return;
    }
    let cancelled = false;
    setAwsDiscoveryLoading(true);
    setAwsDiscoveryFailed(false);
    setAwsDiscovery(null);
    getAwsResources({ connection_id: activeConnection.id })
      .then((res) => {
        if (!cancelled) setAwsDiscovery(res);
      })
      .catch(() => {
        if (!cancelled) {
          setAwsDiscovery(null);
          setAwsDiscoveryFailed(true);
        }
      })
      .finally(() => {
        if (!cancelled) setAwsDiscoveryLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [activeConnection?.id, activeConnection?.provider]);
  const [subscriptionsError, setSubscriptionsError] = useState<string | null>(null);
  const loadSubscriptions = React.useCallback(async (): Promise<number> => {
    // Only load Azure subscriptions if active scope or connection is explicitly Azure
    const currentProvider = activeScope?.provider || activeConnection?.provider || "azure";
    if (currentProvider !== "azure") {
      setSubscriptionsData([]);
      setSubscriptionsError(null);
      return 0;
    }
    setSubscriptionsLoading(true);
    try {
      const subs = await listAzureSubscriptions();
      setSubscriptionsData(
        subs.map((x) => ({
          id: x.scope_id,
          name: x.display_name,
          subscription_id: x.scope_id,
          tenant_id: x.tenant_or_org_id ?? "-",
          status: (["Enabled", "Disabled", "Warned"].includes(x.state) ? x.state : "Enabled") as "Enabled" | "Disabled" | "Warned",
          resource_groups: [],
          resource_count: null,
        }))
      );
      setSubscriptionsError(null);
      // Real ARM resource groups + resources per subscription, loaded in parallel. A failed
      // call keeps the previously loaded inventory for that subscription (marked stale by the API).
      await Promise.all(
        subs.map(async (s) => {
          const [rgRes, resRes] = await Promise.allSettled([
            listAzureResourceGroups(s.scope_id),
            listAzureResources(s.scope_id),
          ]);
          setSubscriptionsData((prev) =>
            prev.map((p) => {
              if (p.subscription_id !== s.scope_id) return p;
              if (rgRes.status === "rejected") {
                return {
                  ...p,
                  discovery: {
                    status: "ERROR" as AzureDiscoveryStatus,
                    message: rgRes.reason instanceof Error ? rgRes.reason.message : "Resource group discovery failed.",
                    stale: p.resource_groups.length > 0,
                    retrievedAt: null,
                  },
                };
              }
              const rgs = rgRes.value;
              const resources: AzureResourceItem[] = resRes.status === "fulfilled" ? resRes.value.items : [];
              const resourcesKnown = resRes.status === "fulfilled" && resRes.value.count !== null;
              return {
                ...p,
                status: (["Enabled", "Disabled", "Warned"].includes(rgs.subscription_state ?? "")
                  ? rgs.subscription_state
                  : p.status) as "Enabled" | "Disabled" | "Warned",
                resource_count: resourcesKnown ? resources.length : null,
                resource_groups: rgs.items.map((g): DiscoveredRgItem => {
                  const inRg = resources.filter((r) => (r.resource_group ?? "").toLowerCase() === g.name.toLowerCase());
                  return {
                    name: g.name,
                    subscription_id: g.subscription_id,
                    region: g.location ?? "-",
                    resource_count: resourcesKnown ? inRg.length : null,
                    workspaces: [],
                    other_resources: inRg.map((r) => ({ id: r.id, name: r.name, type: r.type })),
                  };
                }),
                discovery: {
                  status: rgs.status,
                  message: rgs.status_message,
                  stale: rgs.stale,
                  retrievedAt: rgs.retrieved_at,
                },
              };
            })
          );
        })
      );
      setSubscriptionsLoading(false);
      return subs.length;
    } catch (err) {
      setSubscriptionsData([]);
      setSubscriptionsError(err instanceof Error ? err.message : "Azure subscription discovery failed.");
      setSubscriptionsLoading(false);
      return 0;
    }
  }, [activeScope?.provider, activeConnection?.provider]);
  useEffect(() => {
    void loadSubscriptions();
  }, [loadSubscriptions]);
  useEffect(() => {
    if (subscriptionsError) setErrorMessage(`Azure subscription discovery failed: ${subscriptionsError}`);
  }, [subscriptionsError]);

  const fabricWorkspacesData: DiscoveredFabricWorkspaceItem[] = [];
  const fabricCapacitiesData: DiscoveredFabricCapacityItem[] = [];

  // Sync initial scope from props if present
  useEffect(() => {
    if (activeScope?.subscription_ids?.length) {
      setSelectedSubIds(activeScope.subscription_ids);
    }
    if (activeScope?.resource_groups?.length) {
      setSelectedRgNames(activeScope.resource_groups);
    }
    if (activeScope?.workspace_ids?.length) {
      setSelectedWorkspaceIds(activeScope.workspace_ids);
    }
    if (activeScope?.fabric_workspace_ids?.length) {
      setSelectedFabricWorkspaceIds(activeScope.fabric_workspace_ids);
    }
  }, [activeScope]);

  // Section C Requirement: Resource groups filtered strictly by selected subscriptions!
  // If a subscription is unselected, its RGs MUST NOT appear.
  const availableResourceGroups = useMemo(() => {
    const list: DiscoveredRgItem[] = [];
    subscriptionsData.forEach((sub) => {
      if (selectedSubIds.includes(sub.subscription_id)) {
        sub.resource_groups.forEach((rg) => list.push(rg));
      }
    });
    return list;
  }, [subscriptionsData, selectedSubIds]);

  // Databricks workspaces: the real backend registry filtered by the active provider/cloud
  const availableDatabricksWorkspaces = useMemo(() => {
    const rawProv = activeConnection?.provider || activeScope?.provider;
    const currentProv: CloudProvider = (rawProv === "aws" || rawProv === "gcp") ? rawProv : "azure";

    return databricksConnections
      .filter((c) => {
        // Match workspace cloud provider with current provider
        if (c.cloud) {
          return c.cloud.toLowerCase() === currentProv.toLowerCase();
        }
        // If not specified, default to azure
        return currentProv === "azure";
      })
      .map((c): DiscoveredWorkspaceItem => ({
        workspace_id: c.workspace_id,
        name: c.workspace_name,
        azure_resource_id: "-",
        subscription_id: "-",
        resource_group: "-",
        region: c.region ?? "-",
        workspace_url: c.workspace_url,
        pricing_tier: "-",
        provisioning_status: c.status,
        auth_status: c.status === "connected" ? "verified" : "standby",
        discovery_status:
          c.status === "connected" ? "connected" : c.status === "permission_denied" ? "permission_denied" : "standby",
      }));
  }, [databricksConnections, activeConnection?.provider, activeScope?.provider]);

  // Configuration summary inputs. Unknown values stay null so the UI shows NULL, never a fabricated 0.
  const summaryInputs = useMemo(() => {
    const rawProv = activeConnection?.provider || activeScope?.provider;
    const prov: CloudProvider = rawProv === "aws" || rawProv === "gcp" ? rawProv : "azure";
    if (prov === "aws") {
      return {
        prov,
        discovery: discoveryState({ loading: awsDiscoveryLoading, failed: awsDiscoveryFailed, hasResult: awsDiscovery !== null }),
        resourceCount: awsDiscovery ? awsDiscovery.total_resources : null,
        regionsScanned: awsDiscovery ? awsDiscovery.scanned_regions.length : null,
        lastDiscoveryAt: awsDiscovery?.discovered_at ?? null,
        composition: resourceComposition(awsDiscovery?.resources),
        region: awsDiscovery?.default_region ?? activeScope?.region ?? null,
        unsupported: null as string | null,
        regionsDescription: undefined as string | undefined,
      };
    }
    if (prov === "azure") {
      const known = subscriptionsData.map((x) => x.resource_count).filter((n): n is number => n !== null);
      const regions = new Set<string>();
      subscriptionsData.forEach((x) => x.resource_groups.forEach((g) => g.region && g.region !== "-" && regions.add(g.region)));
      const loading = subscriptionsLoading || (subscriptionsData.length > 0 && subscriptionsData.some((x) => !x.discovery));
      const retrieved = subscriptionsData
        .map((x) => x.discovery?.retrievedAt ?? null)
        .filter((t): t is string => Boolean(t))
        .sort()
        .pop() ?? null;
      return {
        prov,
        discovery: discoveryState({ loading, failed: Boolean(subscriptionsError), hasResult: subscriptionsData.length > 0 }),
        resourceCount: known.length > 0 ? known.reduce((a, b) => a + b, 0) : null,
        regionsScanned: regions.size > 0 ? regions.size : null,
        lastDiscoveryAt: retrieved,
        composition: [] as ReturnType<typeof resourceComposition>,
        region: regions.size > 0 ? Array.from(regions).slice(0, 3).join(", ") : null,
        unsupported: null as string | null,
        regionsDescription: "Regions with resource groups",
      };
    }
    return {
      prov,
      discovery: "not_run" as const,
      resourceCount: null,
      regionsScanned: null,
      lastDiscoveryAt: null,
      composition: [] as ReturnType<typeof resourceComposition>,
      region: activeScope?.region ?? null,
      unsupported: "Resource discovery is not available for Google Cloud in this view." as string | null,
      regionsDescription: undefined as string | undefined,
    };
  }, [activeConnection?.provider, activeScope?.provider, activeScope?.region, awsDiscovery, awsDiscoveryLoading, awsDiscoveryFailed, subscriptionsData, subscriptionsLoading, subscriptionsError]);

  // Section F Requirement: Other resources filtered by selected subscriptions & RGs!
  const availableOtherResources = useMemo(() => {
    const list: Array<{ id: string; name: string; type: string; rg: string; sub: string }> = [];
    subscriptionsData.forEach((sub) => {
      if (selectedSubIds.includes(sub.subscription_id)) {
        sub.resource_groups.forEach((rg) => {
          if (selectedRgNames.includes(rg.name)) {
            rg.other_resources.forEach((r) => {
              list.push({ ...r, rg: rg.name, sub: sub.name });
            });
          }
        });
      }
    });
    return list;
  }, [subscriptionsData, selectedSubIds, selectedRgNames]);

  // Subscription Selection Toggles
  const handleToggleSubscription = (subId: string) => {
    const isSelected = selectedSubIds.includes(subId);
    const sub = subscriptionsData.find((s) => s.subscription_id === subId);
    // A Disabled subscription is read-only in Azure (no usage, billing or monitoring): not selectable.
    if (!sub || (sub.status !== "Enabled" && !isSelected)) return;

    const rgNamesInSub = sub.resource_groups.map((r) => r.name);
    const wsIdsInSub = sub.resource_groups.flatMap((r) => r.workspaces.map((w) => w.workspace_id));

    if (isSelected) {
      // Uncheck sub: remove its RGs and workspaces from selection immediately
      setSelectedSubIds((prev) => prev.filter((id) => id !== subId));
      setSelectedRgNames((prev) => prev.filter((name) => !rgNamesInSub.includes(name)));
      setSelectedWorkspaceIds((prev) => prev.filter((id) => !wsIdsInSub.includes(id)));
    } else {
      // Check sub: auto-select its RGs and workspaces
      setSelectedSubIds((prev) => [...prev, subId]);
      setSelectedRgNames((prev) => Array.from(new Set([...prev, ...rgNamesInSub])));
      setSelectedWorkspaceIds((prev) => Array.from(new Set([...prev, ...wsIdsInSub])));
    }
  };

  const handleSelectAllSubs = () => {
    const enabled = subscriptionsData.filter((s) => s.status === "Enabled");
    const allSubIds = enabled.map((s) => s.subscription_id);
    const allRgs = enabled.flatMap((s) => s.resource_groups.map((r) => r.name));
    setSelectedSubIds(allSubIds);
    setSelectedRgNames(Array.from(new Set(allRgs)));
  };

  const handleClearAllSubs = () => {
    setSelectedSubIds([]);
    setSelectedRgNames([]);
    setSelectedWorkspaceIds([]);
    setSelectedOtherResources([]);
  };

  // Resource Group Toggles
  const handleToggleRg = (rgName: string) => {
    setSelectedRgNames((prev) =>
      prev.includes(rgName) ? prev.filter((n) => n !== rgName) : [...prev, rgName]
    );
  };

  const handleSelectAllRgs = () => {
    setSelectedRgNames(availableResourceGroups.map((r) => r.name));
  };

  const handleClearAllRgs = () => {
    setSelectedRgNames([]);
  };

  // Databricks Workspace Toggles
  const handleToggleWorkspace = (wsId: string) => {
    setSelectedWorkspaceIds((prev) =>
      prev.includes(wsId) ? prev.filter((id) => id !== wsId) : [...prev, wsId]
    );
  };

  const handleSelectAllWorkspaces = () => {
    setSelectedWorkspaceIds(availableDatabricksWorkspaces.map((w) => w.workspace_id));
  };

  const handleClearAllWorkspaces = () => {
    setSelectedWorkspaceIds([]);
  };

  // Fabric Workspace Toggles
  const handleToggleFabricWorkspace = (wsId: string) => {
    setSelectedFabricWorkspaceIds((prev) =>
      prev.includes(wsId) ? prev.filter((id) => id !== wsId) : [...prev, wsId]
    );
  };

  const handleSelectAllFabric = () => {
    setSelectedFabricWorkspaceIds(fabricWorkspacesData.map((w) => w.id));
  };

  const handleClearAllFabric = () => {
    setSelectedFabricWorkspaceIds([]);
  };

  // Other Resources Toggle
  const handleToggleOtherResource = (resId: string) => {
    setSelectedOtherResources((prev) =>
      prev.includes(resId) ? prev.filter((id) => id !== resId) : [...prev, resId]
    );
  };

  // Save Configuration Action
  const handleSaveConfiguration = () => {
    const rawProv = activeConnection?.provider || activeScope?.provider;
    const currentProv: CloudProvider = (rawProv === "aws" || rawProv === "gcp") ? rawProv : "azure";
    const term = getCloudTerminology(currentProv);

    if (currentProv === "azure" && selectedSubIds.length === 0 && selectedWorkspaceIds.length === 0) {
      setErrorMessage("Please select at least one Azure Subscription or Databricks Workspace.");
      return;
    }

    setErrorMessage(null);
    setLoadingState({
      isLoading: true,
      stageMessage: "Saving versioned resource scope configuration and updating FinOps indexes...",
      progressPct: null,
    });

    const activeAccountName = activeConnection?.name || activeScope?.display_name || `${term.displayName} Account`;
    const summaryText = currentProv === "azure"
      ? `${selectedSubIds.length} Subs · ${selectedRgNames.length} RGs · ${selectedWorkspaceIds.length} Databricks · ${selectedFabricWorkspaceIds.length} Fabric`
      : `${term.displayName} (${activeConnection?.scope_id || activeScope?.scope_id || "-"})`;

    const newScope: CloudScope = {
      provider: currentProv,
      scope_type: currentProv === "azure" ? "multi_scope" : "account",
      account_id: activeConnection?.id,
      tenant_id: activeConnection?.tenant_or_org_id ?? undefined,
      scope_id: activeConnection?.scope_id || activeScope?.scope_id || undefined,
      subscription_ids: currentProv === "azure" ? selectedSubIds : undefined,
      subscription_id: currentProv === "azure" ? selectedSubIds[0] || undefined : undefined,
      resource_groups: currentProv === "azure" ? selectedRgNames : undefined,
      resource_group: currentProv === "azure" ? selectedRgNames[0] || undefined : undefined,
      workspace_ids: selectedWorkspaceIds,
      workspace_id: selectedWorkspaceIds[0] || undefined,
      fabric_workspace_ids: currentProv === "azure" ? selectedFabricWorkspaceIds : undefined,
      other_resource_count: currentProv === "azure" ? selectedOtherResources.length : 0,
      display_name: `${activeAccountName} (${summaryText})`,
      is_multi_scope: currentProv === "azure",
    };

    setTimeout(() => {
      if (onSelectScope) onSelectScope(newScope);
      setLoadingState({ isLoading: false });
      setSaveSuccessMessage(`Configuration saved: ${summaryText}. Scope active across all FinOps modules.`);
      setTimeout(() => setSaveSuccessMessage(null), 5000);
    }, 600);
  };

  // Live discovery refresh: real calls, real counts, real failures
  const configRefresh = useRefreshManager({
    scopeKey: "configuration:discovery",
    provider: activeConnection?.provider || activeScope?.provider || null,
    connectionId: activeConnection?.id || null,
    dataSources: ["resource_inventory", "workspace_discovery"],
    triggerType: "MANUAL_PAGE",
    onRefresh: async () => {
      await loadSubscriptions();
      if (onRefreshDatabricks) await onRefreshDatabricks();
    },
  });

  const handleRefreshDiscovery = async () => {
    await configRefresh.refreshNow();
    const rawProv = activeConnection?.provider || activeScope?.provider;
    const currentProv: CloudProvider = (rawProv === "aws" || rawProv === "gcp") ? rawProv : "azure";
    const term = getCloudTerminology(currentProv);

    setLoadingState({
      isLoading: true,
      stageMessage: `Discovering ${term.displayName} resources and Databricks workspaces...`,
      progressPct: null,
      onCancel: () => setLoadingState({ isLoading: false }),
    });
    setErrorMessage(null);
    try {
      const subCount = await loadSubscriptions();
      if (onRefreshDatabricks) await onRefreshDatabricks();
      if (currentProv === "azure") {
        setSaveSuccessMessage(
          `Discovery refreshed: ${subCount} Azure subscription(s), ${availableDatabricksWorkspaces.length} Databricks workspace(s) in the registry.`
        );
      } else {
        setSaveSuccessMessage(
          `Discovery refreshed: ${term.displayName} scope verified, ${availableDatabricksWorkspaces.length} associated Databricks workspace(s).`
        );
      }
      setTimeout(() => setSaveSuccessMessage(null), 4000);
    } catch (err) {
      setErrorMessage(err instanceof Error ? `Discovery failed: ${err.message}` : "Discovery failed.");
    } finally {
      setLoadingState({ isLoading: false });
    }
  };

  // Continue to Monitoring Action
  const handleProceedToMonitoring = () => {
    handleSaveConfiguration();
    if (onContinueToMonitoring) {
      onContinueToMonitoring();
    } else if (onContinueToDashboard) {
      onContinueToDashboard();
    }
  };

  return (
    <div className="space-y-6 w-full pb-2">
      {/* Global Progress & Loading Banner */}
      <GlobalLoadingIndicator state={loadingState} />

      {/* SECTION A: ACTIVE ACCOUNT HEADER (compact) */}
      {(() => {
        const rawProv = activeConnection?.provider || activeScope?.provider;
        const prov: CloudProvider = (rawProv === "aws" || rawProv === "gcp") ? rawProv : "azure";
        const term = getCloudTerminology(prov);
        return (
          <div className="bg-white border border-slate-200 rounded-2xl p-4 sm:p-5 shadow-2xs" data-testid="active-account-header">
            <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
              <div className="flex items-center gap-3.5 min-w-0">
                <CloudProviderIcon provider={prov} size="lg" />
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs font-semibold text-bm-teal uppercase tracking-wide">
                      Active cloud account &bull; {term.displayName}
                    </span>
                    <ResourceStatusIndicator status={toResourceStatus(activeConnection?.status)} />
                  </div>
                  <h1 className="text-2xl font-bold text-navy-950 tracking-tight truncate">
                    {activeConnection?.name || activeScope?.display_name || NULL_LABEL}
                  </h1>
                  <div className="flex flex-wrap items-center gap-x-2 text-sm text-slate-500">
                    <span>
                      {term.primaryScope.singular} ID:{" "}
                      <strong className="font-mono text-[13px] text-navy-900">
                        {activeConnection?.scope_id || activeScope?.scope_id || NULL_LABEL}
                      </strong>
                    </span>
                    {activeConnection?.auth_method && (
                      <>
                        <span aria-hidden="true">&bull;</span>
                        <span>{activeConnection.auth_method}</span>
                      </>
                    )}
                  </div>
                </div>
              </div>

              <div className="flex items-center gap-2 flex-wrap self-start lg:self-auto">
                {onSwitchAccount && (
                  <button
                    type="button"
                    onClick={onSwitchAccount}
                    className="px-3.5 py-2 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 text-sm font-semibold flex items-center gap-1.5 transition shadow-2xs"
                  >
                    <Cloud className="w-4 h-4 text-brand-600" />
                    <span>Switch Account</span>
                  </button>
                )}
                <RefreshButton
                  onClick={handleRefreshDiscovery}
                  isRefreshing={loadingState.isLoading || configRefresh.isRefreshing}
                  label="Refresh Discovery"
                  lastUpdatedAt={configRefresh.lastUpdatedAt}
                  nextScheduledAt={configRefresh.nextScheduledAt}
                  autoRefreshEnabled={configRefresh.autoRefreshEnabled}
                  error={configRefresh.error}
                  testId="configuration-refresh-btn"
                />
              </div>
            </div>

            {saveSuccessMessage && (
              <div className="mt-4 p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 flex items-center gap-2 animate-in fade-in duration-200">
                <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                <span>{saveSuccessMessage}</span>
              </div>
            )}
            {errorMessage && (
              <div className="mt-4 p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0" />
                <span>{errorMessage}</span>
              </div>
            )}
          </div>
        );
      })()}

      {/* CONFIGURATION SUMMARY + DISCOVERY KPIs (Design 02) */}
      <ConfigurationSummary
        connection={activeConnection}
        scopeName={activeConnection?.name || activeScope?.display_name || null}
        scopeId={activeConnection?.scope_id || activeScope?.scope_id || null}
        region={summaryInputs.region}
        discovery={summaryInputs.discovery}
        resourceCount={summaryInputs.resourceCount}
        regionsScanned={summaryInputs.regionsScanned}
        lastDiscoveryAt={summaryInputs.lastDiscoveryAt}
        composition={summaryInputs.composition}
        aws={awsDiscovery}
        discoveryUnsupportedReason={summaryInputs.unsupported}
        regionsDescription={summaryInputs.regionsDescription}
      />

      {/* SECTION TABS / PILLS */}
      {(() => {
        const rawProv = activeConnection?.provider || activeScope?.provider;
        const prov: CloudProvider = (rawProv === "aws" || rawProv === "gcp") ? rawProv : "azure";
        const term = getCloudTerminology(prov);
        const hasDatabricks = Boolean(activeScope?.workspace_id || availableDatabricksWorkspaces.length > 0);
        const hasFabric = prov === "azure" && fabricWorkspacesData.length > 0;

        const tabs: Array<{ id: "all" | "subscriptions" | "rgs" | "databricks" | "fabric" | "other"; label: string; count: number }> = [
          { id: "all", label: "All Scope Sections", count: prov === "azure" ? (selectedSubIds.length + selectedRgNames.length) : 1 },
          { id: "subscriptions", label: `1. ${term.primaryScope.plural}`, count: prov === "azure" ? selectedSubIds.length : 1 },
        ];
        if (prov === "azure") {
          tabs.push({ id: "rgs", label: `2. ${term.resourceGroup.plural}`, count: selectedRgNames.length });
        }
        if (hasDatabricks) {
          tabs.push({ id: "databricks", label: `${prov === "azure" ? "3" : "2"}. Databricks Workspaces`, count: selectedWorkspaceIds.length });
        }
        if (hasFabric) {
          tabs.push({ id: "fabric", label: "4. Microsoft Fabric", count: selectedFabricWorkspaceIds.length });
        }
        if (prov === "azure") {
          tabs.push({ id: "other", label: "Other Resources", count: selectedOtherResources.length });
        }

        return (
          <div className="flex items-center gap-1.5 p-1 bg-slate-100 rounded-xl text-xs overflow-x-auto">
            {tabs.map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveSection(tab.id)}
                className={`px-3 py-1.5 rounded-lg font-semibold transition flex items-center gap-1.5 whitespace-nowrap ${
                  activeSection === tab.id
                    ? "bg-white text-navy-950 shadow-2xs"
                    : "text-slate-600 hover:text-navy-900"
                }`}
              >
                <span>{tab.label}</span>
                <span
                  className={`text-[10px] px-1.5 py-0.2 rounded-full font-bold ${
                    activeSection === tab.id ? "bg-blue-100 text-blue-800" : "bg-slate-200 text-slate-700"
                  }`}
                >
                  {tab.count}
                </span>
              </button>
            ))}
          </div>
        );
      })()}

      {/* SECTION B: PRIMARY SCOPE SELECTION (Subscriptions / Accounts / Projects) */}
      {(activeSection === "all" || activeSection === "subscriptions") && (() => {
        const rawProv = activeConnection?.provider || activeScope?.provider;
        const prov: CloudProvider = (rawProv === "aws" || rawProv === "gcp") ? rawProv : "azure";
        const term = getCloudTerminology(prov);
        const isAzure = prov === "azure";

        if (!isAzure) {
          // For GCP and AWS, render native scope overview & discovered resources
          return (
            <div className="bg-white border border-slate-200 rounded-2xl p-5 shadow-2xs space-y-4">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-slate-100">
                <div>
                  <h2 className="text-base font-bold text-navy-950 flex items-center gap-2">
                    <FolderTree className="w-4 h-4 text-brand-600" />
                    <span>{term.displayName} {term.primaryScope.singular} Configuration</span>
                  </h2>
                  <p className="text-xs text-slate-500 mt-0.5">
                    Authorized {term.primaryScope.singular.toLowerCase()} active for discovery and read-only telemetry.
                  </p>
                </div>
              </div>
              {prov === "gcp" && (
                <p className="text-xs text-slate-500" data-testid="gcp-discovery-note">
                  {summaryInputs.unsupported}
                </p>
              )}

              {prov === "aws" && (
                <div className="space-y-2.5 pt-2">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-bold text-navy-900">
                      Discovered AWS Resources ({awsDiscovery ? awsDiscovery.total_resources : NULL_LABEL})
                    </span>
                    <span className="text-[11px] text-slate-500">
                      Scanned regions: {awsDiscovery?.scanned_regions?.join(", ") || NULL_LABEL}
                    </span>
                  </div>
                  {awsDiscoveryLoading ? (
                    <div className="space-y-2 py-1" role="status" aria-label="Discovering AWS resources" data-testid="aws-discovery-skeleton">
                      {[0, 1, 2].map((i) => (
                        <span key={i} className="bm-shimmer block h-10 rounded-lg" />
                      ))}
                    </div>
                  ) : awsDiscovery && awsDiscovery.resources.length > 0 ? (
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                      {awsDiscovery.resources.slice(0, 12).map((res) => (
                        <div key={`${res.region}-${res.resource_id}`} className="p-3 rounded-lg border border-slate-200 bg-white text-xs flex items-center justify-between gap-2">
                          <div className="min-w-0">
                            <div className="font-semibold text-navy-900 truncate">{res.resource_name || res.resource_id}</div>
                            <div className="text-[11px] text-slate-500 font-mono truncate">{res.resource_type} &bull; {res.region}</div>
                          </div>
                          <span className="shrink-0 px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 text-[10px] font-semibold">
                            {res.state || "active"}
                          </span>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="text-xs text-slate-500 bg-slate-50 border border-slate-200 rounded-lg p-3">
                      {awsDiscovery
                        ? `No EC2, EBS, S3, Lambda, or RDS resources found in ${awsDiscovery.scanned_regions.join(", ")}.`
                        : awsDiscoveryFailed
                        ? "Resource discovery failed. Use Refresh Discovery to retry."
                        : "Run Refresh Discovery to inspect AWS resources."}
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        }

        return (
        <div className="bg-white border border-slate-200 rounded-2xl p-5 shadow-2xs space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-slate-100">
            <div>
              <h2 className="text-base font-bold text-navy-950 flex items-center gap-2">
                <FolderTree className="w-4 h-4 text-blue-600" />
                <span>Azure Subscriptions Selection</span>
              </h2>
              <p className="text-xs text-slate-500 mt-0.5">
                Select one or more subscriptions accessible via this account to define the baseline discovery scope.
              </p>
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={handleSelectAllSubs}
                className="px-2.5 py-1 text-xs font-semibold text-blue-700 hover:bg-blue-50 rounded-lg border border-blue-200 transition"
              >
                Select All
              </button>
              <button
                type="button"
                onClick={handleClearAllSubs}
                className="px-2.5 py-1 text-xs font-semibold text-slate-600 hover:bg-slate-50 rounded-lg border border-slate-200 transition"
              >
                Clear All
              </button>
            </div>
          </div>

          {/* Subscriptions List */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {subscriptionsData.map((sub) => {
              const isChecked = selectedSubIds.includes(sub.subscription_id);
              const isDisabledSub = sub.status !== "Enabled";
              return (
                <div
                  key={sub.subscription_id}
                  onClick={() => handleToggleSubscription(sub.subscription_id)}
                  aria-disabled={isDisabledSub}
                  title={isDisabledSub ? `Subscription is ${sub.status} in Azure and cannot be selected for analysis.` : undefined}
                  className={`p-4 rounded-xl border transition flex items-start gap-3 ${
                    isDisabledSub
                      ? "border-slate-200 bg-slate-50 opacity-70 cursor-not-allowed"
                      : isChecked
                      ? "border-blue-500 bg-blue-50/30 ring-1 ring-blue-500/20 cursor-pointer"
                      : "border-slate-200 hover:border-slate-300 bg-white cursor-pointer"
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={isChecked}
                    disabled={isDisabledSub}
                    onChange={() => {}} // handled by parent onClick
                    className="mt-1 rounded text-blue-600 focus:ring-blue-500 w-4 h-4"
                  />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-bold text-xs text-navy-950 truncate">{sub.name}</span>
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-bold border ${
                          isDisabledSub
                            ? "bg-amber-50 text-amber-700 border-amber-200"
                            : "bg-emerald-50 text-emerald-700 border-emerald-200"
                        }`}
                      >
                        {sub.status}
                      </span>
                    </div>
                    {sub.discovery && sub.discovery.status !== "OK" && sub.discovery.status !== "EMPTY" && (
                      <div className="text-[11px] text-red-700 mt-1">{sub.discovery.message}</div>
                    )}
                    {sub.discovery?.stale && (
                      <div className="text-[11px] text-amber-700 mt-1">Stale: showing last successful inventory.</div>
                    )}
                    {isDisabledSub && (
                      <div className="text-[11px] text-amber-700 mt-1">
                        Disabled in Azure: inventory is read-only, not selectable for analysis.
                      </div>
                    )}
                    <div className="text-[11px] font-mono text-slate-500 mt-1 truncate">
                      {sub.subscription_id}
                    </div>
                    <div className="flex items-center gap-2 text-[11px] text-slate-500 mt-2">
                      <span>{sub.resource_count ?? "-"} Total Resources</span>
                      <span>&bull;</span>
                      <span>{sub.resource_groups.length} Resource Groups</span>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
        );
      })()}

      {/* SECTION C: RESOURCE GROUP SELECTION (FILTERED STRICTLY BY SELECTED SUBSCRIPTIONS) */}
      {(activeSection === "all" || activeSection === "rgs") && (activeConnection?.provider === "azure" || activeScope?.provider === "azure") && (
        <div className="bg-white border border-slate-200 rounded-2xl p-5 shadow-2xs space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-slate-100">
            <div>
              <h2 className="text-base font-bold text-navy-950 flex items-center gap-2">
                <Layers className="w-4 h-4 text-indigo-600" />
                <span>Resource Group Selection</span>
              </h2>
              <p className="text-xs text-slate-500 mt-0.5">
                Displays only resource groups belonging to your selected subscriptions ({selectedSubIds.length} subscriptions selected).
              </p>
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={handleSelectAllRgs}
                disabled={availableResourceGroups.length === 0}
                className="px-2.5 py-1 text-xs font-semibold text-blue-700 hover:bg-blue-50 rounded-lg border border-blue-200 transition disabled:opacity-40"
              >
                Select All
              </button>
              <button
                type="button"
                onClick={handleClearAllRgs}
                disabled={availableResourceGroups.length === 0}
                className="px-2.5 py-1 text-xs font-semibold text-slate-600 hover:bg-slate-50 rounded-lg border border-slate-200 transition disabled:opacity-40"
              >
                Clear All
              </button>
            </div>
          </div>

          {availableResourceGroups.length === 0 ? (
            <div className="p-8 text-center text-xs text-slate-500 bg-slate-50 rounded-xl border border-dashed border-slate-200 space-y-2">
              <AlertTriangle className="w-5 h-5 text-amber-500 mx-auto" />
              <p className="font-semibold text-slate-700">No Resource Groups Available</p>
              <p>Select at least one subscription above to load and filter its resource groups.</p>
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3">
              {availableResourceGroups.map((rg) => {
                const isChecked = selectedRgNames.includes(rg.name);
                return (
                  <div
                    key={rg.name}
                    onClick={() => handleToggleRg(rg.name)}
                    className={`p-3.5 rounded-xl border transition cursor-pointer flex items-start gap-2.5 ${
                      isChecked
                        ? "border-indigo-500 bg-indigo-50/20 ring-1 ring-indigo-500/20"
                        : "border-slate-200 hover:border-slate-300 bg-white"
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={isChecked}
                      onChange={() => {}}
                      className="mt-0.5 rounded text-indigo-600 focus:ring-indigo-500 w-4 h-4"
                    />
                    <div className="min-w-0 flex-1 text-xs">
                      <span className="font-bold text-navy-950 block truncate font-mono text-[11px]">{rg.name}</span>
                      <div className="flex items-center gap-1.5 text-[10px] text-slate-500 mt-1">
                        <span className="font-mono bg-slate-100 px-1 py-0.2 rounded">{rg.region}</span>
                        <span>&bull;</span>
                        <span>{rg.resource_count ?? "-"} resources</span>
                      </div>
                      {rg.workspaces.length > 0 && (
                        <div className="mt-1.5 inline-flex items-center gap-1 text-[10px] text-orange-700 bg-orange-50 px-1.5 py-0.5 rounded border border-orange-200">
                          <Database className="w-3 h-3 text-orange-600" />
                          <span>Contains Databricks</span>
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* SECTION D: DATABRICKS WORKSPACES (Gated by explicit workspace availability for current provider) */}
      {(activeSection === "all" || activeSection === "databricks") && availableDatabricksWorkspaces.length > 0 && (() => {
        const rawProv = activeConnection?.provider || activeScope?.provider;
        const currentProv: CloudProvider = (rawProv === "aws" || rawProv === "gcp") ? rawProv : "azure";
        const term = getCloudTerminology(currentProv);
        return (
        <div className="bg-white border border-slate-200 rounded-2xl p-5 shadow-2xs space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-slate-100">
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-base font-bold text-navy-950 flex items-center gap-2">
                  <Database className="w-4 h-4 text-orange-600" />
                  <span>{term.displayName} Databricks Workspaces</span>
                </h2>
                <span className="px-2 py-0.2 rounded-full text-[10px] font-bold bg-orange-50 text-orange-700 border border-orange-200">
                  Ecosystem Service
                </span>
              </div>
              <p className="text-xs text-slate-500 mt-0.5">
                Workspaces associated with your {term.displayName} account. Note: Telemetry access requires independent workspace-level authentication.
              </p>
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={handleSelectAllWorkspaces}
                disabled={availableDatabricksWorkspaces.length === 0}
                className="px-2.5 py-1 text-xs font-semibold text-blue-700 hover:bg-blue-50 rounded-lg border border-blue-200 transition disabled:opacity-40"
              >
                Select All
              </button>
              <button
                type="button"
                onClick={handleClearAllWorkspaces}
                disabled={availableDatabricksWorkspaces.length === 0}
                className="px-2.5 py-1 text-xs font-semibold text-slate-600 hover:bg-slate-50 rounded-lg border border-slate-200 transition disabled:opacity-40"
              >
                Clear All
              </button>
            </div>
          </div>

          {availableDatabricksWorkspaces.length === 0 ? (
            <div className="p-8 text-center text-xs text-slate-500 bg-slate-50 rounded-xl border border-dashed border-slate-200 space-y-2">
              <Database className="w-5 h-5 text-slate-400 mx-auto" />
              <p className="font-semibold text-slate-700">No Databricks Workspaces Associated</p>
              <p>Register or associate Databricks workspaces with this {term.displayName} account to enable Lakehouse analytics.</p>
            </div>
          ) : (
            <div className="overflow-x-auto rounded-xl border border-slate-200" data-testid="databricks-workspace-table">
              <table className="w-full text-sm min-w-[760px]">
                <thead className="bg-slate-50 text-xs text-slate-500">
                  <tr>
                    <th className="w-10 px-3 py-2.5 text-left">
                      <span className="sr-only">Select</span>
                    </th>
                    <th className="px-3 py-2.5 text-left font-medium">Workspace</th>
                    <th className="px-3 py-2.5 text-left font-medium">Authentication</th>
                    <th className="px-3 py-2.5 text-left font-medium">Monitoring</th>
                    <th className="px-3 py-2.5 text-left font-medium">Billing</th>
                    <th className="px-3 py-2.5 text-left font-medium">Required action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {availableDatabricksWorkspaces.map((ws) => {
                    const isChecked = selectedWorkspaceIds.includes(ws.workspace_id);
                    const connected = ws.discovery_status === "connected";
                    const denied = ws.discovery_status === "permission_denied";
                    return (
                      <tr
                        key={ws.workspace_id}
                        data-testid="databricks-workspace-row"
                        onClick={() => handleToggleWorkspace(ws.workspace_id)}
                        className={`cursor-pointer transition ${isChecked ? "bg-orange-50/40" : "hover:bg-slate-50"}`}
                      >
                        <td className="px-3 py-3">
                          <input
                            type="checkbox"
                            checked={isChecked}
                            onChange={() => handleToggleWorkspace(ws.workspace_id)}
                            onClick={(e) => e.stopPropagation()}
                            aria-label={`Select workspace ${ws.name}`}
                            className="rounded text-orange-600 focus:ring-orange-500 w-4 h-4"
                          />
                        </td>
                        <td className="px-3 py-3 min-w-0">
                          <div className="font-semibold text-navy-950">{ws.name}</div>
                          <div className="text-xs text-slate-500 font-mono">ID {ws.workspace_id}</div>
                          {ws.workspace_url && (
                            <a
                              href={ws.workspace_url}
                              target="_blank"
                              rel="noopener noreferrer"
                              onClick={(e) => e.stopPropagation()}
                              className="text-xs text-brand-600 hover:underline inline-flex items-center gap-0.5"
                            >
                              <span>Open console</span>
                              <ExternalLink className="w-3 h-3" />
                            </a>
                          )}
                        </td>
                        <td className="px-3 py-3">
                          <ResourceStatusIndicator status={toResourceStatus(ws.provisioning_status)} />
                        </td>
                        <td className="px-3 py-3 text-xs">
                          {connected ? (
                            <span className="font-medium text-emerald-700" title="Workspace REST connectivity verified">
                              Available
                            </span>
                          ) : (
                            <span className="text-slate-400" title="Workspace is not connected">
                              {NULL_LABEL}
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-3 text-xs">
                          <span className="text-slate-400" title="Billing system tables need a SQL warehouse and separate approval; not verified.">
                            {NULL_LABEL}
                          </span>{" "}
                          <DataAvailabilityIndicator state="not_queried" reason="Billing system tables are not verified (needs SQL warehouse access)." />
                        </td>
                        <td className="px-3 py-3 text-xs text-slate-600">
                          {connected
                            ? "None"
                            : denied
                            ? "Review workspace permissions"
                            : "Authenticate this workspace"}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
        );
      })()}

      {/* SECTION E: MICROSOFT FABRIC WORKSPACES & CAPACITIES */}
      {(activeSection === "all" || activeSection === "fabric") && (activeConnection?.provider === "azure" || activeScope?.provider === "azure") && (
        <div className="bg-white border border-slate-200 rounded-2xl p-5 shadow-2xs space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-slate-100">
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-base font-bold text-navy-950 flex items-center gap-2">
                  <Layers className="w-4 h-4 text-teal-600" />
                  <span>Microsoft Fabric Workspaces &amp; Capacities</span>
                </h2>
                <span className="px-2 py-0.2 rounded-full text-[10px] font-bold bg-teal-50 text-teal-700 border border-teal-200">
                  Azure Ecosystem Service
                </span>
              </div>
              <p className="text-xs text-slate-500 mt-0.5">
                Fabric Lakehouse and Capacity telemetry configured as an integrated service under your Azure tenant.
              </p>
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={handleSelectAllFabric}
                className="px-2.5 py-1 text-xs font-semibold text-blue-700 hover:bg-blue-50 rounded-lg border border-blue-200 transition"
              >
                Select All
              </button>
              <button
                type="button"
                onClick={handleClearAllFabric}
                className="px-2.5 py-1 text-xs font-semibold text-slate-600 hover:bg-slate-50 rounded-lg border border-slate-200 transition"
              >
                Clear All
              </button>
            </div>
          </div>

          {/* Capacities Pill (only when Fabric discovery returned a capacity) */}
          {fabricCapacitiesData.length > 0 ? (
            <div className="p-3 bg-teal-50/60 rounded-xl border border-teal-200/80 flex items-center justify-between text-xs">
              <div className="flex items-center gap-2">
                <Sparkles className="w-4 h-4 text-teal-600 shrink-0" />
                <span>
                  <strong>Fabric Capacity:</strong> <code className="font-mono font-bold text-teal-900">{fabricCapacitiesData[0].name}</code> ({fabricCapacitiesData[0].sku})
                </span>
              </div>
              <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-white text-teal-800 border border-teal-300">
                {fabricCapacitiesData[0].state} &bull; {fabricCapacitiesData[0].region}
              </span>
            </div>
          ) : (
            <div className="p-3 bg-slate-50 rounded-xl border border-slate-200 text-xs text-slate-600">
              No Fabric workspaces or capacities were discovered (Fabric integration is disabled or not configured).
            </div>
          )}

          {/* Workspaces List */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {fabricWorkspacesData.map((fws) => {
              const isChecked = selectedFabricWorkspaceIds.includes(fws.id);
              return (
                <div
                  key={fws.id}
                  onClick={() => handleToggleFabricWorkspace(fws.id)}
                  className={`p-4 rounded-xl border transition cursor-pointer flex items-start gap-3 ${
                    isChecked
                      ? "border-teal-500 bg-teal-50/20 ring-1 ring-teal-500/20"
                      : "border-slate-200 hover:border-slate-300 bg-white"
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={isChecked}
                    onChange={() => {}}
                    className="mt-1 rounded text-teal-600 focus:ring-teal-500 w-4 h-4"
                  />
                  <div className="min-w-0 flex-1 text-xs">
                    <span className="font-bold text-navy-950 block truncate">{fws.name}</span>
                    <span className="font-mono text-[10px] text-slate-400 block mt-0.5">ID: {fws.id}</span>
                    <div className="flex items-center gap-2 text-[10px] text-slate-500 mt-2">
                      <span>{fws.lakehouse_count} Lakehouse Tables</span>
                      <span>&bull;</span>
                      <span className="text-teal-700 font-semibold">{fws.capacity_name}</span>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* SECTION F: OTHER SUPPORTED AZURE RESOURCES */}
      {(activeSection === "all" || activeSection === "other") && (activeConnection?.provider === "azure" || activeScope?.provider === "azure") && (
        <div className="bg-white border border-slate-200 rounded-2xl p-5 shadow-2xs space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-slate-100">
            <div>
              <h2 className="text-base font-bold text-navy-950 flex items-center gap-2">
                <Server className="w-4 h-4 text-slate-700" />
                <span>Other Supported Azure Resources</span>
              </h2>
              <p className="text-xs text-slate-500 mt-0.5">
                Virtual machines, storage accounts, and networking infrastructure discovered in selected resource groups.
              </p>
            </div>
          </div>

          {availableOtherResources.length === 0 ? (
            <div className="p-6 text-center text-xs text-slate-500 bg-slate-50 rounded-xl border border-dashed border-slate-200">
              No additional standalone resources in currently selected resource groups.
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3">
              {availableOtherResources.map((res) => {
                const isChecked = selectedOtherResources.includes(res.id);
                return (
                  <div
                    key={res.id}
                    onClick={() => handleToggleOtherResource(res.id)}
                    className={`p-3 rounded-xl border transition cursor-pointer flex items-center gap-2.5 text-xs ${
                      isChecked
                        ? "border-slate-500 bg-slate-50 ring-1 ring-slate-400/20"
                        : "border-slate-200 hover:border-slate-300 bg-white"
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={isChecked}
                      onChange={() => {}}
                      className="rounded text-slate-700 focus:ring-slate-500 w-4 h-4"
                    />
                    <div className="min-w-0 flex-1">
                      <span className="font-semibold text-navy-900 block truncate">{res.name}</span>
                      <span className="text-[10px] text-slate-400 block truncate">{res.type.split("/")[1]}</span>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* SECTION 6: DYNAMIC CONFIGURATION SUMMARY BAR (STICKY BOTTOM ACTION STRIP) */}
      {(() => {
        const rawProv = activeConnection?.provider || activeScope?.provider;
        const currentProv: CloudProvider = (rawProv === "aws" || rawProv === "gcp") ? rawProv : "azure";
        const isAzure = currentProv === "azure";
        const term = getCloudTerminology(currentProv);

        return (
          <div className="sticky bottom-0 z-30 -mx-4 sm:-mx-6 lg:-mx-8 bg-white/95 backdrop-blur-md border-t border-slate-200 py-3 px-4 sm:px-6 lg:px-8 shadow-[0_-4px_12px_rgba(15,23,42,0.06)]" data-testid="config-action-bar">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 pr-16">
              {/* Dynamic Selection Counts */}
              <div className="flex flex-wrap items-center gap-3 text-xs">
                <span className="font-semibold text-slate-500 text-xs">Selection scope</span>
                {isAzure ? (
                  <>
                    <span className="px-2.5 py-1 rounded-lg bg-blue-50 text-blue-800 border border-blue-200 font-semibold">
                      {selectedSubIds.length} Subscriptions
                    </span>
                    <span className="px-2.5 py-1 rounded-lg bg-indigo-50 text-indigo-800 border border-indigo-200 font-semibold">
                      {selectedRgNames.length} Resource Groups
                    </span>
                    <span className="px-2.5 py-1 rounded-lg bg-orange-50 text-orange-800 border border-orange-200 font-semibold">
                      {selectedWorkspaceIds.length} Databricks
                    </span>
                    <span className="px-2.5 py-1 rounded-lg bg-teal-50 text-teal-800 border border-teal-200 font-semibold">
                      {selectedFabricWorkspaceIds.length} Fabric
                    </span>
                    <span className="px-2.5 py-1 rounded-lg bg-slate-100 text-slate-700 border border-slate-200 font-medium">
                      {selectedOtherResources.length} Other Resources
                    </span>
                  </>
                ) : (
                  <>
                    <span className="px-2.5 py-1 rounded-lg bg-blue-50 text-blue-800 border border-blue-200 font-semibold">
                      1 {term.primaryScope.singular} Active ({activeConnection?.scope_id || activeScope?.scope_id || "-"})
                    </span>
                    {availableDatabricksWorkspaces.length > 0 && (
                      <span className="px-2.5 py-1 rounded-lg bg-orange-50 text-orange-800 border border-orange-200 font-semibold">
                        {selectedWorkspaceIds.length} Databricks Workspaces
                      </span>
                    )}
                  </>
                )}
              </div>

              {/* Action Buttons */}
              <div className="flex items-center gap-2">
                {isAzure && (
                  <button
                    type="button"
                    onClick={() => setIsClearConfirmOpen(true)}
                    className="px-3 py-2 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-slate-600 text-xs font-semibold transition"
                  >
                    Clear Selection
                  </button>
                )}
                <button
                  type="button"
                  onClick={handleSaveConfiguration}
                  className="px-4 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-bold transition shadow-2xs"
                >
                  Save Configuration
                </button>
                <button
                  type="button"
                  onClick={handleProceedToMonitoring}
                  className="px-5 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-bold transition shadow-md flex items-center gap-1.5"
                >
                  <span>Continue to Monitoring</span>
                  <ArrowRight className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
          </div>
        );
      })()}

      {/* MODAL: CLEAR CONFIRMATION */}
      {isClearConfirmOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-950/60 backdrop-blur-xs p-4 animate-in fade-in duration-150">
          <div className="bg-white rounded-2xl border border-slate-200 max-w-sm w-full p-6 shadow-2xl space-y-4">
            <div className="flex items-center gap-2.5 pb-2 border-b border-slate-100">
              <AlertTriangle className="w-5 h-5 text-amber-500 shrink-0" />
              <h3 className="font-bold text-sm text-navy-950">Clear Resource Selection?</h3>
            </div>
            <p className="text-xs text-slate-600 leading-relaxed">
              This will unselect all subscriptions, resource groups, and workspace integrations. You will need to select at least one resource before running FinOps analytics.
            </p>
            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100">
              <button
                type="button"
                onClick={() => setIsClearConfirmOpen(false)}
                className="px-3 py-1.5 rounded-lg border border-slate-200 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => {
                  handleClearAllSubs();
                  setIsClearConfirmOpen(false);
                }}
                className="px-3.5 py-1.5 rounded-lg bg-rose-600 text-white text-xs font-bold hover:bg-rose-700"
              >
                Clear All
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
