"use client";

import React, { useMemo, useState } from "react";
import {
  AlertTriangle,
  Bell,
  CheckCircle2,
  Clock,
  DollarSign,
  Search,
  ShieldAlert,
} from "lucide-react";
import type {
  AnomalyDetectionData,
  AnomalyItemData,
  FinOpsKpiMetric,
  ForecastBudgetsData,
  ReportsAuditData,
} from "@/types";
import { DataAvailabilityIndicator } from "@/components/shared/DataAvailabilityIndicator";
import { DataFreshnessIndicator } from "@/components/shared/DataFreshnessIndicator";
import { ProvenanceBanner } from "@/components/shared/FinOpsProvenance";
import { NULL_LABEL, resolveMetric } from "@/lib/availability";
import { fmtMoney } from "@/lib/finopsProvenance";

export interface AnomaliesAlertsScreenProps {
  workspaceId: string;
  anomalyData: AnomalyDetectionData | null;
  forecastData: ForecastBudgetsData | null;
  reportsData: ReportsAuditData | null;
  isLoading: boolean;
  error: string | null;
  onSelectKpi: (key: string, metric: FinOpsKpiMetric) => void;
  onSelectAnomaly: (anomaly: AnomalyItemData) => void;
  onUpdateAnomalyStatus: (anomalyId: string, newStatus: string) => void;
}

type AlertCategory = "all" | "cost" | "dbu_token" | "budget" | "historical";

function severityBadge(severity: string): string {
  switch (severity.toLowerCase()) {
    case "critical":
      return "bg-rose-100 text-rose-800 border border-rose-300";
    case "high":
      return "bg-orange-100 text-orange-800 border border-orange-300";
    case "medium":
      return "bg-amber-100 text-amber-800 border border-amber-300";
    default:
      return "bg-slate-100 text-slate-700 border border-slate-200";
  }
}

function lifecycleBadge(status: string): string {
  switch (status.toLowerCase()) {
    case "resolved":
      return "bg-emerald-50 text-emerald-700 border border-emerald-200";
    case "acknowledged":
    case "investigating":
      return "bg-blue-50 text-blue-700 border border-blue-200";
    case "dismissed":
      return "bg-slate-100 text-slate-600 border border-slate-200";
    default:
      return "bg-rose-50 text-rose-700 border border-rose-200";
  }
}

