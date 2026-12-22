
import React, { useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Bot,
  Calendar,
  Cpu,
  DollarSign,
  Layers,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import type {
  AiEconomicsData,
  AnomalyDetectionData,
  AnomalyItemData,
  FinOpsKpiMetric,
} from "../../types";
import { DataAvailabilityIndicator } from "../shared/DataAvailabilityIndicator";
import { DataFreshnessIndicator } from "../shared/DataFreshnessIndicator";
import { ProvenanceBanner } from "../shared/FinOpsProvenance";
import { NULL_LABEL, resolveMetric, type DataAvailability } from "../../lib/availability";
import { fmtMoney } from "../../lib/finopsProvenance";

function mapKpiStatusToAvailability(status?: string | null): DataAvailability | null {
  if (!status) return null;
  const s = status.trim().toUpperCase();
  if (s === "BLOCKED_PENDING_APPROVAL" || s === "APPROVAL_REQUIRED") return "approval_required";
  if (s === "PERMISSION_DENIED" || s === "NOT_AUTHORIZED") return "access_denied";
  if (s === "NO_DATA" || s === "NO_ACTIVITY" || s === "NO_DATA_AVAILABLE") return "no_data_observed";
  if (s === "STOPPED_WAREHOUSE") return "compute_unavailable";
  if (s === "CALCULATED" || s === "ESTIMATED") return "estimated";
  if (s === "LIVE" || s === "AVAILABLE") return "available";
  if (s === "PARTIAL") return "partial_data";
  if (s === "UNAVAILABLE" || s === "SOURCE_UNAVAILABLE") return "not_queried";
  return null;
}

export interface AiTokenIntelligenceScreenProps {
  workspaceId: string;
  aiData: AiEconomicsData | null;
  anomalyData: AnomalyDetectionData | null;
  isLoading: boolean;
  error: string | null;
  periodFilter?: string;
  onSelectKpi: (key: string, metric: FinOpsKpiMetric) => void;
  onSelectAnomaly: (anomaly: AnomalyItemData) => void;
  onViewLastActivePeriod?: (latestDate?: string) => void;
}

type AiViewTab = "models" | "endpoints" | "attribution" | "unusual";

function parseCompactCount(raw: string | number | null | undefined): number | null {
  if (typeof raw === "number") return Number.isFinite(raw) ? raw : null;
  if (!raw || typeof raw !== "string") return null;
  const cleaned = raw.trim().toUpperCase().replace(/,/g, "");
  if (cleaned === "" || cleaned === "-" || cleaned === "NULL" || cleaned === "N/A") return null;
  const match = cleaned.match(/^([0-9]+(?:\.[0-9]+)?)\s*([KMB])?$/);
  if (!match) {
    const n = Number(cleaned);
    return Number.isFinite(n) ? n : null;
  }
  const base = Number(match[1]);
  const suffix = match[2];
  if (!Number.isFinite(base)) return null;
  if (suffix === "K") return base * 1_000;
  if (suffix === "M") return base * 1_000_000;
  if (suffix === "B") return base * 1_000_000_000;
  return base;
}

export const AiTokenIntelligenceScreen: React.FC<AiTokenIntelligenceScreenProps> = ({
  aiData,
  anomalyData,
  isLoading,
  error,
  periodFilter,
  onSelectKpi,
  onSelectAnomaly,
  onViewLastActivePeriod,
}) => {
  const [tab, setTab] = useState<AiViewTab>("models");

  const kpis = aiData?.kpis ?? {};
  const modelEconomics = useMemo(() => aiData?.model_economics ?? [], [aiData]);
  const tokenByModel = useMemo(() => aiData?.token_consumption_by_model ?? [], [aiData]);
  const costDrivers = aiData?.token_cost_drivers ?? [];
  const endpoints = aiData?.serving_endpoints ?? [];
  const genie = aiData?.genie_scorecard ?? [];
  const agents = aiData?.agents ?? [];

  const totals = useMemo(() => {
    let input = 0;
    let output = 0;
    let cached = 0;
    let requests = 0;
    let cost = 0;
    let hasTokens = false;
    let hasRequests = false;
    let hasCost = false;

    for (const m of modelEconomics) {
      const inp = parseCompactCount(m.input_tokens);
      const out = parseCompactCount(m.output_tokens);
      const cac = parseCompactCount(m.cached_tokens);
      const req = parseCompactCount(m.requests);
      if (inp !== null) {
        input += inp;
        hasTokens = true;
      }
      if (out !== null) {
        output += out;
        hasTokens = true;
      }
      if (cac !== null) cached += cac;
      if (req !== null) {
        requests += req;
        hasRequests = true;
      }
      if (typeof m.cost_mtd === "number" && Number.isFinite(m.cost_mtd)) {
        cost += m.cost_mtd;
        hasCost = true;
      }
    }

    if (!hasTokens && tokenByModel.length > 0) {
      for (const t of tokenByModel) {
        if (Number.isFinite(t.tokens)) {
          input += t.tokens;
          hasTokens = true;
        }
        if (Number.isFinite(t.spend)) {
          cost += t.spend;
          hasCost = true;
        }
      }
    }

    const totalTokens = hasTokens ? input + output : null;
    const uncachedTokens = hasTokens ? Math.max(0, input + output - cached) : null;
    const costPer1M =
      hasCost && totalTokens !== null && totalTokens > 0 ? (cost / totalTokens) * 1_000_000 : null;

    return {
      input: hasTokens ? input : null,
      output: hasTokens ? output : null,
      cached: hasTokens ? cached : null,
      uncached: uncachedTokens,
      totalTokens,
      requests: hasRequests ? requests : null,
      cost: hasCost ? cost : null,
      costPer1M,
    };
  }, [modelEconomics, tokenByModel]);

  const observedAt =
    Object.values(kpis).find((m) => m?.last_refreshed)?.last_refreshed ?? null;

  const tokenKpi = kpis.total_tokens ?? kpis.ai_tokens ?? kpis.input_tokens ?? null;
  const inputKpiVal = kpis.input_tokens?.value;
  const outputKpiVal = kpis.output_tokens?.value;
  const hasInputOutputSum =
    typeof inputKpiVal === "number" &&
    Number.isFinite(inputKpiVal) &&
    typeof outputKpiVal === "number" &&
    Number.isFinite(outputKpiVal);
  const summedTokenValue = hasInputOutputSum ? inputKpiVal + outputKpiVal : null;
  const resolvedTokenValue =
    kpis.total_tokens?.value ?? kpis.ai_tokens?.value ?? summedTokenValue ?? totals.totalTokens;

  const costKpi =
    kpis.token_cost ?? kpis.ai_spend_mtd ?? kpis.total_ai_cost ?? kpis.ai_spend ?? null;
  const tokenCostKpi = kpis.token_cost ?? kpis.ai_spend_mtd ?? kpis.total_ai_cost ?? null;
  const dbuSpendKpi = kpis.ai_spend ?? null;
  const hasTokenAttributedCost =
    (typeof tokenCostKpi?.value === "number" && Number.isFinite(tokenCostKpi.value)) ||
    (totals.cost !== null && totals.totalTokens !== null && totals.totalTokens > 0);
  const isDbuComputeOnlyCost =
    !hasTokenAttributedCost &&
    typeof dbuSpendKpi?.value === "number" &&
    Number.isFinite(dbuSpendKpi.value);

  const tokenUnavailableState =
    mapKpiStatusToAvailability(tokenKpi?.status) ?? "no_data_observed";

  const totalTokensResolved = resolveMetric({
    value: isLoading && !aiData ? null : resolvedTokenValue,
    state:
      isLoading && !aiData
        ? "loading"
        : resolvedTokenValue === 0
        ? "verified_zero"
        : resolvedTokenValue !== null
        ? "available"
        : tokenUnavailableState,
    observedAt,
    reason: tokenKpi?.reason ?? "No AI token consumption telemetry recorded for this period.",
  });

  const requestsResolved = resolveMetric({
    value: isLoading && !aiData ? null : kpis.total_requests?.value ?? totals.requests,
    state:
      isLoading && !aiData
        ? "loading"
        : (kpis.total_requests?.value ?? totals.requests) === 0
        ? "verified_zero"
        : (kpis.total_requests?.value ?? totals.requests) !== null
        ? "available"
        : mapKpiStatusToAvailability(kpis.total_requests?.status) ?? tokenUnavailableState,
    observedAt,
    reason:
      kpis.total_requests?.reason ??
      tokenKpi?.reason ??
      "Model serving request counts not observed.",
  });

  const resolvedCostValue = hasTokenAttributedCost
    ? tokenCostKpi?.value ?? totals.cost
    : isDbuComputeOnlyCost
    ? dbuSpendKpi?.value ?? null
    : null;

  const aiCostResolved = resolveMetric({
    value: isLoading && !aiData ? null : resolvedCostValue,
    state:
      isLoading && !aiData
        ? "loading"
        : resolvedCostValue !== null
        ? "estimated"
        : mapKpiStatusToAvailability(costKpi?.status) ?? tokenUnavailableState,
    observedAt,
    reason: isDbuComputeOnlyCost
      ? costKpi?.caveats ??
        "DBU compute billing only (LIST_PRICE_ESTIMATE); no token-level attribution."
      : costKpi?.reason ??
        costKpi?.caveats ??
        "Estimated from observed token volume and model rate cards.",
  });

  const verifiedCostPer1M =
    kpis.cost_per_1m_tokens?.value ??
    (totalTokensResolved.value !== null && totalTokensResolved.value > 0
      ? totals.costPer1M
      : null);

  const costPer1MResolved = resolveMetric({
    value: isLoading && !aiData ? null : verifiedCostPer1M,
    state:
      isLoading && !aiData
        ? "loading"
        : verifiedCostPer1M !== null
        ? "estimated"
        : mapKpiStatusToAvailability(kpis.cost_per_1m_tokens?.status) ?? tokenUnavailableState,
    observedAt,
    reason:
      kpis.cost_per_1m_tokens?.reason ??
      "Requires verified positive token volume (NULL when token telemetry is missing).",
  });

  const unusualAiAnomalies = useMemo(() => {
    const list = anomalyData?.anomalies ?? [];
    return list.filter((a) => {
      const text = `${a.signal} ${a.metric ?? ""} ${a.resource} ${a.resource_type ?? ""}`.toLowerCase();
      return (
        text.includes("token") ||
        text.includes("ai") ||
        text.includes("model") ||
        text.includes("llm") ||
        text.includes("serving") ||
        text.includes("genie")
      );
    });
  }, [anomalyData]);

  const maxModelTokens = Math.max(1, ...tokenByModel.map((m) => m.tokens || 0));

  const aiMeta = aiData as
    | (AiEconomicsData & {
        data_freshness?: { latest_usage_date?: string | null; earliest_usage_date?: string | null } | null;
        applied_filters?: {
          latest_activity_at?: string | null;
          latest_available_date?: string | null;
          token_telemetry_status?: string | null;
          period_start?: string | null;
          period_end?: string | null;
        } | null;
      })
    | null;

  const rawLatestActivity =
    aiMeta?.applied_filters?.latest_activity_at ??
    aiMeta?.applied_filters?.latest_available_date ??
    null;
  const latestActiveDate = rawLatestActivity ? rawLatestActivity.slice(0, 10) : null;
  const tokenTelemetryStatus = aiMeta?.applied_filters?.token_telemetry_status ?? null;

  const isTokenTelemetryEmpty =
    !isLoading &&
    totalTokensResolved.value === null &&
    modelEconomics.length === 0 &&
    tokenByModel.length === 0;

  return (
    <div className="space-y-6" data-testid="screen-ai-tokens">
      {error && !aiData && (
        <div
          className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs text-rose-900 flex items-start gap-2.5"
          role="alert"
        >
          <ShieldAlert className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
          <div>
            <div className="font-bold">AI & Token telemetry could not be loaded</div>
            <div className="text-rose-700 mt-0.5">{error}</div>
          </div>
        </div>
      )}

      <ProvenanceBanner provenance={aiData?.provenance} />

      {isTokenTelemetryEmpty && (
        <div
          className="rounded-xl border border-amber-200 bg-amber-50/80 p-4 text-xs text-amber-950 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
          data-testid="view-last-active-period-banner"
        >
          <div className="flex items-start gap-2.5">
            <Calendar className="w-4 h-4 text-amber-700 shrink-0 mt-0.5" />
            <div>
              <div className="font-bold">
                {tokenTelemetryStatus === "PERMISSION_DENIED"
                  ? "Missing SELECT permission for AI token telemetry"
                  : tokenTelemetryStatus === "APPROVAL_REQUIRED"
                  ? "SQL approval required for AI token telemetry"
                  : "No recent AI token telemetry in the selected period"}
              </div>
              <div className="text-amber-800 mt-0.5">
                {latestActiveDate
                  ? `Latest AI token telemetry activity reported: ${latestActiveDate}. Switch the global period to inspect historical usage.`
                  : tokenTelemetryStatus === "PERMISSION_DENIED"
                  ? "SELECT permission on system.serving.endpoint_usage / system.ai_gateway.usage is denied for this connection."
                  : tokenTelemetryStatus === "APPROVAL_REQUIRED"
                  ? "Approved SQL execution on system.serving / system.ai_gateway tables is required to retrieve token counts."
                  : periodFilter && periodFilter !== "all"
                  ? "No token consumption was recorded in the current window. Switch to historical data to inspect prior activity."
                  : "No token consumption telemetry has been recorded for this workspace yet."}
              </div>
            </div>
          </div>
          {onViewLastActivePeriod && (
            <button
              type="button"
              onClick={() => onViewLastActivePeriod(latestActiveDate ?? undefined)}
              data-testid="view-last-active-period-btn"
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-amber-700 hover:bg-amber-800 text-white text-xs font-semibold shrink-0 transition shadow-2xs"
            >
              <Calendar className="w-3.5 h-3.5" />
              <span>View Last Active Period</span>
            </button>
          )}
        </div>
      )}

      {/* KPI Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        {/* Total Tokens (Input / Output / Cached / Uncached) */}
        <button
          type="button"
          onClick={() => {
            if (tokenKpi) onSelectKpi("total_tokens", tokenKpi);
          }}
          className="text-left rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs hover:border-brand-300 transition space-y-2"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#667085]">Total Token Volume</span>
            <Sparkles className="w-4 h-4 text-violet-600" />
          </div>
          {totalTokensResolved.state === "loading" ? (
            <div className="h-8 w-28 rounded bg-slate-100 animate-pulse" />
          ) : (
            <div className="flex flex-wrap items-baseline gap-2">
              <span className={`text-2xl font-extrabold tabular-nums ${totalTokensResolved.value === null ? "text-slate-400" : "text-[#182230]"}`}>
                {totalTokensResolved.value === null ? NULL_LABEL : totalTokensResolved.value.toLocaleString()}
              </span>
              <DataAvailabilityIndicator state={totalTokensResolved.state} reason={totalTokensResolved.reason} />
            </div>
          )}
          <div className="text-[11px] text-[#667085]">
            In: {totals.input !== null ? totals.input.toLocaleString() : NULL_LABEL} · Out:{" "}
            {totals.output !== null ? totals.output.toLocaleString() : NULL_LABEL} · Cached:{" "}
            {totals.cached !== null ? totals.cached.toLocaleString() : NULL_LABEL}
          </div>
        </button>

        {/* Request Volume */}
        <button
          type="button"
          onClick={() => {
            if (kpis.total_requests) onSelectKpi("total_requests", kpis.total_requests);
          }}
          className="text-left rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs hover:border-brand-300 transition space-y-2"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#667085]">Request Volume</span>
            <Activity className="w-4 h-4 text-blue-600" />
          </div>
          {requestsResolved.state === "loading" ? (
            <div className="h-8 w-24 rounded bg-slate-100 animate-pulse" />
          ) : (
            <div className="flex flex-wrap items-baseline gap-2">
              <span className={`text-2xl font-extrabold tabular-nums ${requestsResolved.value === null ? "text-slate-400" : "text-[#182230]"}`}>
                {requestsResolved.value === null ? NULL_LABEL : requestsResolved.value.toLocaleString()}
              </span>
              <DataAvailabilityIndicator state={requestsResolved.state} reason={requestsResolved.reason} />
            </div>
          )}
          <div className="text-[11px] text-[#667085]">
            Uncached tokens: {totals.uncached !== null ? totals.uncached.toLocaleString() : NULL_LABEL}
          </div>
        </button>

        {/* Estimated Token Cost or AI/Model Serving DBU Compute Spend */}
        <button
          type="button"
          onClick={() => {
            if (costKpi) onSelectKpi(isDbuComputeOnlyCost ? "ai_spend" : "ai_spend_mtd", costKpi);
          }}
          className="text-left rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs hover:border-brand-300 transition space-y-2"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#667085]">
              {isDbuComputeOnlyCost ? "AI / Model Serving DBU Spend" : "Estimated Token Cost"}
            </span>
            <DollarSign className="w-4 h-4 text-emerald-600" />
          </div>
          {aiCostResolved.state === "loading" ? (
            <div className="h-8 w-24 rounded bg-slate-100 animate-pulse" />
          ) : (
            <div className="flex flex-wrap items-baseline gap-2">
              <span className={`text-2xl font-extrabold tabular-nums ${aiCostResolved.value === null ? "text-slate-400" : "text-[#182230]"}`}>
                {aiCostResolved.value === null ? NULL_LABEL : fmtMoney(aiCostResolved.value)}
              </span>
              <DataAvailabilityIndicator state={aiCostResolved.state} reason={aiCostResolved.reason} />
            </div>
          )}
          <div className="text-[11px] text-[#667085]">
            {isDbuComputeOnlyCost ? (
              <span>DBU compute billing (LIST_PRICE_ESTIMATE) · No token attribution</span>
            ) : (
              <DataFreshnessIndicator observedAt={observedAt} />
            )}
          </div>
        </button>

        {/* Cost per 1M Tokens */}
        <div className="rounded-2xl border border-[#e5eaf1] bg-white p-4 shadow-2xs space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#667085]">Blended Cost / 1M Tokens</span>
            <Layers className="w-4 h-4 text-bm-teal" />
          </div>
          {costPer1MResolved.state === "loading" ? (
            <div className="h-8 w-24 rounded bg-slate-100 animate-pulse" />
          ) : (
            <div className="flex flex-wrap items-baseline gap-2">
              <span className={`text-2xl font-extrabold tabular-nums ${costPer1MResolved.value === null ? "text-slate-400" : "text-[#182230]"}`}>
                {costPer1MResolved.value === null ? NULL_LABEL : fmtMoney(costPer1MResolved.value)}
              </span>
              <DataAvailabilityIndicator state={costPer1MResolved.state} reason={costPer1MResolved.reason} />
            </div>
          )}
          <div className="text-[11px] text-[#667085]">Effective unit cost across active models</div>
        </div>
      </div>

      {/* Model Comparison & Token Cost Drivers */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <div className="lg:col-span-7 rounded-2xl border border-[#e5eaf1] bg-white p-5 shadow-2xs space-y-3">
          <h2 className="text-sm font-bold text-[#182230]">Model Consumption Comparison</h2>
          {tokenByModel.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500">
              No model-level token consumption trends observed.
            </div>
          ) : (
            <div className="space-y-3">
              {tokenByModel.map((m) => (
                <div key={m.model} className="space-y-1">
                  <div className="flex justify-between text-xs">
                    <span className="font-semibold text-[#182230]">{m.model}</span>
                    <span className="tabular-nums text-[#344054]">
                      {m.tokens.toLocaleString()} tokens · {fmtMoney(m.spend)}
                    </span>
                  </div>
                  <div className="w-full h-2 rounded-full bg-slate-100 overflow-hidden">
                    <div
                      className="h-full bg-violet-600 rounded-full"
                      style={{ width: `${Math.min(100, Math.max(3, (m.tokens / maxModelTokens) * 100))}%` }}
                    />
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="lg:col-span-5 rounded-2xl border border-[#e5eaf1] bg-white p-5 shadow-2xs space-y-3">
          <h2 className="text-sm font-bold text-[#182230]">Token Cost Drivers & Cache Deductions</h2>
          {costDrivers.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500">
              No token cost driver breakdown available.
            </div>
          ) : (
            <div className="divide-y divide-[#e5eaf1]">
              {costDrivers.map((d, idx) => (
                <div key={`${d.driver}-${idx}`} className="py-2.5 flex items-center justify-between text-xs">
                  <span className="text-[#344054] font-medium">{d.driver}</span>
                  <span
                    className={`font-bold tabular-nums ${
                      d.is_deduction ? "text-emerald-700" : "text-[#182230]"
                    }`}
                  >
                    {d.amount}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Detailed Tabs: Model Economics, Serving Endpoints, App/User Attribution, Unusual Consumption */}
      <div className="rounded-2xl border border-[#e5eaf1] bg-white p-5 shadow-2xs space-y-4">
        <div className="flex items-center gap-2 flex-wrap">
          {(
            [
              ["models", `Model Economics (${modelEconomics.length})`],
              ["endpoints", `Serving Endpoints (${endpoints.length})`],
              ["attribution", `App & User Attribution (${genie.length + agents.length})`],
              ["unusual", `Unusual Consumption (${unusualAiAnomalies.length})`],
            ] as Array<[AiViewTab, string]>
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setTab(id)}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition ${
                tab === id ? "bg-brand-600 text-white" : "bg-slate-100 text-[#344054] hover:bg-slate-200"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        {tab === "models" && (
          <div className="overflow-x-auto">
            {modelEconomics.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500">
                No model-level economics available for this workspace.
              </div>
            ) : (
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[#e5eaf1] bg-slate-50 text-[10px] font-bold uppercase text-[#667085]">
                    <th className="py-2 px-3">Model</th>
                    <th className="py-2 px-3">Serving Mode</th>
                    <th className="py-2 px-3 text-right">Input</th>
                    <th className="py-2 px-3 text-right">Output</th>
                    <th className="py-2 px-3 text-right">Cached</th>
                    <th className="py-2 px-3 text-right">Requests</th>
                    <th className="py-2 px-3 text-right">Cost MTD</th>
                    <th className="py-2 px-3 text-right">Cost / 1K Out</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#e5eaf1]">
                  {modelEconomics.map((m, idx) => (
                    <tr key={`${m.model_name}-${idx}`} className="hover:bg-slate-50">
                      <td className="py-2.5 px-3 font-semibold text-[#182230]">{m.model_name}</td>
                      <td className="py-2.5 px-3 text-[#667085]">{m.serving_mode}</td>
                      <td className="py-2.5 px-3 text-right tabular-nums">{m.input_tokens}</td>
                      <td className="py-2.5 px-3 text-right tabular-nums">{m.output_tokens}</td>
                      <td className="py-2.5 px-3 text-right tabular-nums text-emerald-700">{m.cached_tokens}</td>
                      <td className="py-2.5 px-3 text-right tabular-nums">{m.requests}</td>
                      <td className="py-2.5 px-3 text-right tabular-nums font-semibold">{fmtMoney(m.cost_mtd)}</td>
                      <td className="py-2.5 px-3 text-right tabular-nums text-[#667085]">{m.cost_per_1k_output}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}

        {tab === "endpoints" && (
          <div className="overflow-x-auto">
            {endpoints.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500">
                No model serving endpoints discovered.
              </div>
            ) : (
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[#e5eaf1] bg-slate-50 text-[10px] font-bold uppercase text-[#667085]">
                    <th className="py-2 px-3">Endpoint</th>
                    <th className="py-2 px-3">Model</th>
                    <th className="py-2 px-3">Type</th>
                    <th className="py-2 px-3 text-right">Req / Day</th>
                    <th className="py-2 px-3 text-right">Utilization</th>
                    <th className="py-2 px-3 text-right">Monthly Cost</th>
                    <th className="py-2 px-3">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#e5eaf1]">
                  {endpoints.map((ep, idx) => (
                    <tr key={`${ep.endpoint_name}-${idx}`} className="hover:bg-slate-50">
                      <td className="py-2.5 px-3 font-semibold text-[#182230]">{ep.endpoint_name}</td>
                      <td className="py-2.5 px-3 text-[#667085]">{ep.model}</td>
                      <td className="py-2.5 px-3">{ep.serving_type}</td>
                      <td className="py-2.5 px-3 text-right tabular-nums">{ep.requests_per_day}</td>
                      <td className="py-2.5 px-3 text-right tabular-nums">{ep.capacity_utilization}</td>
                      <td className="py-2.5 px-3 text-right tabular-nums font-semibold">
                        {ep.monthly_cost !== null ? fmtMoney(ep.monthly_cost) : NULL_LABEL}
                      </td>
                      <td className="py-2.5 px-3 text-[#667085]">{ep.action}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}

        {tab === "attribution" && (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <div className="space-y-2">
              <h3 className="text-xs font-bold uppercase text-[#667085] flex items-center gap-1.5">
                <Cpu className="w-3.5 h-3.5" /> Genie Spaces (Business Owner Attribution)
              </h3>
              {genie.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-200 p-4 text-xs text-slate-500">
                  No Genie Space attribution data available.
                </div>
              ) : (
                <div className="divide-y divide-[#e5eaf1] border border-[#e5eaf1] rounded-xl">
                  {genie.map((g, idx) => (
                    <div key={`${g.space_name}-${idx}`} className="p-3 flex items-center justify-between text-xs">
                      <div>
                        <div className="font-semibold text-[#182230]">{g.space_name}</div>
                        <div className="text-[11px] text-[#667085]">
                          Owner: {g.business_owner} · {g.questions.toLocaleString()} questions
                        </div>
                      </div>
                      <div className="text-right tabular-nums">
                        <div className="font-bold">{fmtMoney(g.spend)}</div>
                        <div className="text-[11px] text-[#667085]">{g.cost_per_success}/success</div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="space-y-2">
              <h3 className="text-xs font-bold uppercase text-[#667085] flex items-center gap-1.5">
                <Bot className="w-3.5 h-3.5" /> AI Agents & Applications
              </h3>
              {agents.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-200 p-4 text-xs text-slate-500">
                  No AI agent attribution data available.
                </div>
              ) : (
                <div className="divide-y divide-[#e5eaf1] border border-[#e5eaf1] rounded-xl">
                  {agents.map((a, idx) => (
                    <div key={`${a.agent_name}-${idx}`} className="p-3 flex items-center justify-between text-xs">
                      <div>
                        <div className="font-semibold text-[#182230]">{a.agent_name}</div>
                        <div className="text-[11px] text-[#667085]">
                          {a.runs.toLocaleString()} runs · {a.success_rate} success · {a.avg_steps} avg steps
                        </div>
                      </div>
                      <div className="text-right tabular-nums">
                        <div className="font-bold">{fmtMoney(a.total_cost)}</div>
                        <div className="text-[11px] text-[#667085]">{a.cost_per_success}/success</div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}

        {tab === "unusual" && (
          <div className="space-y-2">
            {unusualAiAnomalies.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500">
                No unusual AI or token consumption spikes detected in the current window.
              </div>
            ) : (
              unusualAiAnomalies.map((anom) => (
                <button
                  key={anom.id}
                  type="button"
                  onClick={() => onSelectAnomaly(anom)}
                  className="w-full text-left p-3.5 rounded-xl border border-orange-200 bg-orange-50/50 hover:bg-orange-50 flex items-center justify-between gap-3 transition"
                >
                  <div className="flex items-start gap-2.5">
                    <AlertTriangle className="w-4 h-4 text-bm-orange shrink-0 mt-0.5" />
                    <div>
                      <div className="text-xs font-bold text-[#182230]">{anom.signal} — {anom.resource}</div>
                      <div className="text-[11px] text-[#667085]">{anom.likely_cause}</div>
                    </div>
                  </div>
                  <div className="text-right shrink-0 text-xs">
                    <div className="font-bold text-rose-700">{anom.estimated_impact}</div>
                    <div className="text-[10px] text-slate-500">{anom.detected}</div>
                  </div>
                </button>
              ))
            )}
          </div>
        )}
      </div>

    </div>
  );
};
