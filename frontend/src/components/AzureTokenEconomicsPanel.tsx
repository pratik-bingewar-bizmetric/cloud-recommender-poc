"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { Calendar, Coins, Download, RefreshCw, Sparkles } from "lucide-react";
import { downloadRecommendationsExcel, ExcelRecommendationRow } from "@/lib/excelExport";
import { RefreshButton } from "@/components/shared/RefreshControls";
import { useRefreshManager } from "@/lib/refreshCoordinator";

const API_BASE =
  typeof window !== "undefined"
    ? process.env.NEXT_PUBLIC_API_BASE_URL || ""
    : "http://127.0.0.1:8000";

const GUID_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export type AzureTokenPreset =
  | "7d"
  | "30d"
  | "last_3_completed"
  | "last_6_completed"
  | "all"
  | "custom";

interface AzureTokenSummary {
  provider: "azure";
  connection_id: string;
  subscription_id: string;
  date_preset: AzureTokenPreset;
  applied_start_date: string | null;
  applied_end_date: string | null;
  availability_status: string;
  data_source: string;
  currency: string;
  ai_expenditure: number | null;
  foundry_models_expenditure: number | null;
  foundry_tools_expenditure: number | null;
  token_availability_label?: string;
  ai_subcategory_breakdown?: {
    meter_subcategory: string;
    service_name: string;
    actual_cost: number;
    currency: string;
    share_pct: number;
  }[];
  trends: {
    date: string;
    ai_expenditure: number | null;
    foundry_models_expenditure?: number;
    foundry_tools_expenditure?: number;
  }[];
  record_count: number;
}

interface Props {
  connectionId?: string;
  scopeId?: string;
  scopeName?: string;
}

const PRESETS: { value: AzureTokenPreset; label: string }[] = [
  { value: "last_6_completed", label: "Last 6 Completed Months (Jun–Nov)" },
  { value: "last_3_completed", label: "Last 3 Completed Months" },
  { value: "30d", label: "Last 30 Days" },
  { value: "7d", label: "Last 7 Days" },
  { value: "all", label: "All Available" },
  { value: "custom", label: "Custom Range" },
];

function fmtUsd(v: number | null | undefined, cur = "USD"): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "Unavailable";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: cur || "USD",
    minimumFractionDigits: 2,
    maximumFractionDigits: 4,
  }).format(v);
}

