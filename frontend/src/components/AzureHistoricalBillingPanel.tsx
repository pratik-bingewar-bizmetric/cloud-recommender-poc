"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  Calendar,
  CloudDownload,
  Database,
  Download,
  FileSpreadsheet,
  Info,
  RefreshCw,
  Sparkles,
  TrendingUp,
  Upload,
} from "lucide-react";
import { downloadRecommendationsExcel, ExcelRecommendationRow } from "@/lib/excelExport";

const API_BASE =
  typeof window !== "undefined"
    ? process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000"
    : "http://127.0.0.1:8000";

const GUID_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export type AzureDatePreset =
  | "last_3_completed"
  | "last_6_completed"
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

export interface SpendingAnomalyInsight {
  anomaly_id: string;
  billing_month: string;
  severity: "high" | "medium" | "info";
  title: string;
  description: string;
  observed_cost: number;
  baseline_cost: number | null;
  delta_pct: number | null;
}

export interface AzureHistoricalSummary {
  provider: "azure";
  connection_id: string;
  subscription_id: string;
  date_preset: AzureDatePreset;
  applied_start_month: string | null;
  applied_end_month: string | null;
  half_open_start: string | null;
  half_open_end: string | null;
  granularity: string;
  granularity_limitation: string | null;
  data_source: string;
  availability_status: string;
  source_filename: string | null;
  source_checksum: string | null;
  import_timestamp: string | null;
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
    note: string;
  } | null;
  monthly_series: MonthlyBillingPoint[];
  anomalies: SpendingAnomalyInsight[];
  breakdown_coverage: {
    subscription_monthly?: boolean;
    resource_group_breakdown?: boolean;
    service_breakdown?: boolean;
    regional_breakdown?: boolean;
    token_economics?: boolean;
    note?: string;
  };
  sync_state: {
    api_version?: string;
    last_attempt_at?: string | null;
    last_successful_sync_at?: string | null;
    last_status?: string;
    last_http_status?: number | null;
    last_error_message?: string | null;
    retry_after_seconds?: number | null;
  };
  provider_subscription_total?: number | null;
  provider_service_breakdown?: {
    service_family: string;
    service_name: string;
    actual_cost: number;
    currency: string;
    share_pct: number;
  }[];
  record_count: number;
}

export interface AzureAiSpendingFinding {
  title: string;
  priority: "high" | "medium" | "low";
  executive_summary: string;
  finding: string;
  supporting_financial_evidence: string[];
  recommendation: string;
  implementation_steps: string[];
  confidence: "high" | "medium" | "low";
  potential_impact: string;
  missing_evidence: string[];
  is_investigation_opportunity: boolean;
}

export interface AzureAiAnalysisResult {
  status: "READY" | "CACHED" | "APPROVAL_REQUIRED" | "DISABLED" | "NO_DATA";
  connection_id: string;
  subscription_id: string;
  date_preset: AzureDatePreset;
  applied_start_month: string | null;
  applied_end_month: string | null;
  cache_key: string;
  cache_hit: boolean;
  generated_at: string;
  executive_summary: string;
  findings: AzureAiSpendingFinding[];
  groq_usage: {
    model?: string;
    total_tokens?: number;
    latency_ms?: number;
  };
  message?: string | null;
}

interface Props {
  connectionId?: string;
  scopeId?: string;
  scopeName?: string;
}

const DATE_PRESET_OPTIONS: { value: AzureDatePreset; label: string }[] = [
  { value: "last_3_completed", label: "Last 3 Completed Months" },
  { value: "last_6_completed", label: "Last 6 Completed Months" },
  { value: "current_month", label: "Current Month" },
  { value: "previous_month", label: "Previous Month" },
  { value: "ytd", label: "Year to Date" },
  { value: "all", label: "All Historical Data" },
  { value: "custom", label: "Custom Month Range" },
];

