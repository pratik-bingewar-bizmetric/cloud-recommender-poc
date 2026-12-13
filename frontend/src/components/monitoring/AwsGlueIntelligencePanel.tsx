"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Cpu,
  GitBranch,
  KeyRound,
  Loader2,
  RefreshCw,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import { getAwsGlueIntelligence } from "@/lib/api";
import type { AwsGlueIntelligenceResponse } from "@/types/awsGlue";

interface AwsGlueIntelligencePanelProps {
  connectionId: string;
}

export const AwsGlueIntelligencePanel: React.FC<AwsGlueIntelligencePanelProps> = ({
  connectionId,
}) => {
  const [data, setData] = useState<AwsGlueIntelligenceResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadGlue = useCallback(
    async (refresh = false) => {
      if (!connectionId) return;
      setLoading(true);
      setError(null);
      try {
        const res = await getAwsGlueIntelligence(connectionId, { refresh });
        setData(res);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load AWS Glue intelligence.");
      } finally {
        setLoading(false);
      }
    },
    [connectionId]
  );

  useEffect(() => {
    void loadGlue(false);
  }, [loadGlue]);

  return (
    <div className="bg-white rounded-2xl border border-slate-200/90 p-5 shadow-xs space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-slate-100">
        <div>
          <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
            <Cpu className="w-4 h-4 text-brand-600" />
            AWS Glue Jobs, Workflows &amp; Governance Intelligence
          </h3>
          <p className="text-xs text-slate-500 mt-0.5">
            Multi-region ETL &amp; Python Shell workloads, IAM role verification, redacted credential argument checks, and workflow DAG validation.
          </p>
        </div>

        <div className="flex items-center gap-2">
          {data && (
            <span className="px-2.5 py-1 rounded-md text-[11px] font-mono bg-slate-100 text-slate-700 border border-slate-200">
              Source: {data.data_source}
            </span>
          )}
          <button
            type="button"
            onClick={() => void loadGlue(true)}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-white border border-slate-200 hover:bg-slate-50 text-navy-900 disabled:opacity-50"
          >
            {loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
            Refresh Glue
          </button>
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {data && (
        <div className="space-y-5">
          {/* 1. Glue Jobs */}
          <div className="space-y-2">
            <div className="text-xs font-bold text-navy-900">
              Discovered Glue Jobs ({data.jobs.length}) &bull; Workflows ({data.workflows.length}) &bull; Triggers ({data.triggers.length})
            </div>
            {data.jobs.length === 0 ? (
              <div className="p-3 rounded-xl border border-slate-200 bg-slate-50 text-xs text-slate-500">
                No Glue jobs persisted in cache yet. Click &ldquo;Refresh Glue&rdquo; to inspect {data.scanned_regions.join(", ")}.
              </div>
            ) : (
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
                {data.jobs.map((job) => (
                  <div key={`${job.region}-${job.job_name}`} className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/50 space-y-2 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono font-bold text-navy-900 truncate">{job.job_name}</span>
                      <span
                        className={`px-2 py-0.5 rounded font-semibold text-[10px] shrink-0 ${
                          job.role_status === "ROLE_NOT_FOUND"
                            ? "bg-rose-50 text-rose-700 border border-rose-200"
                            : job.role_status === "ROLE_AVAILABLE"
                            ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                            : "bg-amber-50 text-amber-800 border border-amber-200"
                        }`}
                      >
                        {job.role_status}
                      </span>
                    </div>

                    <div className="text-slate-600 flex flex-wrap gap-x-3 gap-y-1">
                      <span>Type: <strong>{job.job_category}</strong> ({job.command_name})</span>
                      <span>Region: <span className="font-mono">{job.region}</span></span>
                      <span>Glue: <strong>{job.glue_version ?? "unknown"}</strong></span>
                      <span>
                        Compute:{" "}
                        <strong>
                          {job.job_category === "python_shell"
                            ? `${job.max_capacity ?? 0.0625} DPU`
                            : `${job.worker_type ?? "G.1X"} x ${job.number_of_workers ?? "?"}`}
                        </strong>
                      </span>
                    </div>

                    <div className="text-[11px] text-slate-500">
                      Role: <span className="font-mono">{job.role_name ?? "unknown"}</span> &bull; Run History:{" "}
                      <strong>{job.run_history_status}</strong> ({job.recent_runs.length} runs)
                    </div>

                    {job.sensitive_argument_keys.length > 0 && (
                      <div className="p-2 rounded-lg bg-rose-50/80 border border-rose-200 text-[11px] text-rose-900 flex items-center gap-1.5">
                        <KeyRound className="w-3.5 h-3.5 shrink-0 text-rose-600" />
                        <span>
                          Sensitive argument keys flagged (values redacted):{" "}
                          <span className="font-mono">{job.sensitive_argument_keys.join(", ")}</span>
                        </span>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* 2. Workflows & Broken Dependencies */}
          {data.workflows.length > 0 && (
            <div className="space-y-2">
              <div className="text-xs font-bold text-navy-900 flex items-center gap-1.5">
                <GitBranch className="w-3.5 h-3.5 text-brand-600" />
                Glue Workflows &amp; Dependency Validation ({data.workflows.length})
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                {data.workflows.map((wf) => (
                  <div key={`${wf.region}-${wf.workflow_name}`} className="p-3 rounded-xl border border-slate-200 bg-slate-50/50 space-y-1.5">
                    <div className="flex items-center justify-between">
                      <span className="font-mono font-bold text-navy-900">{wf.workflow_name}</span>
                      <span className="font-mono text-[10px] text-slate-500">{wf.region}</span>
                    </div>
                    <div className="text-slate-600">
                      Nodes: {wf.nodes.length} &bull; Edges: {wf.edges.length}
                    </div>
                    {wf.broken_dependencies.length > 0 && (
                      <div className="p-2 rounded bg-amber-50 border border-amber-200 text-amber-900 text-[11px]">
                        Broken dependency:{" "}
                        {wf.broken_dependencies.map((b) => `${b.missing_job} (missing in ${b.region})`).join(", ")}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* 3. Governance & Optimization */}
          {(data.governance_findings.length > 0 || data.optimization_recommendations.length > 0) && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 text-xs">
              <div className="space-y-2">
                <div className="font-bold text-navy-900 flex items-center gap-1.5">
                  <ShieldAlert className="w-3.5 h-3.5 text-rose-600" />
                  Glue Governance Findings ({data.governance_findings.length})
                </div>
                <div className="space-y-2 max-h-60 overflow-y-auto">
                  {data.governance_findings.map((f) => (
                    <div key={f.finding_id} className="p-2.5 rounded-xl border border-rose-200 bg-rose-50/40 space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold text-navy-900">{f.title}</span>
                        <span className="px-1.5 py-0.5 rounded bg-rose-100 text-rose-800 text-[10px] uppercase font-semibold">
                          {f.severity}
                        </span>
                      </div>
                      <p className="text-slate-600">{f.evidence}</p>
                      <p className="text-[11px] text-slate-500">{f.advisory_guidance}</p>
                    </div>
                  ))}
                </div>
              </div>

              <div className="space-y-2">
                <div className="font-bold text-navy-900 flex items-center gap-1.5">
                  <Sparkles className="w-3.5 h-3.5 text-brand-600" />
                  Deterministic Glue Optimization ({data.optimization_recommendations.length})
                </div>
                <div className="space-y-2 max-h-60 overflow-y-auto">
                  {data.optimization_recommendations.map((r) => (
                    <div key={r.recommendation_id} className="p-2.5 rounded-xl border border-slate-200 bg-slate-50/60 space-y-1">
                      <div className="font-bold text-navy-900">
                        {r.job_name}: {r.title}
                      </div>
                      <p className="text-slate-600">{r.evidence}</p>
                      <p className="text-[11px] text-slate-500">{r.advisory_guidance}</p>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};

