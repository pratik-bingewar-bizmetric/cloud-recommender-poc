import { useCallback, useState } from "react";
import { ArchitectStepper, type ArchitectStep } from "../components/ArchitectStepper";
import { SectionRequirements } from "../components/SectionRequirements";
import { SectionAssumptions } from "../components/SectionAssumptions";
import { SectionArchitecture } from "../components/SectionArchitecture";
import { SectionCostSimulator } from "../components/SectionCostSimulator";
import { SectionTradeOffs } from "../components/SectionTradeOffs";
import { FoundryConfigAlert } from "../components/FoundryConfigAlert";
import {
  analyzeRequirements,
  generateArchitecture,
  simulatePricing,
} from "../lib/api";
import type {
  ApiErrorDetail,
  ArchitectureComponent,
  ClarifyingAnswer,
  ClarifyingQuestion,
  CostBreakdown,
  PricingReference,
  TradeOffAssessment,
  WorkloadAssumptions,
  WorkloadProfile,
} from "../types";
import { ArrowRight, ArrowLeft, Sparkles, Calculator } from "lucide-react";

const DEFAULT_ASSUMPTIONS: WorkloadAssumptions = {
  customer_count: 10000,
  monthly_active_users: 2500,
  requests_per_user_per_day: 20,
  peak_rps: 50.0,
  db_storage_gb: 100.0,
  blob_storage_gb: 200.0,
  monthly_egress_gb: 150.0,
  ai_support_monthly_tokens: 5000000,
  target_sla_percentage: 99.95,
  ha_required: true,
  backup_retention_days: 30,
  target_region: "eastus",
};

