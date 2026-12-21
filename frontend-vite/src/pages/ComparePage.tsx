import { SectionMultiCloudCompare } from "../components/SectionMultiCloudCompare";
import type { WorkloadAssumptions } from "../types";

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

export function ComparePage() {
  return (
    <SectionMultiCloudCompare
      currentAssumptions={DEFAULT_ASSUMPTIONS}
      currentBufferPct="15.00"
    />
  );
}
