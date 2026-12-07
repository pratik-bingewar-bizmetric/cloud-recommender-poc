"use client";

import React, { useMemo, useState } from "react";
import { Download, Eye, Sparkles, X } from "lucide-react";
import { downloadRecommendationsExcel, ExcelRecommendationRow } from "@/lib/excelExport";

export type UnifiedRecSource = "rule_based" | "groq_ai" | "evidence_based";

export interface UnifiedRecommendationItem {
  id: string;
  title: string;
  category: string;
  priority: string;
  confidence: string;
  source: UnifiedRecSource;
  sourceLabel: string;
  summary: string;
  savingsUsd: number | null;
  savingsLabel: string | null;
  evidenceCoverage: string;
  baseline: string;
  proposedChange: string;
  estimatedImpact: string;
  implementationSteps: string[];
  risks: string[];
  evidenceSources: string[];
  assumptions: string[];
  resourceIdentity: string;
  timestamp: string;
  availabilityStatus: string;
}

export interface UnifiedRecommendationsCenterProps {
  provider: string;
  scope: string;
  items: UnifiedRecommendationItem[];
  onOpenAiGenerate?: () => void;
  testId?: string;
}

const CATEGORY_TABS = [
  { id: "all", label: "All Recommendations" },
  { id: "cost", label: "Cost Optimization" },
  { id: "token", label: "Token Efficiency" },
  { id: "caching", label: "Caching" },
  { id: "model", label: "Model Optimization" },
  { id: "governance", label: "Governance & Budgets" },
] as const;

const PRIORITY_STYLE: Record<string, string> = {
  high: "bg-rose-50 text-rose-700 border-rose-200",
  critical: "bg-rose-50 text-rose-700 border-rose-200",
  medium: "bg-amber-50 text-amber-800 border-amber-200",
  low: "bg-slate-100 text-slate-700 border-slate-200",
};

function matchesTab(category: string, title: string, tab: string): boolean {
  if (tab === "all") return true;
  const hay = `${category} ${title}`.toLowerCase();
  if (tab === "cost") return hay.includes("cost") || hay.includes("spend") || hay.includes("waste");
  if (tab === "token") return hay.includes("token") || hay.includes("output") || hay.includes("input") || hay.includes("prompt");
  if (tab === "caching") return hay.includes("cach");
  if (tab === "model") return hay.includes("model") || hay.includes("tier") || hay.includes("route");
  if (tab === "governance") return hay.includes("govern") || hay.includes("budget") || hay.includes("policy") || hay.includes("log");
  return true;
}

