"use client";

import React, { useState, useEffect } from "react";
import { ENABLE_AI_ARCHITECT } from "@/config/features";
import { NO_DATA_LABEL } from "@/lib/financials";
import { useActiveCloudContext } from "@/context/ActiveCloudContext";
import { getAwsCostSummary, getAwsResources, listConnections } from "@/lib/api";
import { getCloudTerminology } from "@/lib/terminology";
import type { AwsCostSummary, AwsDiscoveryResponse, CloudConnection } from "@/types";
import {
  Sparkles,
  ShieldCheck,
  Calculator,
  FolderTree,
  Activity,
  ArrowRight,
  CheckCircle2,
  Layers,
  Lock,
  Coins,
} from "lucide-react";

interface LandingViewProps {
  onNavigate: (view: "architect" | "dashboard" | "inventory" | "monitoring" | "compare" | "configuration") => void;
  monthlyTotal?: string | null;
  connectedScope?: string | null;
  potentialSavings?: string | null;
  onSelectSubscription?: (subscriptionId: string, subscriptionName: string) => void;
}

export const LandingView: React.FC<LandingViewProps> = ({
  onNavigate,
  monthlyTotal,
  connectedScope,
  potentialSavings,
  onSelectSubscription,
}) => {
  const { activeConnection, switchConnection } = useActiveCloudContext();
  const [connections, setConnections] = useState<CloudConnection[]>([]);
  const [isLoadingConnections, setIsLoadingConnections] = useState<boolean>(true);
  const [awsCost, setAwsCost] = useState<AwsCostSummary | null>(null);
  const [awsDiscovery, setAwsDiscovery] = useState<AwsDiscoveryResponse | null>(null);

  useEffect(() => {
    if (activeConnection?.provider !== "aws" || !activeConnection.id) {
      setAwsCost(null);
      setAwsDiscovery(null);
      return;
    }
    let cancelled = false;
    getAwsCostSummary("UnblendedCost", activeConnection.id)
      .then((res) => {
        if (!cancelled) setAwsCost(res);
      })
      .catch(() => {
        if (!cancelled) setAwsCost(null);
      });
    getAwsResources({ connection_id: activeConnection.id })
      .then((res) => {
        if (!cancelled) setAwsDiscovery(res);
      })
      .catch(() => {
        if (!cancelled) setAwsDiscovery(null);
      });
    return () => {
      cancelled = true;
    };
  }, [activeConnection?.id, activeConnection?.provider]);

  useEffect(() => {
    let isMounted = true;
    listConnections()
      .then((data) => {
        if (isMounted) {
          setConnections(data);
          setIsLoadingConnections(false);
        }
      })
      .catch((err) => {
        console.warn("Failed to load connections for landing view:", err);
        if (isMounted) setIsLoadingConnections(false);
      });
    return () => {
      isMounted = false;
    };
  }, []);
  return (
    <div className="space-y-12 pb-16">
      {/* Hero Section */}
      <section className="relative pt-6 sm:pt-10 pb-8 text-center max-w-4xl mx-auto px-4">
        {/* Subtle top badge */}
        <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-blue-50 border border-blue-200 text-blue-700 text-xs font-semibold mb-6">
          <Sparkles className="w-3.5 h-3.5 text-blue-600" />
          <span>Enterprise FinOps &amp; Infrastructure Intelligence</span>
          <span className="w-1 h-1 rounded-full bg-blue-400" />
          <span className="text-blue-600 font-medium">Read-Only Advisory</span>
        </div>

        {/* Main Headline */}
        <h1 className="text-3xl sm:text-5xl font-extrabold tracking-tight text-navy-900 leading-[1.15]">
          Understand your infrastructure.{" "}
          <span className="text-brand-600">Optimize your costs.</span>{" "}
          Engineer what comes next.
        </h1>

        {/* Subtitle */}
        <p className="mt-5 text-base sm:text-lg text-navy-600 max-w-2xl mx-auto font-normal leading-relaxed">
          AI-powered cloud architecture blueprinting, live subscription hierarchy discovery,
          centralized telemetry analytics, and zero-hallucination deterministic pricing.
        </p>

        {/* Primary CTAs */}
        <div className="mt-8 flex flex-col sm:flex-row items-center justify-center gap-3">
          {ENABLE_AI_ARCHITECT ? (
            <button
              type="button"
              onClick={() => onNavigate("architect")}
              className="w-full sm:w-auto inline-flex items-center justify-center gap-2 px-6 py-3 rounded-lg bg-brand-600 hover:bg-brand-700 text-white font-medium text-sm shadow-subtle hover:shadow-card transition"
            >
              <Sparkles className="w-4 h-4" />
              <span>Open AI Architect</span>
              <ArrowRight className="w-4 h-4 ml-0.5" />
            </button>
          ) : (
            <button
              type="button"
              onClick={() => onNavigate("monitoring")}
              className="w-full sm:w-auto inline-flex items-center justify-center gap-2 px-6 py-3 rounded-lg bg-brand-600 hover:bg-brand-700 text-white font-medium text-sm shadow-subtle hover:shadow-card transition"
            >
              <Activity className="w-4 h-4" />
              <span>Launch Infrastructure Monitoring</span>
              <ArrowRight className="w-4 h-4 ml-0.5" />
            </button>
          )}

          {ENABLE_AI_ARCHITECT ? (
            <button
              type="button"
              onClick={() => onNavigate("monitoring")}
              className="w-full sm:w-auto inline-flex items-center justify-center gap-2 px-6 py-3 rounded-lg bg-white hover:bg-slate-50 text-navy-800 font-medium text-sm border border-slate-200 shadow-subtle transition"
            >
              <Activity className="w-4 h-4 text-brand-600" />
              <span>Launch Monitoring</span>
            </button>
          ) : (
            <button
              type="button"
              onClick={() => onNavigate("configuration")}
              className="w-full sm:w-auto inline-flex items-center justify-center gap-2 px-6 py-3 rounded-lg bg-white hover:bg-slate-50 text-navy-800 font-medium text-sm border border-slate-200 shadow-subtle transition"
            >
              <FolderTree className="w-4 h-4 text-slate-500" />
              <span>Configure Scope</span>
            </button>
          )}
        </div>

        {/* Trust & Guardrail indicators */}
        <div className="mt-8 flex flex-wrap items-center justify-center gap-6 text-xs text-navy-500">
          <div className="flex items-center gap-1.5">
            <ShieldCheck className="w-4 h-4 text-accent-emerald" />
            <span>Zero-Execution Policy (Strictly Read-Only)</span>
          </div>
          <div className="flex items-center gap-1.5">
            <Calculator className="w-4 h-4 text-brand-600" />
            <span>
              {activeConnection?.provider === "aws"
                ? "AWS Cost Explorer & Price List API"
                : activeConnection?.provider === "gcp"
                ? "Google Cloud Billing Catalog API"
                : "Official Azure Retail Prices API"}
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            <Lock className="w-4 h-4 text-slate-500" />
            <span>Enterprise Secret Scrubbing</span>
          </div>
        </div>
      </section>

      {/* Platform Preview Showcase (Screen 1 Main Mockup Card) */}
      <section className="max-w-5xl mx-auto px-4">
        <div className="app-card overflow-hidden shadow-card border border-slate-200">
          {/* Mock Browser / Window Chrome */}
          <div className="h-10 bg-slate-100 border-b border-slate-200 px-4 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <span className="w-3 h-3 rounded-full bg-rose-400" />
              <span className="w-3 h-3 rounded-full bg-amber-400" />
              <span className="w-3 h-3 rounded-full bg-emerald-400" />
              <span className="ml-3 text-xs font-mono text-slate-500">
                cloud-recommender.finops.internal
              </span>
            </div>
            <div className="flex items-center gap-2 text-xs">
              {connectedScope ? (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-emerald-100 text-emerald-800 font-medium text-[10px]">
                  <CheckCircle2 className="w-3 h-3" /> Live Scope: {connectedScope.substring(0, 18)}...
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-amber-100 text-amber-800 font-medium text-[10px]" title="No cloud scope is connected">
                  <Layers className="w-3 h-3" /> No scope connected
                </span>
              )}
              <span className="text-slate-400 font-mono text-[11px]">global</span>
            </div>
          </div>

          {/* Inner Preview Content */}
          <div className="p-6 bg-slate-50/50 space-y-6">
            {/* Quick KPI Row */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div className="bg-white p-3.5 rounded-lg border border-slate-200 shadow-2xs">
                <span className="text-[11px] text-slate-500 font-medium block">Monthly Spend</span>
                <div className="mt-1 flex items-baseline gap-2">
                  <span className="text-xl font-bold text-navy-900 font-mono tabular-nums">
                    {awsCost?.current_month_to_date_cost !== null && awsCost?.current_month_to_date_cost !== undefined
                      ? `$${awsCost.current_month_to_date_cost.toFixed(2)}`
                      : monthlyTotal
                      ? `$${parseFloat(monthlyTotal).toFixed(2)}`
                      : NO_DATA_LABEL}
                  </span>
                  <span className="text-[10px] text-accent-emerald font-semibold">
                    {awsCost?.current_month_to_date_cost !== null && awsCost?.current_month_to_date_cost !== undefined
                      ? "AWS Cost Explorer MTD"
                      : monthlyTotal
                      ? "Live BOM"
                      : ""}
                  </span>
                </div>
              </div>

              <div className="bg-white p-3.5 rounded-lg border border-slate-200 shadow-2xs">
                <span className="text-[11px] text-slate-500 font-medium block">Monitored Resources</span>
                <div className="mt-1 flex items-baseline gap-2">
                  <span className="text-xl font-bold text-navy-900 font-mono tabular-nums">
                    {awsDiscovery ? String(awsDiscovery.total_resources) : NO_DATA_LABEL}
                  </span>
                  <span className="text-[10px] text-slate-400">
                    {awsDiscovery
                      ? `${awsDiscovery.scanned_regions.join(", ")}`
                      : "Discovery pending"}
                  </span>
                </div>
              </div>

              <div className="bg-white p-3.5 rounded-lg border border-slate-200 shadow-2xs">
                <span className="text-[11px] text-slate-500 font-medium block">Potential Savings</span>
                <div className="mt-1 flex items-baseline gap-2">
                  <span className="text-xl font-bold text-accent-emerald font-mono tabular-nums">
                    {potentialSavings ? `$${parseFloat(potentialSavings).toFixed(2)}` : NO_DATA_LABEL}
                  </span>
                  <span className="text-[10px] text-accent-emerald font-semibold">
                    {monthlyTotal && potentialSavings && parseFloat(monthlyTotal) > 0
                      ? `${((parseFloat(potentialSavings) / parseFloat(monthlyTotal)) * 100).toFixed(0)}%`
                      : ""}
                  </span>
                </div>
              </div>

              <div className="bg-white p-3.5 rounded-lg border border-slate-200 shadow-2xs">
                <span className="text-[11px] text-slate-500 font-medium block">Target SLA</span>
                <div className="mt-1 flex items-baseline gap-2">
                  <span className="text-xl font-bold text-navy-900 font-mono tabular-nums">{NO_DATA_LABEL}</span>
                  <span className="text-[10px] text-slate-400">Scope evaluation</span>
                </div>
              </div>
            </div>

            {/* Split Preview: Mini Blueprint & Cost Bar */}
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              {/* Architecture Blueprint Card */}
              <div className="md:col-span-2 bg-white p-4 rounded-lg border border-slate-200 flex flex-col justify-between">
                <div className="flex items-center justify-between pb-3 border-b border-slate-100">
                  <div className="flex items-center gap-2">
                    <Layers className="w-4 h-4 text-brand-600" />
                    <span className="text-xs font-semibold text-navy-900">
                      {activeConnection
                        ? `${activeConnection.display_name || activeConnection.name} Topology`
                        : "Scope Architecture Topology"}
                    </span>
                  </div>
                  <span className="text-[10px] px-2 py-0.5 rounded bg-blue-50 text-blue-700 font-medium border border-blue-200 uppercase">
                    {activeConnection?.provider || "Multi-Cloud"}
                  </span>
                </div>

                <div className="py-6 text-center text-xs">
                  <Layers className="w-8 h-8 text-slate-300 mx-auto mb-2" />
                  <p className="text-xs font-medium text-slate-700 max-w-md mx-auto">
                    {activeConnection
                      ? `Architecture topology for ${activeConnection.display_name || activeConnection.name} is synthesized on-demand via AI Architect or discovered via Centralized Monitoring.`
                      : "No active cloud connection selected. Select an authorized account below to explore topology."}
                  </p>
                  <div className="mt-3 flex items-center justify-center gap-2.5">
                    <button
                      type="button"
                      onClick={() => onNavigate(ENABLE_AI_ARCHITECT ? "architect" : "monitoring")}
                      className="px-3 py-1.5 rounded-lg bg-brand-600 hover:bg-brand-700 text-white text-xs font-medium transition shadow-2xs"
                    >
                      {ENABLE_AI_ARCHITECT ? "Open AI Architect" : "Open Monitoring"}
                    </button>
                    <button
                      type="button"
                      onClick={() => onNavigate("inventory")}
                      className="px-3 py-1.5 rounded-lg bg-white border border-slate-200 hover:bg-slate-50 text-slate-700 text-xs font-medium transition shadow-2xs"
                    >
                      Explore Inventory
                    </button>
                  </div>
                </div>
              </div>

              {/* Spend Breakdown Preview */}
              <div className="bg-white p-4 rounded-lg border border-slate-200 flex flex-col justify-between">
                <div>
                  <div className="flex items-center justify-between pb-3 border-b border-slate-100">
                    <span className="text-xs font-semibold text-navy-900">Spend Distribution</span>
                    <span className="text-[10px] text-slate-400 font-mono">
                      {activeConnection?.provider === "aws" ? "AWS Cost Explorer" : "Cloud Services"}
                    </span>
                  </div>
                  <div className="mt-3 space-y-2">
                    {awsCost && awsCost.top_services && awsCost.top_services.length > 0 ? (
                      awsCost.top_services.slice(0, 3).map((svc, idx) => {
                        const pct = Math.min(100, Math.round(svc.percentage));
                        const barColor =
                          idx === 0 ? "bg-brand-600" : idx === 1 ? "bg-accent-emerald" : "bg-purple-600";
                        return (
                          <div key={svc.key}>
                            <div className="flex justify-between text-[11px] mb-1">
                              <span className="text-slate-600 truncate pr-2">{svc.key}</span>
                              <span className="font-mono font-medium text-navy-900">${svc.amount.toFixed(2)}</span>
                            </div>
                            <div className="w-full h-1.5 rounded-full bg-slate-100 overflow-hidden">
                              <div className={`h-full ${barColor} rounded-full`} style={{ width: `${pct}%` }} />
                            </div>
                          </div>
                        );
                      })
                    ) : (
                      <div className="text-xs text-slate-500 py-2">
                        {activeConnection?.provider === "aws"
                          ? "No AWS service spend breakdown available for the current billing period."
                          : NO_DATA_LABEL}
                      </div>
                    )}
                  </div>
                </div>

                <div className="mt-3 pt-3 border-t border-slate-100 flex items-center justify-between">
                  <span className="text-[11px] text-slate-500">
                    {activeConnection?.provider === "aws" ? "Cost Source" : "Retail Prices Meter Confidence"}
                  </span>
                  <span className="text-xs font-bold text-slate-500 font-mono">
                    {awsCost ? "AWS Cost Explorer (USD)" : NO_DATA_LABEL}
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Cloud Accounts & Scopes — Dynamic Selection */}
      <section className="max-w-5xl mx-auto px-4">
        <div className="bg-gradient-to-br from-blue-50/70 via-white to-indigo-50/40 border border-blue-200/80 rounded-2xl p-6 shadow-sm space-y-5">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-4 border-b border-blue-100">
            <div>
              <div className="flex items-center gap-2">
                <div className="w-8 h-8 rounded-lg bg-brand-600 text-white flex items-center justify-center font-bold text-xs shadow-2xs">
                  <Layers className="w-4 h-4" />
                </div>
                <div>
                  <h2 className="text-lg font-bold text-navy-950 tracking-tight">
                    Authorized Cloud Accounts &amp; Scopes
                  </h2>
                  <p className="text-xs text-navy-600">
                    Select an authorized account to configure scope, explore discovered inventory, and run FinOps telemetry.
                  </p>
                </div>
              </div>
            </div>
          </div>

          {isLoadingConnections ? (
            <div className="py-8 text-center text-xs text-slate-400">
              Loading authorized cloud accounts...
            </div>
          ) : connections.length === 0 ? (
            <div className="p-6 bg-white border border-slate-200 rounded-xl text-center">
              <Layers className="w-8 h-8 text-slate-300 mx-auto mb-2" />
              <p className="text-xs font-medium text-slate-700">No cloud accounts connected yet.</p>
              <p className="text-[11px] text-slate-500 mt-0.5">
                Register an Azure subscription, AWS account, or GCP project to begin.
              </p>
              <button
                type="button"
                onClick={() => onNavigate("configuration")}
                className="mt-3 px-3.5 py-1.5 rounded-lg bg-brand-600 hover:bg-brand-700 text-white text-xs font-semibold transition"
              >
                Connect Cloud Account
              </button>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
              {connections.map((conn) => {
                const term = getCloudTerminology(conn.provider);
                const isSelected = activeConnection?.id === conn.id;
                return (
                  <div
                    key={conn.id}
                    onClick={async () => {
                      await switchConnection(conn);
                      if (onSelectSubscription && conn.provider === "azure") {
                        onSelectSubscription(conn.scope_id, conn.display_name || conn.name);
                      } else {
                        onNavigate("configuration");
                      }
                    }}
                    className={`app-card-interactive p-4 bg-white border ${
                      isSelected
                        ? "border-brand-500 ring-2 ring-brand-100"
                        : "border-slate-200 hover:border-brand-400"
                    } rounded-xl cursor-pointer transition flex flex-col justify-between group shadow-2xs`}
                  >
                    <div>
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-center gap-2 min-w-0">
                          <span
                            className={`w-7 h-7 rounded-lg ${term.badgeClass} flex items-center justify-center font-bold text-xs uppercase shrink-0`}
                          >
                            {term.shortName}
                          </span>
                          <div className="min-w-0">
                            <h3 className="font-bold text-xs text-navy-900 group-hover:text-brand-700 transition truncate">
                              {conn.display_name || conn.name}
                            </h3>
                            <span className="font-mono text-[10px] text-slate-400 block truncate">
                              {conn.scope_id}
                            </span>
                          </div>
                        </div>
                        {isSelected && (
                          <span className="px-1.5 py-0.5 rounded text-[10px] font-bold bg-emerald-50 text-emerald-700 border border-emerald-200 shrink-0">
                            Active
                          </span>
                        )}
                      </div>

                      <div className="mt-3 pt-2.5 border-t border-slate-100 text-[11px] text-slate-500 flex items-center justify-between">
                        <span>{term.primaryScope.singular}</span>
                        <span className="font-mono text-[10px] text-slate-400 capitalize">
                          {conn.auth_method.replace(/_/g, " ")}
                        </span>
                      </div>
                    </div>

                    <div className="mt-3 pt-2 border-t border-slate-100 flex items-center justify-between">
                      <span className="text-[11px] font-semibold text-brand-600 group-hover:underline flex items-center gap-1">
                        Configure Scope &rarr;
                      </span>
                      <span className="text-[10px] text-slate-400 capitalize">
                        {conn.status}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </section>

      {/* 5 Core Platform Capabilities */}
      <section className="max-w-5xl mx-auto px-4">
        <div className="text-center mb-8">
          <h2 className="text-xl sm:text-2xl font-bold text-navy-900 tracking-tight">
            Comprehensive Cloud Intelligence Engines
          </h2>
          <p className="text-sm text-navy-600 mt-1 max-w-xl mx-auto">
            Five coordinated engines that power requirements synthesis, hierarchy discovery, cost governance, and observability.
          </p>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {/* Card 1: AI Cloud Architect or Token Economics */}
          {ENABLE_AI_ARCHITECT ? (
            <div
              onClick={() => onNavigate("architect")}
              className="app-card-interactive p-5 cursor-pointer flex flex-col justify-between"
            >
              <div>
                <div className="w-9 h-9 rounded-lg bg-blue-50 border border-blue-200 text-brand-600 flex items-center justify-center mb-3">
                  <Sparkles className="w-5 h-5" />
                </div>
                <h3 className="text-sm font-bold text-navy-900">AI Cloud Architect</h3>
                <p className="text-xs text-navy-600 mt-1.5 leading-relaxed">
                  Ingest application requirements, validate functional &amp; non-functional constraints, and synthesize production topologies with interactive clarifying question loops.
                </p>
              </div>
              <div className="mt-4 flex items-center gap-1 text-xs font-semibold text-brand-600">
                <span>Launch Architect</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </div>
            </div>
          ) : (
            <div
              onClick={() => onNavigate("monitoring")}
              className="app-card-interactive p-5 cursor-pointer flex flex-col justify-between"
            >
              <div>
                <div className="w-9 h-9 rounded-lg bg-blue-50 border border-blue-200 text-brand-600 flex items-center justify-center mb-3">
                  <Coins className="w-5 h-5" />
                </div>
                <h3 className="text-sm font-bold text-navy-900">Token Economics &amp; AI FinOps</h3>
                <p className="text-xs text-navy-600 mt-1.5 leading-relaxed">
                  Monitor token consumption, prompt vs completion distributions, model-level pricing rates, and honest diagnostic settings guidance.
                </p>
              </div>
              <div className="mt-4 flex items-center gap-1 text-xs font-semibold text-brand-600">
                <span>Inspect Token Telemetry</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </div>
            </div>
          )}

          {/* Card 2: Subscription Hierarchy */}
          <div
            onClick={() => onNavigate("inventory")}
            className="app-card-interactive p-5 cursor-pointer flex flex-col justify-between"
          >
            <div>
              <div className="w-9 h-9 rounded-lg bg-indigo-50 border border-indigo-200 text-indigo-600 flex items-center justify-center mb-3">
                <FolderTree className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-bold text-navy-900">Subscription Hierarchy</h3>
              <p className="text-xs text-navy-600 mt-1.5 leading-relaxed">
                Explore authorized Azure subscriptions, resource groups, and GCP projects with interactive dependency graphs and multi-level FinOps spend rollups.
              </p>
            </div>
            <div className="mt-4 flex items-center gap-1 text-xs font-semibold text-indigo-600">
              <span>Explore Hierarchy</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </div>
          </div>

          {/* Card 3: Centralized Monitoring */}
          <div
            onClick={() => onNavigate("monitoring")}
            className="app-card-interactive p-5 cursor-pointer flex flex-col justify-between"
          >
            <div>
              <div className="w-9 h-9 rounded-lg bg-emerald-50 border border-emerald-200 text-accent-emerald flex items-center justify-center mb-3">
                <Activity className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-bold text-navy-900">Centralized Monitoring</h3>
              <p className="text-xs text-navy-600 mt-1.5 leading-relaxed">
                Live timeseries telemetry, historical error analysis, active alert monitoring, and a 7-pillar resource inspector with automated secret redaction.
              </p>
            </div>
            <div className="mt-4 flex items-center gap-1 text-xs font-semibold text-accent-emerald">
              <span>View Telemetry</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </div>
          </div>

          {/* Card 4: Deterministic Pricing Engine or FinOps Waste */}
          {ENABLE_AI_ARCHITECT ? (
            <div
              onClick={() => onNavigate("architect")}
              className="app-card-interactive p-5 cursor-pointer flex flex-col justify-between"
            >
              <div>
                <div className="w-9 h-9 rounded-lg bg-amber-50 border border-amber-200 text-accent-amber flex items-center justify-center mb-3">
                  <Calculator className="w-5 h-5" />
                </div>
                <h3 className="text-sm font-bold text-navy-900">Deterministic Pricing Engine</h3>
                <p className="text-xs text-navy-600 mt-1.5 leading-relaxed">
                  Eliminate generative pricing hallucination. Every line item is calculated using real meters from the Azure Retail Prices API with offline cache fallback.
                </p>
              </div>
              <div className="mt-4 flex items-center gap-1 text-xs font-semibold text-accent-amber">
                <span>Simulate Pricing</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </div>
            </div>
          ) : (
            <div
              onClick={() => onNavigate("monitoring")}
              className="app-card-interactive p-5 cursor-pointer flex flex-col justify-between"
            >
              <div>
                <div className="w-9 h-9 rounded-lg bg-amber-50 border border-amber-200 text-accent-amber flex items-center justify-center mb-3">
                  <Calculator className="w-5 h-5" />
                </div>
                <h3 className="text-sm font-bold text-navy-900">Deterministic List Pricing</h3>
                <p className="text-xs text-navy-600 mt-1.5 leading-relaxed">
                  Eliminate generative hallucination. Catalog rates query official provider pricing APIs with local offline cache fallback.
                </p>
              </div>
              <div className="mt-4 flex items-center gap-1 text-xs font-semibold text-accent-amber">
                <span>View Cost Telemetry</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </div>
            </div>
          )}

          {/* Card 5: Azure vs. GCP Multi-Cloud */}
          <div
            onClick={() => onNavigate("compare")}
            className="app-card-interactive p-5 cursor-pointer flex flex-col justify-between"
          >
            <div>
              <div className="w-9 h-9 rounded-lg bg-purple-50 border border-purple-200 text-accent-purple flex items-center justify-center mb-3">
                <Layers className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-bold text-navy-900">Multi-Cloud Alignment</h3>
              <p className="text-xs text-navy-600 mt-1.5 leading-relaxed">
                Direct side-by-side architectural mapping between Microsoft Azure and Google Cloud Platform with exact cost differential calculations.
              </p>
            </div>
            <div className="mt-4 flex items-center gap-1 text-xs font-semibold text-accent-purple">
              <span>Compare Clouds</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </div>
          </div>

          {/* Card 6: Zero-Execution Policy */}
          <div className="app-card p-5 bg-slate-50/70 border border-slate-200 flex flex-col justify-between">
            <div>
              <div className="w-9 h-9 rounded-lg bg-slate-200/80 text-navy-700 flex items-center justify-center mb-3">
                <ShieldCheck className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-bold text-navy-900">Strict Zero-Execution Guardrail</h3>
              <p className="text-xs text-navy-600 mt-1.5 leading-relaxed">
                The platform is 100% read-only and advisory. It will never deploy, modify, or terminate client infrastructure without explicit manual engineering review.
              </p>
            </div>
            <div className="mt-4 text-[11px] font-mono text-slate-500">
              Least-Privilege &bull; Read-Only Audit &bull; Zero Mutation
            </div>
          </div>
        </div>
      </section>
    </div>
  );
};