export function ArchitectPage() {
  const [architectStep, setArchitectStep] = useState<ArchitectStep>("requirements");
  const [architectMode, setArchitectMode] = useState<"step" | "all">("step");

  const [idea, setIdea] = useState(
    "I want a customer management platform for 10,000 customers with user authentication, a web frontend, REST APIs, PostgreSQL, document storage, monitoring, high availability, and AI-powered customer support.",
  );
  const [targetRegion, setTargetRegion] = useState("eastus");
  const [customerPreset, setCustomerPreset] = useState(10000);
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [workloadProfile, setWorkloadProfile] = useState<WorkloadProfile | null>(null);
  const [clarifyingQuestions, setClarifyingQuestions] = useState<ClarifyingQuestion[]>([]);
  const [clarifyingAnswers, setClarifyingAnswers] = useState<Record<string, string>>({});
  const [missingRequirements, setMissingRequirements] = useState<string[]>([]);
  const [foundryError, setFoundryError] = useState<ApiErrorDetail | null>(null);

  const [assumptions, setAssumptions] = useState<WorkloadAssumptions>(DEFAULT_ASSUMPTIONS);
  const [safetyBufferPct, setSafetyBufferPct] = useState("15.00");

  const [isGeneratingArch, setIsGeneratingArch] = useState(false);
  const [architectureDescription, setArchitectureDescription] = useState("");
  const [mermaidDiagram, setMermaidDiagram] = useState("");
  const [components, setComponents] = useState<ArchitectureComponent[]>([]);

  const [costBreakdown, setCostBreakdown] = useState<CostBreakdown | null>(null);
  const [pricingProvenance, setPricingProvenance] = useState<PricingReference[]>([]);
  const [tradeOffs, setTradeOffs] = useState<TradeOffAssessment | null>(null);
  const [archAssumptions, setArchAssumptions] = useState<string[]>([]);
  const [archLimitations, setArchLimitations] = useState<string[]>([]);
  const [missingPriceWarnings, setMissingPriceWarnings] = useState<string[]>([]);
  const [isSimulating, setIsSimulating] = useState(false);

  const handleAnalyze = useCallback(async () => {
    setIsAnalyzing(true);
    setFoundryError(null);
    try {
      const res = await analyzeRequirements(idea, targetRegion, customerPreset);
      setWorkloadProfile(res.workload_profile);
      setClarifyingQuestions(res.clarifying_questions);
      setAssumptions(res.workload_assumptions);
      setMissingRequirements(res.missing_critical_requirements ?? []);
    } catch (err: unknown) {
      const apiErr = err as { detail?: ApiErrorDetail; message?: string };
      setFoundryError(apiErr.detail ?? { message: apiErr.message });
    } finally {
      setIsAnalyzing(false);
    }
  }, [idea, targetRegion, customerPreset]);

  const handleGenerateArchitecture = useCallback(async () => {
    if (!workloadProfile) return;
    setIsGeneratingArch(true);
    try {
      const answers: ClarifyingAnswer[] = clarifyingQuestions.map((q) => ({
        question_id: q.id,
        selected_option: clarifyingAnswers[q.id] || "",
      }));
      const res = await generateArchitecture(
        workloadProfile,
        assumptions,
        answers,
        targetRegion,
      );
      setArchitectureDescription(res.architecture_description);
      setMermaidDiagram(res.mermaid_diagram);
      setComponents(res.components || []);
      setCostBreakdown(res.cost_breakdown || null);
      setPricingProvenance(res.pricing_provenance || []);
      setTradeOffs(res.trade_offs || null);
      setArchAssumptions(res.assumptions || []);
      setArchLimitations(res.limitations || []);
      setArchitectStep("blueprint");
    } catch (err: unknown) {
      const apiErr = err as { detail?: ApiErrorDetail; message?: string };
      setFoundryError(apiErr.detail ?? { message: apiErr.message });
    } finally {
      setIsGeneratingArch(false);
    }
  }, [workloadProfile, clarifyingQuestions, clarifyingAnswers, assumptions, targetRegion]);

  const handleSimulate = useCallback(async () => {
    if (components.length === 0) return;
    setIsSimulating(true);
    try {
      const res = await simulatePricing(components, assumptions, targetRegion, safetyBufferPct);
      setCostBreakdown(res.cost_breakdown);
      setPricingProvenance(res.pricing_provenance || []);
      setMissingPriceWarnings(res.missing_price_warnings || []);
      setArchAssumptions(res.assumptions || []);
      setArchitectStep("simulator");
    } catch (err: unknown) {
      const apiErr = err as { detail?: ApiErrorDetail; message?: string };
      setFoundryError(apiErr.detail ?? { message: apiErr.message });
    } finally {
      setIsSimulating(false);
    }
  }, [components, assumptions, targetRegion, safetyBufferPct]);

  const handleTargetRegionChange = useCallback((region: string) => {
    setTargetRegion(region);
    setAssumptions((prev) => ({ ...prev, target_region: region }));
  }, []);

  const handleAssumptionsChange = useCallback((updated: WorkloadAssumptions) => {
    setAssumptions(updated);
  }, []);

  const handlePresetSelect = useCallback((preset: number) => {
    setCustomerPreset(preset);
  }, []);

  const handleSafetyBufferChange = useCallback((val: string) => {
    setSafetyBufferPct(val);
  }, []);

  const handleClarifyingAnswer = useCallback((questionId: string, answer: string) => {
    setClarifyingAnswers((prev) => ({ ...prev, [questionId]: answer }));
  }, []);

  const handleComponentsChange = useCallback((updated: ArchitectureComponent[]) => {
    setComponents(updated);
  }, []);

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 border-b border-slate-200 pb-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-navy-900 sm:text-2xl">
            AI Cloud Architect &amp; FinOps Simulator
          </h1>
          <p className="mt-0.5 text-xs text-navy-600">
            Synthesize production architectures, explore deterministic bills of materials,
            and assess 5-pillar trade-offs.
          </p>
        </div>
        <div className="flex items-center gap-2 self-start sm:self-auto">
          <div className="flex items-center rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setArchitectMode("step")}
              className={`rounded-md px-3 py-1 font-medium transition ${
                architectMode === "step"
                  ? "bg-white font-semibold text-navy-900 shadow-2xs"
                  : "text-navy-600 hover:text-navy-900"
              }`}
            >
              Step-by-Step Focus
            </button>
            <button
              type="button"
              onClick={() => setArchitectMode("all")}
              className={`rounded-md px-3 py-1 font-medium transition ${
                architectMode === "all"
                  ? "bg-white font-semibold text-navy-900 shadow-2xs"
                  : "text-navy-600 hover:text-navy-900"
              }`}
            >
              Combined View
            </button>
          </div>
        </div>
      </div>

      {foundryError && (
        <FoundryConfigAlert
          errorDetail={foundryError}
          onDismiss={() => setFoundryError(null)}
        />
      )}

      <ArchitectStepper
        currentStep={architectStep}
        onStepChange={setArchitectStep}
        hasProfile={!!workloadProfile}
        hasArchitecture={components.length > 0}
        hasCost={!!costBreakdown}
        hasAssessment={!!tradeOffs}
      />

      {(architectMode === "all" || architectStep === "requirements") && (
        <div className="space-y-4">
          <SectionRequirements
            idea={idea}
            setIdea={setIdea}
            targetRegion={targetRegion}
            setTargetRegion={handleTargetRegionChange}
            customerPreset={customerPreset}
            setCustomerPreset={setCustomerPreset}
            onAnalyze={handleAnalyze}
            isAnalyzing={isAnalyzing}
            workloadProfile={workloadProfile}
            clarifyingQuestions={clarifyingQuestions}
            clarifyingAnswers={clarifyingAnswers}
            onAnswerChange={handleClarifyingAnswer}
            missingRequirements={missingRequirements}
            onGenerateArchitecture={handleGenerateArchitecture}
            isGeneratingArch={isGeneratingArch}
          />
          {architectMode === "step" && workloadProfile && (
            <div className="flex justify-end pt-2">
              <button
                type="button"
                onClick={() => setArchitectStep("sizing")}
                className="inline-flex items-center gap-1.5 rounded-lg bg-navy-900 px-4 py-2 text-xs font-medium text-white shadow-2xs transition hover:bg-navy-800"
              >
                <span>Continue to Workload Sizing (Step 02)</span>
                <ArrowRight className="h-4 w-4" />
              </button>
            </div>
          )}
        </div>
      )}

      {(architectMode === "all" || architectStep === "sizing") && (
        <div className="space-y-4">
          <SectionAssumptions
            assumptions={assumptions}
            onAssumptionsChange={handleAssumptionsChange}
            onPresetSelect={handlePresetSelect}
            safetyBufferPct={safetyBufferPct}
            onSafetyBufferChange={handleSafetyBufferChange}
          />
          {architectMode === "step" && (
            <div className="flex items-center justify-between pt-2">
              <button
                type="button"
                onClick={() => setArchitectStep("requirements")}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-4 py-2 text-xs font-medium text-navy-700 transition hover:bg-slate-50"
              >
                <ArrowLeft className="h-4 w-4" />
                <span>Back to Requirements</span>
              </button>
              {components.length > 0 ? (
                <button
                  type="button"
                  onClick={() => setArchitectStep("blueprint")}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-navy-900 px-4 py-2 text-xs font-medium text-white shadow-2xs transition hover:bg-navy-800"
                >
                  <span>View Architecture Blueprint (Step 03)</span>
                  <ArrowRight className="h-4 w-4" />
                </button>
              ) : (
                <button
                  type="button"
                  onClick={handleGenerateArchitecture}
                  disabled={!workloadProfile || isGeneratingArch}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-5 py-2.5 text-xs font-medium text-white shadow-2xs transition hover:bg-brand-700 disabled:bg-slate-300"
                >
                  <Sparkles className="h-4 w-4" />
                  <span>Generate Architecture Blueprint</span>
                  <ArrowRight className="h-4 w-4" />
                </button>
              )}
            </div>
          )}
        </div>
      )}

      {(architectMode === "all" || architectStep === "blueprint") && components.length > 0 && (
        <div className="space-y-4">
          <SectionArchitecture
            architectureDescription={architectureDescription}
            mermaidDiagram={mermaidDiagram}
            components={components}
            onComponentsChange={handleComponentsChange}
          />
          {architectMode === "step" && (
            <div className="flex items-center justify-between pt-2">
              <button
                type="button"
                onClick={() => setArchitectStep("sizing")}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-4 py-2 text-xs font-medium text-navy-700 transition hover:bg-slate-50"
              >
                <ArrowLeft className="h-4 w-4" />
                <span>Back to Sizing</span>
              </button>
              {costBreakdown ? (
                <button
                  type="button"
                  onClick={() => setArchitectStep("simulator")}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-navy-900 px-4 py-2 text-xs font-medium text-white shadow-2xs transition hover:bg-navy-800"
                >
                  <span>View Cost Simulation (Step 04)</span>
                  <ArrowRight className="h-4 w-4" />
                </button>
              ) : (
                <button
                  type="button"
                  onClick={handleSimulate}
                  disabled={isSimulating}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-5 py-2.5 text-xs font-medium text-white shadow-2xs transition hover:bg-brand-700 disabled:bg-slate-300"
                >
                  <Calculator className="h-4 w-4" />
                  <span>Simulate Costs</span>
                  <ArrowRight className="h-4 w-4" />
                </button>
              )}
            </div>
          )}
        </div>
      )}

      {(architectMode === "all" || architectStep === "simulator") && costBreakdown && (
        <div className="space-y-4">
          <SectionCostSimulator
            costBreakdown={costBreakdown}
            components={components}
            pricingProvenance={pricingProvenance}
            unverifiedWarnings={missingPriceWarnings}
            isSimulating={isSimulating}
          />
          {architectMode === "step" && (
            <div className="flex items-center justify-between pt-2">
              <button
                type="button"
                onClick={() => setArchitectStep("blueprint")}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-4 py-2 text-xs font-medium text-navy-700 transition hover:bg-slate-50"
              >
                <ArrowLeft className="h-4 w-4" />
                <span>Back to Blueprint</span>
              </button>
              {tradeOffs && (
                <button
                  type="button"
                  onClick={() => setArchitectStep("review")}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-navy-900 px-4 py-2 text-xs font-medium text-white shadow-2xs transition hover:bg-navy-800"
                >
                  <span>View Assessment (Step 05)</span>
                  <ArrowRight className="h-4 w-4" />
                </button>
              )}
            </div>
          )}
        </div>
      )}

      {(architectMode === "all" || architectStep === "review") && tradeOffs && (
        <div className="space-y-4">
          <SectionTradeOffs
            tradeOffs={tradeOffs}
            assumptions={archAssumptions}
            limitations={archLimitations}
          />
          {architectMode === "step" && (
            <div className="flex justify-start pt-2">
              <button
                type="button"
                onClick={() => setArchitectStep("simulator")}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-4 py-2 text-xs font-medium text-navy-700 transition hover:bg-slate-50"
              >
                <ArrowLeft className="h-4 w-4" />
                <span>Back to Cost Simulation</span>
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
