"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Coins,
  Cpu,
  DollarSign,
  Loader2,
  RefreshCw,
  ShieldCheck,
  Sliders,
  Sparkles,
} from "lucide-react";
import { getAwsAiTokenEconomics } from "@/lib/api";
import type { AwsAiTokenEconomicsResponse } from "@/types/awsTokenFinops";

interface AwsAiTokenFinopsPanelProps {
  connectionId: string;
}

type TokenMode = "historical" | "live" | "scenarios";

const DATE_RANGES = [
  { id: "24h", label: "Last 24h" },
  { id: "7d", label: "Last 7d" },
  { id: "30d", label: "Last 30d" },
  { id: "90d", label: "Last 90d" },
  { id: "current_month", label: "Current Month" },
  { id: "previous_month", label: "Previous Month" },
  { id: "custom", label: "Custom Range" },
];

export const AwsAiTokenFinopsPanel: React.FC<AwsAiTokenFinopsPanelProps> = ({
  connectionId,
}) => {
  const [data, setData] = useState<AwsAiTokenEconomicsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [mode, setMode] = useState<TokenMode>("historical");
  const [dateRange, setDateRange] = useState<string>("7d");
  const [customStart, setCustomStart] = useState<string>("2026-09-01");
  const [customEnd, setCustomEnd] = useState<string>("2026-10-01");
  const [scenarioInputTokensK, setScenarioInputTokensK] = useState<number>(500);
  const [scenarioOutputTokensK, setScenarioOutputTokensK] = useState<number>(100);
  const [scenarioCacheHitPct, setScenarioCacheHitPct] = useState<number>(40);

  const loadData = useCallback(
    async (refresh = false, range = dateRange) => {
      if (!connectionId) return;
      setLoading(true);
      setError(null);
      try {
        const res = await getAwsAiTokenEconomics(connectionId, {
          refresh,
          dateRange: range,
          ...(range === "custom" ? { startDate: customStart, endDate: customEnd } : {}),
        });
        setData(res);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load AWS AI Token Economics.");
      } finally {
        setLoading(false);
      }
    },
    [connectionId, dateRange, customStart, customEnd]
  );

  useEffect(() => {
    void loadData(false, dateRange);
  }, [loadData, dateRange]);

  const novaInRate = 0.035;
  const novaOutRate = 0.14;
  const novaCacheReadRate = 0.00875;
  const uncachedCost = (scenarioInputTokensK / 1000) * novaInRate + (scenarioOutputTokensK / 1000) * novaOutRate;
  const cachedInK = scenarioInputTokensK * (scenarioCacheHitPct / 100);
  const regularInK = scenarioInputTokensK - cachedInK;
  const cachedCost =
    (regularInK / 1000) * novaInRate +
    (cachedInK / 1000) * novaCacheReadRate +
    (scenarioOutputTokensK / 1000) * novaOutRate;

  return (
    <div className="bg-white rounded-2xl border border-slate-200/90 p-5 shadow-xs space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-slate-100">
        <div>
          <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
            <Coins className="w-4 h-4 text-brand-600" />
            AWS Bedrock Runtime, Mantle &amp; AI Token FinOps
          </h3>
          <p className="text-xs text-slate-500 mt-0.5">
            Historical AI billing intelligence, live CloudWatch/invocation telemetry, and pricing-backed optimization scenarios.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="AWS Token Date Range"
            value={dateRange}
            onChange={(e) => setDateRange(e.target.value)}
            className="px-2.5 py-1.5 rounded-lg text-xs border border-slate-200 bg-white text-navy-900"
          >
            {DATE_RANGES.map((r) => (
              <option key={r.id} value={r.id}>
                {r.label}
              </option>
            ))}
          </select>
          {dateRange === "custom" && (
            <div className="flex items-center gap-1.5 text-xs">
              <input
                type="date"
                aria-label="Custom Start Date"
                value={customStart}
                onChange={(e) => setCustomStart(e.target.value)}
                className="px-2 py-1 rounded border border-slate-200 text-xs"
              />
              <span className="text-slate-400">to</span>
              <input
                type="date"
                aria-label="Custom End Date"
                value={customEnd}
                onChange={(e) => setCustomEnd(e.target.value)}
                className="px-2 py-1 rounded border border-slate-200 text-xs"
              />
            </div>
          )}
          {data && (
            <span className="px-2.5 py-1 rounded-md text-[11px] font-mono bg-amber-50 text-amber-800 border border-amber-200">
              {data.availability_state}
            </span>
          )}
          <button
            type="button"
            onClick={() => void loadData(true, dateRange)}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-white border border-slate-200 hover:bg-slate-50 text-navy-900 disabled:opacity-50"
          >
            {loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
            Refresh AWS AI Telemetry
          </button>
        </div>
      </div>

      {/* 3 Mode Switcher */}
      <div className="flex flex-wrap gap-2 border-b border-slate-100 pb-3 text-xs">
        <button
          type="button"
          onClick={() => setMode("historical")}
          className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-semibold ${
            mode === "historical" ? "bg-navy-950 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"
          }`}
        >
          <DollarSign className="w-3.5 h-3.5" />
          Historical Financial Intelligence
        </button>
        <button
          type="button"
          onClick={() => setMode("live")}
          className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-semibold ${
            mode === "live" ? "bg-navy-950 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"
          }`}
        >
          <Activity className="w-3.5 h-3.5" />
          Live Operational Telemetry
        </button>
        <button
          type="button"
          onClick={() => setMode("scenarios")}
          className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-semibold ${
            mode === "scenarios" ? "bg-navy-950 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"
          }`}
        >
          <Sliders className="w-3.5 h-3.5" />
          Optimization Scenarios
        </button>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {data && (
        <div className="space-y-5">
          <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs text-slate-700 flex flex-wrap items-center justify-between gap-2">
            <div>
              <strong className="text-navy-900">{data.billing_telemetry_banner ?? data.availability_state}:</strong>{" "}
              {data.status_message}
            </div>
            <span className="font-mono text-[11px] text-slate-500">
              AWS/Bedrock: {data.runtime_metrics_count} &bull; AWS/BedrockMantle: {data.mantle_metrics_count}
            </span>
          </div>

          {data.source_states && Object.keys(data.source_states).length > 0 && (
            <div className="flex flex-wrap gap-1.5 text-[11px]">
              {Object.entries(data.source_states).map(([k, v]) => (
                <span
                  key={k}
                  className={`px-2 py-0.5 rounded border font-mono ${
                    v === "available"
                      ? "bg-emerald-50 text-emerald-800 border-emerald-200"
                      : v === "approval_required" || v === "partial_data"
                      ? "bg-amber-50 text-amber-800 border-amber-200"
                      : "bg-slate-50 text-slate-600 border-slate-200"
                  }`}
                >
                  {k}: {v}
                </span>
              ))}
            </div>
          )}

          {mode === "historical" && (
            <div className="space-y-4">
              <div className="grid grid-cols-1 md:grid-cols-4 gap-3 text-xs">
                <div className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/60">
                  <div className="text-slate-500">Observed Billed AI Spend</div>
                  <div className="text-base font-bold font-mono text-navy-900 mt-0.5">
                    {data.observed_billed_spend_usd != null
                      ? `$${Number(data.observed_billed_spend_usd).toFixed(4)}`
                      : "Unavailable"}
                  </div>
                  <div className="text-[11px] text-slate-500 mt-1">
                    {data.billing_summary?.billing_period_label ?? "No persisted billing snapshot"}
                  </div>
                </div>
                <div className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/60">
                  <div className="text-slate-500">Billed Token Quantities</div>
                  <div className="text-base font-bold font-mono text-navy-900 mt-0.5">
                    {data.billing_summary?.total_billed_tokens != null
                      ? data.billing_summary.total_billed_tokens.toLocaleString()
                      : "Unavailable"}
                  </div>
                  <div className="text-[11px] text-slate-500 mt-1">
                    Verified token units only (never assumes generic Units)
                  </div>
                </div>
                <div className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/60">
                  <div className="text-slate-500">Pricing Coverage &amp; Confidence</div>
                  <div className="text-sm font-bold text-navy-900 mt-0.5">
                    {data.billing_summary?.attribution_confidence?.toUpperCase() ?? "UNAVAILABLE"}
                  </div>
                  <div className="text-[11px] text-slate-500 mt-1">
                    {data.billing_summary?.pricing_coverage_status ?? "Unavailable"}
                  </div>
                </div>
                <div className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/60">
                  <div className="text-slate-500">Bounded Retrieval Plans</div>
                  <div className="text-base font-bold font-mono text-navy-900 mt-0.5">
                    {data.approval_plans?.length ?? 0} Plans Ready
                  </div>
                  <div className="text-[11px] text-slate-500 mt-1">
                    Freshness: {data.last_synced_at ? new Date(data.last_synced_at).toLocaleString() : "Not synced"}
                  </div>
                </div>
              </div>

              {data.billing_summary?.has_billing_data && (
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
                  <div className="p-3.5 rounded-xl border border-slate-200 bg-white space-y-1.5">
                    <div className="font-bold text-navy-900">Model-Wise Billed Expenditure</div>
                    {Object.entries(data.billing_summary.by_model).map(([m, v]) => (
                      <div key={m} className="flex justify-between font-mono text-[11px]">
                        <span className="text-slate-700 truncate pr-2">{m}</span>
                        <span className="font-semibold text-navy-900">${Number(v).toFixed(4)}</span>
                      </div>
                    ))}
                  </div>
                  <div className="p-3.5 rounded-xl border border-slate-200 bg-white space-y-1.5">
                    <div className="font-bold text-navy-900">Token-Category Expenditure</div>
                    {Object.entries(data.billing_summary.by_token_category ?? {}).map(([c, v]) => (
                      <div key={c} className="flex justify-between font-mono text-[11px]">
                        <span className="text-slate-700">{c}</span>
                        <span className="font-semibold text-navy-900">${Number(v).toFixed(4)}</span>
                      </div>
                    ))}
                  </div>
                  <div className="p-3.5 rounded-xl border border-slate-200 bg-white space-y-1.5">
                    <div className="font-bold text-navy-900">Streaming vs Non-Streaming</div>
                    {Object.entries(data.billing_summary.by_streaming_mode ?? {}).map(([s, v]) => (
                      <div key={s} className="flex justify-between font-mono text-[11px]">
                        <span className="text-slate-700">{s}</span>
                        <span className="font-semibold text-navy-900">${Number(v).toFixed(4)}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {data.approval_plans && data.approval_plans.length > 0 && (
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
                  {data.approval_plans.map((p) => (
                    <div key={p.plan_id} className="p-3 rounded-xl border border-slate-200 bg-slate-50/40 space-y-1">
                      <div className="font-bold text-navy-900">{p.title}</div>
                      <div className="font-mono text-[11px] text-slate-600">
                        Max Requests: {p.max_requests} &bull; Est: {p.estimated_cost_usd}
                      </div>
                      <p className="text-[11px] text-slate-500">{p.scope_note}</p>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {mode === "live" && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 text-xs">
                <div className="p-3 rounded-xl border border-slate-200 bg-slate-50/60">
                  <div className="text-slate-500">Input Tokens</div>
                  <div className="text-sm font-bold font-mono text-navy-900 mt-0.5">
                    {data.total_requests > 0 ? data.total_input_tokens.toLocaleString() : "Unavailable"}
                  </div>
                </div>
                <div className="p-3 rounded-xl border border-slate-200 bg-slate-50/60">
                  <div className="text-slate-500">Output Tokens</div>
                  <div className="text-sm font-bold font-mono text-navy-900 mt-0.5">
                    {data.total_requests > 0 ? data.total_output_tokens.toLocaleString() : "Unavailable"}
                  </div>
                </div>
                <div className="p-3 rounded-xl border border-slate-200 bg-slate-50/60">
                  <div className="text-slate-500">Cache Read / Write</div>
                  <div className="text-sm font-bold font-mono text-navy-900 mt-0.5">
                    {data.total_requests > 0
                      ? `${data.total_cache_read_tokens.toLocaleString()} / ${data.total_cache_write_tokens.toLocaleString()}`
                      : "Unavailable"}
                  </div>
                </div>
                <div className="p-3 rounded-xl border border-slate-200 bg-slate-50/60">
                  <div className="text-slate-500">Requests</div>
                  <div className="text-sm font-bold font-mono text-navy-900 mt-0.5">{data.total_requests}</div>
                </div>
                <div className="p-3 rounded-xl border border-slate-200 bg-slate-50/60">
                  <div className="text-slate-500">Cost / Request</div>
                  <div className="text-sm font-bold font-mono text-navy-900 mt-0.5">
                    {data.total_requests > 0 && data.catalog_estimated_cost_usd != null
                      ? `$${(Number(data.catalog_estimated_cost_usd) / data.total_requests).toFixed(6)}`
                      : "Unavailable"}
                  </div>
                </div>
              </div>

              {data.catalog_by_region.length > 0 && (
                <div className="space-y-2">
                  <div className="text-xs font-bold text-navy-900 flex items-center gap-1.5">
                    <Cpu className="w-3.5 h-3.5 text-brand-600" />
                    Verified Regional AI Catalog &amp; Logging
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                    {data.catalog_by_region.map((c) => (
                      <div key={c.region} className="p-3 rounded-xl border border-slate-200 bg-slate-50/50 space-y-1">
                        <div className="flex items-center justify-between font-mono font-bold text-navy-900">
                          <span>{c.region}</span>
                          <span className={c.logging_configured ? "text-emerald-700" : "text-slate-500"}>
                            {c.logging_configured ? `Logging: ${c.log_group_name}` : "Logging Not Configured"}
                          </span>
                        </div>
                        <div className="text-slate-600">
                          Foundation Models: <strong>{c.foundation_models_count}</strong> &bull; System Inference Profiles:{" "}
                          <strong>{c.inference_profiles_count}</strong> (catalog only, not active runs)
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {data.controlled_inference_plan && (
                <div className="p-3.5 rounded-xl border border-indigo-200 bg-indigo-50/40 space-y-1.5 text-xs">
                  <div className="font-bold text-navy-900 flex items-center gap-1.5">
                    <ShieldCheck className="w-3.5 h-3.5 text-indigo-600" />
                    Controlled Live Acceptance Plan (Approval Required — Not Executed)
                  </div>
                  <div className="text-slate-700">
                    Model: <span className="font-mono font-semibold">{data.controlled_inference_plan.model_id}</span> (
                    {data.controlled_inference_plan.region}) &bull; API:{" "}
                    <span className="font-mono">{data.controlled_inference_plan.api_operation}</span>
                  </div>
                  <div className="text-slate-600">
                    Prompt: &ldquo;{data.controlled_inference_plan.synthetic_prompt}&rdquo; &bull; Max Tokens:{" "}
                    {data.controlled_inference_plan.max_output_tokens} &bull; Est. Max Cost: $
                    {data.controlled_inference_plan.estimated_max_cost_usd}
                  </div>
                  <div className="text-[11px] text-slate-600 flex items-center gap-1">
                    <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
                    <span>FinOps monitoring identity remains strictly read-only.</span>
                  </div>
                </div>
              )}
            </div>
          )}

          {mode === "scenarios" && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 text-xs">
              <div className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/50 space-y-3">
                <div className="font-bold text-navy-900 flex items-center gap-1.5">
                  <Sliders className="w-3.5 h-3.5 text-brand-600" />
                  Interactive Token Scenario Simulator (Amazon Nova Micro — Illustrative)
                </div>
                <div className="space-y-2">
                  <label className="block">
                    <span className="text-slate-600">Input Volume: {scenarioInputTokensK}K tokens</span>
                    <input
                      type="range"
                      min={100}
                      max={5000}
                      step={100}
                      value={scenarioInputTokensK}
                      onChange={(e) => setScenarioInputTokensK(Number(e.target.value))}
                      className="w-full"
                    />
                  </label>
                  <label className="block">
                    <span className="text-slate-600">Output Volume: {scenarioOutputTokensK}K tokens</span>
                    <input
                      type="range"
                      min={50}
                      max={2000}
                      step={50}
                      value={scenarioOutputTokensK}
                      onChange={(e) => setScenarioOutputTokensK(Number(e.target.value))}
                      className="w-full"
                    />
                  </label>
                  <label className="block">
                    <span className="text-slate-600">Simulated Cache Hit Ratio: {scenarioCacheHitPct}%</span>
                    <input
                      type="range"
                      min={0}
                      max={90}
                      step={5}
                      value={scenarioCacheHitPct}
                      onChange={(e) => setScenarioCacheHitPct(Number(e.target.value))}
                      className="w-full"
                    />
                  </label>
                </div>
                <div className="p-2.5 rounded-lg bg-white border border-slate-200 font-mono text-[11px]">
                  Uncached: ${uncachedCost.toFixed(4)} &bull; With {scenarioCacheHitPct}% Cache Read: $
                  {cachedCost.toFixed(4)} (Scenario delta: ${(uncachedCost - cachedCost).toFixed(4)})
                </div>
                <p className="text-[11px] text-slate-500">
                  Scenario calculations are illustrative simulations and are never reported as verified historical savings.
                </p>
              </div>

              <div className="space-y-2">
                <div className="font-bold text-navy-900 flex items-center gap-1.5">
                  <Sparkles className="w-3.5 h-3.5 text-brand-600" />
                  Evidence-Based Optimization Findings ({data.optimization_recommendations.length})
                </div>
                {data.optimization_recommendations.map((rec) => (
                  <div key={rec.recommendation_id} className="p-3 rounded-xl border border-slate-200 bg-slate-50/50 space-y-1">
                    <div className="font-bold text-navy-900">{rec.affected_workload_or_model}</div>
                    <p className="text-slate-600">{rec.identified_issue}</p>
                    <p className="text-slate-700">{rec.proposed_change}</p>
                    <p className="text-[11px] font-mono text-slate-500">{rec.financial_calculation}</p>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
