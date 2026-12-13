"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Archive,
  HardDrive,
  Loader2,
  RefreshCw,
  Server,
  ShieldAlert,
  Zap,
} from "lucide-react";
import { getAwsComputeStorageIntelligence } from "@/lib/api";
import type { AwsComputeStorageLambdaResponse } from "@/types/awsComputeStorage";

interface AwsComputeStoragePanelProps {
  connectionId: string;
}

export const AwsComputeStoragePanel: React.FC<AwsComputeStoragePanelProps> = ({
  connectionId,
}) => {
  const [data, setData] = useState<AwsComputeStorageLambdaResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadData = useCallback(
    async (refresh = false) => {
      if (!connectionId) return;
      setLoading(true);
      setError(null);
      try {
        const res = await getAwsComputeStorageIntelligence(connectionId, { refresh });
        setData(res);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load AWS compute, Lambda, and S3 intelligence.");
      } finally {
        setLoading(false);
      }
    },
    [connectionId]
  );

  useEffect(() => {
    void loadData(false);
  }, [loadData]);

  return (
    <div className="bg-white rounded-2xl border border-slate-200/90 p-5 shadow-xs space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-slate-100">
        <div>
          <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
            <Server className="w-4 h-4 text-brand-600" />
            AWS Compute, Lambda Lifecycle, S3 Storage &amp; Governance
          </h3>
          <p className="text-xs text-slate-500 mt-0.5">
            Current vs historical EC2/EBS signals, Lambda runtime deprecation governance, historical log retention, and S3 bucket inventory.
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
            onClick={() => void loadData(true)}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-white border border-slate-200 hover:bg-slate-50 text-navy-900 disabled:opacity-50"
          >
            {loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
            Refresh Compute &amp; Storage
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
          {/* 1. EC2 / EBS Current vs Historical Summary */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
            <div className="p-3 rounded-xl border border-slate-200 bg-slate-50/60">
              <div className="text-slate-500">Current EC2 / EBS / Snaps</div>
              <div className="text-sm font-bold font-mono text-navy-900 mt-0.5">
                {data.ec2_ebs.current_instances_count} / {data.ec2_ebs.current_volumes_count} / {data.ec2_ebs.current_snapshots_count}
              </div>
            </div>
            <div className="p-3 rounded-xl border border-slate-200 bg-slate-50/60">
              <div className="text-slate-500">Historical Metric-Only Signals</div>
              <div className="text-sm font-bold font-mono text-navy-900 mt-0.5">
                {data.ec2_ebs.historical_metric_only_resources.length}
              </div>
            </div>
            <div className="p-3 rounded-xl border border-slate-200 bg-slate-50/60">
              <div className="text-slate-500">Lambda Functions</div>
              <div className="text-sm font-bold font-mono text-navy-900 mt-0.5">
                {data.lambda_functions.length} ({data.historical_lambda_log_groups.length} log groups)
              </div>
            </div>
            <div className="p-3 rounded-xl border border-slate-200 bg-slate-50/60">
              <div className="text-slate-500">S3 Buckets</div>
              <div className="text-sm font-bold font-mono text-navy-900 mt-0.5">
                {data.s3_buckets.length}
              </div>
            </div>
          </div>

          <p className="text-[11px] text-slate-500">{data.ec2_ebs.telemetry_note}</p>

          {/* 2. Lambda Functions */}
          {data.lambda_functions.length > 0 && (
            <div className="space-y-2">
              <div className="text-xs font-bold text-navy-900 flex items-center gap-1.5">
                <Zap className="w-3.5 h-3.5 text-amber-600" />
                AWS Lambda Functions &amp; Runtime Lifecycle ({data.lambda_functions.length})
              </div>
              <div className="overflow-x-auto border border-slate-200 rounded-xl">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-500 border-b border-slate-200">
                    <tr>
                      <th className="py-2 px-3">Function</th>
                      <th className="py-2 px-3">Region</th>
                      <th className="py-2 px-3">Runtime</th>
                      <th className="py-2 px-3">Memory / Timeout</th>
                      <th className="py-2 px-3">IAM Role Status</th>
                      <th className="py-2 px-3">IaC Stack</th>
                      <th className="py-2 px-3">Lifecycle</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {data.lambda_functions.map((fn) => (
                      <tr key={`${fn.region}-${fn.function_name}`}>
                        <td className="py-2 px-3 font-mono font-semibold text-navy-900">{fn.function_name}</td>
                        <td className="py-2 px-3 font-mono">{fn.region}</td>
                        <td className="py-2 px-3 font-mono">{fn.runtime ?? "unknown"}</td>
                        <td className="py-2 px-3 font-mono">{fn.memory_mb ?? "?"} MB / {fn.timeout_seconds ?? "?"}s</td>
                        <td className="py-2 px-3 font-mono text-[11px]">
                          <span className={fn.role_status === "ROLE_NOT_FOUND" ? "text-rose-700 font-semibold" : "text-slate-600"}>
                            {fn.role_status}
                          </span>
                        </td>
                        <td className="py-2 px-3 font-mono text-[11px] text-slate-600">{fn.cfn_stack_name ?? "Standalone"}</td>
                        <td className="py-2 px-3">
                          <span
                            className={`px-2 py-0.5 rounded text-[10px] font-semibold ${
                              fn.runtime_lifecycle_status === "DEPRECATED"
                                ? "bg-rose-50 text-rose-700 border border-rose-200"
                                : fn.runtime_lifecycle_status === "SUPPORTED"
                                ? "bg-emerald-50 text-emerald-700"
                                : "bg-amber-50 text-amber-800"
                            }`}
                          >
                            {fn.runtime_lifecycle_status}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* 3. S3 Buckets & Unified Governance Findings */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 text-xs">
            <div className="space-y-2">
              <div className="font-bold text-navy-900 flex items-center gap-1.5">
                <HardDrive className="w-3.5 h-3.5 text-brand-600" />
                S3 Buckets ({data.s3_buckets.length})
              </div>
              <div className="space-y-1.5 max-h-56 overflow-y-auto border border-slate-200 rounded-xl p-2.5 bg-slate-50/40">
                {data.s3_buckets.map((b) => (
                  <div key={b.bucket_name} className="flex items-center justify-between gap-2 p-2 rounded bg-white border border-slate-200">
                    <span className="font-mono font-semibold text-navy-900 truncate">{b.bucket_name}</span>
                    <span className="font-mono text-[11px] text-slate-500 shrink-0">{b.region ?? "global"}</span>
                  </div>
                ))}
              </div>
            </div>

            <div className="space-y-2">
              <div className="font-bold text-navy-900 flex items-center gap-1.5">
                <ShieldAlert className="w-3.5 h-3.5 text-rose-600" />
                Unified Compute &amp; Storage Governance ({data.unified_governance_findings.length})
              </div>
              <div className="space-y-2 max-h-56 overflow-y-auto">
                {data.unified_governance_findings.map((f) => (
                  <div key={f.finding_id} className="p-2.5 rounded-xl border border-amber-200 bg-amber-50/40 space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-bold text-navy-900">{f.service.toUpperCase()} &bull; {f.category_type}</span>
                      <span className="px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 text-[10px] uppercase font-semibold">
                        {f.severity}
                      </span>
                    </div>
                    <p className="text-slate-700">{f.evidence}</p>
                    <p className="text-[11px] text-slate-500">{f.remediation_prerequisites}</p>
                  </div>
                ))}
              </div>
            </div>
          </div>

          {/* 4. CloudFormation Stacks */}
          {data.cloudformation_stacks && data.cloudformation_stacks.length > 0 && (
            <div className="space-y-2">
              <div className="text-xs font-bold text-navy-900">
                CloudFormation Stacks ({data.cloudformation_stacks.length})
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2 text-xs">
                {data.cloudformation_stacks.map((st) => (
                  <div key={`${st.region}-${st.stack_name}`} className="p-2.5 rounded-xl border border-slate-200 bg-slate-50/50">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono font-semibold text-navy-900 truncate">{st.stack_name}</span>
                      <span className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 text-[10px] font-mono">
                        {st.stack_status} &bull; Drift: {st.drift_status}
                      </span>
                    </div>
                    {st.failure_reason && (
                      <div className="mt-1 text-[11px] text-rose-700">
                        {st.failed_resource_logical_id}: {st.failure_reason}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* 5. Historical Lambda Log Groups */}
          {data.historical_lambda_log_groups.length > 0 && (
            <div className="text-[11px] text-slate-600 flex items-center gap-1.5">
              <Archive className="w-3.5 h-3.5 text-slate-500 shrink-0" />
              <span>
                {data.historical_lambda_log_groups.length} Lambda log group(s) discovered;{" "}
                {data.historical_lambda_log_groups.filter((l) => l.classification === "HISTORICAL_OR_POSSIBLE_ORPHAN").length}{" "}
                labeled as historical / possible orphan (retention never altered automatically).
              </span>
            </div>
          )}
        </div>
      )}
    </div>
  );
};

