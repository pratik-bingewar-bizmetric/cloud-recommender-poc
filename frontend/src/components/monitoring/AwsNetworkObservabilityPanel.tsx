"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Globe,
  Loader2,
  Network,
  RefreshCw,
  Shield,
  Terminal,
} from "lucide-react";
import {
  getAwsCloudTrailEvents,
  getAwsLogsObservability,
  getAwsNetworkIntelligence,
} from "@/lib/api";
import type {
  AwsCloudTrailResponse,
  AwsLogsResponse,
  AwsNetworkIntelligenceResponse,
} from "@/types/awsObservability";

interface AwsNetworkObservabilityPanelProps {
  connectionId: string;
  mode?: "network" | "logs";
}

export const AwsNetworkObservabilityPanel: React.FC<AwsNetworkObservabilityPanelProps> = ({
  connectionId,
  mode = "network",
}) => {
  const [regionFilter, setRegionFilter] = useState<string>("us-east-1,eu-north-1");
  const [days, setDays] = useState<number>(7);
  const [networkData, setNetworkData] = useState<AwsNetworkIntelligenceResponse | null>(null);
  const [logsData, setLogsData] = useState<AwsLogsResponse | null>(null);
  const [trailData, setTrailData] = useState<AwsCloudTrailResponse | null>(null);
  const [selectedGroup, setSelectedGroup] = useState<string>("");
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [loading, setLoading] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadNetwork = useCallback(
    async (refresh = false) => {
      setLoading(true);
      setErrorMsg(null);
      try {
        const res = await getAwsNetworkIntelligence(connectionId, {
          regions: regionFilter,
          days,
          refresh,
        });
        setNetworkData(res);
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : "Failed to load AWS network telemetry.");
      } finally {
        setLoading(false);
      }
    },
    [connectionId, days, regionFilter]
  );

  const loadLogsAndTrail = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [lg, ct] = await Promise.all([
        getAwsLogsObservability(connectionId, {
          regions: regionFilter,
          logGroupName: selectedGroup || undefined,
          searchQuery: searchQuery || undefined,
          limit: 50,
        }),
        getAwsCloudTrailEvents(connectionId, { regions: regionFilter, maxResults: 25 }),
      ]);
      setLogsData(lg);
      setTrailData(ct);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load CloudWatch Logs & CloudTrail.");
    } finally {
      setLoading(false);
    }
  }, [connectionId, regionFilter, searchQuery, selectedGroup]);

  useEffect(() => {
    if (!connectionId) return;
    if (mode === "network") {
      void loadNetwork(false);
    } else {
      void loadLogsAndTrail();
    }
  }, [connectionId, loadLogsAndTrail, loadNetwork, mode]);

  if (mode === "logs") {
    return (
      <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-4 shadow-2xs">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-bold text-navy-900 flex items-center gap-2">
              <Terminal className="w-4 h-4 text-brand-600" />
              <span>AWS CloudWatch Logs &amp; CloudTrail Audit Explorer</span>
            </h3>
            <p className="text-xs text-slate-500 mt-0.5">
              Dynamic log group discovery across us-east-1 &amp; eu-north-1 with secret redaction and CloudTrail LookupEvents.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={regionFilter}
              onChange={(e) => setRegionFilter(e.target.value)}
              className="px-2.5 py-1.5 rounded-lg border border-slate-200 text-xs bg-white"
            >
              <option value="us-east-1,eu-north-1">us-east-1 &amp; eu-north-1</option>
              <option value="us-east-1">us-east-1</option>
              <option value="eu-north-1">eu-north-1</option>
            </select>
            <select
              value={selectedGroup}
              onChange={(e) => setSelectedGroup(e.target.value)}
              className="px-2.5 py-1.5 rounded-lg border border-slate-200 text-xs bg-white max-w-[240px]"
            >
              <option value="">All discovered log groups ({logsData?.log_groups.length ?? 0})</option>
              {logsData?.log_groups.map((g) => (
                <option key={`${g.region}-${g.log_group_name}`} value={g.log_group_name}>
                  [{g.region}] {g.log_group_name}
                </option>
              ))}
            </select>
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Filter pattern..."
              className="px-2.5 py-1.5 rounded-lg border border-slate-200 text-xs w-40"
            />
            <button
              type="button"
              onClick={() => void loadLogsAndTrail()}
              disabled={loading}
              className="px-3 py-1.5 rounded-lg bg-slate-900 text-white text-xs font-semibold inline-flex items-center gap-1.5 hover:bg-slate-800 disabled:opacity-60"
            >
              {loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
              <span>Query Logs</span>
            </button>
          </div>
        </div>

        {errorMsg && (
          <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-800">{errorMsg}</div>
        )}

        {/* Log Events */}
        {logsData && logsData.events.length > 0 && (
          <div className="space-y-2">
            <div className="text-xs font-semibold text-navy-900">
              Redacted Log Events ({logsData.events.length})
            </div>
            <div className="max-h-64 overflow-y-auto border border-slate-200 rounded-lg divide-y divide-slate-100 text-xs">
              {logsData.events.map((ev, idx) => (
                <div key={`${ev.event_id || idx}`} className="p-2.5 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <div className="min-w-0">
                    <span className="font-mono text-[11px] text-slate-500 mr-2">
                      {new Date(ev.timestamp).toLocaleString()}
                    </span>
                    <span className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 font-semibold text-[10px] mr-2">
                      {ev.severity}
                    </span>
                    {ev.is_historical && (
                      <span className="px-1.5 py-0.5 rounded bg-amber-50 text-amber-800 text-[10px] font-semibold mr-2">
                        Historical (&gt;30d)
                      </span>
                    )}
                    <span className="font-mono text-navy-900 break-all">{ev.message_redacted}</span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* CloudTrail Audit Events */}
        {trailData && (
          <div className="space-y-2 pt-2 border-t border-slate-100">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-bold text-navy-900 flex items-center gap-1.5">
                <Shield className="w-3.5 h-3.5 text-brand-600" />
                CloudTrail Management Events ({trailData.events.length})
              </span>
              <span className="text-[11px] text-slate-500">{trailData.coverage_note}</span>
            </div>
            {trailData.events.length === 0 ? (
              <div className="text-xs text-slate-500 p-3 bg-slate-50 rounded-lg border border-slate-200">
                No CloudTrail management events returned for the selected scope.
              </div>
            ) : (
              <div className="overflow-x-auto border border-slate-200 rounded-lg">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-500 border-b border-slate-200">
                    <tr>
                      <th className="py-2 px-3">Time</th>
                      <th className="py-2 px-3">Region</th>
                      <th className="py-2 px-3">Event</th>
                      <th className="py-2 px-3">Type</th>
                      <th className="py-2 px-3">Actor</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {trailData.events.slice(0, 15).map((ev) => (
                      <tr key={`${ev.region}-${ev.event_id}`}>
                        <td className="py-2 px-3 font-mono text-[11px] text-slate-500">
                          {new Date(ev.event_time).toLocaleString()}
                        </td>
                        <td className="py-2 px-3 font-mono">{ev.region}</td>
                        <td className="py-2 px-3 font-semibold text-navy-900">{ev.event_name}</td>
                        <td className="py-2 px-3">
                          <span
                            className={`px-2 py-0.5 rounded text-[10px] font-semibold ${
                              ev.classification === "read_only"
                                ? "bg-emerald-50 text-emerald-700"
                                : ev.classification === "mutation"
                                ? "bg-amber-50 text-amber-800"
                                : "bg-slate-100 text-slate-600"
                            }`}
                          >
                            {ev.classification}
                          </span>
                        </td>
                        <td className="py-2 px-3 text-slate-600">{ev.actor || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </div>
    );
  }

  // Network Intelligence View
  const primaryNat = networkData?.nat_gateways[0];
  const natBytesChart =
    primaryNat?.metrics
      .find((m) => m.metric_name === "BytesInFromSource")
      ?.datapoints.map((p) => ({
        date: new Date(p.timestamp).toLocaleDateString(),
        bytesIn: p.value ?? 0,
      })) || [];

  return (
    <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-5 shadow-2xs">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-slate-100">
        <div>
          <h3 className="text-sm font-bold text-navy-900 flex items-center gap-2">
            <Network className="w-4 h-4 text-brand-600" />
            <span>AWS Network Intelligence (NAT Gateways, PrivateLink &amp; VPC Flow Logs)</span>
          </h3>
          <p className="text-xs text-slate-500 mt-0.5">
            Cached PostgreSQL telemetry served by default; click Sync Live Metrics to query AWS CloudWatch &amp; EC2 explicitly.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={regionFilter}
            onChange={(e) => setRegionFilter(e.target.value)}
            className="px-2.5 py-1.5 rounded-lg border border-slate-200 text-xs bg-white"
          >
            <option value="us-east-1,eu-north-1">us-east-1 &amp; eu-north-1</option>
            <option value="us-east-1">us-east-1</option>
            <option value="eu-north-1">eu-north-1</option>
          </select>
          <select
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
            className="px-2.5 py-1.5 rounded-lg border border-slate-200 text-xs bg-white"
          >
            <option value={7}>Last 7 days</option>
            <option value={14}>Last 14 days</option>
            <option value={30}>Last 30 days</option>
          </select>
          <button
            type="button"
            disabled={loading}
            onClick={() => void loadNetwork(true)}
            className="px-3 py-1.5 rounded-lg bg-brand-600 hover:bg-brand-700 text-white text-xs font-semibold inline-flex items-center gap-1.5 disabled:opacity-60"
          >
            {loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
            <span>Sync Live Metrics</span>
          </button>
        </div>
      </div>

      {errorMsg && (
        <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-800">{errorMsg}</div>
      )}

      {networkData && (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
            <div className="p-3 rounded-xl border border-slate-200 bg-slate-50/60">
              <div className="text-slate-500">NAT Gateways</div>
              <div className="text-lg font-bold text-navy-900 mt-0.5">{networkData.nat_gateways.length}</div>
            </div>
            <div className="p-3 rounded-xl border border-slate-200 bg-slate-50/60">
              <div className="text-slate-500">VPC Endpoints</div>
              <div className="text-lg font-bold text-navy-900 mt-0.5">{networkData.vpc_endpoints.length}</div>
            </div>
            <div className="p-3 rounded-xl border border-slate-200 bg-slate-50/60">
              <div className="text-slate-500">VPC Flow Logs</div>
              <div className="text-lg font-bold text-navy-900 mt-0.5">{networkData.flow_logs.length}</div>
            </div>
            <div className="p-3 rounded-xl border border-slate-200 bg-slate-50/60">
              <div className="text-slate-500">Data Source</div>
              <div className="text-xs font-semibold text-navy-900 mt-1 flex items-center gap-1">
                <Globe className="w-3.5 h-3.5 text-brand-600" />
                {networkData.data_source}
              </div>
            </div>
          </div>

          {natBytesChart.length > 0 && (
            <div className="border border-slate-200 rounded-xl p-4 space-y-2">
              <div className="flex items-center justify-between text-xs">
                <span className="font-bold text-navy-900 flex items-center gap-1.5">
                  <Activity className="w-4 h-4 text-brand-600" />
                  NAT Gateway BytesInFromSource ({primaryNat?.nat_gateway_id} &bull; {primaryNat?.region})
                </span>
                <span className="px-2 py-0.5 rounded bg-blue-50 text-blue-700 font-semibold text-[11px]">
                  {primaryNat?.utilization_classification}
                </span>
              </div>
              <div className="space-y-1.5">
                {(() => {
                  const maxBytes = Math.max(1, ...natBytesChart.map((d) => d.bytesIn));
                  return natBytesChart.map((pt) => {
                    const pct = Math.max(2, Math.round((pt.bytesIn / maxBytes) * 100));
                    return (
                      <div key={pt.date} className="flex items-center gap-3 text-[11px] font-mono">
                        <span className="w-24 text-slate-500 shrink-0">{pt.date}</span>
                        <div className="flex-1 h-4 bg-slate-100 rounded overflow-hidden">
                          <div
                            className="h-full bg-brand-600 rounded transition-all"
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                        <span className="w-28 text-right text-navy-900 shrink-0">
                          {pt.bytesIn.toLocaleString()} B
                        </span>
                      </div>
                    );
                  });
                })()}
              </div>
            </div>
          )}

          {networkData.flow_logs.length > 0 && (
            <div className="space-y-2">
              <div className="text-xs font-bold text-navy-900">VPC Flow Logs</div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                {networkData.flow_logs.map((fl) => (
                  <div key={fl.flow_log_id} className="p-3 rounded-xl border border-slate-200 bg-slate-50/50 space-y-1">
                    <div className="flex items-center justify-between">
                      <span className="font-mono font-bold text-navy-900">{fl.flow_log_id}</span>
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 font-semibold text-[10px]">
                        <CheckCircle2 className="w-3 h-3" />
                        {fl.verification_state}
                      </span>
                    </div>
                    <div className="text-slate-600">
                      VPC: <span className="font-mono">{fl.vpc_id}</span> &bull; Filter: <strong>{fl.traffic_type}</strong> &bull; Interval: {fl.aggregation_interval_seconds}s
                    </div>
                    <div className="text-slate-500">
                      Log Group: <span className="font-mono">{fl.log_group_name || "—"}</span> &bull; Rejected: {fl.rejected_events_count ?? "Not retrieved"}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {networkData.recommendations.length > 0 && (
            <div className="space-y-2">
              <div className="text-xs font-bold text-navy-900">Network FinOps Recommendations</div>
              <div className="space-y-2">
                {networkData.recommendations.map((rec) => (
                  <div key={rec.recommendation_id} className="p-3 rounded-xl border border-amber-200 bg-amber-50/50 text-xs space-y-1">
                    <div className="font-bold text-navy-900 flex items-center gap-1.5">
                      <AlertTriangle className="w-3.5 h-3.5 text-amber-600" />
                      <span>{rec.title}</span>
                      <span className="font-mono text-[11px] text-slate-500">({rec.resource_id} &bull; {rec.region})</span>
                    </div>
                    <div className="text-slate-700">{rec.evidence}</div>
                    <div className="text-slate-600">{rec.action_guidance}</div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
};
