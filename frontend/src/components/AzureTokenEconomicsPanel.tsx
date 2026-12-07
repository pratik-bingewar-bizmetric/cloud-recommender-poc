"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Calendar,
  Coins,
  Database,
  Info,
  RefreshCw,
  Sparkles,
  Upload,
} from "lucide-react";

const API_BASE =
  typeof window !== "undefined"
    ? process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000"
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
  last_successful_sync: string | null;
  currency: string;
  total_observed_tokens: number | null;
  billed_token_quantities: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  cached_tokens: number | null;
  ai_expenditure: number | null;
  foundry_models_expenditure: number | null;
  foundry_tools_expenditure: number | null;
  token_availability_label?: string;
  estimated_cost: number | null;
  unattributed_expenditure: number | null;
  cost_per_1m_tokens: number | null;
  non_token_ai_expenditure: number | null;
  ai_subcategory_breakdown?: {
    meter_subcategory: string;
    service_name: string;
    actual_cost: number;
    currency: string;
    share_pct: number;
  }[];
  model_portfolio: {
    model_name: string;
    deployment_name: string;
    observed_tokens: number | null;
    billed_tokens: number | null;
    input_tokens: number | null;
    output_tokens: number | null;
    cached_tokens: number | null;
    expenditure: number | null;
    currency: string;
    classification: string;
  }[];
  trends: {
    date: string;
    observed_tokens: number | null;
    billed_tokens: number | null;
    ai_expenditure: number | null;
    foundry_models_expenditure?: number;
    foundry_tools_expenditure?: number;
  }[];
  inventory_diagnostic: {
    subscription_id?: string;
    eligible_ai_resources_count?: number;
    total_arm_resources_verified?: number;
    root_causes?: string[];
  };
  portal_download_steps: string[];
  record_count: number;
}

interface Props {
  connectionId?: string;
  scopeId?: string;
  scopeName?: string;
}

const PRESETS: { value: AzureTokenPreset; label: string }[] = [
  { value: "7d", label: "Last 7 Days" },
  { value: "30d", label: "Last 30 Days" },
  { value: "last_3_completed", label: "Last 3 Completed Months" },
  { value: "last_6_completed", label: "Last 6 Completed Months" },
  { value: "all", label: "All Available" },
  { value: "custom", label: "Custom Range" },
];

