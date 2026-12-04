"use client";

import React from "react";
import { Boxes, CalendarClock, Database, Globe2 } from "lucide-react";
import type { CloudConnection } from "@/types";
import { DataAvailability, NULL_LABEL } from "@/lib/availability";
import {
  CompositionSegment,
  DiscoveryState,
  dataSourceAvailability,
  permissionHealth,
} from "@/lib/configurationSummary";
import { MetricCard } from "./shared/MetricCard";
import { DashboardGrid } from "./shared/DashboardGrid";
import { ChartCard } from "./shared/ChartCard";
import { DonutChart } from "./shared/DonutChart";
import { ResourceStatusIndicator, toResourceStatus } from "./shared/ResourceStatusIndicator";
import { formatObservedAt } from "./shared/DataFreshnessIndicator";
import { MetricValue } from "./shared/MetricValue";
import type { AwsDiscoveryResponse } from "@/types";

export interface ConfigurationSummaryProps {
  connection: CloudConnection | null | undefined;
  scopeName: string | null;
  scopeId: string | null;
  region: string | null;
  discovery: DiscoveryState;
  resourceCount: number | null;
  regionsScanned: number | null;
  lastDiscoveryAt: string | null;
  composition: CompositionSegment[];
  aws: Pick<AwsDiscoveryResponse, "services_status"> | null;
  /** Reason shown when discovery is not supported for this provider in this view. */
  discoveryUnsupportedReason?: string | null;
  regionsDescription?: string;
}

const DISCOVERY_LABEL: Record<DiscoveryState, string> = {
  loading: "Discovering…",
  complete: "Complete",
  not_run: "Not run yet",
  failed: "Failed",
};

function discoveryAvailability(state: DiscoveryState, unsupported: boolean): DataAvailability {
  if (unsupported) return "unsupported";
  if (state === "loading") return "loading";
  if (state === "failed") return "provider_error";
  if (state === "not_run") return "not_queried";
  return "available";
}

/** Design 02 summary: configuration grid, discovery KPIs and (only with real evidence) a composition chart. */
export const ConfigurationSummary: React.FC<ConfigurationSummaryProps> = ({
  connection,
  scopeName,
  scopeId,
  region,
  discovery,
  resourceCount,
  regionsScanned,
  lastDiscoveryAt,
  composition,
  aws,
  discoveryUnsupportedReason,
  regionsDescription,
}) => {
  const perm = permissionHealth(connection);
  const sources = dataSourceAvailability(connection, aws);
  const unsupported = Boolean(discoveryUnsupportedReason);
  const dState = discoveryAvailability(discovery, unsupported);
  const dReason = discoveryUnsupportedReason ?? undefined;
  const lastAt = formatObservedAt(lastDiscoveryAt);

  const Field: React.FC<{ label: string; children: React.ReactNode; testId: string }> = ({ label, children, testId }) => (
    <div className="min-w-0" data-testid={testId}>
      <dt className="text-xs font-medium text-slate-500">{label}</dt>
      <dd className="mt-0.5 text-sm font-semibold text-navy-900 truncate">{children}</dd>
    </div>
  );
  const Null: React.FC<{ reason: string }> = ({ reason }) => (
    <span className="text-slate-400" title={reason}>
      {NULL_LABEL}
    </span>
  );

  return (
    <div className="space-y-4" data-testid="configuration-summary">
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs">
        <dl className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-x-6 gap-y-4">
          <Field label="Scope name" testId="cfg-scope-name">
            {scopeName ?? <Null reason="No scope name available." />}
          </Field>
          <Field label="Account / subscription / project ID" testId="cfg-scope-id">
            {scopeId ? <span className="font-mono text-[13px]">{scopeId}</span> : <Null reason="No identifier available." />}
          </Field>
          <Field label="Region" testId="cfg-region">
            {region ?? <Null reason="No region reported for this connection." />}
          </Field>
          <Field label="Authentication" testId="cfg-auth">
            {connection?.auth_method ?? <Null reason="Authentication method not reported." />}
          </Field>
          <Field label="Connection state" testId="cfg-connection-state">
            <ResourceStatusIndicator status={toResourceStatus(connection?.status)} />
          </Field>
          <Field label="Permission health" testId="cfg-permission-health">
            <span title={perm.detail}>
              {perm.state === "unknown" ? <Null reason={perm.detail} /> : perm.label}
            </span>
          </Field>
          <Field label="Discovery state" testId="cfg-discovery-state">
            {unsupported ? <Null reason={discoveryUnsupportedReason ?? ""} /> : DISCOVERY_LABEL[discovery]}
          </Field>
          <Field label="Data source availability" testId="cfg-data-sources">
            {sources.available === null ? (
              <Null reason="No data-source checks have been recorded." />
            ) : (
              `${sources.available} / ${sources.total} available`
            )}
          </Field>
          <Field label="Last successful discovery" testId="cfg-last-discovery">
            {discovery === "loading" ? (
              <MetricValue value={null} state="loading" format={{ kind: "number" }} size="sm" />
            ) : (
              lastAt ?? <Null reason="Discovery has not completed." />
            )}
          </Field>
        </dl>
      </section>

      <DashboardGrid cols={4} testId="cfg-discovery-kpis">
        <MetricCard
          title="Discovered resources"
          icon={<Boxes className="w-5 h-5" />}
          tone="teal"
          variant="inventory"
          value={resourceCount}
          state={dState}
          reason={dReason}
          format={{ kind: "number" }}
          description="Current inventory snapshot"
          testId="kpi-discovered-resources"
        />
        <MetricCard
          title="Regions scanned"
          icon={<Globe2 className="w-5 h-5" />}
          tone="blue"
          variant="inventory"
          value={regionsScanned}
          state={dState}
          reason={dReason}
          format={{ kind: "number" }}
          description={regionsDescription}
          testId="kpi-regions-scanned"
        />
        <MetricCard
          title="Data sources available"
          icon={<Database className="w-5 h-5" />}
          tone="orange"
          variant="inventory"
          value={sources.available}
          state={sources.available === null ? "not_queried" : "available"}
          reason="No data-source checks have been recorded."
          format={{ kind: "number" }}
          description={sources.total !== null ? `of ${sources.total} checked` : undefined}
          testId="kpi-data-sources"
        />
        <div
          className="rounded-2xl border border-slate-200 bg-white p-4 shadow-2xs flex gap-3"
          data-testid="kpi-last-discovery"
        >
          <span className="shrink-0 w-10 h-10 rounded-xl bg-violet-50 text-violet-600 flex items-center justify-center" aria-hidden="true">
            <CalendarClock className="w-5 h-5" />
          </span>
          <span className="min-w-0 flex-1 space-y-1">
            <span className="block text-[13px] font-medium text-slate-600">Last discovery</span>
            {discovery === "loading" ? (
              <MetricValue value={null} state="loading" format={{ kind: "number" }} />
            ) : lastAt ? (
              <span className="block text-base font-bold text-navy-900">{lastAt}</span>
            ) : (
              <span className="block text-2xl font-bold text-slate-400" title="Discovery has not completed.">
                {NULL_LABEL}
              </span>
            )}
          </span>
        </div>
      </DashboardGrid>

      {composition.length > 0 && (
        <ChartCard title="Resource composition" subtitle="From the discovered inventory snapshot" testId="cfg-composition">
          <DonutChart segments={composition} centerValue={resourceCount !== null ? resourceCount.toLocaleString("en-US") : undefined} centerLabel="resources" />
        </ChartCard>
      )}
    </div>
  );
};
