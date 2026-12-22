"use client";

import React, { useMemo, useState } from "react";
import {
  Cpu,
  Database,
  DollarSign,
  HardDrive,
  Search,
  Server,
  ShieldAlert,
  Zap,
} from "lucide-react";
import type {
  BillingSummaryResponse,
  ComputeWarehousesData,
  CostExplorerData,
  DataStorageData,
  DatabricksConnection,
  DiscoveredResourceItem,
  FinOpsKpiMetric,
  SettingsIntegrationsData,
} from "@/types";
import type { SourceCurrency } from "@/lib/billing";
import { costBasisLabel, formatSourceMoney } from "@/lib/billing";
import { DataAvailabilityIndicator } from "@/components/shared/DataAvailabilityIndicator";
import { DataFreshnessIndicator } from "@/components/shared/DataFreshnessIndicator";
import { ProvenanceBanner } from "@/components/shared/FinOpsProvenance";
import { NULL_LABEL, resolveMetric } from "@/lib/availability";
import { fmtMoney, fmtNumber } from "@/lib/finopsProvenance";

export interface CostDbuIntelligenceScreenProps {
  workspaceId: string;
  costData: CostExplorerData | null;
  computeData: ComputeWarehousesData | null;
  storageData: DataStorageData | null;
  settingsData: SettingsIntegrationsData | null;
  billingSummary: BillingSummaryResponse | null;
  availableConnections: DatabricksConnection[];
  sourceCurrency: SourceCurrency;
  isLoading: boolean;
  error: string | null;
  onSelectKpi: (key: string, metric: FinOpsKpiMetric) => void;
  onSelectResource: (resource: DiscoveredResourceItem) => void;
}

type ComputeTab = "sku" | "clusters" | "warehouses" | "jobs" | "ledger" | "pricing";

