"use client";

import React, { useMemo, useState } from "react";
import {
  DatabricksOptimizationAnalysisResponse,
  DatabricksOptimizationRecommendation,
} from "@/types";
import { downloadRecommendationsExcel } from "@/lib/excelExport";
import {
  Sparkles,
  RefreshCw,
  ShieldCheck,
  AlertTriangle,
  Copy,
  Check,
  X,
  Code2,
  Cpu,
  Layers,
} from "lucide-react";

interface Props {
  data: DatabricksOptimizationAnalysisResponse | null;
  isLoading: boolean;
  isGenerating: boolean;
  isEnriching: boolean;
  errorMessage: string | null;
  onGenerateDeterministic: () => void;
  onEnrichWithGroq: (opts: {
    analysis_mode: "metadata_only" | "source_assisted";
    model: string;
    human_approved: boolean;
    approval_note: string;
  }) => void;
}

export function DatabricksAiOptimizationSection({
  data,
  isLoading,
  isGenerating,
  isEnriching,
  errorMessage,
  onGenerateDeterministic,
  onEnrichWithGroq,
}: Props) {
  const [categoryFilter, setCategoryFilter] = useState<string>("all");
  const [priorityFilter, setPriorityFilter] = useState<string>("all");
  const [sourceFilter, setSourceFilter] = useState<string>("all");
  const [selectedRec, setSelectedRec] =
    useState<DatabricksOptimizationRecommendation | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [humanApproved, setHumanApproved] = useState<boolean>(false);
  const [analysisMode, setAnalysisMode] = useState<"metadata_only" | "source_assisted">(
    "metadata_only"
  );
  const [selectedModel, setSelectedModel] = useState<string>(
    data?.groq_readiness.model || "openai/gpt-oss-120b"
  );

  const filteredRecs = useMemo(() => {
    const items = data?.recommendations ?? [];
    return items.filter((r) => {
      if (categoryFilter !== "all" && r.category !== categoryFilter) return false;
      if (priorityFilter !== "all" && r.priority !== priorityFilter) return false;
      if (sourceFilter !== "all" && r.source_type !== sourceFilter) return false;
      return true;
    });
  }, [data?.recommendations, categoryFilter, priorityFilter, sourceFilter]);

  const handleCopy = (id: string, text: string) => {
    navigator.clipboard?.writeText(text);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 1800);
  };

  if (isLoading && !data) {
    return (
      <div className="bg-white rounded-xl border border-slate-200 p-8 text-center text-sm text-slate-500">
        Loading persisted Phase D6 AI Optimization &amp; Complexity assessments...
      </div>
    );
  }

  const readiness = data?.groq_readiness;
  const summary = data?.summary;

  return (
    <div className="space-y-4">
      {/* Header & Governance Action Bar */}
      <div className="bg-white rounded-xl border border-slate-200 p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-base font-bold text-navy-900 flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-violet-600" />
              <span>AI Optimization &amp; Job Complexity Intelligence (Phase D6)</span>
            </h3>
            <p className="text-xs text-slate-500 mt-0.5">
              Deterministic rules run offline with zero LLM cost; Groq enrichment requires explicit human approval.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={onGenerateDeterministic}
              disabled={isGenerating}
              className="px-3 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold flex items-center gap-1.5 disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${isGenerating ? "animate-spin" : ""}`} />
              <span>{isGenerating ? "Generating..." : "Generate Deterministic Recommendations"}</span>
            </button>
          </div>
        </div>

        {errorMessage && (
          <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700 flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>{errorMessage}</span>
          </div>
        )}

        {/* Executive KPI Cards */}
        {summary && (
          <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
            <div className="p-3 rounded-lg bg-slate-50 border border-slate-200">
              <div className="text-[11px] font-semibold text-slate-500 uppercase">Recommendations</div>
              <div className="text-xl font-bold text-navy-900 mt-1">{summary.total_recommendations}</div>
              <div className="text-[11px] text-slate-500">
                {summary.deterministic_count} deterministic / {summary.ai_enriched_count} AI
              </div>
            </div>
            <div className="p-3 rounded-lg bg-amber-50 border border-amber-200">
              <div className="text-[11px] font-semibold text-amber-700 uppercase">Critical / High</div>
              <div className="text-xl font-bold text-amber-900 mt-1">{summary.critical_or_high_count}</div>
              <div className="text-[11px] text-amber-700">Prioritized for review</div>
            </div>
            <div className="p-3 rounded-lg bg-indigo-50 border border-indigo-200">
              <div className="text-[11px] font-semibold text-indigo-700 uppercase">Jobs Assessed</div>
              <div className="text-xl font-bold text-indigo-900 mt-1">{summary.jobs_assessed}</div>
              <div className="text-[11px] text-indigo-700">
                S:{summary.complexity_distribution.Small ?? 0} M:{summary.complexity_distribution.Medium ?? 0} L:{summary.complexity_distribution.Large ?? 0}
              </div>
            </div>
            <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200">
              <div className="text-[11px] font-semibold text-emerald-700 uppercase">Est. Monthly Savings</div>
              <div className="text-xl font-bold text-emerald-900 mt-1">
                {summary.estimated_monthly_savings_usd != null
                  ? `$${summary.estimated_monthly_savings_usd.toFixed(2)}`
                  : "Unavailable"}
              </div>
              <div className="text-[11px] text-emerald-700">
                {summary.estimated_monthly_savings_usd != null ? "Evidence-backed" : "Pending billing SQL"}
              </div>
            </div>
            <div className="p-3 rounded-lg bg-slate-50 border border-slate-200">
              <div className="text-[11px] font-semibold text-slate-500 uppercase">Standalone Excluded</div>
              <div className="text-xl font-bold text-navy-900 mt-1">{summary.standalone_samples_excluded}</div>
              <div className="text-[11px] text-slate-500">Validation samples isolated</div>
            </div>
          </div>
        )}

        {/* Groq Governance & Approval Panel */}
        {readiness && (
          <div className="p-3.5 rounded-lg border border-violet-200 bg-violet-50/50 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-violet-900">
                <ShieldCheck className="w-4 h-4 text-violet-600" />
                <span>
                  Groq AI Readiness: {readiness.live_inference_ready ? "Ready" : "Gated / Disabled"} (
                  {readiness.model})
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <select
                  value={analysisMode}
                  onChange={(e) =>
                    setAnalysisMode(e.target.value as "metadata_only" | "source_assisted")
                  }
                  className="border border-slate-200 rounded px-2 py-1 bg-white text-xs"
                  aria-label="AI Analysis Mode"
                >
                  <option value="metadata_only">Mode A: Metadata-Only</option>
                  <option value="source_assisted" disabled={!readiness.source_ai_enabled}>
                    Mode B: Source-Assisted {readiness.source_ai_enabled ? "" : "(Disabled)"}
                  </option>
                </select>
                <select
                  value={selectedModel}
                  onChange={(e) => setSelectedModel(e.target.value)}
                  className="border border-slate-200 rounded px-2 py-1 bg-white text-xs"
                  aria-label="Groq Model"
                >
                  {readiness.allowed_models.map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
                <label className="flex items-center gap-1.5 text-xs text-slate-700">
                  <input
                    type="checkbox"
                    checked={humanApproved}
                    onChange={(e) => setHumanApproved(e.target.checked)}
                  />
                  <span>Human Approval</span>
                </label>
                <button
                  onClick={() =>
                    onEnrichWithGroq({
                      analysis_mode: analysisMode,
                      model: selectedModel,
                      human_approved: humanApproved,
                      approval_note: "Approved via FinOps AI Optimization UI",
                    })
                  }
                  disabled={!readiness.live_inference_ready || !humanApproved || isEnriching}
                  className="px-3 py-1 rounded bg-violet-600 hover:bg-violet-700 text-white text-xs font-semibold disabled:opacity-40"
                >
                  {isEnriching ? "Enriching..." : "Enrich with Groq AI"}
                </button>
              </div>
            </div>
            {readiness.blocking_reasons.length > 0 && (
              <div className="text-[11px] text-violet-800">
                Governance gates active: {readiness.blocking_reasons.join(" ")}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Filters & Recommendations Table */}
      <div className="bg-white rounded-xl border border-slate-200 p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-sm font-bold text-navy-900">Optimization Recommendations</h4>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <select
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value)}
              className="border border-slate-200 rounded px-2 py-1 bg-white"
              aria-label="Category filter"
            >
              <option value="all">All Categories</option>
              <option value="cost_optimization">Cost Optimization</option>
              <option value="compute_rightsizing">Compute Rightsizing</option>
              <option value="reliability">Reliability</option>
              <option value="code_quality">Code Quality</option>
              <option value="observability">Observability</option>
              <option value="governance">Governance</option>
            </select>
            <select
              value={priorityFilter}
              onChange={(e) => setPriorityFilter(e.target.value)}
              className="border border-slate-200 rounded px-2 py-1 bg-white"
              aria-label="Priority filter"
            >
              <option value="all">All Priorities</option>
              <option value="Critical">Critical</option>
              <option value="High">High</option>
              <option value="Medium">Medium</option>
              <option value="Low">Low</option>
            </select>
            <select
              value={sourceFilter}
              onChange={(e) => setSourceFilter(e.target.value)}
              className="border border-slate-200 rounded px-2 py-1 bg-white"
              aria-label="Source filter"
            >
              <option value="all">All Sources</option>
              <option value="deterministic">Deterministic</option>
              <option value="ai_enriched">AI-Enriched</option>
            </select>
            <button
              type="button"
              disabled={filteredRecs.length === 0}
              onClick={() =>
                downloadRecommendationsExcel(
                  filteredRecs.map((r) => ({
                    provider: "DATABRICKS",
                    scope: data?.workspace_id ?? "unknown",
                    resource_identity: r.job_name || r.job_id || r.recommendation_id,
                    category: r.category,
                    priority: r.priority,
                    confidence: String(r.confidence_score ?? "medium"),
                    current_configuration: r.complexity_level ?? "N/A",
                    observed_evidence: r.evidence_summary,
                    recommended_changes: r.proposed_change,
                    estimated_savings: r.estimated_monthly_savings_usd ?? null,
                    currency: "USD",
                    savings_assumptions: r.assumptions.join("; "),
                    risks: r.risks_and_tradeoffs.join("; "),
                    implementation_steps: r.implementation_steps.join(" | "),
                    data_source: r.source_type,
                    recommendation_timestamp: data?.generated_at ?? new Date().toISOString(),
                    availability_status: r.estimated_monthly_savings_usd != null ? "available" : "unavailable",
                  })),
                  "databricks-optimization",
                  "Databricks Optimization"
                )
              }
              data-testid="databricks-download-excel"
              className="px-2.5 py-1 rounded border border-slate-200 bg-slate-50 hover:bg-slate-100 text-navy-900 font-semibold disabled:opacity-50"
            >
              Download Excel
            </button>
          </div>
        </div>

        {filteredRecs.length === 0 ? (
          <div className="py-8 text-center text-xs text-slate-500">
            No recommendations match the current filter. Click &ldquo;Generate Deterministic Recommendations&rdquo; to evaluate persisted D3–D5 evidence.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-[10px] uppercase font-bold text-slate-500">
                  <th className="py-2 px-3">Recommendation</th>
                  <th className="py-2 px-3">Job / Scope</th>
                  <th className="py-2 px-3">Complexity</th>
                  <th className="py-2 px-3">Priority</th>
                  <th className="py-2 px-3">Origin</th>
                  <th className="py-2 px-3">Est. Savings</th>
                  <th className="py-2 px-3 text-right">Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filteredRecs.map((rec) => (
                  <tr
                    key={rec.recommendation_id}
                    onClick={() => setSelectedRec(rec)}
                    className="hover:bg-slate-50 cursor-pointer"
                  >
                    <td className="py-2.5 px-3 font-semibold text-navy-900">
                      <div>{rec.title}</div>
                      <div className="text-[11px] font-normal text-slate-500">{rec.rule_id} · {rec.category}</div>
                    </td>
                    <td className="py-2.5 px-3 text-slate-700">
                      {rec.job_name || "Workspace Governance"}
                    </td>
                    <td className="py-2.5 px-3">
                      <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-slate-100 text-slate-700">
                        {rec.complexity_level || "Workspace"}
                      </span>
                    </td>
                    <td className="py-2.5 px-3">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                          rec.priority === "Critical" || rec.priority === "High"
                            ? "bg-amber-100 text-amber-800"
                            : "bg-sky-100 text-sky-800"
                        }`}
                      >
                        {rec.priority}
                      </span>
                    </td>
                    <td className="py-2.5 px-3">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                          rec.source_type === "ai_enriched"
                            ? "bg-violet-100 text-violet-800"
                            : "bg-emerald-100 text-emerald-800"
                        }`}
                      >
                        {rec.source_type === "ai_enriched" ? "AI-Enriched" : "Deterministic"}
                      </span>
                    </td>
                    <td className="py-2.5 px-3 text-slate-600">
                      {rec.estimated_monthly_savings_usd != null
                        ? `$${rec.estimated_monthly_savings_usd.toFixed(2)}/mo`
                        : "Unavailable"}
                    </td>
                    <td className="py-2.5 px-3 text-right">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          setSelectedRec(rec);
                        }}
                        className="text-violet-700 font-semibold hover:underline"
                      >
                        Inspect
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Job Complexity Table */}
      {(data?.complexity_assessments.length ?? 0) > 0 && (
        <div className="bg-white rounded-xl border border-slate-200 p-5 space-y-3">
          <h4 className="text-sm font-bold text-navy-900 flex items-center gap-2">
            <Layers className="w-4 h-4 text-indigo-600" />
            <span>Job Complexity Assessments ({data?.scoring_version})</span>
          </h4>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-[10px] uppercase font-bold text-slate-500">
                  <th className="py-2 px-3">Job</th>
                  <th className="py-2 px-3">Level</th>
                  <th className="py-2 px-3">Score</th>
                  <th className="py-2 px-3">Completeness</th>
                  <th className="py-2 px-3">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data?.complexity_assessments.map((a) => (
                  <tr key={a.job_id}>
                    <td className="py-2 px-3 font-semibold text-navy-900">
                      {a.job_name} <span className="font-mono text-[10px] text-slate-400">({a.job_id})</span>
                    </td>
                    <td className="py-2 px-3 font-semibold">{a.complexity_level}</td>
                    <td className="py-2 px-3">{a.total_score != null ? `${a.total_score}/100` : "N/A"}</td>
                    <td className="py-2 px-3">{Math.round(a.evidence_completeness * 100)}%</td>
                    <td className="py-2 px-3 text-slate-600">
                      {a.is_preliminary ? `Preliminary (${a.missing_signals.join(", ")})` : "Complete"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* FinOps AI Analysis Usage (Separated from Cloud Workload Tokens) */}
      {data && data.recent_invocations && data.recent_invocations.length > 0 && (
        <div className="bg-white rounded-xl border border-slate-200 p-5 space-y-3" data-testid="databricks-finops-ai-usage">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h4 className="text-sm font-bold text-navy-900">FinOps AI Analysis Usage (Internal Platform Telemetry)</h4>
              <p className="text-[11px] text-slate-500">
                Groq enrichment token usage is tracked separately from Databricks DBU and cloud workload token consumption. Cached hits report NULL tokens.
              </p>
            </div>
            <span className="px-2.5 py-1 rounded-full text-[11px] font-semibold bg-violet-50 text-violet-800 border border-violet-200">
              {data.recent_invocations.length} invocation(s)
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="py-2 px-3">Model</th>
                  <th className="py-2 px-3">Mode</th>
                  <th className="py-2 px-3 text-right">Prompt</th>
                  <th className="py-2 px-3 text-right">Completion</th>
                  <th className="py-2 px-3 text-right">Total</th>
                  <th className="py-2 px-3 text-right">Latency</th>
                  <th className="py-2 px-3">Cache</th>
                </tr>
              </thead>
              <tbody>
                {data.recent_invocations.map((inv) => (
                  <tr key={inv.invocation_id} className="border-b border-slate-100 font-mono text-[11px]">
                    <td className="py-2 px-3 font-sans font-medium text-slate-800">{inv.model}</td>
                    <td className="py-2 px-3 text-slate-600">{inv.analysis_mode}</td>
                    <td className="py-2 px-3 text-right text-slate-800">
                      {inv.prompt_tokens != null ? inv.prompt_tokens.toLocaleString() : "NULL"}
                    </td>
                    <td className="py-2 px-3 text-right text-slate-800">
                      {inv.completion_tokens != null ? inv.completion_tokens.toLocaleString() : "NULL"}
                    </td>
                    <td className="py-2 px-3 text-right font-semibold text-navy-900">
                      {inv.total_tokens != null ? inv.total_tokens.toLocaleString() : "NULL"}
                    </td>
                    <td className="py-2 px-3 text-right text-slate-600">
                      {inv.latency_ms != null ? `${inv.latency_ms.toLocaleString()} ms` : "NULL"}
                    </td>
                    <td className="py-2 px-3">
                      <span className={`px-1.5 py-0.5 rounded text-[10px] font-semibold ${
                        inv.cache_hit ? "bg-slate-100 text-slate-600" : "bg-emerald-50 text-emerald-700"
                      }`}>
                        {inv.cache_hit ? "cache_hit" : "live"}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* 9-Section Recommendation Detail Drawer */}
      {selectedRec && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 flex justify-end">
          <div className="bg-white w-full max-w-2xl h-full overflow-y-auto p-6 shadow-2xl space-y-5 text-xs">
            <div className="flex items-start justify-between gap-3 border-b border-slate-200 pb-3">
              <div>
                <div className="text-[11px] font-mono text-slate-500">
                  {selectedRec.recommendation_id} · {selectedRec.rule_id}
                </div>
                <h3 className="text-base font-bold text-navy-900 mt-0.5">{selectedRec.title}</h3>
              </div>
              <button
                onClick={() => setSelectedRec(null)}
                className="p-1.5 rounded-lg hover:bg-slate-100 text-slate-500"
                aria-label="Close recommendation drawer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* 1. Executive Summary */}
            <section className="space-y-1">
              <h5 className="font-bold text-slate-800 uppercase text-[10px]">1. Executive Summary</h5>
              <p className="text-slate-700">
                Category: <strong>{selectedRec.category}</strong> · Priority: <strong>{selectedRec.priority}</strong> ·
                Confidence: <strong>{Math.round(selectedRec.confidence_score * 100)}%</strong> · Origin:{" "}
                <strong>{selectedRec.source_type}</strong>
              </p>
            </section>

            {/* 2. Technical Evidence */}
            <section className="space-y-1">
              <h5 className="font-bold text-slate-800 uppercase text-[10px]">2. Technical Evidence</h5>
              <p className="text-slate-700">{selectedRec.evidence_summary}</p>
              <ul className="list-disc pl-4 text-slate-600 space-y-0.5">
                {selectedRec.evidence_references.map((ev, idx) => (
                  <li key={idx}>
                    [{ev.source_layer}] {ev.entity_type} ({ev.entity_id}): {ev.summary}
                  </li>
                ))}
              </ul>
            </section>

            {/* 3. Problem & Proposed Optimization */}
            <section className="space-y-1">
              <h5 className="font-bold text-slate-800 uppercase text-[10px]">3. Proposed Optimization</h5>
              <p className="text-slate-700"><strong>Problem:</strong> {selectedRec.problem_statement}</p>
              <p className="text-slate-700"><strong>Change:</strong> {selectedRec.proposed_change}</p>
              <ol className="list-decimal pl-4 text-slate-600 space-y-0.5">
                {selectedRec.implementation_steps.map((s, i) => (
                  <li key={i}>{s}</li>
                ))}
              </ol>
            </section>

            {/* 4. Before / After Code Comparison */}
            {selectedRec.code_comparison && (
              <section className="space-y-2">
                <div className="flex items-center justify-between">
                  <h5 className="font-bold text-slate-800 uppercase text-[10px] flex items-center gap-1.5">
                    <Code2 className="w-3.5 h-3.5 text-violet-600" />
                    <span>4. Code Comparison ({selectedRec.code_comparison.file_path})</span>
                  </h5>
                  <button
                    onClick={() =>
                      handleCopy(selectedRec.recommendation_id, selectedRec.code_comparison!.after_snippet)
                    }
                    className="px-2 py-0.5 rounded border border-slate-200 text-[11px] flex items-center gap-1"
                  >
                    {copiedId === selectedRec.recommendation_id ? (
                      <>
                        <Check className="w-3 h-3 text-emerald-600" />
                        <span>Copied</span>
                      </>
                    ) : (
                      <>
                        <Copy className="w-3 h-3" />
                        <span>Copy Proposed</span>
                      </>
                    )}
                  </button>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                  <pre className="p-2.5 rounded bg-red-50 border border-red-200 text-[11px] overflow-x-auto font-mono">
                    {selectedRec.code_comparison.before_snippet}
                  </pre>
                  <pre className="p-2.5 rounded bg-emerald-50 border border-emerald-200 text-[11px] overflow-x-auto font-mono">
                    {selectedRec.code_comparison.after_snippet}
                  </pre>
                </div>
              </section>
            )}

            {/* 5. Impact & Assumptions */}
            <section className="space-y-1">
              <h5 className="font-bold text-slate-800 uppercase text-[10px]">5. Impact &amp; Assumptions</h5>
              <p className="text-slate-700">
                Est. Monthly Savings:{" "}
                <strong>
                  {selectedRec.estimated_monthly_savings_usd != null
                    ? `$${selectedRec.estimated_monthly_savings_usd.toFixed(2)}`
                    : "Null (unavailable)"}
                </strong>{" "}
                — {selectedRec.savings_basis}
              </p>
            </section>

            {/* 6. Risks & Trade-offs */}
            <section className="space-y-1">
              <h5 className="font-bold text-slate-800 uppercase text-[10px]">6. Risks &amp; Trade-offs</h5>
              <ul className="list-disc pl-4 text-slate-600">
                {selectedRec.risks_and_tradeoffs.map((r, i) => (
                  <li key={i}>{r}</li>
                ))}
              </ul>
            </section>

            {/* 7. Delivery & Human Approval */}
            <section className="space-y-1">
              <h5 className="font-bold text-slate-800 uppercase text-[10px]">7. Delivery &amp; Approval</h5>
              <p className="text-slate-700">
                Effort: <strong>{selectedRec.implementation_effort}</strong> · Human Approval Required:{" "}
                <strong>{selectedRec.requires_human_approval ? "Yes (Zero Auto-Execution)" : "No"}</strong>
              </p>
            </section>

            {/* 8. Validation & Rollback */}
            <section className="space-y-1">
              <h5 className="font-bold text-slate-800 uppercase text-[10px]">8. Validation &amp; Rollback Plan</h5>
              <ul className="list-disc pl-4 text-slate-600">
                {selectedRec.validation_steps.map((v, i) => (
                  <li key={i}>{v}</li>
                ))}
              </ul>
              <p className="text-slate-700"><strong>Rollback:</strong> {selectedRec.rollback_plan}</p>
            </section>

            {/* 9. AI Provenance & Cache Key */}
            <section className="space-y-1 border-t border-slate-200 pt-3">
              <h5 className="font-bold text-slate-800 uppercase text-[10px] flex items-center gap-1">
                <Cpu className="w-3.5 h-3.5" />
                <span>9. AI Provenance &amp; Cache Key</span>
              </h5>
              <div className="font-mono text-[11px] text-slate-600 space-y-0.5">
                <div>Mode: {selectedRec.analysis_mode} | Provider: {selectedRec.provider || "deterministic"} | Model: {selectedRec.model || "n/a"}</div>
                <div>Rule: {selectedRec.rule_version} | Evidence: {selectedRec.evidence_version} | Cache: {selectedRec.cache_key}</div>
              </div>
            </section>
          </div>
        </div>
      )}
    </div>
  );
}

