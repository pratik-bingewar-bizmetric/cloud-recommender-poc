"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  DatabricksComputePerformanceResponse,
  DatabricksCostAnalysisResponse,
  DatabricksJobInventoryItem,
  DatabricksOptimizationAnalysisResponse,
  DatabricksOptimizationRecommendation,
  DatabricksOptimizationRoadmapResponse,
  DatabricksSourceFinding,
  DatabricksSourceIntelligenceResponse,
  DatabricksSourceRecord,
  DatabricksTaskDefinition,
} from "@/types";
import {
  getDatabricksComputePerformance,
  getDatabricksCostAnalysis,
  getDatabricksOptimizationRecommendations,
  getDatabricksOptimizationRoadmap,
  getDatabricksSourceIntelligence,
  getWorkloadPermissions,
  checkWorkloadAccess,
  optimizeSingleDatabricksJob,
} from "@/lib/api";
import { WorkloadPermissionsResponse } from "@/types/accessRequests";
import { AccessRequestModal } from "@/components/access/AccessRequestModal";
import {
  RequestAccessButton,
  RequestAllMissingPermissionsButton,
} from "@/components/access/RequestAccessButton";
import { formatDeterministicDateTime } from "@/lib/dateTimeFormat";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Code2,
  Copy,
  Maximize2,
  Minimize2,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Workflow,
  X,
} from "lucide-react";

export type JobModalTab =
  | "overview"
  | "source"
  | "compute"
  | "cost"
  | "ai_optimization"
  | "roadmap";

interface Props {
  isOpen: boolean;
  connectionId: string;
  workspaceName: string;
  workspaceId: string;
  job: DatabricksJobInventoryItem | null;
  initialTab?: JobModalTab;
  onClose: () => void;
  onOptimizationUpdated?: () => void;
}

const WORKLOAD_LABELS: Record<string, string> = {
  etl_pipeline: "ETL Pipeline",
  batch_processing: "Batch Processing",
  ml_training: "ML Training",
  ml_inference: "ML Inference",
  streaming: "Streaming",
  other_or_unknown: "General Workflow",
};

const SOURCE_AVAILABILITY_LABELS: Record<string, string> = {
  SOURCE_ACCESSIBLE: "Available",
  SOURCE_RESTRICTED: "Access required",
  AUTHENTICATION_REQUIRED: "Access required",
  SOURCE_NOT_FOUND: "Source not found",
  SOURCE_TYPE_UNSUPPORTED: "Source type not supported",
  SOURCE_TOO_LARGE: "Temporarily unavailable",
  SOURCE_UNAVAILABLE: "Temporarily unavailable",
  RETRIEVAL_FAILED: "Temporarily unavailable",
  HISTORICAL_REVISION_UNAVAILABLE: "Not analyzed",
};

const PLAIN_FINDING_TITLES: Record<string, string> = {
  PY_UNNECESSARY_SORT: "Review unnecessary global sorting",
  SPARK_COLLECT_001: "Review driver memory collection",
  PY_COLLECT_ALL: "Review driver memory collection",
  SQL_SELECT_STAR: "Prune unused columns in SQL queries",
  PY_HARDCODED_PATH: "Externalize hardcoded storage paths",
};

const ANALYSIS_STAGES = [
  "Reviewing job configuration",
  "Analyzing execution history",
  "Assessing source and compute efficiency",
  "Preparing optimization recommendations",
  "Validating the optimization report",
];

function formatDuration(seconds: number): string {
  if (!seconds || seconds <= 0) return "—";
  if (seconds < 60) return `${Math.round(seconds)}s`;
  const mins = Math.floor(seconds / 60);
  const secs = Math.round(seconds % 60);
  return secs > 0 ? `${mins}m ${secs}s` : `${mins}m`;
}

function formatComplexity(raw?: string | null): string {
  if (!raw) return "Pending";
  const norm = raw.toLowerCase().replace(/_/g, " ");
  if (norm === "insufficient evidence") return "Insufficient evidence";
  return norm.charAt(0).toUpperCase() + norm.slice(1);
}