function toNum(v: unknown): number | null {
  if (typeof v === "number" && Number.isFinite(v)) return v;
  if (typeof v === "string" && v.trim() !== "") {
    const parsed = Number(v);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

export const CostDbuIntelligenceScreen: React.FC<CostDbuIntelligenceScreenProps> = ({
  workspaceId,
  costData,
  computeData,
  storageData,
  settingsData,
  billingSummary,
  availableConnections,
  sourceCurrency,
  isLoading,
  error,
  onSelectKpi,
  onSelectResource,
}) => {
  const [activeTab, setActiveTab] = useState<ComputeTab>("sku");
  const [searchTerm, setSearchTerm] = useState<string>("");
  const [skuFilter, setSkuFilter] = useState<string>("all");

  const formatCost = (amt: number | null | undefined): string =>
    amt === null || amt === undefined || !Number.isFinite(amt)
      ? NULL_LABEL
      : formatSourceMoney(amt, sourceCurrency);

  const observedAt = billingSummary?.last_refreshed ?? null;
  const totalDbu = billingSummary ? toNum(billingSummary.net_dbu ?? billingSummary.total_dbu) : null;
  const dbuCost =
    billingSummary?.total_spend_verified !== undefined && billingSummary?.total_spend_verified !== null
      ? billingSummary.total_spend_verified
      : costData?.kpis?.total_cost?.value ?? null;

  const effectiveDbuRate =
    dbuCost !== null &&
    totalDbu !== null &&
    totalDbu > 0 &&
    !sourceCurrency.mixed &&
    Boolean(sourceCurrency.code)
      ? dbuCost / totalDbu
      : null;

  const dbuResolved = resolveMetric({
    value: isLoading && !billingSummary ? null : totalDbu,
    state:
      isLoading && !billingSummary
        ? "loading"
        : billingSummary?.data_status === "NO_DATA"
        ? "no_data_observed"
        : totalDbu !== null
        ? "available"
        : "no_data_observed",
    observedAt,
    reason:
      billingSummary?.data_status === "NO_DATA"
        ? "No DBU usage rows recorded in the selected date range."
        : "DBU consumption unavailable until billing ingestion runs.",
  });

  const dbuCostResolved = resolveMetric({
    value: isLoading && !billingSummary && !costData ? null : dbuCost,
    state:
      isLoading && !billingSummary && !costData
        ? "loading"
        : billingSummary?.spend_complete === false
        ? "partial_data"
        : dbuCost !== null
        ? "estimated"
        : "no_data_observed",
    coverage:
      billingSummary?.pricing_coverage_pct != null ? billingSummary.pricing_coverage_pct / 100 : null,
    observedAt,
    reason: costBasisLabel(billingSummary?.cost_basis),
  });

  const rateResolved = resolveMetric({
    value: isLoading && !billingSummary ? null : effectiveDbuRate,
    state:
      isLoading && !billingSummary
        ? "loading"
        : effectiveDbuRate !== null
        ? billingSummary?.spend_complete === false
          ? "partial_data"
          : "estimated"
        : "no_data_observed",
    observedAt,
    reason:
      effectiveDbuRate === null
        ? "Requires priced single-currency spend and positive net DBU."
        : "Derived as Verified/Estimated Spend ÷ Net DBU.",
  });

  const storageKpi =
    storageData?.kpis?.total_storage_gb ??
    storageData?.kpis?.total_storage_tb ??
    Object.values(storageData?.kpis ?? {})[0];
  const storageResolved = resolveMetric({
    value: isLoading && !storageData ? null : storageKpi?.value ?? null,
    state:
      isLoading && !storageData
        ? "loading"
        : storageKpi?.value !== null && storageKpi?.value !== undefined
        ? "available"
        : "no_data_observed",
    observedAt: storageKpi?.last_refreshed ?? observedAt,
    reason: storageKpi?.reason ?? "Storage GB/TB telemetry kept separate from DBU.",
  });

  const skuRows = useMemo(() => {
    const raw = billingSummary?.dbu_by_sku ?? [];
    return raw.map((row) => ({
      sku: String(row.sku ?? row.sku_name ?? "Unknown SKU"),
      product: String(row.product ?? row.billing_origin_product ?? "—"),
      dbu: toNum(row.total_dbu ?? row.dbu ?? row.usage_quantity),
      cost: toNum(row.total_cost ?? row.spend ?? row.cost),
    }));
  }, [billingSummary]);

  const productFamilies = costData?.cost_by_product_family ?? [];
  const ledger = useMemo(() => costData?.billing_ledger ?? [], [costData]);
  const clusters = computeData?.clusters ?? [];
  const warehouses = computeData?.warehouses ?? [];
  const jobs = computeData?.jobs ?? [];
  const rateCards = settingsData?.rate_cards ?? [];

  const uniqueSkus = useMemo(() => {
    const set = new Set<string>();
    skuRows.forEach((r) => set.add(r.sku));
    ledger.forEach((l) => set.add(l.sku));
    return Array.from(set);
  }, [skuRows, ledger]);

  const q = searchTerm.trim().toLowerCase();

  const filteredLedger = ledger.filter((row) => {
    const matchesSku = skuFilter === "all" || row.sku === skuFilter;
    const matchesQuery =
      !q ||
      row.sku.toLowerCase().includes(q) ||
      row.product.toLowerCase().includes(q) ||
      row.workspace.toLowerCase().includes(q) ||
      row.owner_tag.toLowerCase().includes(q);
    return matchesSku && matchesQuery;
  });

  const filteredClusters = clusters.filter(
    (c) => !q || c.name.toLowerCase().includes(q) || c.owner.toLowerCase().includes(q) || c.cluster_id.toLowerCase().includes(q)
  );
  const filteredWarehouses = warehouses.filter(
    (w) => !q || w.name.toLowerCase().includes(q) || w.warehouse_id.toLowerCase().includes(q)
  );
  const filteredJobs = jobs.filter(
    (j) => !q || j.name.toLowerCase().includes(q) || j.job_id.toLowerCase().includes(q)
  );

  const openResourceDrawer = (
    id: string,
    name: string,
    type: DiscoveredResourceItem["resource_type"],
    state: string,
    extra: Record<string, string | number | null | undefined>
  ) => {
    onSelectResource({
      id,
      name,
      resource_type: type,
      workspace_id: workspaceId,
      status: state,
      source_api: "databricks_compute",
      discovered_at: observedAt ?? new Date().toISOString(),
      metadata: extra,
    });
  };

  return (
    <div className="space-y-6" data-testid="screen-cost-dbu">
      {error && !costData && !computeData && (
        <div
          className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs text-rose-900 flex items-start gap-2.5"
          role="alert"
        >
          <ShieldAlert className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
          <div>
            <div className="font-bold">Cost & DBU telemetry failed to load</div>
            <div className="text-rose-700 mt-0.5">{error}</div>
          </div>
        </div>
      )}

      <ProvenanceBanner provenance={costData?.provenance ?? computeData?.provenance} />

      {/* Unit Separation Notice */}
      <div className="rounded-xl border border-blue-200 bg-blue-50/70 px-4 py-2.5 text-xs text-blue-950 flex flex-wrap items-center justify-between gap-2">
        <span>
          <strong>Unit Integrity Enforced:</strong> Compute <strong>DBU</strong>, Storage/Network <strong>GB</strong>, and{" "}
          <strong>DSU</strong> metrics are tracked in separate dimensions and never combined into a single unitless total.
        </span>
        <DataFreshnessIndicator observedAt={observedAt} />
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        {/* DBU Consumption */}
        <button
          type="button"
          onClick={() => {
            const metric = costData?.kpis?.total_dbu ?? computeData?.kpis?.total_dbu;
            if (metric) onSelectKpi("total_dbu", metric);
          }}
          className="text-left rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs hover:border-brand-300 transition space-y-2"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#667085]">Net DBU Consumption</span>
            <span className="px-2 py-0.5 rounded bg-blue-50 text-blue-700 text-[10px] font-bold">DBU</span>
          </div>
          {dbuResolved.state === "loading" ? (
            <div className="h-8 w-28 rounded bg-slate-100 animate-pulse" />
          ) : (
            <div className="flex flex-wrap items-baseline gap-2">
              <span className={`text-2xl font-extrabold tabular-nums ${dbuResolved.value === null ? "text-slate-400" : "text-[#182230]"}`}>
                {dbuResolved.value === null ? NULL_LABEL : `${dbuResolved.value.toLocaleString()} DBU`}
              </span>
              <DataAvailabilityIndicator state={dbuResolved.state} reason={dbuResolved.reason} />
            </div>
          )}
          <div className="text-[11px] text-[#667085]">
            Gross: {billingSummary ? fmtNumber(billingSummary.total_dbu, " DBU") : NULL_LABEL} · Retractions:{" "}
            {billingSummary ? fmtNumber(billingSummary.retraction_dbu, " DBU") : NULL_LABEL}
          </div>
        </button>

        {/* DBU-Specific Cost */}
        <button
          type="button"
          onClick={() => {
            const metric = costData?.kpis?.total_cost ?? costData?.kpis?.total_spend;
            if (metric) onSelectKpi("dbu_cost", metric);
          }}
          className="text-left rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs hover:border-brand-300 transition space-y-2"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#667085]">DBU-Specific Cost</span>
            <DollarSign className="w-4 h-4 text-emerald-600" />
          </div>
          {dbuCostResolved.state === "loading" ? (
            <div className="h-8 w-28 rounded bg-slate-100 animate-pulse" />
          ) : (
            <div className="flex flex-wrap items-baseline gap-2">
              <span className={`text-2xl font-extrabold tabular-nums ${dbuCostResolved.value === null ? "text-slate-400" : "text-[#182230]"}`}>
                {dbuCostResolved.value === null ? NULL_LABEL : formatCost(dbuCostResolved.value)}
              </span>
              <DataAvailabilityIndicator
                state={dbuCostResolved.state}
                reason={dbuCostResolved.reason}
                coverage={dbuCostResolved.coverage}
              />
            </div>
          )}
          <div className="text-[11px] text-[#667085] truncate">{costBasisLabel(billingSummary?.cost_basis)}</div>
        </button>

        {/* Effective DBU Rate */}
        <div className="rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#667085]">Effective DBU Rate</span>
            <Zap className="w-4 h-4 text-bm-orange" />
          </div>
          {rateResolved.state === "loading" ? (
            <div className="h-8 w-24 rounded bg-slate-100 animate-pulse" />
          ) : (
            <div className="flex flex-wrap items-baseline gap-2">
              <span className={`text-2xl font-extrabold tabular-nums ${rateResolved.value === null ? "text-slate-400" : "text-[#182230]"}`}>
                {rateResolved.value === null ? NULL_LABEL : `${formatCost(rateResolved.value)}/DBU`}
              </span>
              <DataAvailabilityIndicator state={rateResolved.state} reason={rateResolved.reason} />
            </div>
          )}
          <div className="text-[11px] text-[#667085]">Weighted blended rate across active SKUs</div>
        </div>

        {/* Storage Volume (GB/TB Separate) */}
        <button
          type="button"
          onClick={() => {
            if (storageKpi) onSelectKpi("storage_volume", storageKpi);
          }}
          className="text-left rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs hover:border-brand-300 transition space-y-2"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#667085]">Storage Volume (Separate)</span>
            <span className="px-2 py-0.5 rounded bg-teal-50 text-bm-teal text-[10px] font-bold">
              {storageKpi?.unit || "GB / TB"}
            </span>
          </div>
          {storageResolved.state === "loading" ? (
            <div className="h-8 w-24 rounded bg-slate-100 animate-pulse" />
          ) : (
            <div className="flex flex-wrap items-baseline gap-2">
              <span className={`text-2xl font-extrabold tabular-nums ${storageResolved.value === null ? "text-slate-400" : "text-[#182230]"}`}>
                {storageResolved.value === null
                  ? NULL_LABEL
                  : storageKpi?.formatted_value || `${storageResolved.value.toLocaleString()} ${storageKpi?.unit ?? "GB"}`}
              </span>
              <DataAvailabilityIndicator state={storageResolved.state} reason={storageResolved.reason} />
            </div>
          )}
          <div className="text-[11px] text-[#667085] flex items-center gap-1">
            <HardDrive className="w-3 h-3" />
            <span>Tracked independently of DBU & DSU</span>
          </div>
        </button>
      </div>

      {/* Filter & Sub-Navigation Bar */}
      <div className="rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs space-y-4">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
          <div className="flex items-center gap-1.5 flex-wrap">
            {(
              [
                ["sku", "SKU & Product Mix"],
                ["clusters", `Clusters (${clusters.length})`],
                ["warehouses", `SQL Warehouses (${warehouses.length})`],
                ["jobs", `Jobs (${jobs.length})`],
                ["ledger", `Billing Ledger (${ledger.length})`],
                ["pricing", "Historical Pricing & Rate Card"],
              ] as Array<[ComputeTab, string]>
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                onClick={() => setActiveTab(id)}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition ${
                  activeTab === id
                    ? "bg-brand-600 text-white shadow-2xs"
                    : "bg-slate-100 text-[#344054] hover:bg-slate-200"
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                placeholder="Search SKU, cluster, job, owner..."
                className="pl-8 pr-3 py-1.5 rounded-lg border border-[#e5eaf1] text-xs w-56 focus:outline-none focus:border-brand-500"
              />
            </div>
            {uniqueSkus.length > 0 && activeTab === "ledger" && (
              <select
                value={skuFilter}
                onChange={(e) => setSkuFilter(e.target.value)}
                className="px-2.5 py-1.5 rounded-lg border border-[#e5eaf1] text-xs bg-white"
              >
                <option value="all">All SKUs</option>
                {uniqueSkus.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </select>
            )}
          </div>
        </div>

        {/* Tab 1: SKU & Product Distribution */}
        {activeTab === "sku" && (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            <div className="lg:col-span-7 overflow-x-auto">
              <h3 className="text-xs font-bold uppercase tracking-wider text-[#667085] mb-2">
                SKU Distribution (DBU & Cost)
              </h3>
              {skuRows.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500">
                  No SKU-level DBU records observed for this workspace and period.
                </div>
              ) : (
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-[#e5eaf1] bg-slate-50 text-[10px] font-bold uppercase text-[#667085]">
                      <th className="py-2 px-3">SKU</th>
                      <th className="py-2 px-3">Product</th>
                      <th className="py-2 px-3 text-right">Volume (DBU)</th>
                      <th className="py-2 px-3 text-right">Cost</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#e5eaf1]">
                    {skuRows.map((row, idx) => (
                      <tr key={`${row.sku}-${idx}`} className="hover:bg-slate-50">
                        <td className="py-2.5 px-3 font-mono font-semibold text-[#182230]">{row.sku}</td>
                        <td className="py-2.5 px-3 text-[#667085]">{row.product}</td>
                        <td className="py-2.5 px-3 text-right tabular-nums">
                          {row.dbu !== null ? `${row.dbu.toLocaleString()} DBU` : NULL_LABEL}
                        </td>
                        <td className="py-2.5 px-3 text-right tabular-nums font-semibold">
                          {row.cost !== null ? formatCost(row.cost) : NULL_LABEL}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>

            <div className="lg:col-span-5 space-y-3">
              <h3 className="text-xs font-bold uppercase tracking-wider text-[#667085]">
                Product Family Breakdown
              </h3>
              {productFamilies.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500">
                  No product family breakdown available.
                </div>
              ) : (
                <div className="space-y-2.5">
                  {productFamilies.map((pf) => (
                    <div key={pf.product} className="p-3 rounded-xl border border-[#e5eaf1] bg-slate-50/50 space-y-1">
                      <div className="flex justify-between text-xs font-semibold">
                        <span>{pf.product}</span>
                        <span className="tabular-nums">
                          {formatCost(pf.cost)} ({pf.share.toFixed(1)}%)
                        </span>
                      </div>
                      <div className="w-full h-1.5 rounded-full bg-slate-200 overflow-hidden">
                        <div
                          className="h-full bg-brand-600 rounded-full"
                          style={{ width: `${Math.min(100, Math.max(2, pf.share))}%` }}
                        />
                      </div>
                    </div>
                  ))}
                </div>
              )}

              <div className="pt-2">
                <h3 className="text-xs font-bold uppercase tracking-wider text-[#667085] mb-2">
                  Connected Workspaces ({availableConnections.length})
                </h3>
                <div className="space-y-1.5">
                  {availableConnections.map((ws) => (
                    <div
                      key={ws.connection_id}
                      className="flex items-center justify-between text-xs px-3 py-2 rounded-lg border border-[#e5eaf1]"
                    >
                      <span className="font-semibold text-[#182230]">{ws.workspace_name}</span>
                      <span className="text-[11px] uppercase text-[#667085]">
                        {ws.cloud || "azure"} · {ws.environment || "prod"}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Tab 2: Clusters */}
        {activeTab === "clusters" && (
          <div className="overflow-x-auto">
            {filteredClusters.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500">
                No cluster telemetry found for the current filter.
              </div>
            ) : (
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[#e5eaf1] bg-slate-50 text-[10px] font-bold uppercase text-[#667085]">
                    <th className="py-2 px-3">Cluster</th>
                    <th className="py-2 px-3">Type & Node</th>
                    <th className="py-2 px-3">Owner</th>
                    <th className="py-2 px-3 text-right">DBU MTD</th>
                    <th className="py-2 px-3 text-right">Cost MTD</th>
                    <th className="py-2 px-3">State</th>
                    <th className="py-2 px-3">Finding</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#e5eaf1]">
                  {filteredClusters.map((c) => (
                    <tr
                      key={c.cluster_id}
                      onClick={() => openResourceDrawer(c.cluster_id, c.name, "cluster", c.state, c)}
                      className="hover:bg-blue-50/40 cursor-pointer"
                    >
                      <td className="py-2.5 px-3 font-semibold text-brand-700 flex items-center gap-1.5">
                        <Server className="w-3.5 h-3.5 shrink-0" />
                        <span>{c.name}</span>
                      </td>
                      <td className="py-2.5 px-3 text-[#667085]">{c.type} · {c.node_profile}</td>
                      <td className="py-2.5 px-3 text-[#667085]">{c.owner}</td>
                      <td className="py-2.5 px-3 text-right tabular-nums">
                        {c.dbu_mtd !== null ? `${c.dbu_mtd.toLocaleString()} DBU` : NULL_LABEL}
                      </td>
                      <td className="py-2.5 px-3 text-right tabular-nums font-semibold">
                        {c.cost_mtd !== null ? fmtMoney(c.cost_mtd) : NULL_LABEL}
                      </td>
                      <td className="py-2.5 px-3">{c.state}</td>
                      <td className="py-2.5 px-3 text-[#667085] max-w-xs truncate">{c.finding}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}

        {/* Tab 3: SQL Warehouses */}
        {activeTab === "warehouses" && (
          <div className="overflow-x-auto">
            {filteredWarehouses.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500">
                No SQL warehouse telemetry found for the current filter.
              </div>
            ) : (
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[#e5eaf1] bg-slate-50 text-[10px] font-bold uppercase text-[#667085]">
                    <th className="py-2 px-3">SQL Warehouse</th>
                    <th className="py-2 px-3">Class & Size</th>
                    <th className="py-2 px-3">Utilization</th>
                    <th className="py-2 px-3 text-right">Auto-Stop</th>
                    <th className="py-2 px-3 text-right">Cost MTD</th>
                    <th className="py-2 px-3">State</th>
                    <th className="py-2 px-3">Recommendation</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#e5eaf1]">
                  {filteredWarehouses.map((w) => (
                    <tr
                      key={w.warehouse_id}
                      onClick={() => openResourceDrawer(w.warehouse_id, w.name, "sql_warehouse", w.state, w)}
                      className="hover:bg-blue-50/40 cursor-pointer"
                    >
                      <td className="py-2.5 px-3 font-semibold text-brand-700 flex items-center gap-1.5">
                        <Database className="w-3.5 h-3.5 shrink-0" />
                        <span>{w.name}</span>
                      </td>
                      <td className="py-2.5 px-3 text-[#667085]">{w.warehouse_class} · {w.size}</td>
                      <td className="py-2.5 px-3">{w.avg_utilization}</td>
                      <td className="py-2.5 px-3 text-right tabular-nums">
                        {w.auto_stop_mins !== null ? `${w.auto_stop_mins}m` : NULL_LABEL}
                      </td>
                      <td className="py-2.5 px-3 text-right tabular-nums font-semibold">
                        {w.cost_mtd !== null ? fmtMoney(w.cost_mtd) : NULL_LABEL}
                      </td>
                      <td className="py-2.5 px-3">{w.state}</td>
                      <td className="py-2.5 px-3 text-[#667085] max-w-xs truncate">{w.recommendation}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}

        {/* Tab 4: Jobs */}
        {activeTab === "jobs" && (
          <div className="overflow-x-auto">
            {filteredJobs.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500">
                No job cost telemetry found for the current filter.
              </div>
            ) : (
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[#e5eaf1] bg-slate-50 text-[10px] font-bold uppercase text-[#667085]">
                    <th className="py-2 px-3">Job Name</th>
                    <th className="py-2 px-3 text-right">Runs</th>
                    <th className="py-2 px-3">Success Rate</th>
                    <th className="py-2 px-3 text-right">DBU / Run</th>
                    <th className="py-2 px-3 text-right">Cost / Run</th>
                    <th className="py-2 px-3">Signal</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#e5eaf1]">
                  {filteredJobs.map((j) => (
                    <tr
                      key={j.job_id}
                      onClick={() => openResourceDrawer(j.job_id, j.name, "job", j.signal, j)}
                      className="hover:bg-blue-50/40 cursor-pointer"
                    >
                      <td className="py-2.5 px-3 font-semibold text-brand-700 flex items-center gap-1.5">
                        <Cpu className="w-3.5 h-3.5 shrink-0" />
                        <span>{j.name}</span>
                      </td>
                      <td className="py-2.5 px-3 text-right tabular-nums">
                        {j.runs !== null ? j.runs.toLocaleString() : NULL_LABEL}
                      </td>
                      <td className="py-2.5 px-3">{j.success_rate}</td>
                      <td className="py-2.5 px-3 text-right tabular-nums">
                        {j.dbu_per_run !== null ? `${j.dbu_per_run.toLocaleString()} DBU` : NULL_LABEL}
                      </td>
                      <td className="py-2.5 px-3 text-right tabular-nums font-semibold">
                        {j.cost_per_run !== null ? fmtMoney(j.cost_per_run) : NULL_LABEL}
                      </td>
                      <td className="py-2.5 px-3 text-[#667085]">{j.signal}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}

        {/* Tab 5: Billing Ledger */}
        {activeTab === "ledger" && (
          <div className="overflow-x-auto">
            {filteredLedger.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500">
                No billing ledger rows match the current filter.
              </div>
            ) : (
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[#e5eaf1] bg-slate-50 text-[10px] font-bold uppercase text-[#667085]">
                    <th className="py-2 px-3">Date</th>
                    <th className="py-2 px-3">Product / SKU</th>
                    <th className="py-2 px-3">Workspace</th>
                    <th className="py-2 px-3 text-right">Usage Qty (Unit)</th>
                    <th className="py-2 px-3 text-right">List Cost</th>
                    <th className="py-2 px-3 text-right">Effective Cost</th>
                    <th className="py-2 px-3">Owner Tag</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#e5eaf1]">
                  {filteredLedger.slice(0, 50).map((row, idx) => (
                    <tr key={`${row.date}-${row.sku}-${idx}`} className="hover:bg-slate-50">
                      <td className="py-2.5 px-3 font-mono text-[#667085]">{row.date}</td>
                      <td className="py-2.5 px-3">
                        <div className="font-semibold text-[#182230]">{row.product}</div>
                        <div className="font-mono text-[10px] text-[#667085]">{row.sku}</div>
                      </td>
                      <td className="py-2.5 px-3 text-[#667085]">{row.workspace}</td>
                      <td className="py-2.5 px-3 text-right tabular-nums">
                        {row.usage_qty.toLocaleString()} {row.unit}
                      </td>
                      <td className="py-2.5 px-3 text-right tabular-nums">{formatCost(row.list_cost)}</td>
                      <td className="py-2.5 px-3 text-right tabular-nums font-semibold">
                        {formatCost(row.effective_cost)}
                      </td>
                      <td className="py-2.5 px-3 text-[#667085]">{row.owner_tag || "Unassigned"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}

        {/* Tab 6: Historical Pricing & Rate Card */}
        {activeTab === "pricing" && (
          <div className="overflow-x-auto">
            {rateCards.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500">
                No historical rate card records available for this workspace.
              </div>
            ) : (
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[#e5eaf1] bg-slate-50 text-[10px] font-bold uppercase text-[#667085]">
                    <th className="py-2 px-3">Provider</th>
                    <th className="py-2 px-3">SKU Family</th>
                    <th className="py-2 px-3">Region</th>
                    <th className="py-2 px-3">List Rate</th>
                    <th className="py-2 px-3">Contract Rate</th>
                    <th className="py-2 px-3">Discount</th>
                    <th className="py-2 px-3">Effective Date</th>
                    <th className="py-2 px-3">Source</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#e5eaf1]">
                  {rateCards.map((r, idx) => (
                    <tr key={`${r.sku_family}-${idx}`} className="hover:bg-slate-50">
                      <td className="py-2.5 px-3 font-semibold">{r.provider}</td>
                      <td className="py-2.5 px-3 font-mono">{r.sku_family}</td>
                      <td className="py-2.5 px-3 text-[#667085]">{r.region}</td>
                      <td className="py-2.5 px-3 tabular-nums">{r.list_rate}</td>
                      <td className="py-2.5 px-3 tabular-nums">{r.contract_rate}</td>
                      <td className="py-2.5 px-3">{r.discount}</td>
                      <td className="py-2.5 px-3 text-[#667085]">{r.effective_date}</td>
                      <td className="py-2.5 px-3 text-[#667085]">{r.source}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}
      </div>

    </div>
  );
};