function fmtNum(v: number | null | undefined, fallback = "Not Available — Detailed Usage Required"): string {
  if (v === null || v === undefined || Number.isNaN(v)) return fallback;
  return v.toLocaleString("en-US");
}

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
}) => {
  const effectiveConnId = connectionId || "default-azure";
  const effectiveSubId =
    scopeId && GUID_RE.test(scopeId.trim())
      ? scopeId.trim()
      : "9636348b-8445-4441-94d2-f6191f131721";

  const [preset, setPreset] = useState<AzureTokenPreset>("last_6_completed");
  const [startDate, setStartDate] = useState("2026-09-01");
  const [endDate, setEndDate] = useState("2026-11-30");
  const [summary, setSummary] = useState<AzureTokenSummary | null>(null);
  const [loading, setLoading] = useState(false);
  const [importMsg, setImportMsg] = useState<string | null>(null);
  const [aiResult, setAiResult] = useState<{
    executive_summary?: string;
    message?: string | null;
    findings?: { title: string; priority: string; finding: string; recommendation: string }[];
  } | null>(null);
  const [aiLoading, setAiLoading] = useState(false);

  const fileRef = useRef<HTMLInputElement | null>(null);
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
      const res = await fetch(
        `${API_BASE}/api/v1/azure/connections/${encodeURIComponent(effectiveConnId)}/subscriptions/${encodeURIComponent(effectiveSubId)}/tokens/summary?${p.toString()}`,
        { signal: ctrl.signal }
      );
      if (res.ok) {
        const data: AzureTokenSummary = await res.json();
        if (seq === seqRef.current) setSummary(data);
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

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setImportMsg(null);
    try {
      const text = await file.text();
      const res = await fetch(
        `${API_BASE}/api/v1/azure/connections/${encodeURIComponent(effectiveConnId)}/subscriptions/${encodeURIComponent(effectiveSubId)}/tokens/import-csv?filename=${encodeURIComponent(file.name)}`,
        {
          method: "POST",
          headers: { "Content-Type": "text/plain" },
          body: text,
        }
      );
      const data = await res.json();
      setImportMsg(
        `Imported ${data.imported_count ?? 0} AI token record(s), skipped ${data.duplicate_skipped_count ?? 0} duplicate(s), ${data.non_ai_skipped_count ?? 0} non-AI row(s).`
      );
      await fetchTokens();
    } catch (err) {
      setImportMsg(`Import failed: ${(err as Error).message}`);
    } finally {
      if (fileRef.current) fileRef.current.value = "";
    }
  };

  const handleAi = async () => {
    setAiLoading(true);
    try {
      const res = await fetch(
        `${API_BASE}/api/v1/azure/connections/${encodeURIComponent(effectiveConnId)}/subscriptions/${encodeURIComponent(effectiveSubId)}/tokens/analyze-ai`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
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

  return (
    <div
      data-testid="azure-token-economics-panel"
      className="bg-white rounded-2xl border border-slate-200 shadow-2xs p-6 space-y-6"
    >
      <div className="flex flex-col xl:flex-row xl:items-center justify-between gap-4 border-b border-slate-100 pb-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Coins className="w-5 h-5 text-brand-600" />
            <h3 className="text-lg font-extrabold text-navy-900">
              Azure AI Token Economics &amp; Telemetry Recovery
            </h3>
            <span className="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-slate-100 text-slate-700 border border-slate-200">
              {summary?.data_source || "Historical Snapshot / Live API"}
            </span>
          </div>
          <p className="text-xs text-slate-500 mt-1">
            Subscription: <span className="font-mono font-semibold">{effectiveSubId}</span>
            {summary?.last_successful_sync && (
              <> &bull; Last Sync: {new Date(summary.last_successful_sync).toLocaleString()}</>
            )}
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

          <input
            ref={fileRef}
            type="file"
            accept=".csv,text/csv"
            className="hidden"
            onChange={handleUpload}
          />
          <button
            type="button"
            onClick={() => fileRef.current?.click()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700"
          >
            <Upload className="w-3.5 h-3.5" />
            <span>Import Cost Details CSV</span>
          </button>

          <button
            type="button"
            onClick={handleAi}
            disabled={aiLoading}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-navy-900 hover:bg-navy-800 text-white text-xs font-bold disabled:opacity-50"
          >
            <Sparkles className={`w-3.5 h-3.5 ${aiLoading ? "animate-spin" : ""}`} />
            <span>{aiLoading ? "Analyzing..." : "Analyze Tokens with AI"}</span>
          </button>
        </div>
      </div>

      {importMsg && (
        <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 flex items-center gap-2">
          <Info className="w-4 h-4 shrink-0" />
          <span>{importMsg}</span>
        </div>
      )}

      {loading && !summary && (
        <div className="py-10 text-center text-xs text-slate-500 flex items-center justify-center gap-2">
          <RefreshCw className="w-4 h-4 animate-spin" />
          <span>Loading Azure Token Economics...</span>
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
              <div className="text-[11px] font-bold uppercase text-slate-500">Observed / Billed Tokens</div>
              <div className="text-xs font-bold text-amber-800 mt-1.5">
                {summary.billed_token_quantities !== null || summary.total_observed_tokens !== null
                  ? `Obs: ${fmtNum(summary.total_observed_tokens)} | Billed: ${fmtNum(summary.billed_token_quantities)}`
                  : summary.token_availability_label || "Not Available — Detailed Usage Required"}
              </div>
              <div className="text-[11px] text-slate-500 mt-1">
                Never derived from assumed retail prices
              </div>
            </div>
          </div>

          {summary.trends.length > 0 && (
            <div className="p-4 rounded-xl border border-slate-200 bg-slate-50/50 space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-extrabold uppercase tracking-wider text-navy-900">
                  Monthly AI Spending Trend (Foundry Models vs Foundry Tools)
                </span>
                <span className="text-[11px] text-slate-500">Source: {summary.data_source}</span>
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
                    <th className="py-2.5 px-3">Meter SubCategory</th>
                    <th className="py-2.5 px-3">Service Name</th>
                    <th className="py-2.5 px-3 text-right">Actual Cost</th>
                    <th className="py-2.5 px-3 text-right">Share</th>
                    <th className="py-2.5 px-3">Token Quantities</th>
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
                      <td className="py-2 px-3 text-[11px] text-amber-800 font-medium">
                        {summary.token_availability_label || "Not Available — Detailed Usage Required"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {summary.record_count === 0 && (
            <div className="p-5 rounded-xl bg-amber-50/70 border border-amber-200 space-y-3 text-xs text-amber-950">
              <div className="flex items-center gap-2 font-bold text-sm">
                <AlertTriangle className="w-4 h-4 text-amber-600" />
                <span>Why Azure Token Telemetry Is Currently Unavailable (Root Cause Diagnostic)</span>
              </div>
              <ul className="list-disc list-inside space-y-1">
                {(summary.inventory_diagnostic?.root_causes || []).map((c, i) => (
                  <li key={i}>{c}</li>
                ))}
              </ul>
              <div className="pt-2 border-t border-amber-200/80">
                <div className="font-bold mb-1 flex items-center gap-1.5">
                  <Database className="w-3.5 h-3.5" />
                  <span>Azure Portal Recovery Steps (Detailed Usage CSV):</span>
                </div>
                <ol className="list-decimal list-inside space-y-1 text-[11px]">
                  {summary.portal_download_steps.map((s, i) => (
                    <li key={i}>{s}</li>
                  ))}
                </ol>
              </div>
            </div>
          )}

          {summary.model_portfolio.length > 0 && (
            <div className="overflow-x-auto rounded-xl border border-slate-200">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 font-bold uppercase text-[10px]">
                  <tr>
                    <th className="py-2.5 px-3">Model / Meter</th>
                    <th className="py-2.5 px-3">Classification</th>
                    <th className="py-2.5 px-3 text-right">Billed Tokens</th>
                    <th className="py-2.5 px-3 text-right">Observed Tokens</th>
                    <th className="py-2.5 px-3 text-right">Expenditure</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {summary.model_portfolio.map((m, idx) => (
                    <tr key={idx}>
                      <td className="py-2 px-3 font-semibold text-navy-900">{m.model_name}</td>
                      <td className="py-2 px-3 text-slate-600">{m.classification}</td>
                      <td className="py-2 px-3 text-right font-mono">{fmtNum(m.billed_tokens)}</td>
                      <td className="py-2 px-3 text-right font-mono">{fmtNum(m.observed_tokens)}</td>
                      <td className="py-2 px-3 text-right font-mono font-bold">
                        {fmtUsd(m.expenditure, m.currency)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {aiResult && (
            <div className="p-4 rounded-xl border border-indigo-200 bg-indigo-50/30 space-y-2 text-xs">
              <div className="font-bold text-navy-900">Groq AI Token Economics Analysis</div>
              {aiResult.message && <p className="text-amber-800">{aiResult.message}</p>}
              {aiResult.executive_summary && <p className="text-slate-700">{aiResult.executive_summary}</p>}
            </div>
          )}
        </>
      )}
    </div>
  );
};
