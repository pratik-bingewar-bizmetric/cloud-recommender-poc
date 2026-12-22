"use client";

import React from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  Clock,
  DollarSign,
  Layers,
  PiggyBank,
  ShieldAlert,
  TrendingUp,
} from "lucide-react";
import type {
  AnomalyDetectionData,
  BillingIngestionStatusResponse,
  BillingSummaryResponse,
  DatabricksConnection,
  ExecutiveOverviewData,
  FinOpsKpiMetric,
  ForecastBudgetsData,
  OptimizationAdvisorData,
} from "@/types";
import type { SourceCurrency } from "@/lib/billing";
import { costBasisLabel, formatSourceMoney, isInvoicedBasis } from "@/lib/billing";
import { DataFreshnessIndicator } from "@/components/shared/DataFreshnessIndicator";
import { DataAvailabilityIndicator } from "@/components/shared/DataAvailabilityIndicator";
import { ProvenanceBanner } from "@/components/shared/FinOpsProvenance";
import { FinOpsAiAnalysisSection } from "@/components/shared/FinOpsAiAnalysisSection";
import { fmtMoney, statusBadgeClass, statusLabel } from "@/lib/finopsProvenance";
import { NULL_LABEL, resolveMetric } from "@/lib/availability";

export type FinOpsScreenId =
  | "executive"
  | "cost_dbu"
  | "ai_tokens"
  | "optimization"
  | "anomalies";

export interface ExecutiveCostScreenProps {
  workspaceId: string;
  overviewData: ExecutiveOverviewData | null;
  forecastData: ForecastBudgetsData | null;
  advisorData: OptimizationAdvisorData | null;
  anomalyData: AnomalyDetectionData | null;
  billingSummary: BillingSummaryResponse | null;
  ingestionStatus: BillingIngestionStatusResponse | null;
  availableConnections: DatabricksConnection[];
  sourceCurrency: SourceCurrency;
  isLoading: boolean;
  error: string | null;
  refreshError: string | null;
  onSelectKpi: (key: string, metric: FinOpsKpiMetric) => void;
  onNavigateScreen: (screen: FinOpsScreenId) => void;
  onInspectIngestion: () => void;
  onSelectWorkspace?: (workspaceId: string) => void;
}

function buildFallbackMetric(
  id: string,
  value: number | null,
  formattedValue: string,
  unit: string,
  source: string,
  status: FinOpsKpiMetric["status"],
  workspaceId: string,
  reason?: string | null,
  observedAt?: string | null
): FinOpsKpiMetric {
  return {
    metric_id: id,
    value,
    formatted_value: formattedValue,
    unit,
    status,
    data_freshness: observedAt ? `Observed ${observedAt}` : "Unavailable",
    source,
    workspace_id: workspaceId,
    last_refreshed: observedAt ?? null,
    configuration_version: 1,
    calculation_version: "1.0",
    coverage: billingSummaryCoverage(value),
    reason: reason ?? null,
  };
}

function billingSummaryCoverage(value: number | null): number {
  return value === null ? 0 : 1;
}

