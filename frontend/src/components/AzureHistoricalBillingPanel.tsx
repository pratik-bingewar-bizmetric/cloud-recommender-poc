"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  Calendar,
  Download,
  RefreshCw,
  Sparkles,
  TrendingUp,
} from "lucide-react";
import { downloadRecommendationsExcel, ExcelRecommendationRow } from "@/lib/excelExport";
import { RefreshButton } from "@/components/shared/RefreshControls";
import { useRefreshManager } from "@/lib/refreshCoordinator";

const API_BASE =
  typeof window !== "undefined"
    ? process.env.NEXT_PUBLIC_API_BASE_URL || ""
    : "http://127.0.0.1:8000";

const GUID_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export type AzureDatePreset =
  | "last_6_completed"
  | "last_3_completed"
  | "current_month"
  | "previous_month"
  | "ytd"
  | "all"
  | "custom";

export interface MonthlyBillingPoint {
  billing_month: string;
  label: string;
  billing_period_start: string;
  billing_period_end: string;
  actual_cost: number;
  currency: string;
  is_partial_period: boolean;
  mom_delta: number | null;
  mom_pct: number | null;
  data_source: string;
}

export interface AzureHistoricalSummary {
  provider: "azure";
  connection_id: string;
  subscription_id: string;
  date_preset: AzureDatePreset;
  applied_start_month: string | null;
  applied_end_month: string | null;
  granularity: string;
  currency: string;
  total_actual_cost: number | null;
  current_month_cost: number | null;
  current_month_label: string | null;
  current_month_is_partial: boolean;
  previous_month_cost: number | null;
  previous_month_label: string | null;
  average_completed_monthly_cost: number | null;
  highest_month: MonthlyBillingPoint | null;
  lowest_month: MonthlyBillingPoint | null;
  mom_change_amount: number | null;
  mom_change_pct: number | null;
  forecast_metric: {
    amount: number;
    date: string;
    currency: string;
  } | null;
  monthly_series: MonthlyBillingPoint[];
  provider_subscription_total?: number | null;
  provider_monthly_series?: MonthlyBillingPoint[];
  provider_service_breakdown?: {
    service_family: string;
    service_name: string;
    actual_cost: number;
    currency: string;
    share_pct: number;
  }[];
  anomalies: {
    anomaly_id: string;
    severity: "high" | "medium" | "info";
    title: string;
    description: string;
  }[];
  record_count: number;
}

interface AzureAiFinding {
  title: string;
  priority: "high" | "medium" | "low";
  finding: string;
  supporting_financial_evidence: string[];
  recommendation: string;
  implementation_steps: string[];
  confidence: "high" | "medium" | "low";
  potential_impact: string;
  missing_evidence: string[];
}

interface AzureAiAnalysisResult {
  status: string;
  applied_start_month: string | null;
  applied_end_month: string | null;
  cache_hit: boolean;
  generated_at: string;
  executive_summary: string;
  findings: AzureAiFinding[];
  groq_usage: { model?: string; total_tokens?: number };
  message?: string | null;
}

interface Props {
  connectionId?: string;
  scopeId?: string;
  scopeName?: string;
}

const DATE_PRESET_OPTIONS: { value: AzureDatePreset; label: string }[] = [
  { value: "last_6_completed", label: "Last 6 Completed Months (Jun–Nov)" },
  { value: "last_3_completed", label: "Last 3 Completed Months" },
  { value: "current_month", label: "Current Month" },
  { value: "previous_month", label: "Previous Month" },
  { value: "ytd", label: "Year to Date" },
  { value: "all", label: "All Historical Data" },
  { value: "custom", label: "Custom Month Range" },
];

function fmtUsd(val: number | null | undefined, currency = "USD"): string {
  if (val === null || val === undefined || Number.isNaN(val)) return "Unavailable";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: currency || "USD",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(val);
}

