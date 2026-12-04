"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { DashboardSkeleton } from "../shared/DashboardSkeleton";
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
import {
  generateAwsAiRecommendations,
  getAwsAiRecommendations,
  getAwsAiTokenEconomics,
  getAwsAiWhatIf,
} from "@/lib/api";
import type {
  AwsAiBillingItem,
  AwsAiTokenEconomicsResponse,
  AwsBillingDataState,
  AwsAiRecommendation,
  AwsAiRecommendationsResponse,
  AwsSavingsScenario,
} from "@/types/awsTokenFinops";

interface AwsAiTokenFinopsPanelProps {
  /** Application connection UUID (never the cloud account id). */
  connectionId: string;
  /** Cloud account id, display only. */
  accountId?: string;
  accountName?: string;
}

type TokenMode = "historical" | "live" | "scenarios";

const DATE_RANGES = [
  { id: "auto", label: "Latest Available Billing Period" },
  { id: "24h", label: "Last 24h" },
  { id: "7d", label: "Last 7d" },
  { id: "30d", label: "Last 30d" },
  { id: "90d", label: "Last 90d" },
  { id: "current_month", label: "Current Month" },
  { id: "previous_month", label: "Previous Month" },
  { id: "custom", label: "Custom Range" },
];

const DATA_STATE_COPY: Record<AwsBillingDataState, { label: string; tone: string }> = {
  available: { label: "Billing data available (complete coverage)", tone: "emerald" },
  incomplete_coverage: { label: "Incomplete coverage for the selected range", tone: "amber" },
  estimated_only: { label: "Estimated billing only (not finalized)", tone: "amber" },
  no_records_in_interval: { label: "No persisted billing in the selected range", tone: "amber" },
  approval_required: { label: "No billing synced yet — approved Cost Explorer sync required", tone: "slate" },
};

const prefKey = (connectionId: string) => `aws-token-range:${connectionId}`;

const fmtUsd = (v: string | number | null | undefined, dp = 4) =>
  v == null ? "Unavailable" : `$${Number(v).toFixed(dp)}`;
const fmtDate = (iso?: string | null) => (iso ? iso.slice(0, 10) : "—");

interface Aggregates {
  tokensByCategory: Record<string, number>;
  tokensByModel: Record<string, number>;
  costByService: Record<string, number>;
  costByPeriod: { label: string; cost: number }[];
}

function aggregateItems(items: AwsAiBillingItem[]): Aggregates {
  const agg: Aggregates = { tokensByCategory: {}, tokensByModel: {}, costByService: {}, costByPeriod: [] };
  const periods: Record<string, number> = {};
  for (const it of items) {
    const verified = it.unit_verification_status !== "UNVERIFIED_UNIT" && it.normalized_tokens != null;
    const cat = it.token_category ?? "unknown";
    if (verified) {
      agg.tokensByCategory[cat] = (agg.tokensByCategory[cat] ?? 0) + (it.normalized_tokens as number);
      const m = it.model_alias ?? "Unattributed";
      agg.tokensByModel[m] = (agg.tokensByModel[m] ?? 0) + (it.normalized_tokens as number);
    }
    agg.costByService[it.service_name] = (agg.costByService[it.service_name] ?? 0) + Number(it.unblended_cost_usd);
    const label = `${fmtDate(it.billing_period_start)} → ${fmtDate(it.billing_period_end)}`;
    periods[label] = (periods[label] ?? 0) + Number(it.unblended_cost_usd);
  }
  agg.costByPeriod = Object.entries(periods)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([label, cost]) => ({ label, cost }));
  return agg;
}

const BarRow: React.FC<{ label: string; value: number; max: number; right: string }> = ({
  label,
  value,
  max,
  right,
}) => (
  <div className="space-y-0.5">
    <div className="flex justify-between font-mono text-[11px] gap-2">
      <span className="text-slate-700 truncate">{label}</span>
      <span className="font-semibold text-navy-900 shrink-0">{right}</span>
    </div>
    <div className="h-1.5 rounded bg-slate-100">
      <div
        className="h-1.5 rounded bg-brand-600"
        style={{ width: `${max > 0 ? Math.max(2, (value / max) * 100) : 0}%` }}
      />
    </div>
  </div>
);

const PRIORITY_TONE: Record<string, string> = {
  high: "bg-rose-50 text-rose-800 border-rose-200",
  medium: "bg-amber-50 text-amber-800 border-amber-200",
  low: "bg-slate-50 text-slate-700 border-slate-200",
};

const RecommendationCard: React.FC<{ rec: AwsAiRecommendation }> = ({ rec }) => (
  <div className="p-3 rounded-xl border border-slate-200 bg-white space-y-1.5" data-testid="aws-token-rec-card">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div className="font-bold text-navy-900">{rec.title}</div>
      <div className="flex gap-1.5 text-[10px] font-mono">
        <span className={`px-1.5 py-0.5 rounded border ${PRIORITY_TONE[rec.priority]}`}>priority: {rec.priority}</span>
        <span className="px-1.5 py-0.5 rounded border bg-slate-50 text-slate-700 border-slate-200">confidence: {rec.confidence}</span>
        {rec.is_hypothesis && (
          <span className="px-1.5 py-0.5 rounded border bg-indigo-50 text-indigo-800 border-indigo-200">hypothesis to validate</span>
        )}
        {rec.recommendation_status === "stale" && (
          <span className="px-1.5 py-0.5 rounded border bg-amber-50 text-amber-800 border-amber-200">stale</span>
        )}
      </div>
    </div>
    <p className="text-slate-700">{rec.executive_summary}</p>
    <p className="text-slate-600">{rec.observed_problem}</p>
    {rec.estimated_savings_usd != null ? (
      <div className="font-mono text-[11px] text-emerald-700">
        Baseline {fmtUsd(rec.baseline_cost_usd, 6)} &rarr; Projected {fmtUsd(rec.projected_cost_usd, 6)} &bull; Potential savings{" "}
        {fmtUsd(rec.estimated_savings_usd, 6)}
        {rec.estimated_savings_percent != null && ` (${rec.estimated_savings_percent}%)`} &mdash; hypothetical, not realized
      </div>
    ) : (
      <div className="font-mono text-[11px] text-slate-500">Savings: not quantified (insufficient evidence)</div>
    )}
    {rec.implementation_steps.length > 0 && (
      <ul className="list-disc pl-4 text-[11px] text-slate-600">
        {rec.implementation_steps.map((x) => (
          <li key={x}>{x}</li>
        ))}
      </ul>
    )}
    {rec.technical_risks.length > 0 && (
      <div className="text-[11px] text-slate-500">Risks: {rec.technical_risks.join(" ")}</div>
    )}
    {rec.required_additional_evidence.length > 0 && (
      <div className="text-[11px] text-slate-500">Evidence gaps: {rec.required_additional_evidence.join(" ")}</div>
    )}
  </div>
);