export const AnomaliesAlertsScreen: React.FC<AnomaliesAlertsScreenProps> = ({
  anomalyData,
  forecastData,
  reportsData,
  isLoading,
  error,
  onSelectKpi,
  onSelectAnomaly,
  onUpdateAnomalyStatus,
}) => {
  const [category, setCategory] = useState<AlertCategory>("all");
  const [severityFilter, setSeverityFilter] = useState<string>("all");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [searchTerm, setSearchTerm] = useState<string>("");

  const anomalies = useMemo(() => anomalyData?.anomalies ?? [], [anomalyData]);
  const budgetControls = useMemo(() => forecastData?.budget_controls ?? [], [forecastData]);
  const auditEvents = useMemo(() => reportsData?.audit_events ?? [], [reportsData]);
  const kpis = anomalyData?.kpis ?? {};
  const observedAt = Object.values(kpis)[0]?.last_refreshed ?? null;

  const activeAnomalies = anomalies.filter(
    (a) => !["resolved", "dismissed"].includes((a.status || "open").toLowerCase())
  );
  const historicalAnomalies = anomalies.filter((a) =>
    ["resolved", "dismissed"].includes((a.status || "open").toLowerCase())
  );
  const budgetBreaches = budgetControls.filter(
    (b) =>
      b.status.toLowerCase().includes("breach") ||
      b.status.toLowerCase().includes("exceed") ||
      b.status.toLowerCase().includes("warn") ||
      (b.burn_pct !== null && b.burn_pct >= 90)
  );

  const filteredAnomalies = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    const sourceList = category === "historical" ? historicalAnomalies : anomalies;
    return sourceList.filter((a) => {
      const text = `${a.signal} ${a.metric ?? ""} ${a.resource} ${a.likely_cause}`.toLowerCase();
      if (category === "cost" && !text.includes("cost") && !text.includes("spend") && !text.includes("spike")) {
        return false;
      }
      if (
        category === "dbu_token" &&
        !text.includes("dbu") &&
        !text.includes("token") &&
        !text.includes("ai") &&
        !text.includes("compute")
      ) {
        return false;
      }
      if (severityFilter !== "all" && a.severity.toLowerCase() !== severityFilter) return false;
      if (statusFilter !== "all" && (a.status || "open").toLowerCase() !== statusFilter) return false;
      if (q && !text.includes(q)) return false;
      return true;
    });
  }, [anomalies, historicalAnomalies, category, severityFilter, statusFilter, searchTerm]);

  const activeCountKpi = kpis.active_anomalies ?? Object.values(kpis)[0];
  const impactKpi = kpis.estimated_impact ?? kpis.financial_impact;

  const activeCountResolved = resolveMetric({
    value: isLoading && !anomalyData ? null : activeCountKpi?.value ?? activeAnomalies.length,
    state:
      isLoading && !anomalyData
        ? "loading"
        : (activeCountKpi?.value ?? activeAnomalies.length) === 0
        ? "verified_zero"
        : "available",
    observedAt,
    reason: activeCountKpi?.reason ?? "Active un-resolved anomalies in current window.",
  });

  const impactResolved = resolveMetric({
    value: isLoading && !anomalyData ? null : impactKpi?.value ?? null,
    state:
      isLoading && !anomalyData
        ? "loading"
        : impactKpi?.value !== null && impactKpi?.value !== undefined
        ? "estimated"
        : "no_data_observed",
    observedAt,
    reason: impactKpi?.reason ?? "Estimated financial exposure across active anomalies.",
  });

  return (
    <div className="space-y-6" data-testid="screen-anomalies">
      {error && !anomalyData && (
        <div
          className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs text-rose-900 flex items-start gap-2.5"
          role="alert"
        >
          <ShieldAlert className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
          <div>
            <div className="font-bold">Anomaly & Alert telemetry failed to load</div>
            <div className="text-rose-700 mt-0.5">{error}</div>
          </div>
        </div>
      )}

      <ProvenanceBanner provenance={anomalyData?.provenance} />

      {/* KPI Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <button
          type="button"
          onClick={() => {
            if (activeCountKpi) onSelectKpi("active_anomalies", activeCountKpi);
          }}
          className="text-left rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs hover:border-brand-300 transition space-y-2"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#667085]">Active Anomalies</span>
            <AlertTriangle className="w-4 h-4 text-bm-orange" />
          </div>
          {activeCountResolved.state === "loading" ? (
            <div className="h-8 w-16 rounded bg-slate-100 animate-pulse" />
          ) : (
            <div className="flex flex-wrap items-baseline gap-2">
              <span className="text-2xl font-extrabold tabular-nums text-[#182230]">
                {activeCountResolved.value === null ? NULL_LABEL : activeCountResolved.value.toLocaleString()}
              </span>
              <DataAvailabilityIndicator state={activeCountResolved.state} reason={activeCountResolved.reason} />
            </div>
          )}
          <div className="text-[11px] text-[#667085]">
            {historicalAnomalies.length} resolved / historical
          </div>
        </button>

        <button
          type="button"
          onClick={() => {
            if (impactKpi) onSelectKpi("anomaly_financial_impact", impactKpi);
          }}
          className="text-left rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs hover:border-brand-300 transition space-y-2"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#667085]">Estimated Financial Impact</span>
            <DollarSign className="w-4 h-4 text-rose-600" />
          </div>
          {impactResolved.state === "loading" ? (
            <div className="h-8 w-24 rounded bg-slate-100 animate-pulse" />
          ) : (
            <div className="flex flex-wrap items-baseline gap-2">
              <span className={`text-2xl font-extrabold tabular-nums ${impactResolved.value === null ? "text-slate-400" : "text-rose-700"}`}>
                {impactResolved.value === null ? NULL_LABEL : fmtMoney(impactResolved.value)}
              </span>
              <DataAvailabilityIndicator state={impactResolved.state} reason={impactResolved.reason} />
            </div>
          )}
          <div className="text-[11px] text-[#667085]">Cumulative unmitigated spike impact</div>
        </button>

        <div className="rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#667085]">Budget Breaches / At-Risk</span>
            <Bell className="w-4 h-4 text-amber-600" />
          </div>
          <div className="text-2xl font-extrabold tabular-nums text-[#182230]">
            {budgetBreaches.length}
          </div>
          <div className="text-[11px] text-[#667085]">
            Out of {budgetControls.length} monitored budget scopes
          </div>
        </div>

        <div className="rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#667085]">Telemetry Freshness</span>
            <CheckCircle2 className="w-4 h-4 text-emerald-600" />
          </div>
          <div className="pt-1">
            <DataFreshnessIndicator observedAt={observedAt} />
          </div>
          <div className="text-[11px] text-[#667085]">Click any anomaly for forensic root cause</div>
        </div>
      </div>

      {/* Category & Filter Bar */}
      <div className="rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs flex flex-col md:flex-row md:items-center justify-between gap-3">
        <div className="flex items-center gap-1.5 flex-wrap">
          {(
            [
              ["all", `All Alerts (${anomalies.length})`],
              ["cost", "Cost Spikes"],
              ["dbu_token", "DBU & AI Token Anomalies"],
              ["budget", `Budget Breaches (${budgetBreaches.length})`],
              ["historical", `Historical (${historicalAnomalies.length})`],
            ] as Array<[AlertCategory, string]>
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setCategory(id)}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition ${
                category === id
                  ? "bg-brand-600 text-white"
                  : "bg-slate-100 text-[#344054] hover:bg-slate-200"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        {category !== "budget" && (
          <div className="flex items-center gap-2 flex-wrap">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                placeholder="Search resource, signal..."
                className="pl-8 pr-3 py-1.5 rounded-lg border border-[#e5eaf1] text-xs w-48 focus:outline-none focus:border-brand-500"
              />
            </div>
            <select
              value={severityFilter}
              onChange={(e) => setSeverityFilter(e.target.value)}
              className="px-2.5 py-1.5 rounded-lg border border-[#e5eaf1] text-xs bg-white"
            >
              <option value="all">All Severities</option>
              <option value="critical">Critical</option>
              <option value="high">High</option>
              <option value="medium">Medium</option>
              <option value="low">Low</option>
            </select>
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="px-2.5 py-1.5 rounded-lg border border-[#e5eaf1] text-xs bg-white"
            >
              <option value="all">All Lifecycle States</option>
              <option value="open">Open</option>
              <option value="acknowledged">Acknowledged</option>
              <option value="investigating">Investigating</option>
              <option value="resolved">Resolved</option>
              <option value="dismissed">Dismissed</option>
            </select>
          </div>
        )}
      </div>

      {/* Budget Breaches View */}
      {category === "budget" ? (
        <div className="rounded-2xl border border-[#e5eaf1] bg-white p-5 shadow-2xs space-y-3">
          <h2 className="text-sm font-bold text-[#182230]">Budget Controls & Breach Monitors</h2>
          {budgetControls.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500">
              No budget controls configured for this workspace.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[#e5eaf1] bg-slate-50 text-[10px] font-bold uppercase text-[#667085]">
                    <th className="py-2 px-3">Budget Scope</th>
                    <th className="py-2 px-3">Owner</th>
                    <th className="py-2 px-3 text-right">Budget</th>
                    <th className="py-2 px-3 text-right">Actual</th>
                    <th className="py-2 px-3 text-right">Burn %</th>
                    <th className="py-2 px-3">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#e5eaf1]">
                  {budgetControls.map((b, idx) => (
                    <tr key={`${b.budget_scope}-${idx}`} className="hover:bg-slate-50">
                      <td className="py-2.5 px-3 font-semibold text-[#182230]">{b.budget_scope}</td>
                      <td className="py-2.5 px-3 text-[#667085]">{b.owner}</td>
                      <td className="py-2.5 px-3 text-right tabular-nums">{fmtMoney(b.budget)}</td>
                      <td className="py-2.5 px-3 text-right tabular-nums">
                        {b.actual !== null ? fmtMoney(b.actual) : NULL_LABEL}
                      </td>
                      <td className="py-2.5 px-3 text-right tabular-nums">
                        {b.burn_pct !== null ? `${b.burn_pct.toFixed(1)}%` : NULL_LABEL}
                      </td>
                      <td className="py-2.5 px-3">
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-slate-100 text-slate-700">
                          {b.status}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : isLoading && !anomalyData ? (
        <div className="space-y-3">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-24 rounded-2xl bg-white border border-[#e5eaf1] animate-pulse" />
          ))}
        </div>
      ) : filteredAnomalies.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-200 bg-white p-10 text-center text-xs text-slate-500 space-y-1">
          <Clock className="w-5 h-5 text-slate-400 mx-auto" />
          <div className="font-semibold text-[#182230]">No anomalies or alerts match the current filter</div>
          <div>All monitored cost, DBU, and token signals are within expected baseline bands.</div>
        </div>
      ) : (
        <div className="space-y-3">
          {filteredAnomalies.map((anom) => {
            const status = anom.status || "open";
            const isResolved = status.toLowerCase() === "resolved";
            const isAck = status.toLowerCase() === "acknowledged";
            return (
              <div
                key={anom.id}
                className="rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs hover:border-brand-200 transition flex flex-col md:flex-row md:items-center justify-between gap-4"
              >
                <button
                  type="button"
                  onClick={() => onSelectAnomaly(anom)}
                  className="text-left flex-1 min-w-0 space-y-1"
                >
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className={`text-[10px] px-2 py-0.5 rounded font-bold uppercase ${severityBadge(anom.severity)}`}>
                      {anom.severity}
                    </span>
                    <span className={`text-[10px] px-2 py-0.5 rounded font-bold uppercase ${lifecycleBadge(status)}`}>
                      {status}
                    </span>
                    <span className="text-sm font-bold text-[#182230]">{anom.signal}</span>
                    <span className="text-xs font-mono text-brand-700">{anom.resource}</span>
                  </div>
                  <div className="text-xs text-[#667085]">{anom.likely_cause}</div>
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-[#344054]">
                    <span>Baseline: <strong>{anom.baseline}</strong></span>
                    <span>Observed: <strong>{anom.observed}</strong></span>
                    <span>Detected: <strong>{anom.detected}</strong></span>
                  </div>
                </button>

                <div className="flex md:flex-col items-end justify-between gap-2 shrink-0">
                  <div className="text-right">
                    <div className="text-sm font-extrabold text-rose-700 tabular-nums">
                      {anom.estimated_impact}
                    </div>
                    <div className="text-[10px] text-[#667085]">Estimated Impact</div>
                  </div>
                  <div className="flex items-center gap-1.5">
                    {!isAck && !isResolved && (
                      <button
                        type="button"
                        onClick={() => onUpdateAnomalyStatus(anom.id, "acknowledged")}
                        className="px-2.5 py-1 rounded-lg bg-blue-50 hover:bg-blue-100 text-blue-700 text-xs font-semibold"
                      >
                        Acknowledge
                      </button>
                    )}
                    {!isResolved && (
                      <button
                        type="button"
                        onClick={() => onUpdateAnomalyStatus(anom.id, "resolved")}
                        className="px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold"
                      >
                        Resolve
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => onSelectAnomaly(anom)}
                      className="px-2.5 py-1 rounded-lg border border-[#e5eaf1] hover:bg-slate-50 text-[#344054] text-xs font-semibold"
                    >
                      Inspect
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Historical Audit Events */}
      {auditEvents.length > 0 && (
        <div className="rounded-2xl border border-[#e5eaf1] bg-white p-5 shadow-2xs space-y-3">
          <h2 className="text-sm font-bold text-[#182230]">Recent Governance & Alert Audit Log</h2>
          <div className="divide-y divide-[#e5eaf1] text-xs">
            {auditEvents.slice(0, 6).map((ev, idx) => (
              <div key={`${ev.timestamp}-${idx}`} className="py-2 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="font-semibold text-[#182230]">{ev.event}</span>{" "}
                  <span className="text-[#667085]">on {ev.resource}</span>
                </div>
                <div className="text-[11px] text-slate-500 font-mono">
                  {ev.actor} · {ev.timestamp}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

    </div>
  );
};