export const ExecutiveCostScreen: React.FC<ExecutiveCostScreenProps> = ({
  workspaceId,
  overviewData,
  forecastData,
  advisorData,
  anomalyData,
  billingSummary,
  ingestionStatus,
  availableConnections,
  sourceCurrency,
  isLoading,
  error,
  refreshError,
  onSelectKpi,
  onNavigateScreen,
  onInspectIngestion,
  onSelectWorkspace,
}) => {
  const formatCost = (amt: number | null | undefined): string =>
    amt === null || amt === undefined || !Number.isFinite(amt)
      ? NULL_LABEL
      : formatSourceMoney(amt, sourceCurrency);

  const kpis = overviewData?.kpis ?? {};
  const observedAt =
    billingSummary?.last_refreshed ??
    ingestionStatus?.last_successful_ingestion ??
    kpis.total_spend_mtd?.last_refreshed ??
    null;

  // Provider-reported vs Estimated Cost
  const providerReportedCost =
    billingSummary?.total_spend_verified !== undefined
      ? billingSummary.total_spend_verified
      : null;
  const isInvoiced = isInvoicedBasis(billingSummary?.cost_basis);
  const pricingCoverage = billingSummary?.pricing_coverage_pct ?? null;
  const basisText = costBasisLabel(billingSummary?.cost_basis);

  const estimatedSpendMetric = kpis.total_spend_mtd ?? kpis.estimated_monthly_cost;
  const budgetUtilMetric =
    forecastData?.kpis?.budget_utilization ?? kpis.budget_utilization ?? kpis.budget_burn_pct;
  const potentialSavingsMetric =
    advisorData?.kpis?.total_potential_savings ?? kpis.potential_savings ?? kpis.optimization_potential;
  const activeAnomaliesMetric =
    anomalyData?.kpis?.active_anomalies ?? kpis.active_anomalies ?? kpis.open_anomalies;

  // Resolved availability for Provider-Reported Spend
  const providerSpendResolved = resolveMetric({
    value: isLoading && !billingSummary ? null : providerReportedCost,
    state:
      isLoading && !billingSummary
        ? "loading"
        : billingSummary?.data_status === "NO_DATA"
        ? "no_data_observed"
        : billingSummary?.spend_complete === false
        ? "partial_data"
        : providerReportedCost !== null && !isInvoiced
        ? "estimated"
        : providerReportedCost !== null
        ? "available"
        : "no_data_observed",
    coverage: pricingCoverage !== null ? pricingCoverage / 100 : null,
    observedAt,
    reason:
      billingSummary?.data_status === "NO_DATA"
        ? "No billing rows recorded in the selected date range."
        : providerReportedCost === null
        ? "Verified spend unavailable until billing rows are ingested and priced."
        : basisText,
  });

  // Resolved availability for Budget Utilization
  const budgetResolved = resolveMetric({
    value: isLoading && !overviewData && !forecastData ? null : budgetUtilMetric?.value ?? null,
    state:
      isLoading && !overviewData && !forecastData
        ? "loading"
        : budgetUtilMetric?.value !== null && budgetUtilMetric?.value !== undefined
        ? budgetUtilMetric.status === "ESTIMATED"
          ? "estimated"
          : "available"
        : "no_data_observed",
    observedAt: budgetUtilMetric?.last_refreshed ?? observedAt,
    reason: budgetUtilMetric?.reason ?? budgetUtilMetric?.caveats ?? "No budget baseline configured for this scope.",
  });

  // Resolved availability for Potential Savings
  const savingsResolved = resolveMetric({
    value: isLoading && !overviewData && !advisorData ? null : potentialSavingsMetric?.value ?? null,
    state:
      isLoading && !overviewData && !advisorData
        ? "loading"
        : potentialSavingsMetric?.value !== null && potentialSavingsMetric?.value !== undefined
        ? "estimated"
        : "no_data_observed",
    observedAt: potentialSavingsMetric?.last_refreshed ?? observedAt,
    reason: potentialSavingsMetric?.reason ?? "No optimization savings estimate available yet.",
  });

  // Resolved availability for Active Anomalies
  const anomaliesCount =
    activeAnomaliesMetric?.value ??
    (anomalyData ? anomalyData.anomalies.filter((a) => (a.status ?? "open") !== "resolved").length : null);
  const anomaliesResolved = resolveMetric({
    value: isLoading && !overviewData && !anomalyData ? null : anomaliesCount,
    state:
      isLoading && !overviewData && !anomalyData
        ? "loading"
        : anomaliesCount !== null
        ? anomaliesCount === 0
          ? "verified_zero"
          : "available"
        : "no_data_observed",
    observedAt: activeAnomaliesMetric?.last_refreshed ?? observedAt,
    reason: activeAnomaliesMetric?.reason ?? "Anomaly telemetry not yet evaluated.",
  });

  const spendTrend = overviewData?.spend_trend ?? [];
  const maxTrendVal = Math.max(
    1,
    ...spendTrend.map((p) => Math.max(p.actual ?? 0, p.forecast ?? 0, p.budget_pace ?? 0))
  );

  const spendComposition = overviewData?.spend_composition ?? [];
  const topDrivers = overviewData?.top_cost_drivers ?? [];
  const decisions = overviewData?.decisions_requiring_attention ?? [];

  const isBlocked =
    ingestionStatus?.warehouse_status === "STOPPED" ||
    ingestionStatus?.warehouse_status === "BLOCKED_PENDING_APPROVAL";

  return (
    <div className="space-y-6" data-testid="screen-executive-cost">
      {/* Explicit Error / Stale / Blocked States */}
      {error && !overviewData && (
        <div
          className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs text-rose-900 flex items-start justify-between gap-3"
          role="alert"
        >
          <div className="flex items-start gap-2.5">
            <ShieldAlert className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
            <div>
              <div className="font-bold">Executive cost telemetry could not be loaded</div>
              <div className="text-rose-700 mt-0.5">{error}</div>
            </div>
          </div>
        </div>
      )}

      {refreshError && overviewData && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-900 flex items-center justify-between gap-2">
          <span>Showing last known telemetry (stale): {refreshError}</span>
          <DataFreshnessIndicator observedAt={observedAt} />
        </div>
      )}

      {isBlocked && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-xs text-amber-950 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
            <div>
              <span className="font-bold">Warehouse / Ingestion Gate Active:</span>{" "}
              <span>
                SQL Warehouse is currently <code className="font-mono font-semibold">{ingestionStatus?.warehouse_status}</code>.
                Zero-execution policy prevents automatic resume without explicit human approval.
              </span>
            </div>
          </div>
          <button
            type="button"
            onClick={onInspectIngestion}
            className="shrink-0 px-3 py-1.5 rounded-lg bg-amber-100 hover:bg-amber-200 text-amber-900 font-semibold transition"
          >
            Inspect Gate
          </button>
        </div>
      )}

      <ProvenanceBanner provenance={overviewData?.provenance} />

      {/* Actionable KPI Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-5 gap-4">
        {/* KPI 1: Provider-Reported vs Estimated Cost */}
        <button
          type="button"
          onClick={() =>
            onSelectKpi(
              "provider_reported_cost",
              estimatedSpendMetric ??
                buildFallbackMetric(
                  "provider_reported_cost",
                  providerReportedCost,
                  formatCost(providerReportedCost),
                  sourceCurrency.code ?? "USD",
                  "Databricks System Tables",
                  isInvoiced ? "LIVE" : "ESTIMATED",
                  workspaceId,
                  providerSpendResolved.reason,
                  observedAt
                )
            )
          }
          className="text-left rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs hover:border-brand-300 hover:shadow-card-hover transition space-y-2"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-[#667085]">Provider-Reported Cost</span>
            <span className="w-8 h-8 rounded-xl bg-blue-50 text-blue-600 flex items-center justify-center shrink-0">
              <DollarSign className="w-4 h-4" />
            </span>
          </div>
          {providerSpendResolved.state === "loading" ? (
            <div className="h-8 w-28 rounded bg-slate-100 animate-pulse" />
          ) : (
            <div className="flex flex-wrap items-baseline gap-2">
              <span
                className={`text-2xl font-extrabold tabular-nums ${
                  providerSpendResolved.value === null ? "text-slate-400" : "text-[#182230]"
                }`}
                title={providerSpendResolved.reason}
              >
                {providerSpendResolved.value === null ? NULL_LABEL : formatCost(providerSpendResolved.value)}
              </span>
              <DataAvailabilityIndicator
                state={providerSpendResolved.state}
                reason={providerSpendResolved.reason}
                coverage={providerSpendResolved.coverage}
                observedAt={observedAt}
              />
            </div>
          )}
          <div className="text-[11px] text-[#667085] flex items-center justify-between gap-2">
            <span className="truncate">{basisText}</span>
            <span className="font-mono text-[10px] text-slate-500 shrink-0">
              Est: {estimatedSpendMetric?.value != null ? estimatedSpendMetric.formatted_value : NULL_LABEL}
            </span>
          </div>
        </button>

        {/* KPI 2: Budget Utilization */}
        <button
          type="button"
          onClick={() =>
            onSelectKpi(
              "budget_utilization",
              budgetUtilMetric ??
                buildFallbackMetric(
                  "budget_utilization",
                  budgetResolved.value,
                  budgetResolved.value !== null ? `${budgetResolved.value}%` : NULL_LABEL,
                  "%",
                  "Forecast & Budgets",
                  "ESTIMATED",
                  workspaceId,
                  budgetResolved.reason,
                  observedAt
                )
            )
          }
          className="text-left rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs hover:border-brand-300 hover:shadow-card-hover transition space-y-2"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-[#667085]">Budget Utilization</span>
            <span className="w-8 h-8 rounded-xl bg-teal-50 text-bm-teal flex items-center justify-center shrink-0">
              <TrendingUp className="w-4 h-4" />
            </span>
          </div>
          {budgetResolved.state === "loading" ? (
            <div className="h-8 w-24 rounded bg-slate-100 animate-pulse" />
          ) : (
            <div className="flex flex-wrap items-baseline gap-2">
              <span
                className={`text-2xl font-extrabold tabular-nums ${
                  budgetResolved.value === null ? "text-slate-400" : "text-[#182230]"
                }`}
                title={budgetResolved.reason}
              >
                {budgetResolved.value === null
                  ? NULL_LABEL
                  : budgetUtilMetric?.formatted_value || `${budgetResolved.value}%`}
              </span>
              <DataAvailabilityIndicator
                state={budgetResolved.state}
                reason={budgetResolved.reason}
                observedAt={observedAt}
              />
            </div>
          )}
          <div className="text-[11px] text-[#667085] truncate">
            {budgetUtilMetric?.delta_label || budgetResolved.reason}
          </div>
        </button>

        {/* KPI 3: Potential Monthly Savings */}
        <button
          type="button"
          onClick={() => {
            if (potentialSavingsMetric) {
              onSelectKpi("potential_savings", potentialSavingsMetric);
            } else {
              onNavigateScreen("optimization");
            }
          }}
          className="text-left rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs hover:border-brand-300 hover:shadow-card-hover transition space-y-2"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-[#667085]">Potential Savings</span>
            <span className="w-8 h-8 rounded-xl bg-emerald-50 text-emerald-600 flex items-center justify-center shrink-0">
              <PiggyBank className="w-4 h-4" />
            </span>
          </div>
          {savingsResolved.state === "loading" ? (
            <div className="h-8 w-24 rounded bg-slate-100 animate-pulse" />
          ) : (
            <div className="flex flex-wrap items-baseline gap-2">
              <span
                className={`text-2xl font-extrabold tabular-nums ${
                  savingsResolved.value === null ? "text-slate-400" : "text-emerald-700"
                }`}
                title={savingsResolved.reason}
              >
                {savingsResolved.value === null
                  ? NULL_LABEL
                  : potentialSavingsMetric?.formatted_value || fmtMoney(savingsResolved.value)}
              </span>
              <DataAvailabilityIndicator
                state={savingsResolved.state}
                reason={savingsResolved.reason}
                observedAt={observedAt}
              />
            </div>
          )}
          <div className="text-[11px] text-emerald-700 font-medium flex items-center gap-1">
            <span>View Optimization Advisor</span>
            <ArrowUpRight className="w-3 h-3" />
          </div>
        </button>

        {/* KPI 4: Active Anomalies */}
        <button
          type="button"
          onClick={() => {
            if (activeAnomaliesMetric) {
              onSelectKpi("active_anomalies", activeAnomaliesMetric);
            } else {
              onNavigateScreen("anomalies");
            }
          }}
          className="text-left rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs hover:border-brand-300 hover:shadow-card-hover transition space-y-2"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-[#667085]">Active Anomalies</span>
            <span className="w-8 h-8 rounded-xl bg-orange-50 text-bm-orange flex items-center justify-center shrink-0">
              <AlertTriangle className="w-4 h-4" />
            </span>
          </div>
          {anomaliesResolved.state === "loading" ? (
            <div className="h-8 w-16 rounded bg-slate-100 animate-pulse" />
          ) : (
            <div className="flex flex-wrap items-baseline gap-2">
              <span
                className={`text-2xl font-extrabold tabular-nums ${
                  anomaliesResolved.value === null ? "text-slate-400" : "text-[#182230]"
                }`}
                title={anomaliesResolved.reason}
              >
                {anomaliesResolved.value === null ? NULL_LABEL : anomaliesResolved.value.toLocaleString()}
              </span>
              <DataAvailabilityIndicator
                state={anomaliesResolved.state}
                reason={anomaliesResolved.reason}
                observedAt={observedAt}
              />
            </div>
          )}
          <div className="text-[11px] text-bm-orange font-medium flex items-center gap-1">
            <span>Inspect Anomalies & Alerts</span>
            <ArrowUpRight className="w-3 h-3" />
          </div>
        </button>

        {/* KPI 5: Pricing Coverage & Freshness */}
        <button
          type="button"
          onClick={onInspectIngestion}
          className="text-left rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs hover:border-brand-300 hover:shadow-card-hover transition space-y-2"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-[#667085]">Pricing Coverage</span>
            <span className="w-8 h-8 rounded-xl bg-indigo-50 text-indigo-600 flex items-center justify-center shrink-0">
              <Layers className="w-4 h-4" />
            </span>
          </div>
          {isLoading && !billingSummary ? (
            <div className="h-8 w-20 rounded bg-slate-100 animate-pulse" />
          ) : (
            <div className="flex flex-wrap items-baseline gap-2">
              <span
                className={`text-2xl font-extrabold tabular-nums ${
                  pricingCoverage === null ? "text-slate-400" : "text-[#182230]"
                }`}
              >
                {pricingCoverage === null ? NULL_LABEL : `${pricingCoverage.toFixed(1)}%`}
              </span>
              {pricingCoverage !== null && pricingCoverage < 100 && (
                <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-50 text-amber-800 border border-amber-200 font-semibold">
                  Partial
                </span>
              )}
            </div>
          )}
          <div className="text-[11px] text-[#667085] flex items-center justify-between gap-2">
            <span>
              {billingSummary
                ? `${billingSummary.matched_pricing_count} matched · ${billingSummary.unmatched_pricing_count} unmatched`
                : "No pricing rows"}
            </span>
          </div>
        </button>
      </div>

      {/* Data Freshness & Coverage Bar */}
      <div className="rounded-xl border border-[#e5eaf1] bg-white px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs">
        <div className="flex flex-wrap items-center gap-3">
          <DataFreshnessIndicator observedAt={observedAt} label="Billing data observed" />
          <span className="text-slate-300">|</span>
          <span className="text-[#667085]">
            Cost Basis: <strong className="text-[#182230]">{basisText}</strong>
          </span>
          <span className="text-slate-300">|</span>
          <span className="text-[#667085]">
            System Tables:{" "}
            <strong className="text-[#182230]">{ingestionStatus?.system_tables_status ?? "UNKNOWN"}</strong>
          </span>
        </div>
        <button
          type="button"
          onClick={() => onNavigateScreen("cost_dbu")}
          className="text-brand-600 hover:text-brand-700 font-semibold inline-flex items-center gap-1"
        >
          <span>Drill into DBU & Compute</span>
          <ArrowUpRight className="w-3.5 h-3.5" />
        </button>
      </div>

      {/* Main Grid: Cost Trend + Cost Distribution */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Cost Trend */}
        <div className="lg:col-span-7 rounded-2xl border border-[#e5eaf1] bg-white p-5 shadow-2xs space-y-4">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <div>
              <h2 className="text-sm font-bold text-[#182230]">Cost Trend (Actual vs Forecast & Budget Pace)</h2>
              <p className="text-xs text-[#667085]">
                Daily trajectory for the selected period. Missing days are omitted, never coerced to zero.
              </p>
            </div>
            <div className="flex items-center gap-3 text-[11px] text-[#667085]">
              <span className="inline-flex items-center gap-1">
                <span className="w-2.5 h-2.5 rounded-sm bg-brand-600" /> Actual
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="w-2.5 h-2.5 rounded-sm bg-bm-teal" /> Forecast
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="w-2.5 h-2.5 rounded-sm bg-slate-300" /> Budget Pace
              </span>
            </div>
          </div>

          {isLoading && !overviewData ? (
            <div className="h-44 rounded-xl bg-slate-100 animate-pulse" />
          ) : spendTrend.length === 0 ? (
            <div className="h-44 rounded-xl border border-dashed border-slate-200 flex flex-col items-center justify-center text-xs text-slate-500 p-4 text-center">
              <Clock className="w-5 h-5 text-slate-400 mb-1.5" />
              <span>No daily cost trend datapoints observed for this period.</span>
            </div>
          ) : (
            <div className="space-y-2">
              <div className="h-44 flex items-end gap-1.5 pt-4">
                {spendTrend.slice(-24).map((pt, idx) => {
                  const actualH = pt.actual !== null ? Math.max(4, (pt.actual / maxTrendVal) * 100) : 0;
                  const forecastH =
                    pt.forecast !== null ? Math.max(4, (pt.forecast / maxTrendVal) * 100) : 0;
                  return (
                    <div
                      key={`${pt.day}-${idx}`}
                      className="flex-1 flex flex-col items-center justify-end h-full group relative"
                      title={`${pt.day}: Actual ${pt.actual !== null ? formatCost(pt.actual) : NULL_LABEL} | Forecast ${pt.forecast !== null ? formatCost(pt.forecast) : NULL_LABEL}`}
                    >
                      <div className="w-full flex items-end justify-center gap-0.5 h-full">
                        {pt.actual !== null && (
                          <div
                            className="w-full max-w-[14px] rounded-t bg-brand-600 group-hover:bg-brand-700 transition"
                            style={{ height: `${actualH}%` }}
                          />
                        )}
                        {pt.actual === null && pt.forecast !== null && (
                          <div
                            className="w-full max-w-[14px] rounded-t bg-bm-teal/75 group-hover:bg-bm-teal transition"
                            style={{ height: `${forecastH}%` }}
                          />
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
              <div className="flex justify-between text-[10px] text-slate-400 font-mono">
                <span>{spendTrend[0]?.day}</span>
                <span>{spendTrend[spendTrend.length - 1]?.day}</span>
              </div>
            </div>
          )}
        </div>

        {/* Cost Distribution */}
        <div className="lg:col-span-5 rounded-2xl border border-[#e5eaf1] bg-white p-5 shadow-2xs space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-sm font-bold text-[#182230]">Cost Distribution</h2>
              <p className="text-xs text-[#667085]">Spend share by Databricks product family.</p>
            </div>
            <button
              type="button"
              onClick={() => onNavigateScreen("cost_dbu")}
              className="text-xs font-semibold text-brand-600 hover:underline"
            >
              Full Explorer
            </button>
          </div>

          {isLoading && !overviewData ? (
            <div className="space-y-3">
              {[1, 2, 3, 4].map((i) => (
                <div key={i} className="h-8 rounded bg-slate-100 animate-pulse" />
              ))}
            </div>
          ) : spendComposition.length === 0 ? (
            <div className="h-44 rounded-xl border border-dashed border-slate-200 flex items-center justify-center text-xs text-slate-500 p-4 text-center">
              No cost distribution breakdown available for this workspace.
            </div>
          ) : (
            <div className="space-y-3">
              {spendComposition.map((item) => (
                <div key={item.family} className="space-y-1">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold text-[#182230]">{item.family}</span>
                    <span className="tabular-nums text-[#344054] font-medium">
                      {formatCost(item.amount)} ({item.share.toFixed(1)}%)
                    </span>
                  </div>
                  <div className="w-full h-2 rounded-full bg-slate-100 overflow-hidden">
                    <div
                      className="h-full rounded-full transition-all"
                      style={{
                        width: `${Math.min(100, Math.max(2, item.share))}%`,
                        backgroundColor: item.color || "#2563eb",
                      }}
                    />
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Workspace Comparison & Top Cost Drivers */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Workspace Comparison */}
        <div className="lg:col-span-6 min-w-0 rounded-2xl border border-[#e5eaf1] bg-white p-5 shadow-2xs space-y-3">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-sm font-bold text-[#182230]">Workspace & Cloud Comparison</h2>
              <p className="text-xs text-[#667085]">Connected workspaces and top cost drivers.</p>
            </div>
            <span className="text-[11px] font-semibold text-slate-500">
              {availableConnections.length} workspace{availableConnections.length === 1 ? "" : "s"}
            </span>
          </div>

          {availableConnections.length === 0 && topDrivers.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500">
              No connected workspaces found.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="table-fixed w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[#e5eaf1] text-[10px] font-bold uppercase text-[#667085]">
                    <th className="w-[42%] sm:w-[44%] py-2 pr-2 sm:pr-3">Workspace / Driver</th>
                    <th className="w-[22%] py-2 px-1.5 sm:px-3">Cloud / Owner</th>
                    <th className="w-[18%] sm:w-[17%] py-2 px-1.5 sm:px-3 text-right whitespace-nowrap">Spend</th>
                    <th className="w-[18%] sm:w-[17%] py-2 pl-1.5 sm:pl-3 text-right whitespace-nowrap">Signal</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#e5eaf1]">
                  {topDrivers.length > 0
                    ? topDrivers.map((d, idx) => (
                        <tr key={`${d.driver}-${idx}`} className="hover:bg-slate-50">
                          <td className="py-2.5 pr-2 sm:pr-3 font-semibold text-[#182230] truncate" title={d.driver}>
                            {d.driver}
                          </td>
                          <td className="py-2.5 px-1.5 sm:px-3 text-[#667085] truncate" title={d.workspace_owner || "—"}>
                            {d.workspace_owner || "—"}
                          </td>
                          <td className="py-2.5 px-1.5 sm:px-3 text-right tabular-nums font-semibold whitespace-nowrap">
                            {d.formatted_spend || formatCost(d.spend)}
                          </td>
                          <td className="py-2.5 pl-1.5 sm:pl-3 text-right whitespace-nowrap">
                            <span className="inline-block px-2 py-0.5 rounded-full text-[10px] font-semibold bg-slate-100 text-slate-700">
                              {d.signal || d.change || "Observed"}
                            </span>
                          </td>
                        </tr>
                      ))
                    : availableConnections.map((ws) => (
                        <tr
                          key={ws.connection_id}
                          className={`hover:bg-slate-50 ${
                            ws.workspace_id === workspaceId ? "bg-blue-50/40" : ""
                          }`}
                        >
                          <td className="py-2.5 pr-2 sm:pr-3 font-semibold text-[#182230] truncate" title={ws.workspace_name}>
                            <button
                              type="button"
                              onClick={() => onSelectWorkspace?.(ws.workspace_id)}
                              className="hover:text-brand-600 text-left block w-full truncate"
                            >
                              {ws.workspace_name}
                            </button>
                          </td>
                          <td
                            className="py-2.5 px-1.5 sm:px-3 uppercase text-[11px] text-[#667085] truncate"
                            title={`${ws.cloud || "azure"} · ${ws.environment || "prod"}`}
                          >
                            {ws.cloud || "azure"} · {ws.environment || "prod"}
                          </td>
                          <td className="py-2.5 px-1.5 sm:px-3 text-right tabular-nums text-slate-500 whitespace-nowrap">
                            {ws.workspace_id === workspaceId ? formatCost(providerReportedCost) : "Select to load"}
                          </td>
                          <td className="py-2.5 pl-1.5 sm:pl-3 text-right whitespace-nowrap">
                            <span
                              className={`inline-block px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                                ws.workspace_id === workspaceId
                                  ? "bg-brand-50 text-brand-700"
                                  : "bg-slate-100 text-slate-600"
                              }`}
                            >
                              {ws.workspace_id === workspaceId ? "Active" : "Available"}
                            </span>
                          </td>
                        </tr>
                      ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Decisions Requiring Attention */}
        <div className="lg:col-span-6 rounded-2xl border border-[#e5eaf1] bg-white p-5 shadow-2xs space-y-3">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-sm font-bold text-[#182230]">Priority Cost Decisions</h2>
              <p className="text-xs text-[#667085]">Highest-impact savings opportunities requiring review.</p>
            </div>
            <button
              type="button"
              onClick={() => onNavigateScreen("optimization")}
              className="text-xs font-semibold text-brand-600 hover:underline"
            >
              Review All
            </button>
          </div>

          {decisions.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500 flex flex-col items-center gap-1.5">
              <CheckCircle2 className="w-5 h-5 text-emerald-500" />
              <span>No pending cost decisions for the current scope.</span>
            </div>
          ) : (
            <div className="space-y-2.5">
              {decisions.slice(0, 4).map((dec) => (
                <div
                  key={dec.id}
                  className="p-3 rounded-xl border border-[#e5eaf1] hover:border-brand-200 bg-slate-50/60 flex items-start justify-between gap-3"
                >
                  <div className="min-w-0 space-y-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="text-xs font-bold text-[#182230] truncate">{dec.title}</span>
                      <span className={`text-[10px] px-1.5 py-0.5 rounded font-semibold ${statusBadgeClass(dec.status)}`}>
                        {statusLabel(dec.status)}
                      </span>
                    </div>
                    <p className="text-[11px] text-[#667085] line-clamp-2">{dec.description}</p>
                  </div>
                  <div className="text-right shrink-0">
                    <div className="text-xs font-extrabold text-emerald-700 tabular-nums">
                      {dec.formatted_savings || fmtMoney(dec.estimated_savings_monthly)}
                    </div>
                    <div className="text-[10px] text-slate-500">{dec.confidence_pct}% conf</div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* AI Executive Analysis */}
      <FinOpsAiAnalysisSection
        moduleId="overview"
        workspaceId={workspaceId}
      />
    </div>
  );
};