function fmtUsd(val: number | null | undefined, currency = "USD"): string {
  if (val === null || val === undefined || Number.isNaN(val)) return "No data";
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
  const effectiveConnId = connectionId || "default-azure";
  const effectiveSubId =
    scopeId && GUID_RE.test(scopeId.trim())
      ? scopeId.trim()
      : "9636348b-8445-4441-94d2-f6191f131721";

  const [datePreset, setDatePreset] = useState<AzureDatePreset>("last_3_completed");
  const [customStartMonth, setCustomStartMonth] = useState("2026-06");
  const [customEndMonth, setCustomEndMonth] = useState("2026-11");

  const [summary, setSummary] = useState<AzureHistoricalSummary | null>(null);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [syncing, setSyncing] = useState(false);
  const [syncNotice, setSyncNotice] = useState<string | null>(null);

  const [importing, setImporting] = useState(false);
  const [importNotice, setImportNotice] = useState<string | null>(null);

  const [aiLoading, setAiLoading] = useState(false);
  const [aiResult, setAiResult] = useState<AzureAiAnalysisResult | null>(null);
  const [aiError, setAiError] = useState<string | null>(null);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const seqRef = useRef(0);

  const fetchSummary = useCallback(async () => {
    if (abortRef.current) abortRef.current.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    const seq = ++seqRef.current;

    setLoading(true);
    setErrorMsg(null);
    // Clear stale AI recommendations when date filter or scope changes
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
        { signal: ctrl.signal }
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

  const handleSyncLive = async () => {
    setSyncing(true);
    setSyncNotice(null);
    try {
      const res = await fetch(
        `${API_BASE}/api/v1/azure/connections/${encodeURIComponent(effectiveConnId)}/subscriptions/${encodeURIComponent(effectiveSubId)}/billing/sync`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            from_date: "2026-01-01",
            to_date: "2026-11-30",
            granularity: "Monthly",
          }),
        }
      );
      const data = await res.json();
      if (data.synced) {
        setSyncNotice(
          `Latest Provider API Sync (2026-06-01) succeeded: ${data.upserted_months ?? 0} month(s) reconciled.`
        );
        await fetchSummary();
      } else {
        setSyncNotice(
          `Live API Sync (${data.api_version || "2026-06-01"}) returned ${data.status || "error"}${data.http_status ? ` (HTTP ${data.http_status})` : ""}: ${data.error_message || "Unavailable"}. Historical snapshot retained.`
        );
        await fetchSummary();
      }
    } catch (err) {
      setSyncNotice(`Sync failed: ${(err as Error).message}. Historical snapshot retained.`);
    } finally {
      setSyncing(false);
    }
  };

  const handleCsvUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setImporting(true);
    setImportNotice(null);
    try {
      const text = await file.text();
      const res = await fetch(
        `${API_BASE}/api/v1/azure/connections/${encodeURIComponent(effectiveConnId)}/subscriptions/${encodeURIComponent(effectiveSubId)}/billing/import-csv?filename=${encodeURIComponent(file.name)}`,
        {
          method: "POST",
          headers: { "Content-Type": "text/plain" },
          body: text,
        }
      );
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data?.detail?.message || `Import failed (HTTP ${res.status})`);
      }
      setImportNotice(
        `Imported ${data.imported_count ?? 0} record(s), skipped ${data.duplicate_skipped_count ?? 0} duplicate(s) from ${file.name}.`
      );
      await fetchSummary();
    } catch (err) {
      setImportNotice(`CSV import error: ${(err as Error).message}`);
    } finally {
      setImporting(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const handleAnalyzeWithAi = async () => {
    setAiLoading(true);
    setAiError(null);
    try {
      const res = await fetch(
        `${API_BASE}/api/v1/azure/connections/${encodeURIComponent(effectiveConnId)}/subscriptions/${encodeURIComponent(effectiveSubId)}/billing/analyze-ai`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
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
        throw new Error(`HTTP ${res.status} during Groq AI analysis`);
      }
      setAiResult(data);
      if (data.status === "DISABLED" || data.status === "NO_DATA") {
        setAiError(data.message || "AI analysis unavailable.");
      }
    } catch (err) {
      setAiError((err as Error).message || "Failed to run Groq AI spending analysis.");
    } finally {
      setAiLoading(false);
    }
  };

  const handleExportExcel = () => {
    if (!summary) return;
    const rows: ExcelRecommendationRow[] = [];
    if (aiResult && aiResult.findings.length > 0) {
      for (const f of aiResult.findings) {
        rows.push({
          provider: "Azure",
          scope: `${scopeName || effectiveSubId} (${summary.applied_start_month || ""} to ${summary.applied_end_month || ""})`,
          resource_identity: `Subscription ${effectiveSubId}`,
          category: f.is_investigation_opportunity ? "Investigation Opportunity" : "Cost Optimization",
          priority: f.priority,
          confidence: f.confidence,
          current_configuration: `Subscription monthly aggregate (${summary.data_source})`,
          observed_evidence: f.supporting_financial_evidence.join("; "),
          recommended_changes: `${f.title}: ${f.recommendation}`,
          estimated_savings: null,
          currency: summary.currency,
          savings_assumptions: f.potential_impact,
          risks: `Missing evidence: ${f.missing_evidence.join("; ")}`,
          implementation_steps: f.implementation_steps.join(" | "),
          data_source: summary.data_source,
          recommendation_timestamp: aiResult.generated_at,
          availability_status: summary.availability_status,
        });
      }
    } else {
      for (const m of summary.monthly_series) {
        rows.push({
          provider: "Azure",
          scope: effectiveSubId,
          resource_identity: `${m.label} (${m.billing_month})`,
          category: m.is_partial_period ? "Partial Period Spend" : "Monthly Actual Spend",
          priority: "medium",
          confidence: "high",
          current_configuration: `${summary.granularity || "Monthly"} subscription total`,
          observed_evidence: `${fmtUsd(m.actual_cost, m.currency)}${m.mom_pct !== null ? ` (MoM ${m.mom_pct > 0 ? "+" : ""}${m.mom_pct}%)` : ""}`,
          recommended_changes: "Review workload drivers for selected month",
          estimated_savings: null,
          currency: m.currency,
          savings_assumptions: "Subscription-level CSV only; resource/service breakdown requires API sync",
          risks: m.is_partial_period ? "Partial billing month" : "None",
          implementation_steps: "Sync Cost Management API 2026-06-01 with ServiceName/ResourceId grouping",
          data_source: m.data_source,
          recommendation_timestamp: summary.import_timestamp || new Date().toISOString(),
          availability_status: summary.availability_status,
        });
      }
    }
    downloadRecommendationsExcel(
      rows,
      `azure-billing-${effectiveSubId.slice(0, 8)}-${datePreset}.xls`,
      "Azure FinOps"
    );
  };

  const maxCost = summary?.monthly_series.length
    ? Math.max(...summary.monthly_series.map((m) => m.actual_cost), 1)
    : 1;

  return (
    <div
      data-testid="azure-historical-billing-panel"
      className="bg-white rounded-2xl border border-slate-200 shadow-2xs p-6 space-y-6"
    >
      {/* Header & Controls */}
      <div className="flex flex-col xl:flex-row xl:items-center justify-between gap-4 border-b border-slate-100 pb-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-lg font-extrabold text-navy-900">
              Azure Subscription Billing &amp; FinOps Intelligence
            </h3>
            <span
              data-testid="azure-data-source-badge"
              className="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-blue-50 text-blue-700 border border-blue-200"
            >
              {summary?.data_source || "Historical CSV Snapshot"}
            </span>
            {summary?.sync_state?.api_version && (
              <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-slate-100 text-slate-600 border border-slate-200">
                Cost Management API {summary.sync_state.api_version}
              </span>
            )}
          </div>
          <p className="text-xs text-slate-500 mt-1">
            Subscription: <span className="font-mono font-semibold text-slate-700">{effectiveSubId}</span>
            {summary?.source_filename && (
              <>
                {" "}
                &bull; Source: <span className="font-medium text-slate-700">{summary.source_filename}</span>
              </>
            )}
            {summary?.import_timestamp && (
              <>
                {" "}
                &bull; Imported:{" "}
                <span className="font-medium text-slate-700">
                  {new Date(summary.import_timestamp).toLocaleString()}
                </span>
              </>
            )}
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

          <input
            ref={fileInputRef}
            type="file"
            accept=".csv,text/csv"
            className="hidden"
            onChange={handleCsvUpload}
          />
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            disabled={importing}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 transition disabled:opacity-50"
          >
            <Upload className="w-3.5 h-3.5" />
            <span>{importing ? "Importing..." : "Import CSV"}</span>
          </button>

          <button
            type="button"
            data-testid="azure-sync-billing-btn"
            onClick={handleSyncLive}
            disabled={syncing}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-blue-200 bg-blue-50 hover:bg-blue-100 text-xs font-semibold text-blue-800 transition disabled:opacity-50"
          >
            <CloudDownload className={`w-3.5 h-3.5 ${syncing ? "animate-pulse" : ""}`} />
            <span>{syncing ? "Syncing..." : "Sync Billing Data"}</span>
          </button>

          <button
            type="button"
            data-testid="azure-analyze-ai-btn"
            onClick={handleAnalyzeWithAi}
            disabled={aiLoading || !summary || summary.record_count === 0}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-navy-900 hover:bg-navy-800 text-white text-xs font-bold shadow-2xs transition disabled:opacity-50"
          >
            <Sparkles className={`w-3.5 h-3.5 ${aiLoading ? "animate-spin" : ""}`} />
            <span>{aiLoading ? "Analyzing..." : "Analyze Spending with AI"}</span>
          </button>

          <button
            type="button"
            data-testid="azure-export-excel-btn"
            onClick={handleExportExcel}
            disabled={!summary || summary.record_count === 0}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-xs font-semibold text-emerald-800 transition disabled:opacity-50"
          >
            <Download className="w-3.5 h-3.5" />
            <span>Download Excel</span>
          </button>
        </div>
      </div>

      {/* Notices */}
      {errorMsg && (
        <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}
      {importNotice && (
        <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 flex items-center gap-2">
          <FileSpreadsheet className="w-4 h-4 shrink-0" />
          <span>{importNotice}</span>
        </div>
      )}
      {syncNotice && (
        <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-900 flex items-center gap-2">
          <Info className="w-4 h-4 shrink-0" />
          <span>{syncNotice}</span>
        </div>
      )}

      {loading && !summary && (
        <div className="py-12 text-center text-xs text-slate-500 flex items-center justify-center gap-2">
          <RefreshCw className="w-4 h-4 animate-spin" />
          <span>Loading Azure historical billing...</span>
        </div>
      )}

      {summary && summary.record_count === 0 && (
        <div className="p-8 rounded-xl bg-slate-50 border border-dashed border-slate-300 text-center space-y-2">
          <Database className="w-6 h-6 text-slate-400 mx-auto" />
          <p className="text-sm font-bold text-slate-700">No Azure Billing Records Imported Yet</p>
          <p className="text-xs text-slate-500 max-w-lg mx-auto">
            Upload your Azure subscription <code>cost-analysis.csv</code> export using &ldquo;Import CSV&rdquo; or run &ldquo;Sync Billing Data&rdquo; via Cost Management API <code>2026-06-01</code>.
          </p>
        </div>
      )}

      {summary && summary.record_count > 0 && (
        <>
          {/* Primary KPI Grid */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <div className="p-4 rounded-xl bg-slate-50 border border-slate-200">
              <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                Total Actual Expenditure
              </div>
              <div
                data-testid="azure-kpi-total-actual"
                className="text-2xl font-black text-navy-900 mt-1"
              >
                {fmtUsd(summary.total_actual_cost, summary.currency)}
              </div>
              <div className="text-[11px] text-slate-500 mt-1">
                {summary.applied_start_month} to {summary.applied_end_month} ({summary.record_count} mo)
              </div>
            </div>

            <div className="p-4 rounded-xl bg-slate-50 border border-slate-200">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                  Latest Period in Range
                </span>
                {summary.current_month_is_partial && (
                  <span className="px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 text-[10px] font-bold">
                    Partial
                  </span>
                )}
              </div>
              <div className="text-2xl font-black text-navy-900 mt-1">
                {fmtUsd(summary.current_month_cost, summary.currency)}
              </div>
              <div className="text-[11px] text-slate-500 mt-1">
                {summary.current_month_label || "—"} &bull; Prev: {fmtUsd(summary.previous_month_cost, summary.currency)}
              </div>
            </div>

            <div className="p-4 rounded-xl bg-slate-50 border border-slate-200">
              <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                Avg Completed Monthly
              </div>
              <div className="text-2xl font-black text-navy-900 mt-1">
                {fmtUsd(summary.average_completed_monthly_cost, summary.currency)}
              </div>
              <div className="text-[11px] text-slate-500 mt-1 flex items-center gap-1">
                <span>MoM:</span>
                {summary.mom_change_pct !== null ? (
                  <span
                    className={`font-bold inline-flex items-center ${
                      summary.mom_change_pct > 0 ? "text-rose-600" : "text-emerald-600"
                    }`}
                  >
                    {summary.mom_change_pct > 0 ? (
                      <ArrowUpRight className="w-3 h-3" />
                    ) : (
                      <ArrowDownRight className="w-3 h-3" />
                    )}
                    {summary.mom_change_pct > 0 ? "+" : ""}
                    {summary.mom_change_pct}%
                  </span>
                ) : (
                  <span>—</span>
                )}
              </div>
            </div>

            <div className="p-4 rounded-xl bg-amber-50/60 border border-amber-200">
              <div className="text-[11px] font-bold uppercase tracking-wider text-amber-800">
                Separate Forecast Field
              </div>
              <div
                data-testid="azure-kpi-forecast"
                className="text-2xl font-black text-amber-950 mt-1"
              >
                {summary.forecast_metric
                  ? fmtUsd(summary.forecast_metric.amount, summary.forecast_metric.currency)
                  : "Not present"}
              </div>
              <div className="text-[11px] text-amber-800 mt-1">
                {summary.forecast_metric
                  ? `Dated ${summary.forecast_metric.date} (excluded from actuals)`
                  : "No separate forecast record"}
              </div>
            </div>
          </div>

          {/* High / Low / Potential Savings / Coverage Strip */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
            <div className="p-3 rounded-xl border border-slate-200 bg-white flex items-center justify-between">
              <span className="text-slate-500 font-semibold">Highest Month</span>
              <span className="font-bold text-navy-900">
                {summary.highest_month
                  ? `${summary.highest_month.label}: ${fmtUsd(summary.highest_month.actual_cost, summary.currency)}`
                  : "—"}
              </span>
            </div>
            <div className="p-3 rounded-xl border border-slate-200 bg-white flex items-center justify-between">
              <span className="text-slate-500 font-semibold">Lowest Month</span>
              <span className="font-bold text-navy-900">
                {summary.lowest_month
                  ? `${summary.lowest_month.label}: ${fmtUsd(summary.lowest_month.actual_cost, summary.currency)}`
                  : "—"}
              </span>
            </div>
            <div className="p-3 rounded-xl border border-slate-200 bg-white flex items-center justify-between">
              <span className="text-slate-500 font-semibold">Potential Savings</span>
              <span className="font-semibold text-slate-600">
                Requires resource-level API &amp; utilization data
              </span>
            </div>
          </div>

          {/* Monthly Trend Chart */}
          <div className="p-4 rounded-xl border border-slate-200 bg-slate-50/50 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <TrendingUp className="w-4 h-4 text-brand-600" />
                <span className="text-xs font-extrabold uppercase tracking-wider text-navy-900">
                  Monthly Actual Expenditure Trend ({summary.currency})
                </span>
              </div>
              <span className="text-[11px] text-slate-500">
                Actual historical subscription totals (catalog estimates &amp; forecast excluded)
              </span>
            </div>

            <div className="flex items-end gap-2 h-44 pt-4 px-2 border-b border-slate-200">
              {summary.monthly_series.map((m) => {
                const heightPct = Math.max(6, Math.round((m.actual_cost / maxCost) * 100));
                return (
                  <div
                    key={m.billing_month}
                    className="flex-1 flex flex-col items-center justify-end h-full group"
                    title={`${m.label}: ${fmtUsd(m.actual_cost, m.currency)}${m.is_partial_period ? " (Partial)" : ""}`}
                  >
                    <div className="text-[10px] font-bold text-slate-700 mb-1 opacity-90">
                      ${Math.round(m.actual_cost).toLocaleString()}
                    </div>
                    <div
                      style={{ height: `${heightPct}%` }}
                      className={`w-full max-w-[44px] rounded-t-lg transition-all ${
                        m.is_partial_period
                          ? "bg-amber-400 border border-amber-500"
                          : "bg-navy-800 hover:bg-brand-600"
                      }`}
                    />
                    <div className="text-[10px] font-semibold text-slate-600 mt-1.5 truncate max-w-full">
                      {m.label.replace(" 20", " '")}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Chronological Cost Table & Anomaly Insights */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
            <div className="lg:col-span-2 overflow-x-auto rounded-xl border border-slate-200">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 font-bold uppercase text-[10px]">
                  <tr>
                    <th className="py-2.5 px-3">Month</th>
                    <th className="py-2.5 px-3 text-right">Actual Cost</th>
                    <th className="py-2.5 px-3 text-right">MoM Change</th>
                    <th className="py-2.5 px-3">Status</th>
                    <th className="py-2.5 px-3">Source</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {summary.monthly_series.map((m) => (
                    <tr key={m.billing_month} className="hover:bg-slate-50/70">
                      <td className="py-2 px-3 font-semibold text-navy-900">{m.label}</td>
                      <td className="py-2 px-3 text-right font-mono font-bold text-navy-900">
                        {fmtUsd(m.actual_cost, m.currency)}
                      </td>
                      <td className="py-2 px-3 text-right font-mono">
                        {m.mom_pct !== null ? (
                          <span
                            className={
                              m.mom_pct > 0 ? "text-rose-600 font-semibold" : "text-emerald-600 font-semibold"
                            }
                          >
                            {m.mom_pct > 0 ? "+" : ""}
                            {m.mom_pct}%
                          </span>
                        ) : (
                          <span className="text-slate-400">—</span>
                        )}
                      </td>
                      <td className="py-2 px-3">
                        <span
                          className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                            m.is_partial_period
                              ? "bg-amber-100 text-amber-800"
                              : "bg-emerald-50 text-emerald-700"
                          }`}
                        >
                          {m.is_partial_period ? "Partial" : "Completed"}
                        </span>
                      </td>
                      <td className="py-2 px-3 text-slate-500">{m.data_source}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="space-y-3">
              <div className="text-xs font-extrabold uppercase tracking-wider text-navy-900">
                Spending Anomaly Insights
              </div>
              {summary.anomalies.length === 0 ? (
                <div className="p-4 rounded-xl border border-slate-200 text-xs text-slate-500">
                  No sharp anomalies detected in the selected date range.
                </div>
              ) : (
                <div className="space-y-2.5">
                  {summary.anomalies.map((a) => (
                    <div
                      key={a.anomaly_id}
                      className={`p-3 rounded-xl border text-xs ${
                        a.severity === "high"
                          ? "bg-rose-50/60 border-rose-200 text-rose-950"
                          : a.severity === "medium"
                          ? "bg-amber-50/60 border-amber-200 text-amber-950"
                          : "bg-blue-50/60 border-blue-200 text-blue-950"
                      }`}
                    >
                      <div className="font-bold">{a.title}</div>
                      <p className="text-[11px] mt-1 opacity-90">{a.description}</p>
                    </div>
                  ))}
                </div>
              )}

              {/* Breakdown & Token Economics Boundary Notice */}
              <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-[11px] text-slate-600 space-y-1">
                <div className="font-bold text-slate-800">Data Coverage &amp; Boundaries</div>
                <p>
                  {summary.breakdown_coverage?.note ||
                    "Resource-wise, service-wise, and regional breakdowns require Cost Management Query API (2026-06-01) dimension access. Token Economics is tracked separately and never derived from subscription spend."}
                </p>
              </div>
            </div>
          </div>

          {summary.provider_service_breakdown && summary.provider_service_breakdown.length > 0 && (
            <div
              data-testid="azure-provider-service-breakdown"
              className="p-4 rounded-xl border border-slate-200 bg-white space-y-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-xs font-extrabold uppercase tracking-wider text-navy-900">
                  Subscription Service Breakdown (Historical Provider Billing)
                </div>
                <div className="text-xs font-semibold text-slate-600">
                  Scope: Subscription Total{" "}
                  <span className="font-mono font-bold text-navy-900">
                    {fmtUsd(summary.provider_subscription_total, summary.currency)}
                  </span>{" "}
                  (kept separate from Resource Group expenditure)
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

          {/* Groq AI Cost Intelligence Output */}
          {(aiResult || aiError) && (
            <div
              data-testid="azure-ai-analysis-panel"
              className="p-5 rounded-2xl border border-indigo-200 bg-indigo-50/30 space-y-4"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Sparkles className="w-4 h-4 text-indigo-600" />
                  <h4 className="text-sm font-extrabold text-navy-900">
                    Groq AI Cost Intelligence ({aiResult?.applied_start_month} to {aiResult?.applied_end_month})
                  </h4>
                  {aiResult?.cache_hit && (
                    <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-indigo-100 text-indigo-800">
                      Cached
                    </span>
                  )}
                </div>
                {aiResult?.groq_usage?.model && (
                  <span className="text-[11px] text-slate-500 font-mono">
                    Model: {aiResult.groq_usage.model} &bull; Tokens: {aiResult.groq_usage.total_tokens ?? "—"}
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
                    <div
                      key={idx}
                      className="p-4 rounded-xl bg-white border border-slate-200 space-y-2 text-xs"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold text-navy-900">{f.title}</span>
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-bold uppercase bg-indigo-50 text-indigo-700 border border-indigo-200">
                          {f.priority} &bull; {f.confidence} conf
                        </span>
                      </div>
                      <p className="text-slate-700">{f.finding}</p>
                      <div className="text-[11px] text-slate-600">
                        <strong>Evidence:</strong> {f.supporting_financial_evidence.join("; ")}
                      </div>
                      <div className="text-[11px] text-navy-900">
                        <strong>Recommendation:</strong> {f.recommendation}
                      </div>
                      <div className="text-[11px] text-amber-800 bg-amber-50/60 p-2 rounded-lg">
                        <strong>Missing Evidence:</strong> {f.missing_evidence.join("; ")}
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
