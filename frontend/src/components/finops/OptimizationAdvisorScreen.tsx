"use client";

import React, { useMemo, useState } from "react";
import {
  CheckCircle2,
  Clock,
  Layers,
  PiggyBank,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import type {
  FinOpsDecisionItem,
  FinOpsKpiMetric,
  GovernancePoliciesData,
  OptimizationAdvisorData,
} from "@/types";
import { DataAvailabilityIndicator } from "@/components/shared/DataAvailabilityIndicator";
import { DataFreshnessIndicator } from "@/components/shared/DataFreshnessIndicator";
import { ProvenanceBanner } from "@/components/shared/FinOpsProvenance";
import { NULL_LABEL, resolveMetric } from "@/lib/availability";
import { fmtMoney, statusBadgeClass, statusLabel } from "@/lib/finopsProvenance";

export interface OptimizationAdvisorScreenProps {
  workspaceId: string;
  advisorData: OptimizationAdvisorData | null;
  governanceData: GovernancePoliciesData | null;
  isLoading: boolean;
  error: string | null;
  onSelectKpi: (key: string, metric: FinOpsKpiMetric) => void;
  onDecisionAction: (decisionId: string, action: string) => Promise<void> | void;
}

export const OptimizationAdvisorScreen: React.FC<OptimizationAdvisorScreenProps> = ({
  advisorData,
  governanceData,
  isLoading,
  error,
  onSelectKpi,
  onDecisionAction,
}) => {
  const [categoryFilter, setCategoryFilter] = useState<string>("all");
  const [impactFilter, setImpactFilter] = useState<string>("all");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [searchTerm, setSearchTerm] = useState<string>("");
  const [expandedId, setExpandedId] = useState<string | null>(null);

  const recommendations = useMemo(() => advisorData?.recommendations ?? [], [advisorData]);
  const kpis = advisorData?.kpis ?? {};
  const observedAt = Object.values(kpis)[0]?.last_refreshed ?? null;

  // Detect overlapping recommendations targeting the same resource so savings are never double-counted.
  const overlapAnalysis = useMemo(() => {
    const byResource = new Map<string, FinOpsDecisionItem[]>();
    const overlappingIds = new Set<string>();
    let unadjustedSum = 0;
    let adjustedSum = 0;
    let hasAnySavings = false;

    for (const rec of recommendations) {
      if ((rec.status || "").toLowerCase() === "dismissed") continue;
      const amt = rec.estimated_savings_monthly;
      if (typeof amt === "number" && Number.isFinite(amt)) {
        unadjustedSum += amt;
        hasAnySavings = true;
      }
      const key = (rec.resource_id || rec.resource_name || "").trim().toLowerCase();
      if (key) {
        const list = byResource.get(key) ?? [];
        list.push(rec);
        byResource.set(key, list);
      } else if (typeof amt === "number" && Number.isFinite(amt)) {
        adjustedSum += amt;
      }
    }

    let overlapGroupCount = 0;
    byResource.forEach((group) => {
      if (group.length > 1) {
        overlapGroupCount += 1;
        group.forEach((g) => overlappingIds.add(g.id));
      }
      const maxAmt = Math.max(
        0,
        ...group.map((g) => (typeof g.estimated_savings_monthly === "number" ? g.estimated_savings_monthly : 0))
      );
      adjustedSum += maxAmt;
    });

    return {
      overlappingIds,
      overlapGroupCount,
      unadjustedSum: hasAnySavings ? unadjustedSum : null,
      adjustedSum: hasAnySavings ? adjustedSum : null,
      deduplicatedDelta: hasAnySavings ? Math.max(0, unadjustedSum - adjustedSum) : 0,
    };
  }, [recommendations]);

  const categories = useMemo(() => {
    const set = new Set<string>();
    recommendations.forEach((r) => {
      if (r.category) set.add(r.category);
    });
    return Array.from(set);
  }, [recommendations]);

  const filtered = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    return recommendations.filter((r) => {
      if (categoryFilter !== "all" && (r.category || "General") !== categoryFilter) return false;
      if (impactFilter !== "all" && (r.impact || "").toLowerCase() !== impactFilter) return false;
      if (statusFilter !== "all" && (r.status || "open").toLowerCase() !== statusFilter) return false;
      if (
        q &&
        !r.title.toLowerCase().includes(q) &&
        !r.description.toLowerCase().includes(q) &&
        !(r.resource_name || "").toLowerCase().includes(q) &&
        !(r.owner || "").toLowerCase().includes(q)
      ) {
        return false;
      }
      return true;
    });
  }, [recommendations, categoryFilter, impactFilter, statusFilter, searchTerm]);

  const totalSavingsKpi = kpis.total_potential_savings ?? kpis.potential_savings ?? Object.values(kpis)[0];
  const realizedKpi = kpis.realized_savings ?? kpis.verified_realized_savings;

  const netSavingsResolved = resolveMetric({
    value: isLoading && !advisorData ? null : overlapAnalysis.adjustedSum ?? totalSavingsKpi?.value ?? null,
    state:
      isLoading && !advisorData
        ? "loading"
        : (overlapAnalysis.adjustedSum ?? totalSavingsKpi?.value) !== null
        ? "estimated"
        : "no_data_observed",
    observedAt,
    reason:
      overlapAnalysis.overlapGroupCount > 0
        ? `Overlap-adjusted across ${overlapAnalysis.overlapGroupCount} shared resource group(s).`
        : totalSavingsKpi?.reason ?? "No optimization savings estimate available.",
  });

  const realizedResolved = resolveMetric({
    value: isLoading && !advisorData ? null : realizedKpi?.value ?? null,
    state:
      isLoading && !advisorData
        ? "loading"
        : realizedKpi?.value !== null && realizedKpi?.value !== undefined
        ? realizedKpi.value === 0
          ? "verified_zero"
          : "available"
        : "no_data_observed",
    observedAt,
    reason: realizedKpi?.reason ?? "No verified post-implementation savings recorded yet.",
  });

  const highConfidenceCount = recommendations.filter((r) => (r.confidence_pct ?? 0) >= 80).length;

  return (
    <div className="space-y-6" data-testid="screen-optimization">
      {error && !advisorData && (
        <div
          className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs text-rose-900 flex items-start gap-2.5"
          role="alert"
        >
          <ShieldAlert className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
          <div>
            <div className="font-bold">Optimization Advisor failed to load</div>
            <div className="text-rose-700 mt-0.5">{error}</div>
          </div>
        </div>
      )}

      <ProvenanceBanner provenance={advisorData?.provenance} />

      {/* Advisory Zero-Execution Notice */}
      <div className="rounded-xl border border-emerald-200 bg-emerald-50/60 px-4 py-2.5 text-xs text-emerald-950 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <ShieldCheck className="w-4 h-4 text-emerald-700 shrink-0" />
          <span>
            <strong>Human-in-the-Loop Advisory:</strong> Recommendations never auto-modify cloud resources. Approving
            records governance intent only.
          </span>
        </div>
        <DataFreshnessIndicator observedAt={observedAt} />
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <button
          type="button"
          onClick={() => {
            if (totalSavingsKpi) onSelectKpi("net_potential_savings", totalSavingsKpi);
          }}
          className="text-left rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs hover:border-brand-300 transition space-y-2"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#667085]">Overlap-Adjusted Monthly Savings</span>
            <PiggyBank className="w-4 h-4 text-emerald-600" />
          </div>
          {netSavingsResolved.state === "loading" ? (
            <div className="h-8 w-28 rounded bg-slate-100 animate-pulse" />
          ) : (
            <div className="flex flex-wrap items-baseline gap-2">
              <span className={`text-2xl font-extrabold tabular-nums ${netSavingsResolved.value === null ? "text-slate-400" : "text-emerald-700"}`}>
                {netSavingsResolved.value === null ? NULL_LABEL : fmtMoney(netSavingsResolved.value)}
              </span>
              <DataAvailabilityIndicator state={netSavingsResolved.state} reason={netSavingsResolved.reason} />
            </div>
          )}
          <div className="text-[11px] text-[#667085]">
            {overlapAnalysis.deduplicatedDelta > 0
              ? `Prevented ${fmtMoney(overlapAnalysis.deduplicatedDelta)} double-count`
              : "Deduplicated across resources"}
          </div>
        </button>

        <button
          type="button"
          onClick={() => {
            if (realizedKpi) onSelectKpi("realized_savings", realizedKpi);
          }}
          className="text-left rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs hover:border-brand-300 transition space-y-2"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#667085]">Verified Realized Savings</span>
            <CheckCircle2 className="w-4 h-4 text-brand-600" />
          </div>
          {realizedResolved.state === "loading" ? (
            <div className="h-8 w-24 rounded bg-slate-100 animate-pulse" />
          ) : (
            <div className="flex flex-wrap items-baseline gap-2">
              <span className={`text-2xl font-extrabold tabular-nums ${realizedResolved.value === null ? "text-slate-400" : "text-[#182230]"}`}>
                {realizedResolved.value === null ? NULL_LABEL : fmtMoney(realizedResolved.value)}
              </span>
              <DataAvailabilityIndicator state={realizedResolved.state} reason={realizedResolved.reason} />
            </div>
          )}
          <div className="text-[11px] text-[#667085]">Confirmed post-change billing delta</div>
        </button>

        <div className="rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#667085]">Evidence-Backed Actions</span>
            <Sparkles className="w-4 h-4 text-violet-600" />
          </div>
          <div className="text-2xl font-extrabold tabular-nums text-[#182230]">
            {isLoading && !advisorData ? "…" : recommendations.length}
          </div>
          <div className="text-[11px] text-[#667085]">
            {highConfidenceCount} high-confidence (≥ 80%)
          </div>
        </div>

        <div className="rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#667085]">Overlap Prevention Groups</span>
            <Layers className="w-4 h-4 text-bm-orange" />
          </div>
          <div className="text-2xl font-extrabold tabular-nums text-[#182230]">
            {overlapAnalysis.overlapGroupCount}
          </div>
          <div className="text-[11px] text-[#667085]">
            {overlapAnalysis.overlappingIds.size} mutually exclusive items flagged
          </div>
        </div>
      </div>

      {/* Filters */}
      <div className="rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2 flex-wrap">
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              placeholder="Search recommendations, resources, owners..."
              className="pl-8 pr-3 py-1.5 rounded-lg border border-[#e5eaf1] text-xs w-64 focus:outline-none focus:border-brand-500"
            />
          </div>
          <select
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            className="px-2.5 py-1.5 rounded-lg border border-[#e5eaf1] text-xs bg-white"
          >
            <option value="all">All Categories</option>
            {categories.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
          <select
            value={impactFilter}
            onChange={(e) => setImpactFilter(e.target.value)}
            className="px-2.5 py-1.5 rounded-lg border border-[#e5eaf1] text-xs bg-white"
          >
            <option value="all">All Impact Levels</option>
            <option value="high">High Impact</option>
            <option value="medium">Medium Impact</option>
            <option value="low">Low Impact</option>
          </select>
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="px-2.5 py-1.5 rounded-lg border border-[#e5eaf1] text-xs bg-white"
          >
            <option value="all">All Statuses</option>
            <option value="open">Open</option>
            <option value="approved">Approved</option>
            <option value="deferred">Deferred</option>
            <option value="dismissed">Dismissed</option>
          </select>
        </div>
        <span className="text-xs text-[#667085]">
          Showing <strong>{filtered.length}</strong> of {recommendations.length}
        </span>
      </div>

      {/* Recommendations List */}
      {isLoading && !advisorData ? (
        <div className="space-y-3">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-28 rounded-2xl bg-white border border-[#e5eaf1] animate-pulse" />
          ))}
        </div>
      ) : filtered.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-200 bg-white p-10 text-center text-xs text-slate-500 space-y-1">
          <Clock className="w-5 h-5 text-slate-400 mx-auto" />
          <div className="font-semibold text-[#182230]">No optimization recommendations match the current filter</div>
          <div>Adjust filters or wait for additional utilization telemetry to accumulate.</div>
        </div>
      ) : (
        <div className="space-y-3">
          {filtered.map((rec) => {
            const isOverlap = overlapAnalysis.overlappingIds.has(rec.id);
            const isExpanded = expandedId === rec.id;
            return (
              <div
                key={rec.id}
                className="rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs hover:border-brand-200 transition space-y-3"
              >
                <div className="flex flex-col md:flex-row md:items-start justify-between gap-4">
                  <div className="space-y-1.5 min-w-0 flex-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="text-sm font-bold text-[#182230]">{rec.title}</span>
                      <span className={`text-[10px] px-2 py-0.5 rounded font-bold uppercase ${statusBadgeClass(rec.status)}`}>
                        {statusLabel(rec.status)}
                      </span>
                      {isOverlap && (
                        <span
                          className="text-[10px] px-2 py-0.5 rounded bg-amber-50 text-amber-800 border border-amber-200 font-semibold"
                          title="Multiple recommendations target this same resource; only the highest-value action is counted in net savings."
                        >
                          Overlap Guarded
                        </span>
                      )}
                      {rec.category && (
                        <span className="text-[10px] px-2 py-0.5 rounded bg-slate-100 text-slate-600 font-medium">
                          {rec.category}
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-[#667085]">{rec.description}</p>
                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-[#344054]">
                      <span>
                        Resource: <strong className="font-mono">{rec.resource_name || rec.resource_id || "Workspace-wide"}</strong>
                      </span>
                      <span>
                        Effort: <strong>{rec.effort}</strong>
                      </span>
                      <span>
                        Risk: <strong>{rec.risk || "Low"}</strong>
                      </span>
                      <span>
                        Confidence: <strong>{rec.confidence_pct}%</strong>
                      </span>
                      <span>
                        Owner: <strong>{rec.owner}</strong>
                      </span>
                    </div>
                  </div>

                  <div className="flex md:flex-col items-end justify-between gap-2 shrink-0">
                    <div className="text-right">
                      <div className="text-lg font-extrabold text-emerald-700 tabular-nums">
                        {rec.estimated_savings_monthly !== null
                          ? rec.formatted_savings || `${fmtMoney(rec.estimated_savings_monthly)}/mo`
                          : NULL_LABEL}
                      </div>
                      <div className="text-[10px] text-[#667085]">Estimated Monthly Savings</div>
                    </div>

                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => setExpandedId(isExpanded ? null : rec.id)}
                        className="px-2.5 py-1 rounded-lg border border-[#e5eaf1] text-xs font-semibold text-[#344054] hover:bg-slate-50"
                      >
                        {isExpanded ? "Hide Evidence" : "Evidence"}
                      </button>
                      <button
                        type="button"
                        onClick={() => onDecisionAction(rec.id, "approved")}
                        className="px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold"
                      >
                        Approve
                      </button>
                      <button
                        type="button"
                        onClick={() => onDecisionAction(rec.id, "deferred")}
                        className="px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-[#344054] text-xs font-semibold"
                      >
                        Defer
                      </button>
                    </div>
                  </div>
                </div>

                {isExpanded && (
                  <div className="pt-3 border-t border-[#e5eaf1] grid grid-cols-1 md:grid-cols-2 gap-3 text-xs bg-slate-50/70 rounded-xl p-3">
                    <div>
                      <div className="text-[10px] font-bold uppercase text-[#667085]">Supporting Evidence</div>
                      <div className="text-[#182230] mt-0.5">{rec.evidence || rec.finding || "Telemetry-backed finding."}</div>
                    </div>
                    <div>
                      <div className="text-[10px] font-bold uppercase text-[#667085]">Recommended Action & Methodology</div>
                      <div className="text-[#182230] mt-0.5">
                        {rec.recommended_action || rec.calculation_methodology || "Review configuration and apply via approved change window."}
                      </div>
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* Governance Guardrails Summary */}
      {governanceData && governanceData.policies.length > 0 && (
        <div className="rounded-2xl border border-[#e5eaf1] bg-white p-5 shadow-2xs space-y-3">
          <h2 className="text-sm font-bold text-[#182230]">Active FinOps Governance Policies</h2>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {governanceData.policies.slice(0, 4).map((p, idx) => (
              <div key={`${p.policy_name}-${idx}`} className="p-3 rounded-xl border border-[#e5eaf1] text-xs space-y-1">
                <div className="flex items-center justify-between">
                  <span className="font-bold text-[#182230]">{p.policy_name}</span>
                  <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 text-[10px] font-semibold">
                    {p.enforcement}
                  </span>
                </div>
                <div className="text-[#667085]">{p.control}</div>
              </div>
            ))}
          </div>
        </div>
      )}

    </div>
  );
};