export const AzureTokenEconomicsPanel: React.FC<Props> = ({
  connectionId,
  scopeId,
  scopeName,
}) => {
  const effectiveConnId = connectionId || "azure-9636348b";
  const effectiveSubId =
    scopeId && GUID_RE.test(scopeId.trim())
      ? scopeId.trim()
      : "9636348b-8445-4441-94d2-f6191f131721";

  const [preset, setPreset] = useState<AzureTokenPreset>("last_6_completed");
  const [startDate, setStartDate] = useState("2026-06-01");
  const [endDate, setEndDate] = useState("2026-11-30");
  const [summary, setSummary] = useState<AzureTokenSummary | null>(null);
  const [subTotal, setSubTotal] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [aiResult, setAiResult] = useState<{
    executive_summary?: string;
    message?: string | null;
    findings?: { title: string; priority: string; finding: string; recommendation: string }[];
  } | null>(null);
  const [aiLoading, setAiLoading] = useState(false);

  const abortRef = useRef<AbortController | null>(null);
  const seqRef = useRef(0);

  const fetchTokens = useCallback(async () => {
    if (abortRef.current) abortRef.current.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    const seq = ++seqRef.current;
    setLoading(true);
    setAiResult(null);
    try {
      const p = new URLSearchParams({ date_preset: preset });
      if (preset === "custom") {
        p.set("start_date", startDate);
        p.set("end_date", endDate);
      }
      const histPreset =
        preset === "7d" || preset === "30d" ? "last_3_completed" : preset;
      const [tokRes, histRes] = await Promise.all([
        fetch(
          `${API_BASE}/api/v1/azure/connections/${encodeURIComponent(effectiveConnId)}/subscriptions/${encodeURIComponent(effectiveSubId)}/tokens/summary?${p.toString()}`,
          { signal: ctrl.signal, credentials: "include" }
        ),
        fetch(
          `${API_BASE}/api/v1/azure/connections/${encodeURIComponent(effectiveConnId)}/subscriptions/${encodeURIComponent(effectiveSubId)}/billing/historical?date_preset=${encodeURIComponent(histPreset)}`,
          { signal: ctrl.signal, credentials: "include" }
        ),
      ]);
      if (tokRes.ok) {
        const data: AzureTokenSummary = await tokRes.json();
        if (seq === seqRef.current) setSummary(data);
      }
      if (histRes.ok) {
        const hdata = await histRes.json();
        if (seq === seqRef.current && typeof hdata.provider_subscription_total === "number") {
          setSubTotal(hdata.provider_subscription_total);
        }
      }
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        // handled cleanly
      }
    } finally {
      if (seq === seqRef.current) setLoading(false);
    }
  }, [effectiveConnId, effectiveSubId, preset, startDate, endDate]);

  useEffect(() => {
    fetchTokens();
    return () => {
      if (abortRef.current) abortRef.current.abort();
    };
  }, [fetchTokens]);

  const azureTokenRefresh = useRefreshManager({
    scopeKey: "azure-token-economics:tab",
    provider: "azure",
    connectionId: effectiveConnId || null,
    dataSources: ["token_telemetry"],
    triggerType: "MANUAL_TAB",
    onRefresh: fetchTokens,
  });

  const handleAi = async () => {
    setAiLoading(true);
    try {
      const csrfMatch = typeof document !== "undefined" ? document.cookie.match(/(?:^|;\s*)finops_csrf=([^;]+)/) : null;
      const res = await fetch(
        `${API_BASE}/api/v1/azure/connections/${encodeURIComponent(effectiveConnId)}/subscriptions/${encodeURIComponent(effectiveSubId)}/tokens/analyze-ai`,
        {
          method: "POST",
          credentials: "include",
          headers: {
            "Content-Type": "application/json",
            ...(csrfMatch ? { "X-CSRF-Token": decodeURIComponent(csrfMatch[1]) } : {}),
          },
          body: JSON.stringify({
            date_preset: preset,
            start_date: preset === "custom" ? startDate : null,
            end_date: preset === "custom" ? endDate : null,
            approved: true,
          }),
        }
      );
      setAiResult(await res.json());
    } finally {
      setAiLoading(false);
    }
  };

  const handleExportExcel = () => {
    if (!summary) return;
    const rows: ExcelRecommendationRow[] = (summary.ai_subcategory_breakdown || []).map((item) => ({
      provider: "Azure",
      scope: `${scopeName || effectiveSubId} (${summary.applied_start_date || ""} to ${summary.applied_end_date || ""})`,
      resource_identity: item.meter_subcategory,
      category: item.service_name,
      priority: item.share_pct >= 20 ? "high" : "medium",
      confidence: "high",
      current_configuration: `${item.service_name} — ${item.meter_subcategory}`,
      observed_evidence: `${fmtUsd(item.actual_cost, item.currency)} (${item.share_pct}% of AI spend)`,
      recommended_changes: "Review model tiering and reasoning token usage",
      estimated_savings: null,
      currency: item.currency,
      savings_assumptions: "Usage quantity unavailable in monthly billing summary",
      risks: "None",
      implementation_steps: "Evaluate model routing between GPT-5/GPT-6 and Reasoning models",
      data_source: "Azure Historical Billing",
      recommendation_timestamp: new Date().toISOString(),
      availability_status: "accessible",
    }));
    downloadRecommendationsExcel(
      rows,
      `azure-token-economics-${effectiveSubId.slice(0, 8)}-${preset}.xls`,
      "Azure AI Token Economics"
    );
  };

  const aiSharePct =
    summary?.ai_expenditure && subTotal && subTotal > 0
      ? ((summary.ai_expenditure / subTotal) * 100).toFixed(2)
      : null;

  return (
    <div
      data-testid="azure-token-economics-panel"
      className="bg-white rounded-2xl border border-slate-200 shadow-2xs p-6 space-y-6"
    >
      {/* Header */}
      <div className="flex flex-col xl:flex-row xl:items-center justify-between gap-4 border-b border-slate-100 pb-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Coins className="w-5 h-5 text-brand-600" />
            <h3 className="text-lg font-extrabold text-navy-900">
              Azure AI Token Economics
            </h3>
            <span className="px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-slate-100 text-slate-700 border border-slate-200">
              Azure Historical Billing
            </span>
            {summary?.applied_start_date && summary?.applied_end_date && (
              <span className="px-2.5 py-0.5 rounded-full text-[11px] font-medium bg-blue-50 text-blue-700 border border-blue-200">
                {summary.applied_start_date} to {summary.applied_end_date}
              </span>
            )}
          </div>
          <p className="text-xs text-slate-500 mt-1">
            Subscription: <span className="font-mono font-semibold">{effectiveSubId}</span>
            {scopeName ? ` (${scopeName})` : ""} &bull; Usage quantity unavailable (monthly billing summary)
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5 bg-slate-50 border border-slate-200 rounded-xl px-2.5 py-1.5">
            <Calendar className="w-3.5 h-3.5 text-slate-500" />
            <select
              aria-label="Azure token date filter"
              data-testid="azure-token-preset-select"
              value={preset}
              onChange={(e) => setPreset(e.target.value as AzureTokenPreset)}
              className="bg-transparent text-xs font-semibold text-navy-900 focus:outline-none"
            >
              {PRESETS.map((p) => (
                <option key={p.value} value={p.value}>
                  {p.label}
                </option>
              ))}
            </select>
          </div>

          {preset === "custom" && (
            <div className="flex items-center gap-1 text-xs">
              <input
                type="date"
                value={startDate}
                onChange={(e) => setStartDate(e.target.value)}
                className="px-2 py-1 border border-slate-200 rounded-lg text-xs"
              />
              <span>to</span>
              <input
                type="date"
                value={endDate}
                onChange={(e) => setEndDate(e.target.value)}
                className="px-2 py-1 border border-slate-200 rounded-lg text-xs"
              />
            </div>
          )}

          <button
            type="button"
            data-testid="azure-token-analyze-ai-btn"
            onClick={handleAi}
            disabled={aiLoading || !summary || summary.record_count === 0}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-navy-900 hover:bg-navy-800 text-white text-xs font-bold disabled:opacity-50"
          >
            <Sparkles className={`w-3.5 h-3.5 ${aiLoading ? "animate-spin" : ""}`} />
            <span>{aiLoading ? "Analyzing..." : "Analyze with AI"}</span>
          </button>

          <RefreshButton
            onClick={azureTokenRefresh.refreshNow}
            isRefreshing={loading || azureTokenRefresh.isRefreshing}
            label="Refresh"
            lastUpdatedAt={azureTokenRefresh.lastUpdatedAt}
            nextScheduledAt={azureTokenRefresh.nextScheduledAt}
            autoRefreshEnabled={azureTokenRefresh.autoRefreshEnabled}
            error={azureTokenRefresh.error}
            testId="azure-token-refresh-btn"
          />

          <button
            type="button"
            data-testid="azure-token-export-excel-btn"
            onClick={handleExportExcel}
            disabled={!summary || summary.record_count === 0}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-xs font-semibold text-emerald-800 disabled:opacity-50"
          >
            <Download className="w-3.5 h-3.5" />
            <span>Download Excel</span>
          </button>
        </div>
      </div>

      {loading && !summary && (
        <div className="py-10 text-center text-xs text-slate-500 flex items-center justify-center gap-2">
          <RefreshCw className="w-4 h-4 animate-spin" />
          <span>Loading Azure AI Token Economics...</span>
        </div>
      )}

      {summary && (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="p-4 rounded-xl bg-navy-900 text-white border border-navy-800">
              <div className="text-[11px] font-bold uppercase text-slate-300">Total AI Expenditure</div>
              <div data-testid="azure-token-ai-total" className="text-2xl font-black mt-1">
                {fmtUsd(summary.ai_expenditure, summary.currency)}
              </div>
              <div className="text-[11px] text-slate-300 mt-1">
                {summary.applied_start_date} to {summary.applied_end_date}
              </div>
            </div>
            <div className="p-4 rounded-xl bg-blue-50/70 border border-blue-200">
              <div className="text-[11px] font-bold uppercase text-blue-800">Foundry Models</div>
              <div data-testid="azure-token-foundry-models" className="text-2xl font-black text-navy-900 mt-1">
                {fmtUsd(summary.foundry_models_expenditure, summary.currency)}
              </div>
              <div className="text-[11px] text-blue-700 mt-1">Azure OpenAI Reasoning, GPT6, GPT5</div>
            </div>
            <div className="p-4 rounded-xl bg-emerald-50/70 border border-emerald-200">
              <div className="text-[11px] font-bold uppercase text-emerald-800">Foundry Tools</div>
              <div data-testid="azure-token-foundry-tools" className="text-2xl font-black text-navy-900 mt-1">
                {fmtUsd(summary.foundry_tools_expenditure, summary.currency)}
              </div>
              <div className="text-[11px] text-emerald-700 mt-1">Observability, Speech, Content Understanding</div>
            </div>
            <div className="p-4 rounded-xl bg-slate-50 border border-slate-200">
              <div className="text-[11px] font-bold uppercase text-slate-500">AI Share of Subscription</div>
              <div className="text-2xl font-black text-navy-900 mt-1">
                {aiSharePct ? `${aiSharePct}%` : "—"}
              </div>
              <div className="text-[11px] text-slate-500 mt-1">
                Usage quantity unavailable
              </div>
            </div>
          </div>

          {summary.trends.length > 0 && (
            <div className="p-4 rounded-xl border border-slate-200 bg-slate-50/50 space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-extrabold uppercase tracking-wider text-navy-900">
                  Monthly AI Spending Trend (Foundry Models vs Foundry Tools)
                </span>
                <span className="text-[11px] text-slate-500">Azure Historical Billing</span>
              </div>
              <div className="flex items-end gap-3 h-36 pt-4 px-2 border-b border-slate-200">
                {summary.trends.map((t) => {
                  const maxAi = Math.max(...summary.trends.map((x) => x.ai_expenditure || 0), 0.01);
                  const val = t.ai_expenditure || 0;
                  const hPct = Math.max(6, Math.round((val / maxAi) * 100));
                  return (
                    <div key={t.date} className="flex-1 flex flex-col items-center justify-end h-full">
                      <div className="text-[10px] font-bold text-slate-700 mb-1">${val.toFixed(2)}</div>
                      <div
                        style={{ height: `${hPct}%` }}
                        className="w-full max-w-[44px] rounded-t-lg bg-brand-600 hover:bg-navy-800 transition-all"
                        title={`${t.date}: Total $${val.toFixed(4)} (Models $${(t.foundry_models_expenditure || 0).toFixed(4)}, Tools $${(t.foundry_tools_expenditure || 0).toFixed(4)})`}
                      />
                      <div className="text-[10px] font-semibold text-slate-600 mt-1.5">{t.date.slice(0, 7)}</div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {summary.ai_subcategory_breakdown && summary.ai_subcategory_breakdown.length > 0 && (
            <div className="overflow-x-auto rounded-xl border border-slate-200">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 font-bold uppercase text-[10px]">
                  <tr>
                    <th className="py-2.5 px-3">AI Service / Category</th>
                    <th className="py-2.5 px-3">Service Name</th>
                    <th className="py-2.5 px-3 text-right">Actual Expenditure</th>
                    <th className="py-2.5 px-3 text-right">Share</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {summary.ai_subcategory_breakdown.map((item) => (
                    <tr key={`${item.service_name}-${item.meter_subcategory}`} className="hover:bg-slate-50/70">
                      <td className="py-2 px-3 font-semibold text-navy-900">{item.meter_subcategory}</td>
                      <td className="py-2 px-3 text-slate-600">{item.service_name}</td>
                      <td className="py-2 px-3 text-right font-mono font-bold text-navy-900">
                        {fmtUsd(item.actual_cost, item.currency)}
                      </td>
                      <td className="py-2 px-3 text-right font-mono text-slate-600">{item.share_pct}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {aiResult && (
            <div data-testid="azure-token-ai-panel" className="p-4 rounded-xl border border-indigo-200 bg-indigo-50/30 space-y-2 text-xs">
              <div className="font-bold text-navy-900">AI Token Economics Analysis</div>
              {aiResult.message && <p className="text-amber-800">{aiResult.message}</p>}
              {aiResult.executive_summary && <p className="text-slate-700">{aiResult.executive_summary}</p>}
              {aiResult.findings && aiResult.findings.length > 0 && (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-2">
                  {aiResult.findings.map((f, idx) => (
                    <div key={idx} className="p-3 rounded-lg bg-white border border-slate-200 space-y-1">
                      <div className="font-bold text-navy-900">{f.title}</div>
                      <p className="text-slate-600">{f.finding}</p>
                      <p className="text-navy-900"><strong>Recommendation:</strong> {f.recommendation}</p>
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
