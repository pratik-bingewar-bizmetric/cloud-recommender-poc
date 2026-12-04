"use client";

/**
 * Component catalog and acceptance harness for the shared UI foundations (U6.2).
 * Development/test only: it is not routed in production unless NEXT_PUBLIC_UI_KIT=1. Every value
 * here is a labelled sample used to exercise component STATES; none of it is application data.
 * All "requests" are local mocks: this page never calls a provider, a paid API or Groq.
 */
import React, { useState } from "react";
import { notFound } from "next/navigation";
import { Coins, DollarSign, Gauge, Layers } from "lucide-react";
import { MetricCard } from "@/components/shared/MetricCard";
import { DashboardGrid } from "@/components/shared/DashboardGrid";
import { PageHeader } from "@/components/shared/PageHeader";
import { ChartCard } from "@/components/shared/ChartCard";
import { DonutChart } from "@/components/shared/DonutChart";
import { FilterToolbar } from "@/components/shared/FilterToolbar";
import { DateRangeSelector } from "@/components/shared/DateRangeSelector";
import { DashboardSkeleton } from "@/components/shared/DashboardSkeleton";
import { AnimatedDataLoader } from "@/components/shared/AnimatedDataLoader";
import { AIAnalysisWorkflow } from "@/components/shared/AIAnalysisWorkflow";
import { EvidenceAccordion } from "@/components/shared/EvidenceAccordion";
import { ResourceStatusIndicator } from "@/components/shared/ResourceStatusIndicator";
import { CloudProviderIcon } from "@/components/shared/CloudProviderIcon";
import { useGuardedRequest } from "@/lib/useGuardedRequest";
import { filterKey, DashboardFilters } from "@/lib/dashboardFilters";
import { RangeId, resolveRange } from "@/lib/dateRanges";

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

function GuardedDemo() {
  const [provider, setProvider] = useState<"aws" | "azure">("aws");
  const [range, setRange] = useState<RangeId>("last_30d");
  const r = resolveRange(range, new Date("2026-12-04T10:00:00Z"), "financial");
  const filters: DashboardFilters = {
    provider,
    connectionId: provider === "aws" ? "conn-aws" : "conn-azure",
    scopeId: provider === "aws" ? "acct-1" : "sub-1",
    rangeId: range,
    start: r?.start ?? null,
    end: r?.end ?? null,
    granularity: r?.granularity ?? null,
  };
  const key = filterKey(filters, "kit");
  // Mock transport: the AWS request is slow, so a quick switch to Azure must win.
  const req = useGuardedRequest(key, async () => {
    await sleep(provider === "aws" ? 900 : 100);
    return `${provider.toUpperCase()} · ${range}`;
  });
  return (
    <section className="space-y-3" data-testid="guarded-demo">
      <h2 className="text-lg font-semibold">Stale-response protection (mock transport)</h2>
      <div className="flex gap-2">
        <button type="button" data-testid="kit-provider-aws" onClick={() => setProvider("aws")} className="px-3 py-1.5 rounded-lg border text-sm">
          AWS (slow)
        </button>
        <button type="button" data-testid="kit-provider-azure" onClick={() => setProvider("azure")} className="px-3 py-1.5 rounded-lg border text-sm">
          Azure (fast)
        </button>
        <button type="button" data-testid="kit-range-90" onClick={() => setRange("last_90d")} className="px-3 py-1.5 rounded-lg border text-sm">
          Last 90 days
        </button>
      </div>
      <p className="text-sm" data-testid="guarded-status" data-status={req.status}>
        status: {req.status}
      </p>
      <p className="text-sm font-mono" data-testid="guarded-data">
        {req.status === "loading" ? "…" : req.data ?? "NULL"}
      </p>
      <p className="text-xs text-slate-500 break-all" data-testid="guarded-key">
        {key}
      </p>
    </section>
  );
}

function TimeoutDemo() {
  const req = useGuardedRequest("kit-timeout", () => new Promise<string>(() => {}), { timeoutMs: 800 });
  return (
    <div data-testid="timeout-demo" data-status={req.status}>
      {req.status === "loading" ? (
        <AnimatedDataLoader title="Retrieving billing evidence" />
      ) : (
        <AnimatedDataLoader title="Retrieving billing evidence" timedOut={req.status === "timeout"} onRetry={req.reload} />
      )}
    </div>
  );
}

export default function UiKitPage() {
  if (process.env.NODE_ENV === "production" && process.env.NEXT_PUBLIC_UI_KIT !== "1") notFound();
  return <UiKit />;
}

