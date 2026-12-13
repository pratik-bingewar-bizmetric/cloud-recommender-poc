"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Database,
  DollarSign,
  HardDrive,
  Loader2,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";
import { getAwsDatabaseIntelligence } from "@/lib/api";
import type { AwsDatabaseIntelligenceResponse } from "@/types/awsDatabases";

interface AwsDatabaseIntelligencePanelProps {
  connectionId: string;
}

export const AwsDatabaseIntelligencePanel: React.FC<AwsDatabaseIntelligencePanelProps> = ({
  connectionId,
}) => {
  const [data, setData] = useState<AwsDatabaseIntelligenceResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadData = useCallback(
    async (refresh = false, includeMetrics = false) => {
      if (!connectionId) return;
      setLoading(true);
      setError(null);
      try {
        const res = await getAwsDatabaseIntelligence(connectionId, { refresh, includeMetrics });
        setData(res);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load AWS database intelligence.");
      } finally {
        setLoading(false);
      }
    },
    [connectionId]
  );

  useEffect(() => {
    void loadData(false, false);
  }, [loadData]);

  return (
    <div className="bg-white rounded-2xl border border-slate-200/90 p-5 shadow-xs space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-slate-100">
        <div>
          <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
            <Database className="w-4 h-4 text-brand-600" />
            AWS Database &amp; Redshift Serverless Intelligence
          </h3>
          <p className="text-xs text-slate-500 mt-0.5">
            Multi-region inventory (RDS, Aurora, DocumentDB, DynamoDB, Redshift, ElastiCache, MemoryDB), Redshift Serverless workgroups/namespaces, and CloudWatch descriptors.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {data && (
            <span className="px-2.5 py-1 rounded-md text-[11px] font-mono bg-slate-100 text-slate-700 border border-slate-200">
              Source: {data.data_source}
            </span>
          )}
          <button
            type="button"
            onClick={() => void loadData(true, false)}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-white border border-slate-200 hover:bg-slate-50 text-navy-900 disabled:opacity-50"
          >
            {loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
            Refresh Inventory
          </button>
          <button
            type="button"
            onClick={() => void loadData(true, true)}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-brand-600 hover:bg-brand-700 text-white disabled:opacity-50"
          >
            <Activity className="w-3.5 h-3.5" />
            Retrieve Approved Metrics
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
          {/* 1. Service x Region Discovery Matrix */}
          {data.service_region_matrix.length > 0 && (
            <div className="space-y-2">
              <div className="text-xs font-bold text-navy-900">
                Verified Database Service Coverage ({data.scanned_regions.join(", ")})
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
                {data.service_region_matrix.map((cell) => (
                  <div
                    key={`${cell.service}-${cell.region}`}
                    className="p-2.5 rounded-lg border border-slate-200 bg-slate-50/60"
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="font-mono font-semibold text-navy-900">{cell.service}</span>
                      <span className="font-mono text-[10px] text-slate-500">{cell.region}</span>
                    </div>
                    <div className="mt-1 flex items-center justify-between text-[11px]">
                      <span
                        className={`px-1.5 py-0.5 rounded font-semibold ${
                          cell.status === "DISCOVERED"
                            ? "bg-emerald-50 text-emerald-700"
                            : cell.status === "NO_RESOURCES_IN_VERIFIED_SCOPE"
                            ? "bg-slate-100 text-slate-600"
                            : "bg-amber-50 text-amber-800"
                        }`}
                      >
                        {cell.status === "NO_RESOURCES_IN_VERIFIED_SCOPE" ? "Empty Scope" : cell.status}
                      </span>
                      <span className="font-mono text-slate-700">{cell.resource_count}</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* 2. Redshift Serverless Workgroups & Namespaces */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="space-y-2">
              <div className="text-xs font-bold text-navy-900">
                Redshift Serverless Workgroups ({data.redshift_workgroups.length})
              </div>
              {data.redshift_workgroups.length === 0 ? (
                <div className="p-3 rounded-xl border border-slate-200 bg-slate-50 text-xs text-slate-500">
                  No Redshift Serverless workgroups discovered in verified regions.
                </div>
              ) : (
                data.redshift_workgroups.map((wg) => (
                  <div key={wg.workgroup_id} className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/50 space-y-1.5 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono font-bold text-navy-900">{wg.workgroup_name}</span>
                      <span className="px-2 py-0.5 rounded bg-blue-50 text-blue-700 font-semibold text-[10px]">
                        {wg.status} &bull; {wg.region}
                      </span>
                    </div>
                    <div className="text-slate-600">
                      Namespace: <span className="font-mono">{wg.namespace_name ?? "Unlinked"}</span> &bull; Base Capacity:{" "}
                      <strong>{wg.base_capacity_rpu ?? "Unknown"} RPU</strong>
                      {wg.max_capacity_rpu ? ` / Max ${wg.max_capacity_rpu} RPU` : ""}
                    </div>
                    <div className="flex flex-wrap gap-2 text-[11px] font-mono">
                      <span className="px-2 py-0.5 rounded bg-white border border-slate-200">
                        Publicly Accessible: {String(wg.publicly_accessible ?? "unknown")}
                      </span>
                      <span className="px-2 py-0.5 rounded bg-white border border-slate-200">
                        SSL Required: {String(wg.require_ssl ?? "unknown")}
                      </span>
                      <span className="px-2 py-0.5 rounded bg-white border border-slate-200">
                        Tags: {wg.tags.length}
                      </span>
                    </div>
                    <p className="text-[11px] text-slate-500">{wg.status_note}</p>
                  </div>
                ))
              )}
            </div>

            <div className="space-y-2">
              <div className="text-xs font-bold text-navy-900">
                Redshift Serverless Namespaces ({data.redshift_namespaces.length})
              </div>
              {data.redshift_namespaces.length === 0 ? (
                <div className="p-3 rounded-xl border border-slate-200 bg-slate-50 text-xs text-slate-500">
                  No Redshift Serverless namespaces discovered in verified regions.
                </div>
              ) : (
                data.redshift_namespaces.map((ns) => (
                  <div key={ns.namespace_id} className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/50 space-y-1.5 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono font-bold text-navy-900">{ns.namespace_name}</span>
                      <span className="px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 font-semibold text-[10px]">
                        {ns.status} &bull; {ns.region}
                      </span>
                    </div>
                    <div className="text-slate-600">
                      Default DB: <span className="font-mono">{ns.db_name ?? "unknown"}</span> &bull; Audit Log Exports:{" "}
                      <strong>{ns.log_exports.length > 0 ? ns.log_exports.join(", ") : "None Configured"}</strong>
                    </div>
                    <div className="flex flex-wrap gap-2 text-[11px] font-mono">
                      <span className="px-2 py-0.5 rounded bg-white border border-slate-200">
                        Usage Limits (RPU-hours): {data.redshift_usage_limits.length}
                      </span>
                      <span className="px-2 py-0.5 rounded bg-white border border-slate-200">
                        Recovery Points: {data.recovery_points.length}
                      </span>
                      <span className="px-2 py-0.5 rounded bg-white border border-slate-200">
                        Snapshots: {data.snapshots.length}
                      </span>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>

          {/* 3. CloudWatch Metrics & Recovery Points */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/40 space-y-2 text-xs">
              <div className="font-bold text-navy-900 flex items-center justify-between">
                <span className="flex items-center gap-1.5">
                  <Activity className="w-3.5 h-3.5 text-brand-600" />
                  CloudWatch Metrics ({data.metric_series.length})
                </span>
                <span className="text-[11px] font-mono text-slate-500">
                  ChargedSeconds: {data.charged_seconds_descriptor_present ? "Descriptor Verified" : "Not Observed"}
                </span>
              </div>
              {data.metric_series.length === 0 ? (
                <div className="text-slate-500">
                  Telemetry unavailable in cache. Click &ldquo;Refresh Inventory&rdquo; or &ldquo;Retrieve Approved Metrics&rdquo; (never displays fake zero usage).
                </div>
              ) : (
                <div className="space-y-1.5 max-h-48 overflow-y-auto">
                  {data.metric_series.map((s, idx) => (
                    <div key={`${s.metric_name}-${idx}`} className="p-2 rounded bg-white border border-slate-200 flex items-center justify-between gap-2">
                      <div>
                        <div className="font-mono font-semibold text-navy-900">
                          {s.metric_name} ({s.statistic})
                        </div>
                        <div className="text-[10px] text-slate-500">
                          {Object.entries(s.dimensions).map(([k, v]) => `${k}=${v}`).join(", ")}
                        </div>
                      </div>
                      <span className="px-2 py-0.5 rounded text-[10px] font-mono bg-slate-100 text-slate-700">
                        {s.collection_status} ({s.datapoints.length} pts)
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/40 space-y-2 text-xs">
              <div className="font-bold text-navy-900 flex items-center gap-1.5">
                <DollarSign className="w-3.5 h-3.5 text-emerald-600" />
                Database Financial Attribution &amp; Backup Metadata
              </div>
              <div className="text-slate-700">
                Billed Spend:{" "}
                <strong>
                  {data.cost_summary.billed_attribution_available && data.cost_summary.actual_billed_spend_usd != null
                    ? `$${data.cost_summary.actual_billed_spend_usd.toFixed(2)}`
                    : "Pending Approved Cost Explorer Attribution"}
                </strong>
              </div>
              <div className="text-slate-600 flex items-center gap-1.5">
                <HardDrive className="w-3.5 h-3.5 text-slate-500 shrink-0" />
                <span>
                  {data.recovery_points.length} recovery point(s) &amp; {data.snapshots.length} manual snapshot(s) tracked (sizes are not summed as independently billed storage).
                </span>
              </div>
              <ul className="list-disc list-inside text-[11px] text-slate-500 space-y-0.5">
                {data.cost_summary.attribution_notes.map((n, i) => (
                  <li key={i}>{n}</li>
                ))}
              </ul>
            </div>
          </div>

          {/* 4. Advisory Governance Findings */}
          {data.governance_findings.length > 0 && (
            <div className="space-y-2">
              <div className="text-xs font-bold text-navy-900 flex items-center gap-1.5">
                <ShieldAlert className="w-3.5 h-3.5 text-amber-600" />
                Advisory Database Governance Findings ({data.governance_findings.length})
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 text-xs">
                {data.governance_findings.map((f) => (
                  <div key={f.finding_id} className="p-3 rounded-xl border border-amber-200 bg-amber-50/40 space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-bold text-navy-900">{f.title}</span>
                      <span className="px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 text-[10px] font-semibold uppercase">
                        {f.severity} &bull; Advisory
                      </span>
                    </div>
                    <p className="text-slate-600">{f.evidence}</p>
                    <p className="text-[11px] text-slate-500">{f.advisory_guidance}</p>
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

