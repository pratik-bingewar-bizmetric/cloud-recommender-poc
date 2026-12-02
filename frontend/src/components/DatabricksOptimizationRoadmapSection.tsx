"use client";

import React from "react";
import { DatabricksOptimizationRoadmapResponse } from "@/types";
import { Target, CheckCircle2, ShieldAlert, RefreshCw, TrendingUp } from "lucide-react";

interface Props {
  data: DatabricksOptimizationRoadmapResponse | null;
  isLoading: boolean;
  errorMessage: string | null;
  onRefresh: () => void;
}

export function DatabricksOptimizationRoadmapSection({
  data,
  isLoading,
  errorMessage,
  onRefresh,
}: Props) {
  if (isLoading && !data) {
    return (
      <div className="bg-white rounded-xl border border-slate-200 p-8 text-center text-sm text-slate-500">
        Loading Phase D7 Financial Benefits &amp; Implementation Roadmap...
      </div>
    );
  }

  const fb = data?.financial_benefits;

  return (
    <div className="space-y-4">
      <div className="bg-white rounded-xl border border-slate-200 p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-base font-bold text-navy-900 flex items-center gap-2">
              <Target className="w-4 h-4 text-indigo-600" />
              <span>Financial Benefits &amp; Phased Optimization Roadmap (Phase D7)</span>
            </h3>
            <p className="text-xs text-slate-500 mt-0.5">
              Prioritized by ROI rank score, effort level, and human-approval governance.
            </p>
          </div>
          <button
            onClick={onRefresh}
            disabled={isLoading}
            className="px-3 py-1.5 rounded-lg border border-slate-200 hover:bg-slate-50 text-xs font-semibold flex items-center gap-1.5"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isLoading ? "animate-spin" : ""}`} />
            <span>Refresh Roadmap</span>
          </button>
        </div>

        {errorMessage && (
          <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700">
            {errorMessage}
          </div>
        )}

        {fb && (
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div className="p-3.5 rounded-lg bg-emerald-50 border border-emerald-200">
              <div className="text-[11px] font-semibold text-emerald-700 uppercase">
                Est. Monthly Savings
              </div>
              <div className="text-xl font-bold text-emerald-900 mt-1">
                {fb.total_estimated_monthly_savings_usd != null
                  ? `$${fb.total_estimated_monthly_savings_usd.toFixed(2)}`
                  : "Unavailable (Null)"}
              </div>
              <div className="text-[11px] text-emerald-700 mt-0.5">
                {fb.billing_telemetry_available ? "Billing telemetry verified" : "Pending billing SQL approval"}
              </div>
            </div>
            <div className="p-3.5 rounded-lg bg-sky-50 border border-sky-200">
              <div className="text-[11px] font-semibold text-sky-700 uppercase">
                Est. Annualized Savings
              </div>
              <div className="text-xl font-bold text-sky-900 mt-1">
                {fb.total_estimated_annual_savings_usd != null
                  ? `$${fb.total_estimated_annual_savings_usd.toFixed(2)}`
                  : "Unavailable (Null)"}
              </div>
              <div className="text-[11px] text-sky-700 mt-0.5">12x monthly evidence-backed projection</div>
            </div>
            <div className="p-3.5 rounded-lg bg-indigo-50 border border-indigo-200">
              <div className="text-[11px] font-semibold text-indigo-700 uppercase">
                Total Roadmap Items
              </div>
              <div className="text-xl font-bold text-indigo-900 mt-1">{data?.total_items ?? 0}</div>
              <div className="text-[11px] text-indigo-700 mt-0.5">
                Across {data?.phases.length ?? 0} implementation waves
              </div>
            </div>
          </div>
        )}

        {fb && (
          <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 text-xs text-amber-900 flex items-start gap-2">
            <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5 text-amber-700" />
            <div>
              <div className="font-semibold">Non-Fabrication &amp; Governance Notice</div>
              <p className="mt-0.5">{fb.non_fabrication_notice}</p>
              <p className="mt-1 text-[11px] text-amber-800">Methodology: {fb.methodology}</p>
            </div>
          </div>
        )}
      </div>

      {/* Phased Implementation Waves */}
      <div className="space-y-4">
        {data?.phases.map((phase) => (
          <div key={phase.phase_id} className="bg-white rounded-xl border border-slate-200 p-5 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2.5">
              <div>
                <h4 className="text-sm font-bold text-navy-900 flex items-center gap-2">
                  <TrendingUp className="w-4 h-4 text-indigo-600" />
                  <span>{phase.phase_name}</span>
                </h4>
                <p className="text-xs text-slate-500">{phase.description}</p>
              </div>
              <div className="flex items-center gap-2 text-xs">
                <span className="px-2.5 py-0.5 rounded-full bg-indigo-50 text-indigo-700 font-semibold">
                  {phase.target_window}
                </span>
                <span className="px-2.5 py-0.5 rounded-full bg-slate-100 text-slate-700 font-semibold">
                  {phase.item_count} item(s)
                </span>
              </div>
            </div>

            {phase.items.length === 0 ? (
              <div className="text-xs text-slate-500 py-3">No items assigned to this phase.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 bg-slate-50 text-[10px] uppercase font-bold text-slate-500">
                      <th className="py-2 px-3">Item</th>
                      <th className="py-2 px-3">Job / Scope</th>
                      <th className="py-2 px-3">Priority</th>
                      <th className="py-2 px-3">Effort</th>
                      <th className="py-2 px-3">ROI Rank</th>
                      <th className="py-2 px-3">Approval</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {phase.items.map((item) => (
                      <tr key={item.recommendation_id} className="hover:bg-slate-50">
                        <td className="py-2.5 px-3 font-semibold text-navy-900">
                          <div>{item.title}</div>
                          <div className="text-[11px] font-normal text-slate-500">
                            {item.rule_id} · {item.category}
                          </div>
                        </td>
                        <td className="py-2.5 px-3 text-slate-700">
                          {item.job_name || "Workspace Governance"}
                        </td>
                        <td className="py-2.5 px-3 font-semibold">{item.priority}</td>
                        <td className="py-2.5 px-3">{item.implementation_effort}</td>
                        <td className="py-2.5 px-3 font-mono font-semibold text-indigo-700">
                          {item.roi_rank_score.toFixed(2)}
                        </td>
                        <td className="py-2.5 px-3">
                          <span className="inline-flex items-center gap-1 text-[11px] text-emerald-700 font-medium">
                            <CheckCircle2 className="w-3.5 h-3.5" />
                            <span>Human Required</span>
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