function UiKit() {
  const [range, setRange] = useState<RangeId>("latest_billing_period");
  const [financial, setFinancial] = useState(true);

  return (
    <main className="max-w-[1400px] mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-8 bg-background min-h-screen">
      <PageHeader title="UI foundations" scope="Sample values exercise component states. Not application data." icon={<Layers className="w-6 h-6" />} />

      <section className="space-y-3" data-testid="kit-metric-states">
        <h2 className="text-lg font-semibold">Metric states</h2>
        <DashboardGrid cols={4}>
          <MetricCard title="Actual value" icon={<DollarSign className="w-5 h-5" />} tone="green" variant="financial" value="67.956745" format={{ kind: "currency" }} description="Sample" testId="kit-actual" />
          <MetricCard title="Confirmed zero" icon={<DollarSign className="w-5 h-5" />} tone="slate" value={0} state="verified_zero" format={{ kind: "currency" }} testId="kit-zero" />
          <MetricCard title="Missing value" icon={<Gauge className="w-5 h-5" />} tone="slate" value={null} state="no_data_observed" format={{ kind: "currency" }} testId="kit-null" />
          <MetricCard title="Access denied" icon={<Gauge className="w-5 h-5" />} tone="rose" value={123} state="access_denied" format={{ kind: "number" }} testId="kit-denied" />
          <MetricCard title="Partial evidence" icon={<Coins className="w-5 h-5" />} tone="amber" value={1234} state="partial_data" coverage={0.4} format={{ kind: "number" }} testId="kit-partial" />
          <MetricCard title="Estimated" icon={<Coins className="w-5 h-5" />} tone="purple" value={115} state="estimated" format={{ kind: "currency" }} testId="kit-estimated" />
          <MetricCard title="Stale (observed)" icon={<Coins className="w-5 h-5" />} tone="amber" value={42} state="stale" observedAt="2026-12-01T08:00:00Z" format={{ kind: "number" }} testId="kit-stale" />
          <MetricCard title="Loading" icon={<Coins className="w-5 h-5" />} tone="blue" value={0} state="loading" format={{ kind: "number" }} testId="kit-loading" />
          <MetricCard title="Trend with evidence" icon={<DollarSign className="w-5 h-5" />} tone="blue" value={110} format={{ kind: "currency" }} comparison={{ current: 110, previous: 100, goodWhen: "down", periodLabel: "previous month" }} testId="kit-trend" />
          <MetricCard title="No comparable trend" icon={<DollarSign className="w-5 h-5" />} tone="blue" value={110} format={{ kind: "currency" }} comparison={{ current: 110, previous: null }} testId="kit-no-trend" />
        </DashboardGrid>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Charts</h2>
        <DashboardGrid cols={2}>
          <ChartCard title="Empty chart (NULL, not zero)" state="no_datapoints" testId="kit-chart-empty">
            <div />
          </ChartCard>
          <ChartCard title="Distribution" subtitle="Sample segments" testId="kit-chart-donut">
            <DonutChart segments={[{ label: "Alpha", value: 60 }, { label: "Beta", value: 30 }, { label: "Gamma", value: 10 }]} centerValue="100" centerLabel="items" />
          </ChartCard>
          <ChartCard title="Loading chart" loading testId="kit-chart-loading">
            <div />
          </ChartCard>
          <ChartCard title="Partial chart" state="partial_data" coverage={0.5} testId="kit-chart-partial">
            <div className="h-24 flex items-center justify-center text-sm text-slate-500">chart body</div>
          </ChartCard>
        </DashboardGrid>
      </section>

      <section className="space-y-3" data-testid="kit-filters">
        <h2 className="text-lg font-semibold">Filters</h2>
        <button type="button" data-testid="kit-toggle-context" onClick={() => setFinancial((v) => !v)} className="px-3 py-1.5 rounded-lg border text-sm">
          Switch to {financial ? "operational" : "financial"} options
        </button>
        <FilterToolbar>
          <DateRangeSelector context={financial ? "financial" : "operational"} value={range} onChange={(id) => setRange(id)} />
        </FilterToolbar>
        <FilterToolbar isSnapshot snapshotObservedAt="2026-12-03T04:42:00Z" />
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Loading and AI workflow</h2>
        <div data-testid="kit-loader-stages">
          <AnimatedDataLoader
            title="Discovering resources"
            stages={[
              { label: "Verifying connection", state: "done" },
              { label: "Checking authorized scope", state: "done" },
              { label: "Discovering resources", state: "active" },
              { label: "Processing inventory", state: "pending" },
            ]}
            onCancel={() => undefined}
          />
        </div>
        <div data-testid="kit-loader-error">
          <AnimatedDataLoader title="Financial synchronization" error="The provider returned an error." onRetry={() => undefined} />
        </div>
        <TimeoutDemo />
        <div data-testid="kit-ai-idle">
          <AIAnalysisWorkflow state="idle" />
        </div>
        <div data-testid="kit-ai-running">
          <AIAnalysisWorkflow state="running" message="Waiting for the analysis response" />
        </div>
        <div data-testid="kit-ai-staged">
          <AIAnalysisWorkflow state="running" activeStage={2} completedThrough={1} />
        </div>
      </section>

      <GuardedDemo />

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Skeleton, status, provider icons, evidence</h2>
        <div className="flex flex-wrap gap-4 items-center">
          {(["aws", "azure", "gcp", "databricks"] as const).map((p) => (
            <CloudProviderIcon key={p} provider={p} />
          ))}
          {(["connected", "standby", "authentication_required", "access_denied", "partially_available", "unknown"] as const).map((s) => (
            <ResourceStatusIndicator key={s} status={s} />
          ))}
        </div>
        <EvidenceAccordion title="Technical evidence" summary="Collapsed by default">
          <p>Reconciliation, coverage ledger and raw provider states live here.</p>
        </EvidenceAccordion>
        <DashboardSkeleton kpis={4} charts={2} tableRows={3} />
      </section>
    </main>
  );
}
