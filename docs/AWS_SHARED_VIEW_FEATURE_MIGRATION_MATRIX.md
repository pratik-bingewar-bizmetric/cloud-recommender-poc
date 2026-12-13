# AWS Shared View Feature Migration Matrix (Phase U5 Implementation Report)

> **Purpose:** Detailed mapping of features, components, and data structures migrated from `AwsResourceDiscoveryView.tsx` into common, provider-agnostic views for Phase U5.  
> **Repository:** `cloud-recommender-poc`  
> **Branch:** `feature/unified-multicloud-platform`  
> **Date:** November 30, 2026  
> **Status:** Fully Consolidated & Verified

---

## 1. Migration Overview

Prior to Phase U5, AWS had a segregated dedicated discovery view (`frontend/src/components/AwsResourceDiscoveryView.tsx`), causing visual divergence from Azure and GCP which shared the primary application interface (`LandingView.tsx`, `ConfigurationView.tsx`, `SectionCloudScopeInventory.tsx`, `SectionCentralizedMonitoring.tsx`).

In Phase U5, all capabilities from `AwsResourceDiscoveryView.tsx` have been fully consolidated into the shared monitoring and inventory architecture. The separate "AWS Cloud Discovery" navigation button in `Sidebar.tsx` and legacy route in `page.tsx` have been retired.

---

## 2. Feature Mapping & Completion Matrix

| Feature / Capability in `AwsResourceDiscoveryView.tsx` | Target Common View Component | Common Route / Navigation Tab | Canonical Multi-Cloud Contract | Status |
| :--- | :--- | :--- | :--- | :--- |
| **Service Connectivity & Probe Grid** | `SectionCentralizedMonitoring.tsx` | Monitoring -> Overview & Probes | `CloudCapabilityMatrix` / `ServiceStatus` | **Consolidated** |
| **Resource Inventory Tables** | `SectionCloudScopeInventory.tsx` & `SectionCentralizedMonitoring.tsx` | Accounts (`inventory`) & Monitoring -> Resources | `SubscriptionOrProjectAnalysis.resources` / `DiscoveredResource` | **Consolidated** |
| **Individual Resource Deep Dive** | `SectionCentralizedMonitoring.tsx` Resource Drawer | Monitoring -> Resources -> [Click Resource] | `ResourceDetailMonitoringResponse` (7 Tabs: Overview, Metrics, Logs, Alerts, Dependencies, Cost, Debt) | **Consolidated** |
| **Architectural & FinOps Waste Findings** | `SectionCostWaste.tsx` & `waste_debt_engine.py` | Monitoring -> Cost & Waste | `ResourceWasteFinding` & `TechnicalDebtItem` | **Consolidated** |
| **Zero-Execution Guardrail & Banner** | `Header.tsx` & `SectionCentralizedMonitoring.tsx` | Universal Banner | `access_limitations` / Zero-Execution Notice | **Consolidated** |
| **Multi-Region & Scope Selector** | Global Header & Scope Bar | Universal Scope Bar | `CloudScope` / `selectedRegion` | **Consolidated** |
| **Historical Cost & Trend Charts** | `SectionCentralizedMonitoring.tsx` | Monitoring -> Overview | `MetricTimeSeries` / Cost Trend Breakdown | **Consolidated** |
| **CloudWatch Metric Timeseries** | `SectionCentralizedMonitoring.tsx` | Monitoring -> Overview / Resources -> Metrics | `MetricTimeSeries` / CloudWatch Telemetry | **Consolidated** |
| **Sanitized Log Exploration** | `SectionCentralizedMonitoring.tsx` | Monitoring -> Logs | `LogSearchResponse` / CloudWatch Logs | **Consolidated** |
| **Amazon Bedrock Token Economics** | `SectionTokenEconomics.tsx` | Monitoring -> Token Economics | `TokenEconomicsSummary` / Bedrock Pricing Rates | **Consolidated** |
| **Sync Approval & Health Status** | `SectionCloudScopeInventory.tsx` | Accounts -> Sync Approval & Health | `ScopeAnalysisRequest` / Read-Only Discovery | **Consolidated** |

---

## 3. UI/UX Verification Evidence

1. **Sidebar Navigation:** The "AWS Cloud Discovery" item has been removed from `Sidebar.tsx`. The secondary navigation bar now displays dynamic terminology ("Accounts" for AWS, "Subscriptions" for Azure, "Projects" for GCP).
2. **URL Routing & Fallback:** Any legacy navigation attempt to `?view=aws` or `activeView === "aws"` is cleanly redirected to `home` or `monitoring`.
3. **Common Theme & Component Parity:** The unified view uses the exact same typography, palette, Lucide icons, responsive drawer animations, and card layouts across Azure, AWS, and GCP.
