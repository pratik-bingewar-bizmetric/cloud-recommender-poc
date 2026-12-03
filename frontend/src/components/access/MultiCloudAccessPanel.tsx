"use client";

import React, { useCallback, useEffect, useState } from "react";
import { KeyRound, Loader2, ShieldCheck } from "lucide-react";
import { getWorkloadPermissions, listNormalizedWorkloads } from "@/lib/api";
import type {
  NormalizedWorkloadSummary,
  WorkloadPermissionsResponse,
} from "@/types/accessRequests";
import { RequestAccessButton } from "./RequestAccessButton";

interface MultiCloudAccessPanelProps {
  provider: string;
  title?: string;
  onViewRequest?: (requestId: string) => void;
  onNavigateToSettings?: () => void;
}

export const MultiCloudAccessPanel: React.FC<MultiCloudAccessPanelProps> = ({
  provider,
  title = "Workload Permissions & One-Click Access Requests",
  onViewRequest,
  onNavigateToSettings,
}) => {
  const [workloads, setWorkloads] = useState<NormalizedWorkloadSummary[]>([]);
  const [selectedPerms, setSelectedPerms] = useState<Record<string, WorkloadPermissionsResponse>>({});
  const [loading, setLoading] = useState<boolean>(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await listNormalizedWorkloads({ provider });
      setWorkloads(res.workloads);
      const restricted = res.workloads.filter((w) => w.restricted_capabilities_count > 0).slice(0, 5);
      const permsEntries = await Promise.all(
        restricted.map(async (w) => {
          try {
            const p = await getWorkloadPermissions(w.workload_key);
            return [w.workload_key, p] as const;
          } catch {
            return null;
          }
        })
      );
      const map: Record<string, WorkloadPermissionsResponse> = {};
      for (const entry of permsEntries) {
        if (entry) map[entry[0]] = entry[1];
      }
      setSelectedPerms(map);
    } catch {
      setWorkloads([]);
    } finally {
      setLoading(false);
    }
  }, [provider]);

  useEffect(() => {
    void load();
  }, [load]);

  if (loading) {
    return (
      <div className="p-4 rounded-xl border border-slate-200 bg-white flex items-center gap-2 text-xs text-slate-500">
        <Loader2 className="w-4 h-4 animate-spin text-brand-600" />
        <span>Checking {provider.toUpperCase()} workload permission intelligence...</span>
      </div>
    );
  }

  const restrictedWorkloads = workloads.filter((w) => w.restricted_capabilities_count > 0);
  if (workloads.length === 0 || restrictedWorkloads.length === 0) {
    return (
      <div className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/70 flex items-center justify-between gap-2 text-xs text-slate-600">
        <span className="flex items-center gap-2">
          <ShieldCheck className="w-4 h-4 text-emerald-600 shrink-0" />
          <span>
            {workloads.length === 0
              ? `No ${provider.toUpperCase()} workloads with confirmed missing permissions are currently persisted.`
              : `All ${workloads.length} discovered ${provider.toUpperCase()} workload(s) have required read-only permissions.`}
          </span>
        </span>
      </div>
    );
  }

  return (
    <div className="p-4 rounded-xl border border-slate-200 bg-white space-y-3">
      <div className="flex items-center gap-2 text-xs font-bold text-navy-900">
        <KeyRound className="w-4 h-4 text-brand-600" />
        <span>{title}</span>
      </div>
      <div className="space-y-2.5">
        {restrictedWorkloads.slice(0, 5).map((w) => {
          const perms = selectedPerms[w.workload_key];
          return (
            <div key={w.workload_key} className="p-3 rounded-lg border border-slate-200 bg-slate-50/60 space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="font-semibold text-navy-900">{w.workload_name}</span>
                <span className="text-[11px] text-slate-500">{w.workload_type}</span>
              </div>
              {perms?.restricted_capabilities.map((cap) => (
                <RequestAccessButton
                  key={`${w.workload_key}-${cap.capability}`}
                  connectionId={w.connection_id}
                  provider={w.provider}
                  workloadId={w.workload_id}
                  workloadName={w.workload_name}
                  capability={cap.capability}
                  requiredPermission={cap.required_permission}
                  availabilityStatus={cap.availability_status}
                  approverName={perms.owner_resolution.access_approver_name}
                  approverEmail={perms.owner_resolution.access_approver_email}
                  activeRequestId={cap.active_request_id}
                  activeRequestStatus={cap.active_request_status}
                  onViewRequest={onViewRequest}
                  onNavigateToSettings={onNavigateToSettings}
                  onSuccess={() => void load()}
                />
              ))}
            </div>
          );
        })}
      </div>
    </div>
  );
};
