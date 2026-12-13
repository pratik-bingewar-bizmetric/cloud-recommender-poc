import { CloudProvider, TimeWindowPreset } from "@/types";

export type FinancialKpiType =
  | "spend"
  | "savings"
  | "annual_savings"
  | "realized_savings"
  | "resources"
  | "category"
  | "finding";

export interface FinancialCategoryItem {
  name: string;
  category_key: "compute" | "database" | "storage" | "ai" | "networking" | "other";
  amount_usd: number;
  percentage_of_total: number;
  color_class: string;
  resource_count?: number;
  description?: string;
}

export interface FinancialFindingDetail {
  id: string;
  resource_id: string;
  resource_name: string;
  category: string;
  severity: "critical" | "high" | "medium" | "low";
  title: string;
  description: string;
  evidence: string;
  current_monthly_spend: number | null;
  potential_monthly_savings: number | null;
  calculation_formula: string;
  pricing_source: string;
  confidence: "high" | "medium" | "low" | "provisional";
  attribution_group?: string;
  remediation_recommendation?: string;
  pre_remediation_considerations?: string;
  potential_overlaps?: string[];
}

export interface CanonicalFinancialSummary {
  provider: CloudProvider;
  scope_id: string;
  scope_name: string;
  reporting_period: string; // e.g. "30d" or "30-Day Projected Monthly"
  time_window: TimeWindowPreset;
  /** Source currency of the pricing catalog. No conversion is ever applied. */
  currency: "USD";
  data_provenance: "live_authenticated" | "verified_pricing_catalog" | "simulation_benchmark";
  pricing_source: string;
  /** Not reported by the pricing APIs used; null rather than an invented date. */
  rate_effective_date: string | null;
  last_updated: string;

  // 1. Spend Metrics
  estimated_monthly_spend: number | null; // null = source did not provide it (never 0)
  actual_billed_monthly_spend: number | null;
  spend_basis: "actual_billed" | "estimated_public_list" | "hybrid";
  spend_formula: string;

  // 2. Savings & Optimization Opportunities
  potential_monthly_savings: number | null;
  projected_annual_savings: number | null;
  /** Null: the platform never executes changes, so realized savings are not measured (never a claimed 0). */
  realized_monthly_savings: number | null;
  savings_percentage_of_spend: number | null;
  findings_count: number;
  savings_formula: string;

  // 3. Reconciled Category Breakdown (Sum of amounts must equal estimated_monthly_spend)
  categories: FinancialCategoryItem[];

  // 4. Reconciled Itemized Findings (Sum of findings savings must equal potential_monthly_savings)
  findings: FinancialFindingDetail[];

  // 5. Inclusions, Exclusions, Assumptions & Limitations
  included_resources_count: number | null;
  unmonitored_or_unpriced_count: number | null;
  /** U6.3: what the estimate is actually based on. Arithmetic validity never makes it 'verified'. */
  cost_verification?: "unavailable" | "assumption_based" | "partially_supported" | "estimated" | null;
  unpriced_resource_count?: number | null;
  priced_subtotal?: number | null;
  pricing_sources?: string[];
  assumptions: string[];
  limitations: string[];
}