export const UnifiedRecommendationsCenter: React.FC<UnifiedRecommendationsCenterProps> = ({
  provider,
  scope,
  items,
  onOpenAiGenerate,
  testId = "unified-recommendations-center",
}) => {
  const [activeTab, setActiveTab] = useState<string>("all");
  const [sourceFilter, setSourceFilter] = useState<"all" | UnifiedRecSource>("all");
  const [selected, setSelected] = useState<UnifiedRecommendationItem | null>(null);

  // Deduplicate overlapping deterministic and Groq recommendations while retaining provenance
  const deduped = useMemo(() => {
    const map = new Map<string, UnifiedRecommendationItem>();
    for (const item of items) {
      const normKey = item.title.trim().toLowerCase().replace(/[^a-z0-9]+/g, " ");
      const existing = map.get(normKey);
      if (!existing) {
        map.set(normKey, item);
      } else if (item.source === "groq_ai" && existing.source !== "groq_ai") {
        map.set(normKey, {
          ...item,
          sourceLabel: `${item.sourceLabel} + ${existing.sourceLabel}`,
          evidenceSources: Array.from(new Set([...item.evidenceSources, ...existing.evidenceSources])),
        });
      }
    }
    return Array.from(map.values());
  }, [items]);

  const filtered = useMemo(() => {
    return deduped.filter((item) => {
      if (sourceFilter !== "all" && item.source !== sourceFilter) return false;
      return matchesTab(item.category, item.title, activeTab);
    });
  }, [deduped, sourceFilter, activeTab]);

  const handleExport = () => {
    const rows: ExcelRecommendationRow[] = filtered.map((r) => ({
      provider: provider.toUpperCase(),
      scope,
      resource_identity: r.resourceIdentity,
      category: r.category,
      priority: r.priority,
      confidence: r.confidence,
      current_configuration: r.baseline,
      observed_evidence: r.evidenceSources.join("; "),
      recommended_changes: r.proposedChange,
      estimated_savings: r.savingsUsd,
      currency: "USD",
      savings_assumptions: r.assumptions.join("; "),
      risks: r.risks.join("; "),
      implementation_steps: r.implementationSteps.join(" | "),
      data_source: r.sourceLabel,
      recommendation_timestamp: r.timestamp,
      availability_status: r.availabilityStatus,
    }));
    downloadRecommendationsExcel(rows, `${provider}-ai-optimization`, "AI Optimization");
  };

  return (
    <div className="rounded-2xl border border-slate-200/90 bg-white p-5 space-y-4 shadow-2xs" data-testid={testId}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h4 className="text-sm font-bold text-navy-900 flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-violet-600" />
            AI &amp; Evidence-Based Optimization
          </h4>
          <p className="text-xs text-slate-500 mt-0.5">
            Unified, deduplicated deterministic, Groq AI, and evidence-based recommendations ({deduped.length} total).
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Recommendation source filter"
            value={sourceFilter}
            onChange={(e) => setSourceFilter(e.target.value as "all" | UnifiedRecSource)}
            className="px-2.5 py-1.5 rounded-lg text-xs border border-slate-200 bg-white text-navy-900"
          >
            <option value="all">All Sources</option>
            <option value="rule_based">Rule-Based</option>
            <option value="groq_ai">Groq AI</option>
            <option value="evidence_based">Evidence-Based</option>
          </select>
          <button
            type="button"
            onClick={handleExport}
            disabled={filtered.length === 0}
            data-testid="unified-recs-download-excel"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold border border-slate-200 bg-slate-50 hover:bg-slate-100 text-navy-900 disabled:opacity-50"
          >
            <Download className="w-3.5 h-3.5" />
            Download Excel
          </button>
          {onOpenAiGenerate && (
            <button
              type="button"
              onClick={onOpenAiGenerate}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-violet-600 hover:bg-violet-700 text-white"
            >
              <Sparkles className="w-3.5 h-3.5" />
              Analyze with AI
            </button>
          )}
        </div>
      </div>

      {/* Compact Interactive Category Tabs */}
      <div className="flex flex-wrap gap-1.5 border-b border-slate-100 pb-3">
        {CATEGORY_TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setActiveTab(t.id)}
            className={`px-3 py-1 rounded-full text-xs font-semibold transition ${
              activeTab === t.id
                ? "bg-navy-950 text-white"
                : "bg-slate-100 text-slate-700 hover:bg-slate-200"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {filtered.length === 0 ? (
        <div className="p-6 text-center text-xs text-slate-500 border border-dashed border-slate-200 rounded-xl">
          No recommendations match the selected category and source filters.
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
          {filtered.map((item) => (
            <div
              key={item.id}
              className="p-4 rounded-xl border border-slate-200 bg-slate-50/40 hover:bg-white hover:border-slate-300 transition flex flex-col justify-between gap-3"
              data-testid="unified-rec-card"
            >
              <div className="space-y-2">
                <div className="flex items-start justify-between gap-2">
                  <h5 className="text-xs font-bold text-navy-900 leading-snug">{item.title}</h5>
                  {item.savingsLabel ? (
                    <span className="px-2 py-0.5 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-700 font-mono text-[11px] font-bold shrink-0">
                      {item.savingsLabel}
                    </span>
                  ) : (
                    <span className="px-2 py-0.5 rounded-lg bg-slate-100 text-slate-500 font-mono text-[10px] shrink-0">
                      NULL savings
                    </span>
                  )}
                </div>
                <p className="text-[11px] text-slate-600 line-clamp-2">{item.summary}</p>
                <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
                  <span
                    className={`px-1.5 py-0.5 rounded border font-semibold uppercase ${
                      PRIORITY_STYLE[item.priority.toLowerCase()] ?? PRIORITY_STYLE.low
                    }`}
                  >
                    {item.priority}
                  </span>
                  <span className="px-1.5 py-0.5 rounded border border-blue-200 bg-blue-50 text-blue-700 font-semibold">
                    Confidence: {item.confidence}
                  </span>
                  <span className="px-1.5 py-0.5 rounded border border-violet-200 bg-violet-50 text-violet-700 font-semibold">
                    {item.sourceLabel}
                  </span>
                </div>
              </div>
              <div className="flex items-center justify-between pt-2 border-t border-slate-100 text-[11px]">
                <span className="text-slate-500 truncate">{item.evidenceCoverage}</span>
                <button
                  type="button"
                  onClick={() => setSelected(item)}
                  className="inline-flex items-center gap-1 font-semibold text-brand-700 hover:text-brand-900 shrink-0"
                >
                  <Eye className="w-3 h-3" />
                  View Details
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Detail Side Drawer / Modal */}
      {selected && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 flex justify-end" role="dialog" aria-modal="true">
          <div className="bg-white w-full max-w-xl h-full overflow-y-auto p-6 shadow-2xl space-y-4 text-xs">
            <div className="flex items-start justify-between gap-3 border-b border-slate-200 pb-3">
              <div>
                <div className="text-[11px] font-mono text-slate-500">
                  {selected.sourceLabel} &bull; {selected.resourceIdentity}
                </div>
                <h4 className="text-base font-bold text-navy-900 mt-0.5">{selected.title}</h4>
              </div>
              <button
                type="button"
                onClick={() => setSelected(null)}
                aria-label="Close recommendation details"
                className="p-1.5 rounded-lg hover:bg-slate-100 text-slate-500"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="space-y-3">
              <div>
                <div className="font-bold text-slate-700 uppercase text-[10px]">Detailed Analysis</div>
                <p className="text-slate-700 mt-1">{selected.summary}</p>
              </div>
              <div>
                <div className="font-bold text-slate-700 uppercase text-[10px]">Current Baseline</div>
                <p className="text-slate-700 mt-1 font-mono text-[11px] bg-slate-50 p-2 rounded border border-slate-200">
                  {selected.baseline}
                </p>
              </div>
              <div>
                <div className="font-bold text-slate-700 uppercase text-[10px]">Proposed Change</div>
                <p className="text-slate-700 mt-1">{selected.proposedChange}</p>
              </div>
              <div>
                <div className="font-bold text-slate-700 uppercase text-[10px]">Estimated Impact</div>
                <p className="text-emerald-700 font-semibold mt-1">{selected.estimatedImpact}</p>
              </div>
              {selected.implementationSteps.length > 0 && (
                <div>
                  <div className="font-bold text-slate-700 uppercase text-[10px]">Implementation Steps</div>
                  <ol className="list-decimal pl-4 mt-1 space-y-1 text-slate-700">
                    {selected.implementationSteps.map((s, i) => (
                      <li key={i}>{s}</li>
                    ))}
                  </ol>
                </div>
              )}
              {selected.risks.length > 0 && (
                <div>
                  <div className="font-bold text-slate-700 uppercase text-[10px]">Risks</div>
                  <ul className="list-disc pl-4 mt-1 space-y-1 text-slate-700">
                    {selected.risks.map((r, i) => (
                      <li key={i}>{r}</li>
                    ))}
                  </ul>
                </div>
              )}
              <div>
                <div className="font-bold text-slate-700 uppercase text-[10px]">Evidence Sources &amp; Assumptions</div>
                <p className="text-slate-600 mt-1">{selected.evidenceSources.join(" • ") || "Persisted provider evidence"}</p>
                {selected.assumptions.length > 0 && (
                  <p className="text-slate-500 mt-1">{selected.assumptions.join(" • ")}</p>
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