export const AwsAiTokenFinopsPanel: React.FC<AwsAiTokenFinopsPanelProps> = ({ connectionId }) => {
  const [data, setData] = useState<AwsAiTokenEconomicsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const loadSeqRef = useRef(0);
  const [error, setError] = useState<string | null>(null);
  const [mode, setMode] = useState<TokenMode>("historical");
  const [dateRange, setDateRange] = useState<string>("auto");
  const [customStart, setCustomStart] = useState<string>("");
  const [customEnd, setCustomEnd] = useState<string>("");
  const [prefsLoaded, setPrefsLoaded] = useState(false);
  const [scenarioInputTokensK, setScenarioInputTokensK] = useState<number>(500);
  const [scenarioOutputTokensK, setScenarioOutputTokensK] = useState<number>(100);
  const [scenarioCacheHitPct, setScenarioCacheHitPct] = useState<number>(40);
  const [reductionPct, setReductionPct] = useState<number>(15);
  const [whatIf, setWhatIf] = useState<AwsSavingsScenario[] | null>(null);
  const [recs, setRecs] = useState<AwsAiRecommendationsResponse | null>(null);
  const [recsBusy, setRecsBusy] = useState(false);
  const [recsError, setRecsError] = useState<string | null>(null);
  const [groqAuthorized, setGroqAuthorized] = useState(false);

  // Restore the user's explicit date preference (if any); otherwise the backend picks the latest available period.
  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(prefKey(connectionId));
      if (raw) {
        const p = JSON.parse(raw) as { range?: string; start?: string; end?: string };
        if (p.range && DATE_RANGES.some((r) => r.id === p.range)) setDateRange(p.range);
        if (p.start) setCustomStart(p.start);
        if (p.end) setCustomEnd(p.end);
      }
    } catch {
      /* storage unavailable: fall back to auto */
    }
    setPrefsLoaded(true);
  }, [connectionId]);

  const savePref = useCallback(
    (range: string, start: string, end: string) => {
      try {
        if (range === "auto") window.localStorage.removeItem(prefKey(connectionId));
        else window.localStorage.setItem(prefKey(connectionId), JSON.stringify({ range, start, end }));
      } catch {
        /* non-fatal */
      }
    },
    [connectionId]
  );

  const loadData = useCallback(
    async (refresh = false) => {
      if (!connectionId) return;
      if (dateRange === "custom" && (!customStart || !customEnd)) return;
      // Stale-response protection: only the newest request may update state, and data from another
      // connection or interval is cleared immediately so it can never look current.
      const seq = ++loadSeqRef.current;
      setLoading(true);
      setError(null);
      if (!refresh) setData(null);
      try {
        const res = await getAwsAiTokenEconomics(connectionId, {
          refresh,
          dateRange,
          ...(dateRange === "custom" ? { startDate: customStart, endDate: customEnd } : {}),
        });
        if (seq === loadSeqRef.current) setData(res);
      } catch (err) {
        if (seq === loadSeqRef.current) {
          setError(err instanceof Error ? err.message : "Failed to load AWS AI Token Economics.");
        }
      } finally {
        if (seq === loadSeqRef.current) setLoading(false);
      }
    },
    [connectionId, dateRange, customStart, customEnd]
  );

  useEffect(() => {
    if (prefsLoaded) void loadData(false);
  }, [loadData, prefsLoaded]);

  // Deterministic what-if from persisted billing (server-side Decimal math; no AWS or LLM calls). Debounced.
  useEffect(() => {
    if (!prefsLoaded || mode !== "scenarios" || !data?.billing_summary?.has_billing_data) return;
    if (dateRange === "custom" && (!customStart || !customEnd)) return;
    const t = window.setTimeout(() => {
      getAwsAiWhatIf(connectionId, {
        dateRange,
        reductionPct,
        ...(dateRange === "custom" ? { startDate: customStart, endDate: customEnd } : {}),
      })
        .then(setWhatIf)
        .catch(() => setWhatIf(null));
    }, 400);
    return () => window.clearTimeout(t);
  }, [prefsLoaded, mode, data?.billing_summary?.has_billing_data, connectionId, dateRange, customStart, customEnd, reductionPct]);

  // Recommendations are read from persisted state only (never triggers Groq). Generation is an explicit click.
  const rangeArgs = useCallback(
    () => ({
      dateRange,
      ...(dateRange === "custom" ? { startDate: customStart, endDate: customEnd } : {}),
    }),
    [dateRange, customStart, customEnd]
  );

  useEffect(() => {
    if (!prefsLoaded || mode !== "scenarios" || !data?.billing_summary?.has_billing_data) return;
    if (dateRange === "custom" && (!customStart || !customEnd)) return;
    getAwsAiRecommendations(connectionId, rangeArgs())
      .then(setRecs)
      .catch(() => setRecs(null));
  }, [prefsLoaded, mode, data?.billing_summary?.has_billing_data, connectionId, dateRange, customStart, customEnd, rangeArgs]);

  const generateRecs = async (force: boolean) => {
    setRecsBusy(true);
    setRecsError(null);
    try {
      const r = rangeArgs();
      await generateAwsAiRecommendations({
        connection_id: connectionId,
        date_range: r.dateRange,
        start_date: "startDate" in r ? r.startDate : undefined,
        end_date: "endDate" in r ? r.endDate : undefined,
        approved: groqAuthorized,
        force,
      });
      setRecs(await getAwsAiRecommendations(connectionId, rangeArgs()));
    } catch (err) {
      setRecsError(err instanceof Error ? err.message : "Recommendation generation failed.");
    } finally {
      setRecsBusy(false);
    }
  };

  const onRangeChange = (next: string) => {
    let s = customStart;
    let e = customEnd;
    if (next === "custom" && (!s || !e)) {
      const cov = data?.billing_coverage;
      s = fmtDate(cov?.latest_complete_period_start ?? cov?.requested_start);
      e = fmtDate(cov?.latest_complete_period_end ?? cov?.requested_end);
      if (s === "—" || e === "—") {
        s = "";
        e = "";
      }
      setCustomStart(s);
      setCustomEnd(e);
    }
    setDateRange(next);
    savePref(next, s, e);
  };

  const viewLatestAvailable = () => {
    setDateRange("auto");
    savePref("auto", "", "");
  };

  const cov = data?.billing_coverage ?? null;
  const bill = data?.billing_summary;
  const agg = useMemo(() => aggregateItems(bill?.items ?? []), [bill?.items]);
  const logging = data?.catalog_by_region ?? [];
  const loggedRegions = logging.filter((c) => c.logging_configured).length;
  const hasOperationalEvidence = (data?.total_requests ?? 0) > 0;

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

  const modelEntries = Object.entries(bill?.by_model ?? {}).sort((a, b) => Number(b[1]) - Number(a[1]));
  const maxModel = modelEntries.length ? Number(modelEntries[0][1]) : 0;
  const regionEntries = Object.entries(bill?.by_region ?? {}).sort((a, b) => Number(b[1]) - Number(a[1]));
  const serviceEntries = Object.entries(agg.costByService).sort((a, b) => b[1] - a[1]);
  const catEntries = Object.entries(bill?.by_token_category ?? {}).sort((a, b) => Number(b[1]) - Number(a[1]));
  const ac = bill?.attribution_coverage;
  const stateCopy = cov ? DATA_STATE_COPY[cov.data_state] : null;

  return (
    <div className="bg-white rounded-2xl border border-slate-200/90 p-5 shadow-xs space-y-5" data-testid="aws-token-panel">
      <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-slate-100">
        <div>
          <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
            <Coins className="w-4 h-4 text-brand-600" />
            AWS AI Token Economics
          </h3>
          <p className="text-xs text-slate-500 mt-0.5">
            Billing-first financial intelligence from persisted Cost Explorer data, with explicit operational-telemetry states.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="AWS Token Date Range"
            value={dateRange}
            onChange={(e) => onRangeChange(e.target.value)}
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
                onChange={(e) => {
                  setCustomStart(e.target.value);
                  savePref("custom", e.target.value, customEnd);
                }}
                className="px-2 py-1 rounded border border-slate-200 text-xs"
              />
              <span className="text-slate-400">to (exclusive)</span>
              <input
                type="date"
                aria-label="Custom End Date"
                value={customEnd}
                onChange={(e) => {
                  setCustomEnd(e.target.value);
                  savePref("custom", customStart, e.target.value);
                }}
                className="px-2 py-1 rounded border border-slate-200 text-xs"
              />
            </div>
          )}
          <button
            type="button"
            onClick={() => void loadData(true)}
            disabled={loading}
            title="Re-reads live AWS provider state (read-only); never starts a paid Cost Explorer sync."
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-white border border-slate-200 hover:bg-slate-50 text-navy-900 disabled:opacity-50"
          >
            {loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
            Refresh AWS AI Telemetry
          </button>
        </div>
      </div>

      {loading && !data && <DashboardSkeleton kpis={4} charts={2} tableRows={0} />}

      {/* Selected interval and persisted coverage are always visible. */}
      {cov && stateCopy && (
        <div
          data-testid="aws-token-coverage"
          className={`p-3 rounded-xl border text-xs space-y-1 ${
            stateCopy.tone === "emerald"
              ? "bg-emerald-50 border-emerald-200 text-emerald-900"
              : stateCopy.tone === "amber"
              ? "bg-amber-50 border-amber-200 text-amber-900"
              : "bg-slate-50 border-slate-200 text-slate-800"
          }`}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <strong>{cov.requested_label}</strong>
              {cov.auto_selected && <span className="ml-2 font-mono text-[11px]">(auto-selected: latest complete period)</span>}
            </div>
            <span className="font-semibold">{stateCopy.label}</span>
          </div>
          <div className="font-mono text-[11px]">
            Persisted coverage: {fmtDate(cov.earliest_available)} → {fmtDate(cov.latest_available)} &bull; Periods:{" "}
            {cov.available_periods.length} &bull; Granularity: {cov.granularities.join(", ") || "n/a"}
            {cov.requested_days > 0 && ` • Days covered: ${cov.covered_days}/${cov.requested_days}`}
          </div>
          {cov.note && <div>{cov.note}</div>}
          {cov.excluded_partial_period_count > 0 && (
            <div>
              {cov.excluded_partial_period_count} billing period(s) only partly overlap this range and are excluded — monthly
              spend is never prorated into a smaller range.
            </div>
          )}
          {cov.data_state === "no_records_in_interval" && cov.latest_complete_period_start && (
            <button
              type="button"
              onClick={viewLatestAvailable}
              data-testid="aws-view-latest-billing"
              className="mt-1 inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-navy-950 text-white"
            >
              View Latest Available Billing Data ({fmtDate(cov.latest_complete_period_start)} →{" "}
              {fmtDate(cov.latest_complete_period_end)})
            </button>
          )}
        </div>
      )}

      {/* 3 Mode Switcher */}
      <div className="flex flex-wrap gap-2 border-b border-slate-100 pb-3 text-xs">
        {(
          [
            ["historical", "Historical Financial Intelligence", DollarSign],
            ["live", "Live Operational Telemetry", Activity],
            ["scenarios", "Optimization Scenarios", Sliders],
          ] as const
        ).map(([id, label, Icon]) => (
          <button
            key={id}
            type="button"
            onClick={() => setMode(id)}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-semibold ${
              mode === id ? "bg-navy-950 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"
            }`}
          >
            <Icon className="w-3.5 h-3.5" />
            {label}
          </button>
        ))}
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
          </div>

          {data.source_states && Object.keys(data.source_states).length > 0 && (
            <div className="flex flex-wrap gap-1.5 text-[11px]">
              {Object.entries(data.source_states).map(([k, v]) => {
                const d = data.source_state_details?.[k];
                return (
                  <span
                    key={k}
                    title={d ? `${d.origin}${d.observed_at ? ` @ ${d.observed_at}` : ""}${d.note ? ` — ${d.note}` : ""}` : undefined}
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
                );
              })}
            </div>
          )}

          {mode === "historical" && (
            <div className="space-y-4" data-testid="aws-token-historical">
              <div className="grid grid-cols-1 md:grid-cols-4 gap-3 text-xs">
                <div className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/60">
                  <div className="text-slate-500">Total AI Expenditure</div>
                  <div className="text-base font-bold font-mono text-navy-900 mt-0.5" data-testid="aws-token-spend">
                    {fmtUsd(bill?.observed_billed_spend_usd)}
                  </div>
                  <div className="text-[11px] text-slate-500 mt-1">
                    {bill?.has_billing_data
                      ? `${bill.billing_period_label}${bill.is_estimated ? " • ESTIMATED" : " • finalized"}`
                      : "No persisted billing in selected range"}
                  </div>
                </div>
                <div className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/60">
                  <div className="text-slate-500">Verified Billed Tokens</div>
                  <div className="text-base font-bold font-mono text-navy-900 mt-0.5" data-testid="aws-token-total">
                    {bill?.total_billed_tokens != null ? bill.total_billed_tokens.toLocaleString() : "Unavailable"}
                  </div>
                  <div className="text-[11px] text-slate-500 mt-1">Verified token units only (never assumes generic Units)</div>
                </div>
                <div className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/60">
                  <div className="text-slate-500">Attribution Confidence</div>
                  <div className="text-sm font-bold text-navy-900 mt-0.5">
                    {bill?.attribution_confidence?.toUpperCase() ?? "UNAVAILABLE"}
                  </div>
                  <div className="text-[11px] text-slate-500 mt-1">Evidence-based; weakest of model/region/token/unit shares</div>
                </div>
                <div className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/60">
                  <div className="text-slate-500">Last Successful Sync</div>
                  <div className="text-sm font-bold font-mono text-navy-900 mt-0.5">
                    {bill?.last_sync_at ? new Date(bill.last_sync_at).toLocaleString() : "Not synced"}
                  </div>
                  <div className="text-[11px] text-slate-500 mt-1">Source: AWS Cost Explorer (persisted)</div>
                </div>
              </div>

              {bill?.has_billing_data && (
                <>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                    <div className="p-3.5 rounded-xl border border-slate-200 bg-white space-y-2" data-testid="aws-token-model-portfolio">
                      <div className="font-bold text-navy-900">Model Portfolio — Cost &amp; Billed Tokens</div>
                      {modelEntries.map(([m, v]) => (
                        <BarRow
                          key={m}
                          label={m}
                          value={Number(v)}
                          max={maxModel}
                          right={`${fmtUsd(v)} • ${
                            agg.tokensByModel[m] != null ? `${agg.tokensByModel[m].toLocaleString()} tok` : "tokens n/a"
                          }`}
                        />
                      ))}
                    </div>
                    <div className="p-3.5 rounded-xl border border-slate-200 bg-white space-y-2">
                      <div className="font-bold text-navy-900">Token Category — Cost &amp; Billed Tokens</div>
                      {catEntries.map(([c, v]) => (
                        <BarRow
                          key={c}
                          label={c === "unknown" ? "unknown (unclassified)" : c}
                          value={Number(v)}
                          max={Number(catEntries[0][1])}
                          right={`${fmtUsd(v)} • ${
                            agg.tokensByCategory[c] != null ? `${agg.tokensByCategory[c].toLocaleString()} tok` : "tokens n/a"
                          }`}
                        />
                      ))}
                    </div>
                  </div>

                  <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
                    <div className="p-3.5 rounded-xl border border-slate-200 bg-white space-y-1.5">
                      <div className="font-bold text-navy-900">Region Attribution</div>
                      {regionEntries.map(([r, v]) => (
                        <div key={r} className="flex justify-between font-mono text-[11px]">
                          <span className="text-slate-700">{r}</span>
                          <span className="font-semibold text-navy-900">{fmtUsd(v)}</span>
                        </div>
                      ))}
                    </div>
                    <div className="p-3.5 rounded-xl border border-slate-200 bg-white space-y-1.5">
                      <div className="font-bold text-navy-900">Service-Wise Expenditure</div>
                      {serviceEntries.map(([svc, v]) => (
                        <div key={svc} className="flex justify-between font-mono text-[11px] gap-2">
                          <span className="text-slate-700 truncate">{svc}</span>
                          <span className="font-semibold text-navy-900 shrink-0">{fmtUsd(v)}</span>
                        </div>
                      ))}
                    </div>
                    <div className="p-3.5 rounded-xl border border-slate-200 bg-white space-y-1.5">
                      <div className="font-bold text-navy-900">Cost Trend by Billing Period</div>
                      {agg.costByPeriod.map((p) => (
                        <BarRow
                          key={p.label}
                          label={p.label}
                          value={p.cost}
                          max={Math.max(...agg.costByPeriod.map((x) => x.cost))}
                          right={fmtUsd(p.cost)}
                        />
                      ))}
                      {agg.costByPeriod.length < 2 && (
                        <p className="text-[11px] text-slate-500">
                          Single billing period persisted — a trend needs additional approved periods.
                        </p>
                      )}
                    </div>
                  </div>

                  {cov?.trends && cov.trends.monthly.length > 0 && (
                    <div className="p-3.5 rounded-xl border border-slate-200 bg-white text-xs space-y-1.5" data-testid="aws-token-monthly-trend">
                      <div className="font-bold text-navy-900">Monthly AI expenditure (all queried months)</div>
                      {cov.trends.monthly.map((m) => {
                        const label = m.month_start.slice(0, 7);
                        const max = Math.max(...cov.trends!.monthly.map((x) => Number(x.spend_usd)), 0.000001);
                        const noBilling = m.source === "QUERIED_NO_AI_BILLING";
                        return (
                          <div key={label} className="space-y-0.5" data-testid="aws-token-month-row">
                            <div className="flex justify-between font-mono text-[11px] gap-2">
                              <span className="text-slate-700">
                                {label}
                                {m.coverage === "partial" ? ` (partial ${m.covered_days}/${m.days_in_month} days${m.is_estimated ? ", estimated" : ""})` : ""}
                              </span>
                              <span className="font-semibold text-navy-900">
                                {noBilling
                                  ? "queried: no AI billing returned"
                                  : `${fmtUsd(m.spend_usd)}${m.verified_tokens != null ? ` • ${m.verified_tokens.toLocaleString()} tok` : ""}`}
                              </span>
                            </div>
                            {!noBilling && (
                              <div className="h-1.5 rounded bg-slate-100">
                                <div className="h-1.5 rounded bg-brand-600" style={{ width: `${Math.max(2, (Number(m.spend_usd) / max) * 100)}%` }} />
                              </div>
                            )}
                            {m.aggregate_vs_daily_diff_usd != null && (
                              <div className="text-[10px] text-slate-500">Daily rows reconcile to monthly aggregate: difference {m.aggregate_vs_daily_diff_usd} USD</div>
                            )}
                          </div>
                        );
                      })}
                      <p className="text-[11px] text-slate-500">
                        Months show the provider monthly aggregate. &quot;Queried: no AI billing returned&quot; means Cost Explorer was
                        queried and returned no AI billing rows for that month; months never queried are not shown.
                      </p>
                    </div>
                  )}

                  {cov?.trends && cov.trends.daily.length > 0 && (
                    <div className="p-3.5 rounded-xl border border-slate-200 bg-white text-xs space-y-1.5" data-testid="aws-token-daily-trend">
                      <div className="font-bold text-navy-900">Daily billed tokens (actual daily provider rows)</div>
                      {cov.trends.daily.map((d) => {
                        const max = Math.max(...cov.trends!.daily.map((x) => x.verified_tokens ?? 0), 1);
                        return (
                          <div key={d.date} className="space-y-0.5" data-testid="aws-token-day-row">
                            <div className="flex justify-between font-mono text-[11px] gap-2">
                              <span className="text-slate-700">{d.date}</span>
                              <span className="font-semibold text-navy-900">
                                {d.verified_tokens != null ? `${d.verified_tokens.toLocaleString()} tok` : "tokens n/a"} &bull; {fmtUsd(d.spend_usd)}
                              </span>
                            </div>
                            <div className="h-1.5 rounded bg-slate-100">
                              <div className="h-1.5 rounded bg-indigo-500" style={{ width: `${Math.max(2, ((d.verified_tokens ?? 0) / max) * 100)}%` }} />
                            </div>
                            <div className="text-[10px] text-slate-500">
                              {Object.entries(d.tokens_by_category).map(([c, v]) => `${c}: ${v.toLocaleString()}`).join(" • ")}
                            </div>
                          </div>
                        );
                      })}
                      <p className="text-[11px] text-slate-500">
                        Only days with billed AI rows appear. Other days in the queried 90-day window returned no AI billing rows.
                      </p>
                    </div>
                  )}

                  {cov?.trends?.anomaly && (
                    <div className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/40 text-xs space-y-1" data-testid="aws-token-anomaly">
                      <div className="font-bold text-navy-900">Cost anomaly detection</div>
                      <div className="text-slate-700">
                        {cov.trends.anomaly.status === "available" ? "Available" : "Unavailable"}: {cov.trends.anomaly.reason}
                      </div>
                      <div className="text-[11px] text-slate-500">{cov.trends.anomaly.method}</div>
                      {cov.trends.anomaly.not_evaluated.length > 0 && (
                        <div className="text-[11px] text-slate-500">Not evaluated (incomplete): {cov.trends.anomaly.not_evaluated.join("; ")}</div>
                      )}
                      {cov.trends.anomaly.findings.map((f) => (
                        <div key={f.period} className="font-mono text-[11px] text-rose-700">
                          {f.period} {f.direction}: observed ${f.observed_usd} vs baseline mean ${f.baseline_mean_usd} (band ${f.threshold_lower_usd} to ${f.threshold_upper_usd}, {f.deviation_pct}%)
                        </div>
                      ))}
                    </div>
                  )}

                  {data.effective_pricing && (
                    <div className="p-3.5 rounded-xl border border-slate-200 bg-white text-xs space-y-1.5" data-testid="aws-token-effective-pricing">
                      <div className="font-bold text-navy-900">
                        Effective Pricing (billing-derived, USD per 1M verified tokens)
                      </div>
                      <div className="font-mono text-[11px] text-slate-600">
                        Historical effective-rate coverage: {data.effective_pricing.effective_coverage_pct_of_cost ?? "Unavailable"}% of cost
                        &bull; Official catalog coverage: {data.effective_pricing.official_catalog_coverage_pct_of_cost ?? "Unavailable"}% of cost
                      </div>
                      {Object.entries(data.effective_pricing.by_model_blended_per_million_usd).map(([m, v]) => (
                        <div key={m} className="flex justify-between font-mono text-[11px] gap-2">
                          <span className="text-slate-700 truncate">{m}</span>
                          <span className="font-semibold text-navy-900 shrink-0">
                            {v != null ? `$${Number(v).toFixed(4)}/M (historical_effective_rate)` : "unavailable"}
                          </span>
                        </div>
                      ))}
                      <p className="text-[11px] text-slate-500">{data.effective_pricing.note}</p>
                    </div>
                  )}

                  <div className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/40 text-xs space-y-1" data-testid="aws-token-attribution">
                    <div className="font-bold text-navy-900">Data Completeness &amp; Attribution (measured from persisted evidence)</div>
                    <div className="grid grid-cols-2 md:grid-cols-3 gap-x-4 gap-y-0.5 font-mono text-[11px]">
                      <span>Model attribution: {ac?.model_attribution_pct != null ? `${ac.model_attribution_pct}%` : "Unavailable"}</span>
                      <span>Region attribution: {ac?.region_attribution_pct != null ? `${ac.region_attribution_pct}%` : "Unavailable"}</span>
                      <span>Token-category: {ac?.token_category_attribution_pct != null ? `${ac.token_category_attribution_pct}%` : "Unavailable"}</span>
                      <span>Verified units: {ac?.verified_unit_pct != null ? `${ac.verified_unit_pct}%` : "Unavailable"}</span>
                      <span>Official pricing coverage: {ac?.official_pricing_cost_pct != null ? `${ac.official_pricing_cost_pct}% of cost` : "Unavailable"}</span>
                      <span>Reconciliation evidence: {ac?.reconciliation_completeness_pct != null ? `${ac.reconciliation_completeness_pct}% of rows` : "Unavailable"}</span>
                    </div>
                    <div className="text-slate-600">
                      Reconciliation: <strong>{bill.reconciliation_status ?? "unavailable"}</strong> — {bill.reconciliation_note}
                    </div>
                    <div className="text-slate-600">Pricing: {bill.pricing_coverage_status}</div>
                  </div>
                </>
              )}

              {data.historical_recovery_plans && data.historical_recovery_plans.length > 0 && (
                <div className="space-y-1.5" data-testid="aws-token-recovery-plans">
                  <div className="text-xs font-bold text-navy-900">
                    Historical data recovery plans (approval required &mdash; nothing has been executed)
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                    {data.historical_recovery_plans.map((p) => (
                      <div key={p.plan_id} className="p-3 rounded-xl border border-amber-200 bg-amber-50/40 space-y-1">
                        <div className="font-bold text-navy-900">{p.title}</div>
                        <div className="font-mono text-[11px] text-slate-600">
                          Max requests: {p.max_requests} &bull; Max pages: {p.max_pages} &bull; Retries: {p.retry_limit} &bull; Est. max cost:{" "}
                          {p.estimated_cost_usd}
                        </div>
                        <p className="text-[11px] text-slate-500">{p.scope_note}</p>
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
            <div className="space-y-4" data-testid="aws-token-live">
              <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs text-slate-700" data-testid="aws-token-telemetry-sources">
                AWS/Bedrock metric descriptors: {data.source_states?.bedrock_runtime_metrics === "not_queried" ? "Not queried" : data.runtime_metrics_count} &bull;
                AWS/BedrockMantle: {data.source_states?.bedrock_mantle_metrics === "not_queried" ? "Not queried" : data.mantle_metrics_count}.
                Descriptors alone do not prove the absence or presence of datapoints.
              </div>
              {data.operational_metrics && data.operational_metrics.sources.length > 0 && (
                <div className="p-3.5 rounded-xl border border-emerald-200 bg-emerald-50/30 text-xs space-y-2" data-testid="aws-token-ops-persisted">
                  <div className="font-bold text-navy-900">Persisted CloudWatch evidence (operational metrics &mdash; separate from billed tokens)</div>
                  {data.operational_metrics.sources.map((src) => (
                    <div key={`${src.region}-${src.namespace}`} className="space-y-0.5 font-mono text-[11px]" data-testid="aws-token-ops-source">
                      <div className="flex justify-between gap-2">
                        <span className="text-slate-800">{src.namespace} &bull; {src.region}</span>
                        <span className="font-semibold">{src.state} ({src.datapoint_count} datapoints)</span>
                      </div>
                      {Object.keys(src.totals).length > 0 && (
                        <div className="text-slate-600">
                          {Object.entries(src.totals).map(([k, v]) => `${k}: ${Number(v).toLocaleString()}`).join(" • ")}
                          {src.average_latency_ms != null && ` • avg latency ${Number(src.average_latency_ms).toFixed(0)} ms`}
                        </div>
                      )}
                      <div className="text-slate-500">
                        Query window {src.window_start?.slice(0, 10)} &rarr; {src.window_end?.slice(0, 10)} &bull; retrieved {src.retrieved_at ? new Date(src.retrieved_at).toLocaleString() : "n/a"}
                        {src.note ? ` — ${src.note}` : ""}
                      </div>
                    </div>
                  ))}
                  {data.operational_metrics.daily.length > 0 && (
                    <div className="space-y-0.5" data-testid="aws-token-ops-daily">
                      <div className="font-semibold text-slate-700">Operational daily totals (UTC, from hourly datapoints)</div>
                      {data.operational_metrics.daily.map((d) => (
                        <div key={`${d.date}-${d.region}-${d.namespace}`} className="font-mono text-[11px] text-slate-600">
                          {d.date} {d.region}: {d.invocations != null ? `${Number(d.invocations).toLocaleString()} inv` : "inv n/a"} &bull; in {d.input_tokens != null ? Number(d.input_tokens).toLocaleString() : "n/a"} &bull; out {d.output_tokens != null ? Number(d.output_tokens).toLocaleString() : "n/a"} &bull; cache-read {d.cache_read_tokens != null ? Number(d.cache_read_tokens).toLocaleString() : "n/a"}
                        </div>
                      ))}
                    </div>
                  )}
                  <p className="text-[11px] text-slate-500">{data.operational_metrics.note} Live workload acceptance is not claimed: no controlled inference has been run.</p>
                </div>
              )}

              <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 text-xs">
                {[
                  ["Input Tokens", hasOperationalEvidence ? data.total_input_tokens.toLocaleString() : null],
                  ["Output Tokens", hasOperationalEvidence ? data.total_output_tokens.toLocaleString() : null],
                  [
                    "Cache Read / Write",
                    hasOperationalEvidence
                      ? `${data.total_cache_read_tokens.toLocaleString()} / ${data.total_cache_write_tokens.toLocaleString()}`
                      : null,
                  ],
                  ["Requests", hasOperationalEvidence ? String(data.total_requests) : null],
                  [
                    "Cost / Request",
                    hasOperationalEvidence && data.catalog_estimated_cost_usd != null
                      ? `$${(Number(data.catalog_estimated_cost_usd) / data.total_requests).toFixed(6)}`
                      : null,
                  ],
                ].map(([label, val]) => (
                  <div key={label as string} className="p-3 rounded-xl border border-slate-200 bg-slate-50/60">
                    <div className="text-slate-500">{label}</div>
                    <div className="text-sm font-bold font-mono text-navy-900 mt-0.5">{val ?? "Unavailable"}</div>
                  </div>
                ))}
              </div>
              {!hasOperationalEvidence && (
                <p className="text-[11px] text-slate-500">
                  No operational evidence in the selected interval. This is shown as Unavailable, not zero: no invocation
                  records or CloudWatch datapoints have been observed, which does not prove zero consumption.
                </p>
              )}

              {logging.length > 0 ? (
                <div className="space-y-2">
                  <div className="text-xs font-bold text-navy-900 flex items-center gap-1.5">
                    <Cpu className="w-3.5 h-3.5 text-brand-600" />
                    Invocation logging configured in {loggedRegions} of {logging.length} scanned region(s)
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                    {logging.map((c) => (
                      <div key={c.region} className="p-3 rounded-xl border border-slate-200 bg-slate-50/50 space-y-1">
                        <div className="flex items-center justify-between font-mono font-bold text-navy-900">
                          <span>{c.region}</span>
                          <span className={c.logging_configured ? "text-emerald-700" : "text-slate-500"}>
                            {c.logging_configured ? `Logging: ${c.log_group_name}` : "Logging not configured in this region"}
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
              ) : (
                <p className="text-[11px] text-slate-500" data-testid="aws-token-logging-not-queried">
                  Regional logging configuration was not collected in this read, so no configured/not-configured claim is
                  made. Use Refresh AWS AI Telemetry (read-only) to observe it.
                </p>
              )}

              <p className="text-[11px] text-slate-500" data-testid="aws-token-privacy-note">
                Privacy: the FinOps application ingests metadata only (model, region, request id, token counts) and never
                stores prompts or responses. AWS-side Bedrock invocation logging, if enabled in your account, can capture
                prompt and response payloads in your own log group — that is configured and retained by AWS, separately.
              </p>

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
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 text-xs" data-testid="aws-token-scenarios">
              <div className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/50 space-y-3">
                <div className="font-bold text-navy-900 flex items-center gap-1.5">
                  <Sliders className="w-3.5 h-3.5 text-brand-600" />
                  Interactive Token Scenario Simulator (Amazon Nova Micro — Illustrative)
                </div>
                <div className="space-y-2">
                  <label className="block">
                    <span className="text-slate-600">Input Volume: {scenarioInputTokensK}K tokens</span>
                    <input type="range" min={100} max={5000} step={100} value={scenarioInputTokensK} onChange={(e) => setScenarioInputTokensK(Number(e.target.value))} className="w-full" />
                  </label>
                  <label className="block">
                    <span className="text-slate-600">Output Volume: {scenarioOutputTokensK}K tokens</span>
                    <input type="range" min={50} max={2000} step={50} value={scenarioOutputTokensK} onChange={(e) => setScenarioOutputTokensK(Number(e.target.value))} className="w-full" />
                  </label>
                  <label className="block">
                    <span className="text-slate-600">Simulated Cache Hit Ratio: {scenarioCacheHitPct}%</span>
                    <input type="range" min={0} max={90} step={5} value={scenarioCacheHitPct} onChange={(e) => setScenarioCacheHitPct(Number(e.target.value))} className="w-full" />
                  </label>
                </div>
                <div className="p-2.5 rounded-lg bg-white border border-slate-200 font-mono text-[11px]">
                  Uncached: ${uncachedCost.toFixed(4)} &bull; With {scenarioCacheHitPct}% Cache Read: ${cachedCost.toFixed(4)} (Scenario delta: ${(uncachedCost - cachedCost).toFixed(4)})
                </div>
                <p className="text-[11px] text-slate-500">
                  Scenario calculations are illustrative simulations and are never reported as verified historical savings.
                </p>
              </div>

              <div className="space-y-2 lg:col-span-2" data-testid="aws-token-quantified-scenarios">
                <div className="font-bold text-navy-900 flex items-center gap-1.5">
                  <DollarSign className="w-3.5 h-3.5 text-brand-600" />
                  Quantified What-If Scenarios from your billing (hypothetical, not realized savings)
                </div>
                <label className="block">
                  <span className="text-slate-600">Assumed reduction: {reductionPct}%</span>
                  <input type="range" min={1} max={90} step={1} value={reductionPct} aria-label="Assumed reduction percent" onChange={(e) => setReductionPct(Number(e.target.value))} className="w-full" />
                </label>
                {(whatIf ?? data.savings_scenarios ?? []).length === 0 && (
                  <p className="text-[11px] text-slate-500">No billing evidence in the selected range to quantify scenarios.</p>
                )}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  {(whatIf ?? data.savings_scenarios ?? []).map((sc) => (
                    <div key={sc.scenario_id} className="p-3 rounded-xl border border-slate-200 bg-white space-y-1" data-testid="aws-token-whatif-card">
                      <div className="font-bold text-navy-900">{sc.title}</div>
                      {sc.status === "quantified" ? (
                        <>
                          <div className="font-mono text-[11px] text-slate-700">
                            Baseline {fmtUsd(sc.baseline_cost_usd, 6)} &rarr; Projected {fmtUsd(sc.projected_cost_usd, 6)}
                          </div>
                          <div className="font-mono text-[12px] font-bold text-emerald-700">
                            Potential savings {fmtUsd(sc.estimated_savings_usd, 6)}
                            {sc.estimated_savings_percent_of_baseline != null && ` (${sc.estimated_savings_percent_of_baseline}% of baseline)`}
                          </div>
                          <div className="text-[11px] text-slate-500">Confidence: {sc.confidence} &bull; {sc.calculation}</div>
                          <ul className="list-disc pl-4 text-[11px] text-slate-500">
                            {sc.assumptions.map((a) => (
                              <li key={a}>{a}</li>
                            ))}
                          </ul>
                        </>
                      ) : (
                        <div className="text-[11px] text-slate-500">Unavailable: {sc.evidence_gaps.join(" ")}</div>
                      )}
                    </div>
                  ))}
                </div>
              </div>

              <div className="space-y-3 lg:col-span-2" data-testid="aws-token-recommendations">
                <div className="font-bold text-navy-900 flex items-center gap-1.5">
                  <Sparkles className="w-3.5 h-3.5 text-brand-600" />
                  Recommendations
                  {recs?.evidence_period_label && (
                    <span className="font-normal text-slate-500">&mdash; evidence: {recs.evidence_period_label}</span>
                  )}
                </div>

                {recs?.deterministic && (
                  <div className="space-y-2" data-testid="aws-token-deterministic-recs">
                    <div className="text-[11px] font-semibold text-slate-600">
                      Deterministic recommendations (rule-based; financial values from the billing engine)
                    </div>
                    {recs.deterministic.recommendations.map((r) => (
                      <RecommendationCard key={r.recommendation_id} rec={r} />
                    ))}
                  </div>
                )}

                <div className="p-3.5 rounded-xl border border-indigo-200 bg-indigo-50/40 space-y-2" data-testid="aws-token-groq-panel">
                  <div className="font-bold text-navy-900">AI recommendations (Groq)</div>
                  <p className="text-[11px] text-slate-600">
                    Generated only on request from sanitized aggregate evidence (no credentials, account ids, prompts or logs).
                    Groq explains and prioritizes deterministic scenarios; it never computes financial values. Groq usage is
                    tracked separately from your AWS Bedrock spend.
                  </p>
                  {recs?.groq_readiness && (
                    <div className="font-mono text-[11px] text-slate-600">
                      Model: {recs.groq_readiness.model} (fallback {recs.groq_readiness.fallback_model}) &bull; Ready:{" "}
                      {recs.groq_readiness.ready ? "yes" : "no"}
                      {recs.groq_readiness.generations_remaining_this_hour != null &&
                        ` • Generations left this hour: ${recs.groq_readiness.generations_remaining_this_hour}`}
                    </div>
                  )}
                  {recs && !recs.groq_readiness.ready && (
                    <ul className="list-disc pl-4 text-[11px] text-amber-800">
                      {recs.groq_readiness.blocking_reasons.map((b) => (
                        <li key={b}>{b}</li>
                      ))}
                    </ul>
                  )}
                  <label className="flex items-start gap-2 text-[11px] text-slate-700">
                    <input
                      type="checkbox"
                      checked={groqAuthorized}
                      onChange={(e) => setGroqAuthorized(e.target.checked)}
                      aria-label="Authorize sending sanitized aggregates to Groq"
                      className="mt-0.5"
                    />
                    I authorize sending sanitized aggregate billing evidence for this period to the external Groq API.
                  </label>
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      data-testid="aws-generate-ai-recs"
                      disabled={recsBusy || !groqAuthorized || !recs?.groq_readiness.ready || !recs?.deterministic}
                      onClick={() => void generateRecs(false)}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-navy-950 text-white disabled:opacity-50"
                    >
                      {recsBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Sparkles className="w-3.5 h-3.5" />}
                      Generate AI Recommendations
                    </button>
                    {recs?.groq && (
                      <button
                        type="button"
                        disabled={recsBusy || !groqAuthorized || !recs.groq_readiness.ready}
                        onClick={() => void generateRecs(true)}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-white border border-slate-200 disabled:opacity-50"
                      >
                        <RefreshCw className="w-3.5 h-3.5" />
                        Refresh Recommendations
                      </button>
                    )}
                  </div>
                  {recsError && <div className="text-[11px] text-rose-700">{recsError}</div>}
                  {recs?.groq && (
                    <div className="space-y-2">
                      <div className="font-mono text-[11px] text-slate-600">
                        Source: groq_structured_v1 &bull; Model: {recs.groq.model} &bull; Generated:{" "}
                        {new Date(recs.groq.created_at).toLocaleString()}
                        {recs.groq.usage?.total_tokens != null && ` • Groq tokens: ${recs.groq.usage.total_tokens}`}
                        {recs.groq_stale && " • STALE: billing evidence changed since generation"}
                        {recs.groq.rejected_recommendation_count > 0 &&
                          ` • ${recs.groq.rejected_recommendation_count} unsupported item(s) rejected by validation`}
                      </div>
                      {recs.groq.recommendations.map((r) => (
                        <RecommendationCard key={r.recommendation_id} rec={r} />
                      ))}
                    </div>
                  )}
                  {recs && !recs.groq && <p className="text-[11px] text-slate-500">{recs.status_message}</p>}
                </div>
              </div>

              <div className="space-y-2">
                <div className="font-bold text-navy-900 flex items-center gap-1.5">
                  <Sparkles className="w-3.5 h-3.5 text-brand-600" />
                  Evidence-Based Optimization Findings ({data.optimization_recommendations.length})
                </div>
                {data.optimization_recommendations.map((rec) => (
                  <div key={rec.recommendation_id} className="p-3 rounded-xl border border-slate-200 bg-slate-50/50 space-y-1" data-testid="aws-token-scenario-card">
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