export const AzureHistoricalBillingPanel: React.FC<Props> = ({
  connectionId,
  scopeId,
  scopeName,
}) => {
  const effectiveConnId = connectionId || "azure-9636348b";
  const effectiveSubId =
    scopeId && GUID_RE.test(scopeId.trim())
      ? scopeId.trim()
      : "9636348b-8445-4441-94d2-f6191f131721";

  const [datePreset, setDatePreset] = useState<AzureDatePreset>("last_6_completed");
  const [customStartMonth, setCustomStartMonth] = useState("2026-06");
  const [customEndMonth, setCustomEndMonth] = useState("2026-11");

  const [summary, setSummary] = useState<AzureHistoricalSummary | null>(null);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [aiLoading, setAiLoading] = useState(false);
  const [aiResult, setAiResult] = useState<AzureAiAnalysisResult | null>(null);
  const [aiError, setAiError] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const seqRef = useRef(0);

  const fetchSummary = useCallback(async () => {
    if (abortRef.current) abortRef.current.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    const seq = ++seqRef.current;

    setLoading(true);
    setErrorMsg(null);
    setAiResult(null);
    setAiError(null);

    try {
      const params = new URLSearchParams({ date_preset: datePreset });
      if (datePreset === "custom") {
        params.set("start_month", customStartMonth);
        params.set("end_month", customEndMonth);
      }
      const res = await fetch(
        `${API_BASE}/api/v1/azure/connections/${encodeURIComponent(effectiveConnId)}/subscriptions/${encodeURIComponent(effectiveSubId)}/billing/historical?${params.toString()}`,
        { signal: ctrl.signal, credentials: "include" }
      );
      if (!res.ok) {
        throw new Error(`HTTP ${res.status} loading Azure historical billing`);
      }
      const data: AzureHistoricalSummary = await res.json();
      if (seq === seqRef.current) {
        setSummary(data);
      }
    } catch (err) {
      if ((err as Error).name === "AbortError") return;
      if (seq === seqRef.current) {
        setErrorMsg((err as Error).message || "Failed to load Azure historical billing.");
      }
    } finally {
      if (seq === seqRef.current) {
        setLoading(false);
      }
    }
  }, [effectiveConnId, effectiveSubId, datePreset, customStartMonth, customEndMonth]);

  useEffect(() => {
    fetchSummary();
    return () => {
      if (abortRef.current) abortRef.current.abort();
    };
  }, [fetchSummary]);

  const azureBillingRefresh = useRefreshManager({
    scopeKey: "azure-historical-billing:tab",
    provider: "azure",
    connectionId: effectiveConnId || null,
    dataSources: ["cost_billing"],
    triggerType: "MANUAL_TAB",
    onRefresh: fetchSummary,
  });

  const handleAnalyzeWithAi = async () => {
    setAiLoading(true);
    setAiError(null);
    try {
      const csrfMatch = typeof document !== "undefined" ? document.cookie.match(/(?:^|;\s*)finops_csrf=([^;]+)/) : null;
      const res = await fetch(
        `${API_BASE}/api/v1/azure/connections/${encodeURIComponent(effectiveConnId)}/subscriptions/${encodeURIComponent(effectiveSubId)}/billing/analyze-ai`,
        {
          method: "POST",
          credentials: "include",
          headers: {
            "Content-Type": "application/json",
            ...(csrfMatch ? { "X-CSRF-Token": decodeURIComponent(csrfMatch[1]) } : {}),
          },
          body: JSON.stringify({
            date_preset: datePreset,
            start_month: datePreset === "custom" ? customStartMonth : null,
            end_month: datePreset === "custom" ? customEndMonth : null,
            approved: true,
          }),
        }
      );
      const data: AzureAiAnalysisResult = await res.json();
      if (!res.ok) {
        throw new Error(`HTTP ${res.status} during AI analysis`);
      }
      setAiResult(data);
      if (data.status === "DISABLED" || data.status === "NO_DATA") {
        setAiError(data.message || "AI analysis unavailable.");
      }
    } catch (err) {
      setAiError((err as Error).message || "Failed to run AI spending analysis.");
    } finally {
      setAiLoading(false);
    }
  };

  // Prefer full Subscription-scope series when available; keep Resource Group / Legacy separate
  const hasProviderSub =
    typeof summary?.provider_subscription_total === "number" &&
    (summary?.provider_monthly_series?.length ?? 0) > 0;
  const activeSeries = hasProviderSub
    ? summary!.provider_monthly_series!
    : summary?.monthly_series ?? [];
  const activeTotal = hasProviderSub
    ? summary!.provider_subscription_total!
    : summary?.total_actual_cost ?? null;
  const completedCount = activeSeries.filter((m) => !m.is_partial_period).length || activeSeries.length;
  const activeAvg =
    activeTotal !== null && completedCount > 0 ? activeTotal / completedCount : null;
  const latestPt = activeSeries.length ? activeSeries[activeSeries.length - 1] : null;
  const prevPt = activeSeries.length >= 2 ? activeSeries[activeSeries.length - 2] : null;
  const maxCost = activeSeries.length ? Math.max(...activeSeries.map((m) => m.actual_cost), 1) : 1;

  const handleExportExcel = () => {
    if (!summary) return;
    const rows: ExcelRecommendationRow[] = [];
    if (aiResult && aiResult.findings.length > 0) {
      for (const f of aiResult.findings) {
        rows.push({
          provider: "Azure",
          scope: `${scopeName || effectiveSubId} (${summary.applied_start_month || ""} to ${summary.applied_end_month || ""})`,
          resource_identity: `Subscription ${effectiveSubId}`,
          category: "Cost Optimization",
          priority: f.priority,
          confidence: f.confidence,
          current_configuration: "Azure Subscription Monthly Billing",
          observed_evidence: f.supporting_financial_evidence.join("; "),
          recommended_changes: `${f.title}: ${f.recommendation}`,
          estimated_savings: null,
          currency: summary.currency,
          savings_assumptions: f.potential_impact,
          risks: f.missing_evidence.join("; "),
          implementation_steps: f.implementation_steps.join(" | "),
          data_source: "Azure Historical Billing",
          recommendation_timestamp: aiResult.generated_at,
          availability_status: "accessible",
        });
      }
    } else if (summary.provider_service_breakdown && summary.provider_service_breakdown.length > 0) {
      for (const s of summary.provider_service_breakdown) {
        rows.push({
          provider: "Azure",
          scope: `${scopeName || effectiveSubId} (${summary.applied_start_month || ""} to ${summary.applied_end_month || ""})`,
          resource_identity: s.service_name,
          category: s.service_family,
          priority: s.share_pct >= 10 ? "high" : "medium",
          confidence: "high",
          current_configuration: `${s.service_family} — ${s.service_name}`,
          observed_evidence: `${fmtUsd(s.actual_cost, s.currency)} (${s.share_pct}% of subscription spend)`,
          recommended_changes: "Review utilization and reservation/savings-plan eligibility",
          estimated_savings: null,
          currency: s.currency,
          savings_assumptions: "Actual historical subscription billing",
          risks: "None",
          implementation_steps: "Inspect service usage and rightsize underutilized capacity",
          data_source: "Azure Historical Billing",
          recommendation_timestamp: new Date().toISOString(),
          availability_status: "accessible",
        });
      }
    }
    downloadRecommendationsExcel(
      rows,
      `azure-cost-waste-${effectiveSubId.slice(0, 8)}-${datePreset}.xls`,
      "Azure Cost & Waste"
    );
  };

  return (
    <div
      data-testid="azure-historical-billing-panel"
      className="bg-white rounded-2xl border border-slate-200 shadow-2xs p-6 space-y-6"
    >
      {/* Header & Financial Date Controls */}
      <div className="flex flex-col xl:flex-row xl:items-center justify-between gap-4 border-b border-slate-100 pb-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-lg font-extrabold text-navy-900">
              Azure Cost &amp; FinOps Waste Intelligence
            </h3>
            <span
              data-testid="azure-data-source-badge"
              className="px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-slate-100 text-slate-700 border border-slate-200"
            >
              Azure Historical Billing
            </span>
            {summary?.applied_start_month && summary?.applied_end_month && (
              <span className="px-2.5 py-0.5 rounded-full text-[11px] font-medium bg-blue-50 text-blue-700 border border-blue-200">
                {summary.applied_start_month} to {summary.applied_end_month}
              </span>
            )}
          </div>
          <p className="text-xs text-slate-500 mt-1">
            Subscription: <span className="font-mono font-semibold text-slate-700">{effectiveSubId}</span>
            {scopeName ? ` (${scopeName})` : ""}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5 bg-slate-50 border border-slate-200 rounded-xl px-2.5 py-1.5">
            <Calendar className="w-3.5 h-3.5 text-slate-500" />
            <select
              aria-label="Azure billing date filter"
              data-testid="azure-date-preset-select"
              value={datePreset}
              onChange={(e) => setDatePreset(e.target.value as AzureDatePreset)}
              className="bg-transparent text-xs font-semibold text-navy-900 focus:outline-none"
            >
              {DATE_PRESET_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          {datePreset === "custom" && (
            <div className="flex items-center gap-1.5 text-xs">
              <input
                type="month"
                aria-label="Start month"
                value={customStartMonth}
                onChange={(e) => setCustomStartMonth(e.target.value)}
                className="px-2 py-1 border border-slate-200 rounded-lg text-xs"
              />
              <span className="text-slate-400">to</span>
              <input
                type="month"
                aria-label="End month"
                value={customEndMonth}
                onChange={(e) => setCustomEndMonth(e.target.value)}
                className="px-2 py-1 border border-slate-200 rounded-lg text-xs"
              />
            </div>
          )}

          <RefreshButton
            onClick={azureBillingRefresh.refreshNow}
            isRefreshing={loading || azureBillingRefresh.isRefreshing}
            label="Refresh"
            lastUpdatedAt={azureBillingRefresh.lastUpdatedAt}
            nextScheduledAt={azureBillingRefresh.nextScheduledAt}
            autoRefreshEnabled={azureBillingRefresh.autoRefreshEnabled}
            error={azureBillingRefresh.error}
            testId="azure-billing-refresh-btn"
          />

          <button
            type="button"
            data-testid="azure-analyze-ai-btn"
            onClick={handleAnalyzeWithAi}
            disabled={aiLoading || !summary || activeSeries.length === 0}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-navy-900 hover:bg-navy-800 text-white text-xs font-bold shadow-2xs transition disabled:opacity-50"
          >
            <Sparkles className={`w-3.5 h-3.5 ${aiLoading ? "animate-spin" : ""}`} />
            <span>{aiLoading ? "Analyzing..." : "Analyze Spending with AI"}</span>
          </button>

          <button
            type="button"
            data-testid="azure-export-excel-btn"
            onClick={handleExportExcel}
            disabled={!summary || activeSeries.length === 0}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-xs font-semibold text-emerald-800 transition disabled:opacity-50"
          >
            <Download className="w-3.5 h-3.5" />
            <span>Download Excel</span>
          </button>
        </div>
      </div>

      {errorMsg && (
        <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      {loading && !summary && (
        <div className="py-12 text-center text-xs text-slate-500 flex items-center justify-center gap-2">
          <RefreshCw className="w-4 h-4 animate-spin" />
          <span>Loading Azure historical billing...</span>
        </div>
      )}

      {summary && activeSeries.length > 0 && (
        <>
          {/* Primary KPI Grid */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="p-4 rounded-xl bg-navy-900 text-white border border-navy-800">
              <div className="text-[11px] font-bold uppercase tracking-wider text-slate-300">
                Actual Subscription Spend
              </div>
              <div data-testid="azure-kpi-total-actual" className="text-2xl font-black mt-1">
                {fmtUsd(activeTotal, summary.currency)}
              </div>
              <div className="text-[11px] text-slate-300 mt-1">
                {summary.applied_start_month} to {summary.applied_end_month} ({activeSeries.length} mo)
              </div>
            </div>

            <div className="p-4 rounded-xl bg-slate-50 border border-slate-200">
              <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                Average Monthly Spend
              </div>
              <div className="text-2xl font-black text-navy-900 mt-1">
                {fmtUsd(activeAvg, summary.currency)}
              </div>
              <div className="text-[11px] text-slate-500 mt-1 flex items-center gap-1">
                <span>MoM:</span>
                {latestPt?.mom_pct !== null && latestPt?.mom_pct !== undefined ? (
                  <span
                    className={`font-bold inline-flex items-center ${
                      latestPt.mom_pct > 0 ? "text-rose-600" : "text-emerald-600"
                    }`}
                  >
                    {latestPt.mom_pct > 0 ? (
                      <ArrowUpRight className="w-3 h-3" />
                    ) : (
                      <ArrowDownRight className="w-3 h-3" />
                    )}
                    {latestPt.mom_pct > 0 ? "+" : ""}
                    {latestPt.mom_pct}%
                  </span>
                ) : (
                  <span>—</span>
                )}
              </div>
            </div>

            <div className="p-4 rounded-xl bg-slate-50 border border-slate-200">
              <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                Current / Latest Month
              </div>
              <div className="text-2xl font-black text-navy-900 mt-1">
                {fmtUsd(latestPt?.actual_cost, summary.currency)}
              </div>
              <div className="text-[11px] text-slate-500 mt-1">
                {latestPt?.label || "—"} &bull; Prev ({prevPt?.label || "—"}):{" "}
                {fmtUsd(prevPt?.actual_cost, summary.currency)}
              </div>
            </div>

            <div className="p-4 rounded-xl bg-blue-50/60 border border-blue-200">
              <div className="text-[11px] font-bold uppercase tracking-wider text-blue-800">
                Resource-Group Scope (Separate)
              </div>
              <div className="text-2xl font-black text-navy-900 mt-1">
                {fmtUsd(summary.total_actual_cost, summary.currency)}
              </div>
              <div className="text-[11px] text-blue-700 mt-1">
                Never summed with subscription total
              </div>
            </div>
          </div>

          {/* Monthly Trend Chart */}
          <div className="p-4 rounded-xl border border-slate-200 bg-slate-50/50 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <TrendingUp className="w-4 h-4 text-brand-600" />
                <span className="text-xs font-extrabold uppercase tracking-wider text-navy-900">
                  Monthly Subscription Expenditure Trend ({summary.currency})
                </span>
              </div>
              <span className="text-[11px] text-slate-500">
                Actual historical spend (catalog estimates excluded)
              </span>
            </div>

            <div className="flex items-end gap-2 h-44 pt-4 px-2 border-b border-slate-200">
              {activeSeries.map((m) => {
                const heightPct = Math.max(6, Math.round((m.actual_cost / maxCost) * 100));
                return (
                  <div
                    key={m.billing_month}
                    className="flex-1 flex flex-col items-center justify-end h-full"
                    title={`${m.label}: ${fmtUsd(m.actual_cost, m.currency)}`}
                  >
                    <div className="text-[10px] font-bold text-slate-700 mb-1">
                      ${Math.round(m.actual_cost).toLocaleString()}
                    </div>
                    <div
                      style={{ height: `${heightPct}%` }}
                      className="w-full max-w-[44px] rounded-t-lg bg-navy-800 hover:bg-brand-600 transition-all"
                    />
                    <div className="text-[10px] font-semibold text-slate-600 mt-1.5 truncate max-w-full">
                      {m.label.replace(" 20", " '")}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Service-Wise Expenditure & Top Cost-Contributing Services */}
          {summary.provider_service_breakdown && summary.provider_service_breakdown.length > 0 && (
            <div
              data-testid="azure-provider-service-breakdown"
              className="p-4 rounded-xl border border-slate-200 bg-white space-y-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-xs font-extrabold uppercase tracking-wider text-navy-900">
                  Top Cost-Contributing Services (Subscription Scope)
                </div>
                <div className="text-xs font-semibold text-slate-600">
                  Total:{" "}
                  <span className="font-mono font-bold text-navy-900">
                    {fmtUsd(summary.provider_subscription_total, summary.currency)}
                  </span>
                </div>
              </div>
              <div className="overflow-x-auto rounded-lg border border-slate-100">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 font-bold uppercase text-[10px]">
                    <tr>
                      <th className="py-2 px-3">Service Name</th>
                      <th className="py-2 px-3">Service Family</th>
                      <th className="py-2 px-3 text-right">Actual Cost</th>
                      <th className="py-2 px-3 text-right">Share</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {summary.provider_service_breakdown.slice(0, 12).map((s) => (
                      <tr key={`${s.service_family}-${s.service_name}`}>
                        <td className="py-1.5 px-3 font-semibold text-navy-900">{s.service_name}</td>
                        <td className="py-1.5 px-3 text-slate-500">{s.service_family}</td>
                        <td className="py-1.5 px-3 text-right font-mono font-bold">
                          {fmtUsd(s.actual_cost, s.currency)}
                        </td>
                        <td className="py-1.5 px-3 text-right font-mono text-slate-600">{s.share_pct}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Groq AI Output */}
          {(aiResult || aiError) && (
            <div
              data-testid="azure-ai-analysis-panel"
              className="p-5 rounded-2xl border border-indigo-200 bg-indigo-50/30 space-y-4"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Sparkles className="w-4 h-4 text-indigo-600" />
                  <h4 className="text-sm font-extrabold text-navy-900">
                    AI Spending Analysis
                    {aiResult?.applied_start_month && aiResult?.applied_end_month
                      ? ` (${aiResult.applied_start_month} to ${aiResult.applied_end_month})`
                      : ""}
                  </h4>
                  {aiResult?.cache_hit && (
                    <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-indigo-100 text-indigo-800">
                      Cached
                    </span>
                  )}
                </div>
                {aiResult?.groq_usage?.model && (
                  <span className="text-[11px] text-slate-500 font-mono">
                    {aiResult.groq_usage.model} &bull; {aiResult.groq_usage.total_tokens ?? "—"} tokens
                  </span>
                )}
              </div>

              {aiError && (
                <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-900">
                  {aiError}
                </div>
              )}

              {aiResult?.executive_summary && (
                <p className="text-xs text-slate-800 leading-relaxed bg-white p-3.5 rounded-xl border border-indigo-100">
                  {aiResult.executive_summary}
                </p>
              )}

              {aiResult?.findings && aiResult.findings.length > 0 && (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  {aiResult.findings.map((f, idx) => (
                    <div key={idx} className="p-4 rounded-xl bg-white border border-slate-200 space-y-2 text-xs">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold text-navy-900">{f.title}</span>
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-bold uppercase bg-indigo-50 text-indigo-700 border border-indigo-200">
                          {f.priority}
                        </span>
                      </div>
                      <p className="text-slate-700">{f.finding}</p>
                      <div className="text-[11px] text-navy-900">
                        <strong>Recommendation:</strong> {f.recommendation}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
};