export function DatabricksJobDetailsModal({
  isOpen,
  connectionId,
  workspaceName,
  workspaceId,
  job,
  initialTab = "overview",
  onClose,
  onOptimizationUpdated,
}: Props) {
  const [activeTab, setActiveTab] = useState<JobModalTab>(initialTab);
  const [isFullscreen, setIsFullscreen] = useState(false);

  // Scoped tab states
  const [sourceData, setSourceData] = useState<DatabricksSourceIntelligenceResponse | null>(null);
  const [computeData, setComputeData] = useState<DatabricksComputePerformanceResponse | null>(null);
  const [costData, setCostData] = useState<DatabricksCostAnalysisResponse | null>(null);
  const [optData, setOptData] = useState<DatabricksOptimizationAnalysisResponse | null>(null);
  const [roadmapData, setRoadmapData] = useState<DatabricksOptimizationRoadmapResponse | null>(null);

  const [tabLoading, setTabLoading] = useState<Record<string, boolean>>({});
  const [tabErrors, setTabErrors] = useState<Record<string, string | null>>({});

  // Task inspector drawer inside modal
  const [inspectedTask, setInspectedTask] = useState<DatabricksTaskDefinition | null>(null);
  const [inspectedSource, setInspectedSource] = useState<DatabricksSourceRecord | null>(null);
  const [expandedSourceKeys, setExpandedSourceKeys] = useState<Record<string, boolean>>({});
  const [expandedFindingKeys, setExpandedFindingKeys] = useState<Record<string, boolean>>({});
  const [showPermissionDetails, setShowPermissionDetails] = useState(false);

  // AI Optimization flow
  const [selectedRec, setSelectedRec] = useState<DatabricksOptimizationRecommendation | null>(null);
  const [showApprovalDialog, setShowApprovalDialog] = useState(false);
  const [approvalChecked, setApprovalChecked] = useState(false);
  const [isOptimizing, setIsOptimizing] = useState(false);
  const [completedStages, setCompletedStages] = useState<number>(0);
  const [elapsedSeconds, setElapsedSeconds] = useState<number>(0);
  const [optError, setOptError] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  // Phase D9: Permission Intelligence & Access Request state
  const [permissionsData, setPermissionsData] = useState<WorkloadPermissionsResponse | null>(null);
  const [permissionsLoading, setPermissionsLoading] = useState(false);
  const [isAccessModalOpen, setIsAccessModalOpen] = useState(false);

  const activeJobIdRef = useRef<string | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);

  // Reset state cleanly when selected job changes
  useEffect(() => {
    if (!isOpen || !job) return;
    activeJobIdRef.current = job.job_id;
    setActiveTab(initialTab);
    setInspectedTask(null);
    setInspectedSource(null);
    setSelectedRec(null);
    setShowApprovalDialog(false);
    setApprovalChecked(false);
    setOptError(null);
    setSourceData(null);
    setComputeData(null);
    setCostData(null);
    setOptData(null);
    setRoadmapData(null);
    setPermissionsData(null);
    setTabErrors({});

    setPermissionsLoading(true);
    getWorkloadPermissions(job.job_id)
      .then((res) => {
        if (activeJobIdRef.current === job.job_id) setPermissionsData(res);
      })
      .catch(() => {
        // Non-blocking: permission intelligence falls back gracefully if job is not yet synced
      })
      .finally(() => {
        if (activeJobIdRef.current === job.job_id) setPermissionsLoading(false);
      });
  }, [isOpen, job, initialTab]);

  // Background scroll lock, Escape key & focus restoration
  useEffect(() => {
    if (!isOpen) return;
    previousFocusRef.current = document.activeElement as HTMLElement | null;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        if (showApprovalDialog) {
          setShowApprovalDialog(false);
        } else if (inspectedTask || inspectedSource) {
          setInspectedTask(null);
          setInspectedSource(null);
        } else {
          onClose();
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener("keydown", onKeyDown);
      previousFocusRef.current?.focus?.();
    };
  }, [isOpen, onClose, showApprovalDialog, inspectedTask, inspectedSource]);

  // Elapsed timer during AI analysis
  useEffect(() => {
    if (!isOptimizing) return;
    setElapsedSeconds(0);
    const timer = setInterval(() => setElapsedSeconds((s) => s + 1), 1000);
    return () => clearInterval(timer);
  }, [isOptimizing]);

  const loadTab = useCallback(
    async (tab: JobModalTab) => {
      if (!job) return;
      const targetJobId = job.job_id;
      setTabLoading((prev) => ({ ...prev, [tab]: true }));
      setTabErrors((prev) => ({ ...prev, [tab]: null }));
      try {
        if (tab === "source") {
          const res = await getDatabricksSourceIntelligence(connectionId, targetJobId);
          if (activeJobIdRef.current === targetJobId) setSourceData(res);
        } else if (tab === "compute") {
          const res = await getDatabricksComputePerformance(connectionId, targetJobId);
          if (activeJobIdRef.current === targetJobId) setComputeData(res);
        } else if (tab === "cost") {
          const res = await getDatabricksCostAnalysis(connectionId, targetJobId);
          if (activeJobIdRef.current === targetJobId) setCostData(res);
        } else if (tab === "ai_optimization") {
          const res = await getDatabricksOptimizationRecommendations(connectionId, targetJobId);
          if (activeJobIdRef.current === targetJobId) {
            setOptData(res);
            if (res.recommendations.length > 0) setSelectedRec(res.recommendations[0]);
          }
        } else if (tab === "roadmap") {
          const res = await getDatabricksOptimizationRoadmap(connectionId, targetJobId);
          if (activeJobIdRef.current === targetJobId) setRoadmapData(res);
        }
      } catch (err) {
        if (activeJobIdRef.current === targetJobId) {
          setTabErrors((prev) => ({
            ...prev,
            [tab]: err instanceof Error ? err.message : "Failed to load job details.",
          }));
        }
      } finally {
        if (activeJobIdRef.current === targetJobId) {
          setTabLoading((prev) => ({ ...prev, [tab]: false }));
        }
      }
    },
    [connectionId, job]
  );

  // Lazy-load tab data when tab opens
  useEffect(() => {
    if (!isOpen || !job) return;
    if (activeTab === "source" && !sourceData && !tabLoading.source) loadTab("source");
    if (activeTab === "compute" && !computeData && !tabLoading.compute) loadTab("compute");
    if (activeTab === "cost" && !costData && !tabLoading.cost) loadTab("cost");
    if (activeTab === "ai_optimization" && !optData && !tabLoading.ai_optimization) {
      loadTab("ai_optimization");
    }
    if (activeTab === "roadmap" && !roadmapData && !tabLoading.roadmap) loadTab("roadmap");
  }, [
    isOpen,
    job,
    activeTab,
    sourceData,
    computeData,
    costData,
    optData,
    roadmapData,
    tabLoading,
    loadTab,
  ]);

  const executeJobOptimization = async (humanApproved: boolean, forceRefresh = false) => {
    if (!job || isOptimizing) return;
    const targetJobId = job.job_id;
    setShowApprovalDialog(false);
    setActiveTab("ai_optimization");
    setIsOptimizing(true);
    setOptError(null);
    setCompletedStages(1);

    try {
      // Load supporting context truthfully if not yet loaded
      if (!computeData) {
        await getDatabricksComputePerformance(connectionId, targetJobId)
          .then((d) => activeJobIdRef.current === targetJobId && setComputeData(d))
          .catch(() => null);
      }
      setCompletedStages(2);
      if (!sourceData) {
        await getDatabricksSourceIntelligence(connectionId, targetJobId)
          .then((d) => activeJobIdRef.current === targetJobId && setSourceData(d))
          .catch(() => null);
      }
      setCompletedStages(3);

      const res = await optimizeSingleDatabricksJob(connectionId, targetJobId, {
        use_ai: humanApproved,
        human_approved: humanApproved,
        approval_note: humanApproved
          ? "Confirmed via Optimize Job with AI dialog"
          : "Deterministic job optimization",
        force_refresh: forceRefresh,
      });

      if (activeJobIdRef.current !== targetJobId) return;
      setCompletedStages(4);
      setOptData(res);
      if (res.recommendations.length > 0) setSelectedRec(res.recommendations[0]);
      setRoadmapData(null); // invalidate roadmap cache for this job
      setCompletedStages(5);
      onOptimizationUpdated?.();
    } catch (err) {
      if (activeJobIdRef.current !== targetJobId) return;
      const msg = err instanceof Error ? err.message : "Optimization request failed.";
      if (msg.toLowerCase().includes("human confirmation") || msg.includes("409")) {
        setShowApprovalDialog(true);
      } else {
        setOptError(msg);
      }
    } finally {
      if (activeJobIdRef.current === targetJobId) {
        setIsOptimizing(false);
      }
    }
  };

  const handleOptimizeClick = async (forceRefresh = false) => {
    if (!job || isOptimizing) return;
    setOptError(null);
    // Check if external AI is enabled in backend readiness
    const currentOpt =
      optData ||
      (await getDatabricksOptimizationRecommendations(connectionId, job.job_id).catch(() => null));
    if (currentOpt && !optData) setOptData(currentOpt);

    if (currentOpt?.groq_readiness.live_inference_ready) {
      setApprovalChecked(false);
      setShowApprovalDialog(true);
    } else {
      await executeJobOptimization(false, forceRefresh);
    }
  };

  const handleCopy = (id: string, text: string) => {
    navigator.clipboard?.writeText(text);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 1800);
  };

  const jobSources = useMemo(() => {
    if (!sourceData || !job) return [];
    return sourceData.records.filter(
      (r) => r.job_id === job.job_id && !r.is_standalone_validation_sample
    );
  }, [sourceData, job]);

  const hasExecutionHistory =
    !!job &&
    job.history_status !== "HISTORY_UNAVAILABLE" &&
    job.performance_metrics.sample_runs_count > 0;

  if (!isOpen || !job) return null;

  const workloadLabel =
    WORKLOAD_LABELS[job.evidence.workload_category] || "General Workflow";
  const complexityLabel = formatComplexity(
    optData?.complexity_assessments[0]?.complexity_level || job.evidence.job_complexity
  );

  return (
    <div
      className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-[1px] flex items-center justify-center p-0 md:p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="job-modal-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        className={`bg-white border border-slate-200 shadow-2xl flex flex-col overflow-hidden transition-all pb-safe ${
          isFullscreen
            ? "w-screen h-[100dvh] max-w-none rounded-none"
            : "w-screen h-[100dvh] rounded-none md:w-[92vw] md:max-w-7xl md:h-[88dvh] md:rounded-xl"
        }`}
      >
        {/* FIXED MODAL HEADER */}
        <div className="px-4 sm:px-6 py-3 sm:py-4 border-b border-slate-200 bg-white flex flex-wrap items-center justify-between gap-3 shrink-0">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2
                id="job-modal-title"
                className="text-base sm:text-lg font-semibold text-slate-900 truncate max-w-full"
              >
                {job.job_name}
              </h2>
              <span className="px-2 py-0.5 rounded-md bg-slate-100 text-slate-700 text-xs font-medium">
                {workloadLabel}
              </span>
              <span className="px-2 py-0.5 rounded-md bg-slate-100 text-slate-700 text-xs font-medium">
                Complexity: {complexityLabel}
              </span>
              {hasExecutionHistory && job.performance_metrics.last_run_status && (
                <span
                  className={`px-2 py-0.5 rounded-md text-xs font-medium ${
                    job.performance_metrics.last_run_status === "SUCCESS"
                      ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                      : "bg-amber-50 text-amber-800 border border-amber-200"
                  }`}
                >
                  Last run: {job.performance_metrics.last_run_status}
                </span>
              )}
            </div>
            <div className="text-xs text-slate-500 mt-1 flex flex-wrap items-center gap-3">
              <span className="font-mono">Job ID: {job.job_id}</span>
              <span className="truncate">Workspace: {workspaceName} ({workspaceId})</span>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0 w-full sm:w-auto justify-end">
            <button
              type="button"
              onClick={() => handleOptimizeClick(false)}
              disabled={isOptimizing}
              className="flex-1 sm:flex-initial justify-center min-h-[44px] px-3.5 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold flex items-center gap-1.5 disabled:opacity-50"
            >
              <Sparkles className="w-3.5 h-3.5" />
              <span>{isOptimizing ? "Analyzing..." : "Optimize Job with AI"}</span>
            </button>
            <button
              type="button"
              onClick={() => setIsFullscreen((f) => !f)}
              className="hidden md:flex min-w-[44px] min-h-[44px] items-center justify-center rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-600"
              aria-label={isFullscreen ? "Exit full screen" : "Expand full screen"}
              title={isFullscreen ? "Exit full screen" : "Expand full screen"}
            >
              {isFullscreen ? (
                <Minimize2 className="w-4 h-4" />
              ) : (
                <Maximize2 className="w-4 h-4" />
              )}
            </button>
            <button
              type="button"
              onClick={onClose}
              className="min-w-[44px] min-h-[44px] flex items-center justify-center rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-600"
              aria-label="Close job details"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* FIXED TAB NAVIGATION */}
        <div
          className="px-4 sm:px-6 border-b border-slate-200 bg-slate-50/70 flex items-center gap-1 overflow-x-auto shrink-0"
          role="tablist"
          aria-label="Job details sections"
        >
          {(
            [
              ["overview", "Overview"],
              ["source", "Source Intelligence"],
              ["compute", "Compute Performance"],
              ["cost", "Cost Analysis"],
              ["ai_optimization", "AI Optimization"],
              ["roadmap", "Roadmap"],
            ] as [JobModalTab, string][]
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={activeTab === id}
              onClick={() => setActiveTab(id)}
              className={`px-3.5 py-2.5 text-xs font-semibold border-b-2 whitespace-nowrap transition ${
                activeTab === id
                  ? "border-slate-900 text-slate-900 bg-white"
                  : "border-transparent text-slate-600 hover:text-slate-900"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        {/* SCROLLABLE BODY + OPTIONAL RIGHT-SIDE TASK INSPECTOR */}
        <div className="flex-1 min-h-0 flex overflow-hidden">
          <div className="flex-1 overflow-y-auto p-6 space-y-6">
            {/* TAB 1: OVERVIEW */}
            {activeTab === "overview" && (
              <div className="space-y-6">
                {/* Concise Job Summary */}
                <div className="grid grid-cols-2 md:grid-cols-4 gap-4 border border-slate-200 rounded-lg p-4 bg-white">
                  <div>
                    <div className="text-[11px] font-medium text-slate-500">Tasks &amp; Depth</div>
                    <div className="text-sm font-semibold text-slate-900 mt-0.5">
                      {job.task_count} task(s) · Depth {job.dag_depth}
                    </div>
                  </div>
                  <div>
                    <div className="text-[11px] font-medium text-slate-500">Schedule</div>
                    <div className="text-sm font-semibold text-slate-900 mt-0.5">
                      {job.schedule_quartz_expression
                        ? `${job.schedule_quartz_expression}${job.schedule_paused ? " (Paused)" : ""}`
                        : "Manual / Triggered"}
                    </div>
                  </div>
                  <div>
                    <div className="text-[11px] font-medium text-slate-500">Success Rate</div>
                    <div className="text-sm font-semibold text-slate-900 mt-0.5">
                      {hasExecutionHistory
                        ? `${job.performance_metrics.success_rate_percent.toFixed(1)}% (${job.performance_metrics.sample_runs_count} runs)`
                        : "Unavailable"}
                    </div>
                  </div>
                  <div>
                    <div className="text-[11px] font-medium text-slate-500">Avg. Duration</div>
                    <div className="text-sm font-semibold text-slate-900 mt-0.5">
                      {hasExecutionHistory
                        ? formatDuration(job.performance_metrics.mean_duration_seconds)
                        : "Unavailable"}
                    </div>
                  </div>
                </div>

                {/* Phase D9: Permissions & Access Availability */}
                <div className="border border-slate-200 rounded-lg p-4 space-y-3 bg-slate-50/60">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-semibold text-slate-900 flex items-center gap-2">
                        <ShieldCheck className="w-4 h-4 text-slate-700" />
                        <span>Permissions &amp; Access Availability</span>
                      </h3>
                      <p className="text-xs text-slate-500 mt-0.5">
                        {permissionsData
                          ? permissionsData.user_summary_message
                          : permissionsLoading
                            ? "Checking read-only analysis capabilities..."
                            : "Read-only permission intelligence for this workload."}
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={async () => {
                          setPermissionsLoading(true);
                          try {
                            const updated = await checkWorkloadAccess(job.job_id, {
                              connection_id: connectionId,
                              workspace_id: workspaceId,
                            });
                            setPermissionsData(updated);
                          } finally {
                            setPermissionsLoading(false);
                          }
                        }}
                        className="min-h-[40px] px-3 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-100 text-xs font-semibold text-slate-700 inline-flex items-center gap-1.5"
                      >
                        <RefreshCw className={`w-3.5 h-3.5 ${permissionsLoading ? "animate-spin" : ""}`} />
                        <span>Recheck Access</span>
                      </button>
                      {permissionsData &&
                        permissionsData.restricted_capabilities.some((f) => f.request_eligible) && (
                          <>
                            <RequestAllMissingPermissionsButton
                              connectionId={connectionId}
                              provider={permissionsData.provider}
                              workloadId={job.job_id}
                              workloadName={job.job_name}
                              capabilities={permissionsData.restricted_capabilities
                                .filter((f) => f.request_eligible && !f.active_request_id)
                                .map((f) => f.capability)}
                              approverEmail={permissionsData.owner_resolution.access_approver_email}
                              onSuccess={() => {
                                void checkWorkloadAccess(job.job_id, {
                                  connection_id: connectionId,
                                  workspace_id: workspaceId,
                                }).then(setPermissionsData);
                              }}
                            />
                            <button
                              type="button"
                              onClick={() => setIsAccessModalOpen(true)}
                              className="min-h-[36px] px-3 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 text-slate-800 text-xs font-semibold"
                            >
                              Customize ({permissionsData.restricted_capabilities.filter((f) => f.request_eligible).length})
                            </button>
                          </>
                        )}
                    </div>
                  </div>

                  {permissionsData && (
                    <div className="space-y-2">
                      <div className="text-[11px] text-slate-600">
                        <strong>Resolved Approver:</strong>{" "}
                        {permissionsData.owner_resolution.user_message}
                      </div>
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                        {[
                          ...permissionsData.available_capabilities,
                          ...permissionsData.restricted_capabilities,
                          ...permissionsData.unavailable_capabilities,
                        ].map((cap) => (
                          <div
                            key={cap.capability}
                            className="p-2.5 rounded-lg border border-slate-200 bg-white flex items-start justify-between gap-2 text-xs"
                          >
                            <div className="min-w-0 space-y-1.5">
                              <div className="font-semibold text-slate-900">{cap.label}</div>
                              <div className="text-[11px] text-slate-500">{cap.user_message}</div>
                              <RequestAccessButton
                                connectionId={connectionId}
                                provider={permissionsData.provider}
                                workloadId={job.job_id}
                                workloadName={job.job_name}
                                capability={cap.capability}
                                requiredPermission={cap.required_permission}
                                availabilityStatus={cap.availability_status}
                                approverName={permissionsData.owner_resolution.access_approver_name}
                                approverEmail={permissionsData.owner_resolution.access_approver_email}
                                activeRequestId={cap.active_request_id}
                                activeRequestStatus={cap.active_request_status}
                                onSuccess={() => {
                                  void checkWorkloadAccess(job.job_id, {
                                    connection_id: connectionId,
                                    workspace_id: workspaceId,
                                  }).then(setPermissionsData);
                                }}
                              />
                            </div>
                            <span
                              className={`shrink-0 px-2 py-0.5 rounded text-[10px] font-semibold ${
                                cap.availability_status === "ACCESS_GRANTED"
                                  ? "bg-emerald-50 text-emerald-700"
                                  : cap.availability_status === "ACCESS_DENIED"
                                    ? "bg-rose-50 text-rose-700"
                                    : "bg-slate-100 text-slate-600"
                              }`}
                            >
                              {cap.availability_status}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>

                {/* Task Dependency DAG */}
                <div className="border border-slate-200 rounded-lg p-4 space-y-3">
                  <div className="flex items-center justify-between">
                    <h3 className="text-sm font-semibold text-slate-900 flex items-center gap-2">
                      <Workflow className="w-4 h-4 text-slate-600" />
                      <span>Task Workflow &amp; Dependencies</span>
                    </h3>
                    <span className="text-xs text-slate-500">
                      Select any task to inspect configuration and findings
                    </span>
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2.5">
                    {job.tasks.map((task) => (
                      <button
                        key={task.task_key}
                        type="button"
                        onClick={() => {
                          setInspectedTask(task);
                          setInspectedSource(null);
                        }}
                        className={`text-left p-3 rounded-lg border transition ${
                          inspectedTask?.task_key === task.task_key
                            ? "border-slate-900 bg-slate-50"
                            : "border-slate-200 hover:border-slate-400 bg-white"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-semibold text-slate-900 truncate">
                            {task.task_key}
                          </span>
                          <span className="text-[11px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-600">
                            {task.task_type}
                          </span>
                        </div>
                        <div className="text-[11px] text-slate-500 mt-1">
                          Compute: {task.cluster_mode || "Configured"}
                        </div>
                        <div className="text-[11px] text-slate-500 mt-0.5 truncate">
                          Depends on:{" "}
                          {task.depends_on.length > 0 ? task.depends_on.join(", ") : "None (root)"}
                        </div>
                      </button>
                    ))}
                  </div>
                </div>

                {/* Execution History */}
                <div className="border border-slate-200 rounded-lg p-4 space-y-3">
                  <h3 className="text-sm font-semibold text-slate-900 flex items-center gap-2">
                    <Clock className="w-4 h-4 text-slate-600" />
                    <span>Execution History</span>
                  </h3>
                  {!hasExecutionHistory || job.recent_runs.length === 0 ? (
                    <div className="p-4 rounded-lg bg-slate-50 border border-slate-200 text-xs text-slate-600">
                      No execution history available within the selected observation window.
                    </div>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs">
                        <thead>
                          <tr className="border-b border-slate-200 text-[11px] font-semibold text-slate-500">
                            <th className="py-2 px-3">Run ID</th>
                            <th className="py-2 px-3">Status</th>
                            <th className="py-2 px-3">Started</th>
                            <th className="py-2 px-3">Duration</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {job.recent_runs.map((run) => (
                            <tr key={run.run_id} className="hover:bg-slate-50">
                              <td className="py-2 px-3 font-mono text-slate-700">{run.run_id}</td>
                              <td className="py-2 px-3 font-medium text-slate-900">
                                {run.result_state || run.state || "UNKNOWN"}
                              </td>
                              <td className="py-2 px-3 text-slate-600">
                                {run.start_time
                                  ? formatDeterministicDateTime(run.start_time)
                                  : "—"}
                              </td>
                              <td className="py-2 px-3 text-slate-700">
                                {formatDuration(run.run_duration_seconds || 0)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* TAB 2: SOURCE INTELLIGENCE */}
            {activeTab === "source" && (
              <div className="space-y-4">
                {tabLoading.source ? (
                  <div className="p-6 text-xs text-slate-500">Loading job source inventory...</div>
                ) : tabErrors.source ? (
                  <div className="p-4 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700">
                    {tabErrors.source}
                  </div>
                ) : (
                  <>
                    <div className="border border-slate-200 rounded-lg p-4 bg-slate-50/60 flex flex-wrap items-center justify-between gap-2 text-xs">
                      <div>
                        <span className="font-semibold text-slate-900">Job Source Availability: </span>
                        <span className="text-slate-600">
                          {jobSources.filter((s) => s.accessibility_status === "SOURCE_ACCESSIBLE").length} of{" "}
                          {jobSources.length || job.task_count} task source(s) available for inspection.
                        </span>
                      </div>
                      <span className="text-[11px] text-slate-500">
                        Only job-associated sources are shown
                      </span>
                    </div>

                    {jobSources.length === 0 ? (
                      <div className="p-6 border border-slate-200 rounded-lg text-xs text-slate-600">
                        No source references recorded for this job yet.
                      </div>
                    ) : (
                      <div className="border border-slate-200 rounded-lg overflow-hidden">
                        <table className="w-full text-left text-xs">
                          <thead>
                            <tr className="border-b border-slate-200 bg-slate-50 text-[11px] font-semibold text-slate-500">
                              <th className="py-2.5 px-3">Task</th>
                              <th className="py-2.5 px-3">Source name</th>
                              <th className="py-2.5 px-3">Source type</th>
                              <th className="py-2.5 px-3">Language</th>
                              <th className="py-2.5 px-3">Availability</th>
                              <th className="py-2.5 px-3 text-right">Actions</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100">
                            {jobSources.map((src) => {
                              const key = `${src.job_id}:${src.task_key}`;
                              const isExpanded = !!expandedSourceKeys[key];
                              const sourceName =
                                (src.normalized_path || src.original_path || src.task_key)
                                  .split("/")
                                  .pop() || src.task_key;
                              const availLabel =
                                SOURCE_AVAILABILITY_LABELS[src.accessibility_status] ||
                                "Temporarily unavailable";
                              return (
                                <React.Fragment key={key}>
                                  <tr className="hover:bg-slate-50">
                                    <td className="py-2.5 px-3 font-medium text-slate-900">
                                      {src.task_key}
                                    </td>
                                    <td className="py-2.5 px-3 text-slate-800">{sourceName}</td>
                                    <td className="py-2.5 px-3 text-slate-600">{src.source_type}</td>
                                    <td className="py-2.5 px-3 text-slate-600">
                                      {src.source_language || "—"}
                                    </td>
                                    <td className="py-2.5 px-3">
                                      <span
                                        className={`px-2 py-0.5 rounded text-[11px] font-medium ${
                                          src.accessibility_status === "SOURCE_ACCESSIBLE"
                                            ? "bg-emerald-50 text-emerald-700"
                                            : "bg-slate-100 text-slate-700"
                                        }`}
                                      >
                                        {availLabel}
                                      </span>
                                    </td>
                                    <td className="py-2.5 px-3 text-right space-x-3">
                                      <button
                                        type="button"
                                        onClick={() =>
                                          setExpandedSourceKeys((p) => ({ ...p, [key]: !p[key] }))
                                        }
                                        className="text-slate-500 hover:text-slate-900"
                                      >
                                        {isExpanded ? "Hide path" : "Metadata"}
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => {
                                          setInspectedSource(src);
                                          setInspectedTask(
                                            job.tasks.find((t) => t.task_key === src.task_key) || null
                                          );
                                        }}
                                        className="font-semibold text-slate-900 hover:underline"
                                      >
                                        View Details
                                      </button>
                                    </td>
                                  </tr>
                                  {isExpanded && (
                                    <tr className="bg-slate-50/70">
                                      <td colSpan={6} className="px-4 py-2.5 text-[11px] text-slate-600 space-y-1">
                                        <div>
                                          <span className="font-semibold">Path:</span>{" "}
                                          <span className="font-mono">
                                            {src.normalized_path || src.original_path || "N/A"}
                                          </span>
                                        </div>
                                        {src.sha256_content_hash && (
                                          <div>
                                            <span className="font-semibold">SHA-256:</span>{" "}
                                            <span className="font-mono">{src.sha256_content_hash}</span>
                                          </div>
                                        )}
                                        {src.error_detail && (
                                          <div className="text-slate-500">{src.error_detail}</div>
                                        )}
                                      </td>
                                    </tr>
                                  )}
                                </React.Fragment>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </>
                )}
              </div>
            )}

            {/* TAB 3: COMPUTE PERFORMANCE */}
            {activeTab === "compute" && (
              <div className="space-y-4">
                {tabLoading.compute ? (
                  <div className="p-6 text-xs text-slate-500">Loading job compute configuration...</div>
                ) : tabErrors.compute ? (
                  <div className="p-4 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700">
                    {tabErrors.compute}
                  </div>
                ) : (
                  <>
                    {(!computeData || computeData.utilization_observations.length === 0) && (
                      <div className="p-3.5 rounded-lg bg-slate-50 border border-slate-200 text-xs text-slate-700">
                        Utilization data is currently unavailable. Configuration-based analysis remains available.
                      </div>
                    )}

                    <div className="border border-slate-200 rounded-lg overflow-hidden">
                      <table className="w-full text-left text-xs">
                        <thead>
                          <tr className="border-b border-slate-200 bg-slate-50 text-[11px] font-semibold text-slate-500">
                            <th className="py-2.5 px-3">Task / Scope</th>
                            <th className="py-2.5 px-3">Compute Type</th>
                            <th className="py-2.5 px-3">Driver / Worker Instance</th>
                            <th className="py-2.5 px-3">Scaling</th>
                            <th className="py-2.5 px-3">Spot Policy</th>
                            <th className="py-2.5 px-3">Runtime</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {(computeData?.snapshots.length ?? 0) > 0 ? (
                            computeData!.snapshots.map((snap, snapIdx) => {
                              const isServerless = snap.compute_type === "SERVERLESS";
                              return (
                                <tr
                                  key={`${snap.cluster_id || snap.task_key || "snap"}-${snapIdx}`}
                                  className="hover:bg-slate-50"
                                >
                                  <td className="py-2.5 px-3 font-medium text-slate-900">
                                    {snap.task_key || snap.compute_name || "Job compute"}
                                  </td>
                                  <td className="py-2.5 px-3 text-slate-700">
                                    {isServerless ? "Serverless" : snap.compute_type}
                                  </td>
                                  <td className="py-2.5 px-3 text-slate-600 font-mono text-[11px]">
                                    {isServerless
                                      ? "Managed Serverless"
                                      : `${snap.driver_node_type || "—"} / ${snap.worker_node_type || "—"}`}
                                  </td>
                                  <td className="py-2.5 px-3 text-slate-700">
                                    {isServerless
                                      ? "Auto-managed"
                                      : snap.autoscale_min_workers != null
                                        ? `Autoscale ${snap.autoscale_min_workers}–${snap.autoscale_max_workers}`
                                        : snap.fixed_worker_count != null
                                          ? `Fixed (${snap.fixed_worker_count} workers)`
                                          : "—"}
                                  </td>
                                  <td className="py-2.5 px-3 text-slate-700">{snap.spot_policy}</td>
                                  <td className="py-2.5 px-3 text-slate-600 font-mono text-[11px]">
                                    {snap.runtime_version || "—"}
                                  </td>
                                </tr>
                              );
                            })
                          ) : (
                            job.tasks.map((t) => (
                              <tr key={t.task_key} className="hover:bg-slate-50">
                                <td className="py-2.5 px-3 font-medium text-slate-900">
                                  {t.task_key}
                                </td>
                                <td className="py-2.5 px-3 text-slate-700">
                                  {t.cluster_mode || "Configured"}
                                </td>
                                <td className="py-2.5 px-3 text-slate-600">
                                  {t.new_cluster_node_type || "—"}
                                </td>
                                <td className="py-2.5 px-3 text-slate-600">
                                  {t.new_cluster_num_workers != null
                                    ? `Fixed (${t.new_cluster_num_workers})`
                                    : "—"}
                                </td>
                                <td className="py-2.5 px-3 text-slate-600">—</td>
                                <td className="py-2.5 px-3 text-slate-600">—</td>
                              </tr>
                            ))
                          )}
                        </tbody>
                      </table>
                    </div>

                    {computeData && computeData.telemetry_note && (
                      <div className="border border-slate-200 rounded-lg p-3">
                        <button
                          type="button"
                          onClick={() => setShowPermissionDetails((v) => !v)}
                          className="text-xs font-semibold text-slate-700 flex items-center gap-1.5"
                        >
                          {showPermissionDetails ? (
                            <ChevronDown className="w-3.5 h-3.5" />
                          ) : (
                            <ChevronRight className="w-3.5 h-3.5" />
                          )}
                          <span>Telemetry permission diagnostics</span>
                        </button>
                        {showPermissionDetails && (
                          <div className="mt-2 space-y-1 text-[11px] text-slate-600">
                            <div>Coverage: {computeData.telemetry_coverage}</div>
                            <div>{computeData.telemetry_note}</div>
                          </div>
                        )}
                      </div>
                    )}
                  </>
                )}
              </div>
            )}

            {/* TAB 4: COST ANALYSIS */}
            {activeTab === "cost" && (
              <div className="space-y-4">
                {tabLoading.cost ? (
                  <div className="p-6 text-xs text-slate-500">Loading job cost analysis...</div>
                ) : tabErrors.cost ? (
                  <div className="p-4 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700">
                    {tabErrors.cost}
                  </div>
                ) : (
                  <>
                    <div className="grid grid-cols-2 md:grid-cols-4 gap-4 border border-slate-200 rounded-lg p-4">
                      <div>
                        <div className="text-[11px] text-slate-500">Observed Job Cost</div>
                        <div className="text-sm font-semibold text-slate-900 mt-0.5">
                          {costData?.total_invoiced_cost_usd != null
                            ? `$${Number(costData.total_invoiced_cost_usd).toFixed(2)}`
                            : "Unavailable"}
                        </div>
                      </div>
                      <div>
                        <div className="text-[11px] text-slate-500">Catalog Estimate</div>
                        <div className="text-sm font-semibold text-slate-900 mt-0.5">
                          {costData?.total_catalog_estimated_cost_usd != null
                            ? `$${Number(costData.total_catalog_estimated_cost_usd).toFixed(2)}`
                            : "Unavailable"}
                        </div>
                      </div>
                      <div>
                        <div className="text-[11px] text-slate-500">DBU Consumption</div>
                        <div className="text-sm font-semibold text-slate-900 mt-0.5">
                          {costData?.total_dbu_quantity != null
                            ? `${Number(costData.total_dbu_quantity).toFixed(2)} DBUs`
                            : "Unavailable"}
                        </div>
                      </div>
                      <div>
                        <div className="text-[11px] text-slate-500">Potential Savings</div>
                        <div className="text-sm font-semibold text-slate-900 mt-0.5">
                          Not yet quantifiable
                        </div>
                      </div>
                    </div>

                    {costData?.billing_coverage !== "AVAILABLE" && (
                      <div className="p-4 rounded-lg bg-slate-50 border border-slate-200 text-xs text-slate-700 space-y-2">
                        <p className="font-medium text-slate-900">
                          Billing data is unavailable. Additional access is required to calculate job-level financial benefits.
                        </p>
                        <button
                          type="button"
                          onClick={() => setShowPermissionDetails((v) => !v)}
                          className="text-slate-600 hover:text-slate-900 font-semibold flex items-center gap-1"
                        >
                          {showPermissionDetails ? (
                            <ChevronDown className="w-3.5 h-3.5" />
                          ) : (
                            <ChevronRight className="w-3.5 h-3.5" />
                          )}
                          <span>Technical permission &amp; warehouse details</span>
                        </button>
                        {showPermissionDetails && (
                          <div className="pt-1 space-y-1 text-[11px] text-slate-600">
                            <div>
                              Warehouse state: {costData?.warehouse_state || "STOPPED"} (never started automatically)
                            </div>
                            {costData?.limitations.map((lim, i) => (
                              <div key={i}>• {lim}</div>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </>
                )}
              </div>
            )}

            {/* TAB 5: AI OPTIMIZATION */}
            {activeTab === "ai_optimization" && (
              <div className="space-y-5">
                {optError && (
                  <div className="p-3.5 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700 flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <AlertTriangle className="w-4 h-4 shrink-0" />
                      <span>{optError}</span>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleOptimizeClick(false)}
                      className="px-2.5 py-1 rounded bg-white border border-red-200 font-semibold"
                    >
                      Retry
                    </button>
                  </div>
                )}

                {isOptimizing ? (
                  <div className="border border-slate-200 rounded-lg p-6 space-y-5 bg-white">
                    <div className="flex items-center justify-between">
                      <div>
                        <h3 className="text-sm font-semibold text-slate-900">
                          Optimizing {job.job_name}
                        </h3>
                        <p className="text-xs text-slate-500 mt-0.5">
                          Evaluating configuration, execution telemetry, and efficiency opportunities...
                        </p>
                      </div>
                      <span className="text-xs font-mono text-slate-500">{elapsedSeconds}s</span>
                    </div>

                    <div className="space-y-2.5">
                      {ANALYSIS_STAGES.map((stage, idx) => {
                        const done = idx < completedStages;
                        const active = idx === completedStages;
                        return (
                          <div key={stage} className="flex items-center gap-2.5 text-xs">
                            {done ? (
                              <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                            ) : active ? (
                              <RefreshCw className="w-4 h-4 text-slate-700 animate-spin motion-reduce:animate-none shrink-0" />
                            ) : (
                              <div className="w-4 h-4 rounded-full border border-slate-300 shrink-0" />
                            )}
                            <span
                              className={
                                done
                                  ? "text-slate-900 font-medium"
                                  : active
                                    ? "text-slate-900 font-semibold"
                                    : "text-slate-400"
                              }
                            >
                              {stage}
                            </span>
                          </div>
                        );
                      })}
                    </div>

                    {/* Stable skeleton placeholders */}
                    <div className="space-y-2 pt-2">
                      <div className="h-4 bg-slate-100 rounded w-3/4 animate-pulse motion-reduce:animate-none" />
                      <div className="h-4 bg-slate-100 rounded w-1/2 animate-pulse motion-reduce:animate-none" />
                    </div>
                  </div>
                ) : !optData || optData.recommendations.length === 0 ? (
                  <div className="border border-slate-200 rounded-lg p-8 text-center space-y-3">
                    <h3 className="text-sm font-semibold text-slate-900">
                      No optimization report generated for this job yet
                    </h3>
                    <p className="text-xs text-slate-500 max-w-md mx-auto">
                      Click Optimize Job with AI to evaluate compute configuration, execution history, and code efficiency for {job.job_name}.
                    </p>
                    <button
                      type="button"
                      onClick={() => handleOptimizeClick(false)}
                      className="px-4 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold inline-flex items-center gap-1.5"
                    >
                      <Sparkles className="w-3.5 h-3.5" />
                      <span>Optimize Job with AI</span>
                    </button>
                  </div>
                ) : (
                  <div className="space-y-6">
                    {/* Executive Summary */}
                    <div className="border border-slate-200 rounded-lg p-4 bg-slate-50/60 flex flex-wrap items-center justify-between gap-3">
                      <div className="space-y-1">
                        <h3 className="text-sm font-semibold text-slate-900">Executive summary</h3>
                        <p className="text-xs text-slate-700">
                          Identified <strong>{optData.recommendations.length}</strong> prioritized
                          improvement(s) for <strong>{job.job_name}</strong> (Complexity:{" "}
                          <strong>{complexityLabel}</strong>).{" "}
                          {optData.summary.estimated_monthly_savings_usd != null
                            ? `Estimated monthly savings: $${optData.summary.estimated_monthly_savings_usd.toFixed(2)}.`
                            : "Financial savings are not yet quantifiable until billing telemetry is connected."}
                        </p>
                        {optData.generated_at && (
                          <div className="text-[11px] text-slate-500">
                            Last analyzed: {formatDeterministicDateTime(optData.generated_at)}
                          </div>
                        )}
                      </div>
                      <button
                        type="button"
                        onClick={() => handleOptimizeClick(true)}
                        className="px-3 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 flex items-center gap-1.5"
                      >
                        <RefreshCw className="w-3.5 h-3.5" />
                        <span>Refresh analysis</span>
                      </button>
                    </div>

                    {/* Recommended Improvements + Detailed Recommendation Split */}
                    <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
                      <div className="lg:col-span-5 border border-slate-200 rounded-lg overflow-hidden">
                        <div className="px-3.5 py-2.5 bg-slate-50 border-b border-slate-200 text-xs font-semibold text-slate-700">
                          Recommended improvements
                        </div>
                        <div className="divide-y divide-slate-100">
                          {optData.recommendations.map((rec) => (
                            <button
                              key={rec.recommendation_id}
                              type="button"
                              onClick={() => setSelectedRec(rec)}
                              className={`w-full text-left p-3.5 transition ${
                                selectedRec?.recommendation_id === rec.recommendation_id
                                  ? "bg-slate-50 border-l-2 border-l-slate-900"
                                  : "hover:bg-slate-50/70"
                              }`}
                            >
                              <div className="text-xs font-semibold text-slate-900">
                                {rec.title}
                              </div>
                              <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
                                <span>Priority: {rec.priority}</span>
                                <span>·</span>
                                <span>Effort: {rec.implementation_effort}</span>
                                <span>·</span>
                                <span>
                                  {rec.affected_tasks.length > 0
                                    ? `${rec.affected_tasks.length} task(s)`
                                    : "Job-wide"}
                                </span>
                              </div>
                            </button>
                          ))}
                        </div>
                      </div>

                      {selectedRec && (
                        <div className="lg:col-span-7 border border-slate-200 rounded-lg p-5 space-y-4 text-xs">
                          <div>
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <h4 className="text-sm font-semibold text-slate-900">
                                {selectedRec.title}
                              </h4>
                              <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-medium text-[11px]">
                                Confidence: {Math.round(selectedRec.confidence_score * 100)}%
                              </span>
                            </div>
                          </div>

                          <div className="space-y-1">
                            <div className="font-semibold text-slate-800">Current issue</div>
                            <p className="text-slate-600">{selectedRec.problem_statement}</p>
                          </div>

                          <div className="space-y-1">
                            <div className="font-semibold text-slate-800">Supporting evidence</div>
                            <p className="text-slate-600">{selectedRec.evidence_summary}</p>
                          </div>

                          <div className="space-y-1">
                            <div className="font-semibold text-slate-800">Proposed implementation</div>
                            <p className="text-slate-700">{selectedRec.proposed_change}</p>
                            <ol className="list-decimal pl-4 text-slate-600 space-y-0.5 pt-1">
                              {selectedRec.implementation_steps.map((step, i) => (
                                <li key={i}>{step}</li>
                              ))}
                            </ol>
                          </div>

                          {selectedRec.code_comparison && (
                            <div className="space-y-2 border-t border-slate-100 pt-3">
                              <div className="flex items-center justify-between">
                                <span className="font-semibold text-slate-800 flex items-center gap-1.5">
                                  <Code2 className="w-3.5 h-3.5" />
                                  <span>
                                    Suggested code improvement (not automatically applied)
                                  </span>
                                </span>
                                <button
                                  type="button"
                                  onClick={() =>
                                    handleCopy(
                                      selectedRec.recommendation_id,
                                      selectedRec.code_comparison!.after_snippet
                                    )
                                  }
                                  className="px-2 py-1 rounded border border-slate-200 hover:bg-slate-50 text-[11px] flex items-center gap-1"
                                >
                                  {copiedId === selectedRec.recommendation_id ? (
                                    <>
                                      <Check className="w-3 h-3 text-emerald-600" />
                                      <span>Copied</span>
                                    </>
                                  ) : (
                                    <>
                                      <Copy className="w-3 h-3" />
                                      <span>Copy suggestion</span>
                                    </>
                                  )}
                                </button>
                              </div>
                              <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                                <pre className="p-2.5 rounded bg-slate-50 border border-slate-200 text-[11px] font-mono overflow-x-auto">
                                  {selectedRec.code_comparison.before_snippet}
                                </pre>
                                <pre className="p-2.5 rounded bg-emerald-50/50 border border-emerald-200 text-[11px] font-mono overflow-x-auto">
                                  {selectedRec.code_comparison.after_snippet}
                                </pre>
                              </div>
                            </div>
                          )}

                          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 border-t border-slate-100 pt-3">
                            <div>
                              <div className="font-semibold text-slate-800">Financial impact</div>
                              <p className="text-slate-600 mt-0.5">
                                {selectedRec.estimated_monthly_savings_usd != null
                                  ? `$${selectedRec.estimated_monthly_savings_usd.toFixed(2)}/month`
                                  : "Not yet quantifiable"}{" "}
                                — {selectedRec.savings_basis}
                              </p>
                            </div>
                            <div>
                              <div className="font-semibold text-slate-800">Risk &amp; rollback</div>
                              <p className="text-slate-600 mt-0.5">
                                {selectedRec.risks_and_tradeoffs[0] || "Low operational risk."} Rollback:{" "}
                                {selectedRec.rollback_plan}
                              </p>
                            </div>
                          </div>

                          <div className="border-t border-slate-100 pt-3">
                            <div className="font-semibold text-slate-800">Recommended next actions</div>
                            <ul className="list-disc pl-4 text-slate-600 mt-0.5 space-y-0.5">
                              {selectedRec.validation_steps.map((v, i) => (
                                <li key={i}>{v}</li>
                              ))}
                            </ul>
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* TAB 6: ROADMAP */}
            {activeTab === "roadmap" && (
              <div className="space-y-4">
                {tabLoading.roadmap ? (
                  <div className="p-6 text-xs text-slate-500">Loading job roadmap...</div>
                ) : tabErrors.roadmap ? (
                  <div className="p-4 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700">
                    {tabErrors.roadmap}
                  </div>
                ) : !roadmapData || roadmapData.total_items === 0 ? (
                  <div className="p-6 border border-slate-200 rounded-lg text-xs text-slate-600">
                    No job-specific roadmap items yet. Run Optimize Job with AI to populate the implementation sequence for {job.job_name}.
                  </div>
                ) : (
                  <div className="space-y-4">
                    <div className="p-3.5 rounded-lg bg-slate-50 border border-slate-200 text-xs text-slate-700">
                      {roadmapData.financial_benefits.non_fabrication_notice}
                    </div>
                    {roadmapData.phases.map((phase) => (
                      <div key={phase.phase_id} className="border border-slate-200 rounded-lg p-4 space-y-2.5">
                        <div className="flex items-center justify-between">
                          <div>
                            <h4 className="text-sm font-semibold text-slate-900">
                              {phase.phase_name}
                            </h4>
                            <p className="text-xs text-slate-500">{phase.description}</p>
                          </div>
                          <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 text-xs font-medium">
                            {phase.item_count} item(s)
                          </span>
                        </div>
                        {phase.items.length > 0 && (
                          <ol className="divide-y divide-slate-100 border-t border-slate-100">
                            {phase.items.map((item) => (
                              <li key={item.recommendation_id} className="py-2.5 text-xs flex flex-wrap items-center justify-between gap-2">
                                <div>
                                  <div className="font-semibold text-slate-900">{item.title}</div>
                                  <div className="text-[11px] text-slate-500">
                                    Validation: {item.validation_steps[0] || "Verify in staging"}
                                  </div>
                                </div>
                                <div className="flex items-center gap-2 text-[11px]">
                                  <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700">
                                    {item.priority}
                                  </span>
                                  <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700">
                                    Effort: {item.implementation_effort}
                                  </span>
                                </div>
                              </li>
                            ))}
                          </ol>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* IN-MODAL RIGHT-SIDE TASK / SOURCE INSPECTOR */}
          {(inspectedTask || inspectedSource) && (
            <aside
              className="fixed inset-0 z-10 md:static md:w-full md:max-w-md border-l border-slate-200 bg-slate-50 md:bg-slate-50/70 overflow-y-auto p-4 sm:p-5 pb-safe space-y-4 text-xs shrink-0"
              aria-label="Task inspector"
            >
              <div className="flex items-start justify-between gap-2 border-b border-slate-200 pb-3">
                <div>
                  <div className="text-[11px] text-slate-500 uppercase font-semibold">
                    Task Inspector
                  </div>
                  <h3 className="text-sm font-semibold text-slate-900 mt-0.5">
                    {inspectedTask?.task_key || inspectedSource?.task_key}
                  </h3>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setInspectedTask(null);
                    setInspectedSource(null);
                  }}
                  className="min-w-[44px] min-h-[44px] flex items-center justify-center rounded-lg hover:bg-slate-200/70 text-slate-600"
                  aria-label="Close task inspector"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>

              {inspectedTask && (
                <div className="space-y-3 bg-white border border-slate-200 rounded-lg p-3.5">
                  <div>
                    <span className="text-slate-500">Task type:</span>{" "}
                    <span className="font-semibold text-slate-900">{inspectedTask.task_type}</span>
                  </div>
                  <div>
                    <span className="text-slate-500">Compute mode:</span>{" "}
                    <span className="font-semibold text-slate-900">
                      {inspectedTask.cluster_mode || "Configured"}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-500">Node type:</span>{" "}
                    <span className="font-semibold text-slate-900">
                      {inspectedTask.new_cluster_node_type || "Managed / Default"}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-500">Dependencies:</span>{" "}
                    <span className="text-slate-800">
                      {inspectedTask.depends_on.length > 0
                        ? inspectedTask.depends_on.join(", ")
                        : "None"}
                    </span>
                  </div>
                </div>
              )}

              {inspectedSource && (
                <div className="space-y-3">
                  <div className="bg-white border border-slate-200 rounded-lg p-3.5 space-y-1.5">
                    <div className="font-semibold text-slate-900">Source Details</div>
                    <div className="text-slate-600">
                      Availability:{" "}
                      <strong>
                        {SOURCE_AVAILABILITY_LABELS[inspectedSource.accessibility_status] ||
                          "Temporarily unavailable"}
                      </strong>
                    </div>
                    <div className="text-[11px] font-mono text-slate-600 break-all">
                      {inspectedSource.normalized_path || inspectedSource.original_path || "N/A"}
                    </div>
                  </div>

                  <div className="space-y-2">
                    <div className="font-semibold text-slate-900">
                      Findings ({inspectedSource.findings.length})
                    </div>
                    {inspectedSource.findings.length === 0 ? (
                      <div className="p-3 bg-white border border-slate-200 rounded-lg text-slate-500">
                        No code findings recorded for this task.
                      </div>
                    ) : (
                      inspectedSource.findings.map((f: DatabricksSourceFinding) => {
                        const plainTitle =
                          PLAIN_FINDING_TITLES[f.rule_id] || f.observed_pattern;
                        const techOpen = !!expandedFindingKeys[f.finding_id];
                        return (
                          <div
                            key={f.finding_id}
                            className="bg-white border border-slate-200 rounded-lg p-3 space-y-1.5"
                          >
                            <div className="font-semibold text-slate-900">{plainTitle}</div>
                            <p className="text-slate-600">{f.potential_impact}</p>
                            <p className="text-slate-800">
                              <strong>Suggested fix:</strong> {f.proposed_improvement}
                            </p>
                            <button
                              type="button"
                              onClick={() =>
                                setExpandedFindingKeys((p) => ({
                                  ...p,
                                  [f.finding_id]: !p[f.finding_id],
                                }))
                              }
                              className="text-[11px] text-slate-500 hover:text-slate-900 font-medium"
                            >
                              {techOpen ? "Hide technical evidence" : "Technical evidence"}
                            </button>
                            {techOpen && (
                              <div className="pt-1 space-y-1 text-[11px] text-slate-500 font-mono">
                                <div>Rule: {f.rule_id} · {f.source_location}</div>
                                <pre className="p-2 bg-slate-50 rounded overflow-x-auto">
                                  {f.sanitized_evidence}
                                </pre>
                              </div>
                            )}
                          </div>
                        );
                      })
                    )}
                  </div>
                </div>
              )}
            </aside>
          )}
        </div>
      </div>

      {/* CONTEXTUAL AI APPROVAL DIALOG */}
      {showApprovalDialog && (
        <div
          className="fixed inset-0 z-[60] bg-slate-900/60 flex items-center justify-center p-4"
          role="alertdialog"
          aria-modal="true"
          aria-labelledby="ai-approval-title"
        >
          <div className="bg-white rounded-xl border border-slate-200 shadow-2xl max-w-lg w-full p-6 space-y-4 text-xs">
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-2">
                <ShieldCheck className="w-5 h-5 text-slate-800" />
                <h3 id="ai-approval-title" className="text-sm font-semibold text-slate-900">
                  Confirm AI Optimization Analysis
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setShowApprovalDialog(false)}
                className="p-1 rounded hover:bg-slate-100 text-slate-500"
                aria-label="Cancel AI confirmation"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="space-y-2 text-slate-600">
              <p>
                You are requesting AI optimization for <strong>{job.job_name}</strong> (Job ID:{" "}
                <span className="font-mono">{job.job_id}</span>).
              </p>
              <ul className="list-disc pl-4 space-y-1">
                <li>
                  <strong>Data transmitted:</strong> Sanitized job configuration, compute metadata, and deterministic findings only.
                </li>
                <li>
                  <strong>Source code included:</strong> No (raw notebooks, SQL, credentials, and logs are excluded).
                </li>
                <li>
                  <strong>External AI processing:</strong> Authorized metadata is processed by an external AI service within backend token and timeout limits.
                </li>
                <li>
                  <strong>Approval scope:</strong> Single-job analysis for {job.job_name}; no changes are applied to Databricks automatically.
                </li>
              </ul>
            </div>

            <label className="flex items-start gap-2 p-3 rounded-lg bg-slate-50 border border-slate-200 cursor-pointer">
              <input
                type="checkbox"
                checked={approvalChecked}
                onChange={(e) => setApprovalChecked(e.target.checked)}
                className="mt-0.5"
              />
              <span className="text-slate-800 font-medium">
                I confirm external AI analysis of the authorized metadata for {job.job_name}.
              </span>
            </label>

            <div className="flex items-center justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => executeJobOptimization(false, false)}
                className="px-3 py-2 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-700 font-semibold"
              >
                Run without external AI
              </button>
              <button
                type="button"
                disabled={!approvalChecked}
                onClick={() => executeJobOptimization(true, false)}
                className="px-4 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white font-semibold disabled:opacity-40"
              >
                Confirm &amp; Optimize Job
              </button>
            </div>
          </div>
        </div>
      )}
      {isAccessModalOpen && permissionsData && (
        <AccessRequestModal
          isOpen={isAccessModalOpen}
          onClose={() => setIsAccessModalOpen(false)}
          connectionId={connectionId}
          provider="aws_databricks"
          workspaceId={workspaceId}
          workspaceName={workspaceName}
          workloadId={job.job_id}
          workloadName={job.job_name}
          workloadType="databricks_job"
          ownerResolution={permissionsData.owner_resolution}
          eligibleFindings={permissionsData.restricted_capabilities.filter((f) => f.request_eligible)}
          onSubmitted={async () => {
            const refreshed = await getWorkloadPermissions(job.job_id).catch(() => null);
            if (refreshed) setPermissionsData(refreshed);
          }}
        />
      )}
    </div>
  );
}

