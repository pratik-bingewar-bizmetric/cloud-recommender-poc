# Unified Multi-Cloud Architecture & UI/UX Audit (UNIFIED_MULTICLOUD_ARCHITECTURE_AND_UI_UX_AUDIT.md)

> **Document Status:** Master Architecture & Consolidation Specification  
> **Repository:** `cloud-recommender-poc`  
> **Target Cloud Platforms:** Microsoft Azure, Amazon Web Services (AWS), Google Cloud Platform (GCP)  
> **Active Branch:** `feature/unified-multicloud-platform`  
> **Baseline Commit:** `3460fda` (`AWS integration done`)  
> **Last Updated:** 2026-11-27  

---

## 1. Executive Summary & Transformation Charter

The objective of **Phase U1** is to formulate the definitive architectural blueprint to transform the existing FinOps application into a **unified, platform-agnostic multi-cloud application** seamlessly supporting Microsoft Azure, Amazon Web Services (AWS), and Google Cloud Platform (GCP).

### 1.1 Non-Negotiable Architectural Invariants
1. **Preserve Foundation — Zero Rebuild:** Do not design a new dashboard, rewrite working components, or rebuild the navigation shell. The existing application, dashboard, navigation, pages, components, charts, tables, filters, workflows, branding, and implemented features remain the foundation of the unified architecture.
2. **Eliminate Provider Siloing:** Currently, Microsoft Azure and Google Cloud Platform largely share the common application interface (`DashboardView`, `SectionCloudScopeInventory`, `SectionCentralizedMonitoring`, `SectionCostWaste`), while Amazon Web Services was introduced with a detached, standalone view (`AwsResourceDiscoveryView.tsx`). The objective is to bring AWS into the shared common application flow without losing any working AWS capabilities.
3. **Deterministic Truth & Real Data Policy:** The application is strictly an advisory FinOps and architecture platform. Real verified data must be shown. Missing or unconfigured fields must display the literal text `"null"`. Verified zeroes must display `0`. No mock, demo, or synthetic fallback data may be surfaced in live production modes. Public retail pricing estimates must never be masqueraded as actual billed spend.
4. **Least-Privilege & Zero-Execution:** All cloud integrations operate under strictly read-only scopes (`Reader`, `Cost Management Reader`, `Monitoring Reader`, `roles/viewer`, IAM read-only `Describe*`/`Get*`/`List*`). Zero mutation operations (`PUT`/`DELETE`/`POST` mutations) are permitted.

---

## 2. Git Baseline, Safety & Branch Verification

### 2.1 Active Git State
```bash
$ git status
On branch feature/unified-multicloud-platform
nothing to commit, working tree clean

$ git branch -v
* feature/unified-multicloud-platform 3460fda AWS integration done
  feature/gcp-service-account-integration 3460fda AWS integration done
  main 3460fda AWS integration done (in sync with origin/main)

$ git rev-parse multicloud-pre-unification-baseline
954ab0c0f738110a25112977fa2de9601a829840 (tag pointing to commit 3460fda)
```

### 2.2 Safety Protocol Confirmation
- **Dedicated Feature Branch:** Verified active on `feature/unified-multicloud-platform`.
- **Working Tree:** Verified clean working tree. Baseline commit `3460fda` contains all 69 passing AWS automated tests, GCP Service Account integrations, and Databricks FinOps modules.
- **Git Alignment:** Verified that `main`, `origin/main`, and `feature/unified-multicloud-platform` are identical at `3460fda`. (Corrected earlier audit typo stating `main` was behind at `06b0aab`).
- **Recovery Tag:** Annotated recovery tag `multicloud-pre-unification-baseline` firmly anchors the pre-unification state.
- **Guardrail:** Zero commits, pushes, merges, branch switches, or file deletions without explicit authorization.

---

## 3. End-to-End Existing Application Audit

### 3.1 Application Shell & Navigation Topology
The application shell is orchestrated in [`frontend/src/app/page.tsx`](file:///c:/Users/pratik.bingewar/OneDrive%20-%20bizmetric.com/Desktop/Workspace/cloud-recommender-poc/frontend/src/app/page.tsx) and controlled via [`frontend/src/components/Sidebar.tsx`](file:///c:/Users/pratik.bingewar/OneDrive%20-%20bizmetric.com/Desktop/Workspace/cloud-recommender-poc/frontend/src/components/Sidebar.tsx) and [`frontend/src/components/TopNav.tsx`](file:///c:/Users/pratik.bingewar/OneDrive%20-%20bizmetric.com/Desktop/Workspace/cloud-recommender-poc/frontend/src/components/TopNav.tsx).

The application currently routes across 12 distinct functional screens:

```mermaid
flowchart TD
    Shell["Application Shell (page.tsx)"]
    Sidebar["Sidebar.tsx (Nav Tree)"]
    TopNav["TopNav.tsx (Scope & Status)"]
    Shell --> Sidebar
    Shell --> TopNav

    subgraph CommonScreens["Common Application Screens (Azure & GCP)"]
        S1["Screen 1: LandingView.tsx ('home')"]
        S2["Screen 2: DashboardView.tsx ('dashboard')"]
        S3["Screens 3-7: AI Architect ('architect')"]
        S8["Screen 8: Centralized Monitoring ('monitoring')"]
        S9a["Screen 9a: Scope Inventory ('inventory')"]
        S9b["Screen 9b: Multi-Cloud Compare ('compare')"]
        S10["Screen 10: ConfigurationView.tsx ('configuration')"]
        S10b["Screen 10b: ConnectCloudView.tsx ('connections')"]
        S11["Screen 11: Databricks Workspace ('databricks')"]
        S12["Screen 12: FinOps Command Center ('finops')"]
    end

    subgraph SiloedScreen["Siloed AWS Screen"]
        S10c["Screen 10c: AwsResourceDiscoveryView.tsx ('aws')"]
    end

    Shell --> CommonScreens
    Shell --> SiloedScreen
```

### 3.2 Granular Screen & Feature Inventory

| Screen / Feature | Component / File | Current Scope | Classification | Runtime Verification Status | Audit Finding & Gap |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Global Shell & Scope Header** | `page.tsx`, `TopNav.tsx` | Azure, GCP, AWS | **Common and reusable** | **WORKING** | `TopNav.tsx` hardcodes "Foundry Ready / Azure AI Foundry" in the AI status pill. `page.tsx` switches `activeView` to `"aws"` when an AWS connection is selected, diverging from the common flow. |
| **Sidebar Navigation Hierarchy** | `Sidebar.tsx` | Azure, GCP, AWS | **Common / Duplicated branching** | **WORKING** | Sidebar hardcodes "Subscriptions" for `inventory` view; displays an extra "AWS Cloud Discovery" button only when `activeScope.provider === 'aws'`. Databricks operations nav is globally visible even for AWS scopes. |
| **Executive FinOps Dashboard** | `DashboardView.tsx` | Azure, GCP | **Common (AWS excluded)** | **WORKING** (Azure/GCP) / **Not implemented** (AWS) | Consumes `buildCanonicalFinancialSummary` (`lib/financials.ts`), which parses only Azure and GCP. Displays "No data available" when viewing an AWS scope because AWS data is not passed to the builder. |
| **4 Interactive Dashboard KPIs** | `DashboardView.tsx`, `FinancialKpiDrawer.tsx` | Azure, GCP | **Common (AWS excluded)** | **WORKING** | Clickable drawer opens spend, savings, annual savings, and resources drill-downs. Drawer pricing provenance hardcodes "Azure Retail Prices API" or "GCP Cloud Billing Catalog". |
| **AI Cloud Architect (5 Steps)** | `SectionRequirements`, `SectionAssumptions`, `SectionArchitecture`, `SectionCostSimulator`, `SectionSavingsReview` | Azure-first (greenfield) | **Capability-dependent** | **WORKING** (Azure pricing) | Synthesizes architecture and prices via Azure Retail Prices API. Does not yet synthesize native AWS or GCP topologies in Step 3. |
| **Centralized Monitoring (8 Sub-tabs)** | `SectionCentralizedMonitoring.tsx` | Azure, GCP | **Common (AWS excluded)** | **WORKING** (Azure/GCP) / **Not implemented** (AWS) | Sub-tabs: `overview`, `resources`, `health`, `alerts`, `hierarchy`, `logs`, `tokens`, `cost_waste`. In `loadScopes` and `fetchOverview`, provider branching evaluates only `if (targetProvider === "azure") ... else ... (assumes GCP)`. AWS causes unhandled execution. |
| **Resource Inventory & Hierarchy** | `SectionCloudScopeInventory.tsx` | Azure, GCP | **Common (AWS excluded)** | **WORKING** (Azure/GCP) / **Not implemented** (AWS) | `loadScopes` branches only on `"azure"` and `"gcp"`. Does not call AWS discovery endpoints. Hierarchy tree displays Azure Tenant->Sub->RG or GCP Org->Folder->Project. |
| **Multi-Cloud Comparison** | `SectionMultiCloudCompare.tsx` | Azure vs GCP | **Duplicated / Incomplete** | **WORKING** (Azure vs GCP) | Only compares Azure and GCP side-by-side. AWS is omitted from the comparison matrix and topology tabs. |
| **Scope Configuration Manager** | `ConfigurationView.tsx` | Azure, Databricks, Fabric | **Azure-specific** | **WORKING** | Designed around Azure Subscriptions, Resource Groups, and Fabric capacities. Does not provide AWS Account / Region or GCP Project / Zone selection trees. |
| **Cloud Connection Management** | `ConnectCloudView.tsx` | Azure, GCP, AWS | **Common and reusable** | **WORKING** (All 3 Providers) | Fully multi-cloud. Supports Azure Service Principal, GCP Service Account JSON, and AWS Local Profile (`finops-dev`), Access Keys, and AssumeRole. Live registration verified with HTTP 201. |
| **AWS Standalone Discovery View** | `AwsResourceDiscoveryView.tsx` | AWS only | **AWS-specific / Duplicated implementation** | **WORKING** | Implements its own 7 tabs: `overview`, `cost`, `metrics`, `inventory`, `findings`, `services`, `config`. Duplicates the entire functionality of `DashboardView`, `SectionCloudScopeInventory`, `SectionCentralizedMonitoring`, and `SectionCostWaste`. |
| **Databricks Multi-Workspace View** | `DatabricksWorkspaceDetailView.tsx` | Databricks on Azure | **Capability-dependent** | **WORKING** (Azure Databricks) | 11 Operational modules. Currently wired to Azure CLI/OAuth. Not scoped per-connection when viewing AWS or GCP. |
| **FinOps Command Center** | `FinOpsCommandCenterView.tsx` | Databricks / Azure | **Capability-dependent** | **WORKING** | 10 Cost intelligence modules. Hardcoded to Databricks DBU economics and Azure storage rates. |
| **Token Economics** | `SectionTokenEconomics.tsx` | Azure OpenAI, GCP Vertex | **Common (AWS excluded)** | **WORKING** (Azure/GCP) | Evaluates LLM consumption, token trends, and rates. AWS Bedrock is not integrated into token meters. |
| **Cost & Waste Engine** | `SectionCostWaste.tsx`, `waste_debt_engine.py` | Azure, GCP | **Common (AWS excluded)** | **WORKING** | Displays idle compute, unattached storage, and orphan IPs. `financialErrorFromStatus` only knows Azure and GCP. |
| **Notification Simulator** | `NotificationSimulator.tsx`, `useFinOpsNotifications.ts` | Platform-wide | **Common and reusable** | **WORKING** | Independent browser notification simulator for cost threshold breaches. |
| **Governance & Settings Modal** | `SettingsModal.tsx` | Platform-wide | **Common and reusable** | **WORKING** | Region selection, backend health check, and system diagnostic telemetry. |

---

## 4. Current Provider Integration Architecture & Separation of Concerns

### 4.1 Backend Router Topology ([`router.py`](file:///c:/Users/pratik.bingewar/OneDrive%20-%20bizmetric.com/Desktop/Workspace/cloud-recommender-poc/backend/src/cloud_recommender/api/v1/router.py))
```
/api/v1/
├── /connections         <-- Centralized Multi-Cloud Connection CRUD (Azure, GCP, AWS) [UNIFIED]
├── /inventory           <-- Azure & GCP Scope Discovery, Hierarchy & Comparator [AZURE + GCP ONLY]
├── /monitoring          <-- Centralized Telemetry, Metrics, Health & Logs [AZURE + GCP ONLY]
├── /aws                 <-- Dedicated AWS Phase 1, 2, 2.1, 2.2 Endpoints [AWS ISOLATED]
├── /gcp                 <-- Dedicated GCP Connection & Discovery Endpoints [GCP PARALLEL]
├── /azure_live          <-- Azure Live Demo Service Principal Endpoints [AZURE PARALLEL]
├── /databricks          <-- Databricks Multi-Workspace Registry & Sync [WORKSPACE SPECIFIC]
├── /finops              <-- Databricks FinOps Command Center [WORKSPACE SPECIFIC]
├── /catalog             <-- Public Cloud Service Catalog [COMMON]
├── /pricing             <-- Multi-Cloud Deterministic Rate Cards [AZURE + GCP + AWS]
└── /architecture        <-- AI Architecture Synthesis [AZURE FIRST]
```

### 4.2 The Architectural Divergence (Why AWS Was Isolated)
During AWS Phases 1 through 2.2, AWS was built out with extreme security controls (SigV4 signing, outbound action allowlists, HMAC approval tokens, transport-level budget guardrails). To avoid destabilizing existing Azure and GCP customer workflows, AWS views were encapsulated inside `AwsResourceDiscoveryView.tsx` under route `/api/v1/aws/*`.

**The consolidation task now is:** Adapt the backend common endpoints (`/api/v1/inventory/*`, `/api/v1/monitoring/*`) to consume the underlying AWS services (`AwsConnectivityService`, `AwsCostExplorerService`, `AwsCloudWatchService`, `AwsFindingsDetector`), allowing the existing `DashboardView`, `SectionCloudScopeInventory`, and `SectionCentralizedMonitoring` to render AWS data without needing a separate page.

---

## 5. Canonical Multi-Cloud JSON Contracts

To prevent frontend components from needing bespoke conditional rendering for each cloud provider, all responses from `/inventory/*`, `/monitoring/*`, and `/connections/*` must adhere to versioned canonical schemas.

### 5.1 Canonical Resource Identifier Standard
To prevent ID collisions across cloud providers, accounts, and regions:
$$\text{URN} = \text{urn:finops:}\{provider\}:\{connection\_id\}:\{scope\_id\}:\{resource\_type\}:\{native\_id\}$$

Examples:
- **Azure:** `urn:finops:azure:conn-uuid-1:sub-f718c261:Microsoft.Compute/virtualMachines:vm-prod-01`
- **AWS:** `urn:finops:aws:conn-uuid-2:435305479688:AWS::Lambda::Function:databricks-s3-ingest`
- **GCP:** `urn:finops:gcp:conn-uuid-3:smart-expense-511005:compute.googleapis.com/Instance:instance-1`

### 5.2 Canonical Data Contracts (Schema Specification)

#### A. Canonical Cloud Connection (`CanonicalCloudConnection`)
```json
{
  "$schema": "https://finops.bizmetric.com/schemas/v1/canonical-connection.json",
  "id": "061000b0-3641-4fb7-a3e7-5b26cb9fcdae",
  "provider": "aws",
  "name": "Bizmetric AWS Production",
  "display_name": "Bizmetric AWS (435305479688)",
  "scope_id": "435305479688",
  "tenant_or_org_id": "eu-north-1",
  "auth_method": "profile",
  "status": "connected",
  "is_live": true,
  "ownership": "owned",
  "capabilities": [
    "identity_verification",
    "compute_instances",
    "object_storage",
    "serverless_compute",
    "relational_databases",
    "monitoring_metrics",
    "cost_explorer",
    "findings_detection"
  ],
  "access_limitations": [
    "Strictly read-only access; credentials stored encrypted at rest with AES-256-GCM."
  ],
  "integrations": [
    {
      "service": "sts",
      "status": "connected",
      "required_permission": "sts:GetCallerIdentity",
      "message": "STS GetCallerIdentity succeeded; identity verified."
    }
  ],
  "last_verified_at": "2026-11-27T08:10:33.412Z"
}
```

#### B. Canonical Scope Summary (`CanonicalCloudScopeSummary`)
```json
{
  "provider": "aws",
  "scope_id": "435305479688",
  "display_name": "Bizmetric AWS Production",
  "scope_type": "aws_account",
  "parent_id": "o-bizmetric-org",
  "is_default": true,
  "status": "Active",
  "regions_available": ["eu-north-1", "us-east-1"],
  "primary_region": "eu-north-1"
}
```

#### C. Canonical Normalized Discovered Resource (`CanonicalDiscoveredResource`)
```json
{
  "urn": "urn:finops:aws:conn-1:435305479688:AWS::S3::Bucket:bizmetric-cur-reports",
  "provider": "aws",
  "resource_id": "arn:aws:s3:::bizmetric-cur-reports",
  "resource_name": "bizmetric-cur-reports",
  "native_resource_type": "AWS::S3::Bucket",
  "canonical_service_id": "aws-s3",
  "service_category": "storage",
  "region": "eu-north-1",
  "sku_or_tier": "StandardStorage",
  "parent_scope_id": "435305479688",
  "account_id": "435305479688",
  "tags_or_labels": {
    "Environment": "Production",
    "Owner": "FinOps"
  },
  "configuration": {
    "versioning": "Enabled",
    "public_access_block": true
  },
  "data_source": "live_authenticated",
  "pricing_status": "verified",
  "estimated_monthly_cost": "14.20",
  "actual_monthly_spend": null,
  "currency": "USD",
  "waste_findings": [],
  "technical_debt_items": [],
  "discovery_timestamp": "2026-11-27T08:10:33Z"
}
```

#### D. Canonical Scope Analysis (`CanonicalScopeAnalysis`)
```json
{
  "provider": "aws",
  "scope_id": "435305479688",
  "scope_name": "Bizmetric AWS",
  "scope_type": "aws_account",
  "tenant_or_org_id": "eu-north-1",
  "hierarchy_nodes": [
    {
      "node_id": "o-bizmetric-org",
      "name": "Bizmetric Organization",
      "node_type": "aws_organization",
      "parent_id": null
    },
    {
      "node_id": "435305479688",
      "name": "Bizmetric AWS",
      "node_type": "aws_account",
      "parent_id": "o-bizmetric-org"
    }
  ],
  "data_source": "live_authenticated",
  "spend_label": "estimated_public_list_pricing",
  "actual_billed_monthly_spend": null,
  "resource_count": 31,
  "group_count": 2,
  "groups": [
    {
      "group_id": "eu-north-1",
      "group_name": "Europe (Stockholm) - eu-north-1",
      "group_type": "aws_region",
      "resource_count": 23,
      "total_monthly": "142.50"
    },
    {
      "group_id": "us-east-1",
      "group_name": "US East (N. Virginia) - us-east-1",
      "group_type": "aws_region",
      "resource_count": 8,
      "total_monthly": "84.20"
    }
  ],
  "cost_breakdown": {
    "compute": "168.40",
    "storage": "14.20",
    "database": "0.00",
    "networking": "44.10",
    "ai": "0.00",
    "other": "0.00",
    "total_monthly": "226.70"
  },
  "reconciliation_notes": {
    "regional_subtotals_sum": "226.70 (eu-north-1 142.50 + us-east-1 84.20)",
    "category_breakdown_sum": "226.70 (compute 168.40 + storage 14.20 + networking 44.10)",
    "reconciliation_variance": "0.00"
  },
  "total_potential_monthly_savings": "44.10",
  "total_potential_annual_savings": "529.20",
  "waste_findings": [
    {
      "id": "aws-find-01",
      "resource_id": "rtb-0cdd26464ffae3443",
      "resource_name": "rtb-0cdd26464ffae3443",
      "category": "redundant_network",
      "severity": "high",
      "title": "Blackhole Route in VPC Route Table",
      "evidence": "Route destination 192.168.1.0/24 targets inactive gateway vgw-037b0ca497c933a30",
      "potential_monthly_savings": "0.00"
    }
  ],
  "telemetry_coverage": {
    "metric_window_days": 30,
    "telemetry_source": "AWS CloudWatch API",
    "monitored_resources_count": 8,
    "unmonitored_resources_count": 23,
    "coverage_percentage": "25.80"
  },
  "completeness_warning": null
}
```

---

## 6. Centralized Provider Terminology Registry

Rather than sprinkling ternary checks (`provider === 'azure' ? 'Subscriptions' : provider === 'gcp' ? 'Projects' : 'Accounts'`) throughout every component, the frontend will consume a centralized terminology registry:

```typescript
// frontend/src/lib/terminology.ts

export interface CloudTerminology {
  providerDisplayName: string;
  scopeLevel1: string;       // Tenant / Organization / AWS Org
  scopeLevel2: string;       // Management Group / Folder / OU
  scopeLevel3: string;       // Subscription / Project / Account
  scopeLevel4: string;       // Resource Group / Label Namespace / Tag Group
  computeInstance: string;   // Virtual Machine / Compute Engine / EC2 Instance
  objectStorage: string;     // Blob Container / Cloud Storage Bucket / S3 Bucket
  relationalDb: string;      // Azure SQL & Flex Server / Cloud SQL / RDS Instance
  nosqlDb: string;           // Cosmos DB / Firestore & Bigtable / DynamoDB
  serverlessCompute: string; // Azure Functions / Cloud Functions / Lambda Functions
  containerService: string;  // Container Apps / Cloud Run / ECS Tasks
  kubernetesService: string; // AKS Cluster / GKE Cluster / EKS Cluster
  networkingVpc: string;     // Virtual Network (VNet) / VPC Network / VPC
  loadBalancer: string;      // Azure Load Balancer & App GW / Cloud Load Balancing / ALB & NLB
  monitoringService: string; // Azure Monitor / Cloud Monitoring / Amazon CloudWatch
  loggingService: string;    // Azure Log Analytics / Cloud Logging / CloudWatch Logs
  billingService: string;    // Azure Cost Management / Cloud Billing / AWS Cost Explorer
  pricingService: string;    // Azure Retail Prices API / Cloud Billing Catalog / AWS Price List API
  secretsService: string;    // Azure Key Vault / Secret Manager / Secrets Manager & SSM
  primaryRegionKey: string;  // Location / Region / Region
}

export const CLOUD_TERMINOLOGY: Record<"azure" | "gcp" | "aws", CloudTerminology> = {
  azure: {
    providerDisplayName: "Microsoft Azure",
    scopeLevel1: "Entra Tenant",
    scopeLevel2: "Management Group",
    scopeLevel3: "Subscription",
    scopeLevel4: "Resource Group",
    computeInstance: "Virtual Machine",
    objectStorage: "Blob Storage",
    relationalDb: "Azure Database / SQL",
    nosqlDb: "Cosmos DB",
    serverlessCompute: "Azure Function",
    containerService: "Container App",
    kubernetesService: "AKS Cluster",
    networkingVpc: "Virtual Network (VNet)",
    loadBalancer: "Azure Load Balancer",
    monitoringService: "Azure Monitor",
    loggingService: "Log Analytics",
    billingService: "Azure Cost Management",
    pricingService: "Azure Retail Prices API",
    secretsService: "Azure Key Vault",
    primaryRegionKey: "Location",
  },
  gcp: {
    providerDisplayName: "Google Cloud Platform",
    scopeLevel1: "Google Organization",
    scopeLevel2: "Folder",
    scopeLevel3: "Project",
    scopeLevel4: "Resource Zone / Service Domain",
    computeInstance: "Compute Engine (GCE)",
    objectStorage: "Cloud Storage Bucket",
    relationalDb: "Cloud SQL Instance",
    nosqlDb: "Firestore / Bigtable",
    serverlessCompute: "Cloud Function",
    containerService: "Cloud Run Service",
    kubernetesService: "GKE Cluster",
    networkingVpc: "VPC Network",
    loadBalancer: "Cloud Load Balancer",
    monitoringService: "Google Cloud Monitoring",
    loggingService: "Cloud Logging",
    billingService: "Cloud Billing Export",
    pricingService: "Cloud Billing Catalog API",
    secretsService: "Secret Manager",
    primaryRegionKey: "Region / Zone",
  },
  aws: {
    providerDisplayName: "Amazon Web Services",
    scopeLevel1: "AWS Organization",
    scopeLevel2: "Organizational Unit (OU)",
    scopeLevel3: "AWS Account",
    scopeLevel4: "Region / Resource Tag Group",
    computeInstance: "EC2 Instance",
    objectStorage: "S3 Bucket",
    relationalDb: "Amazon RDS / Aurora",
    nosqlDb: "DynamoDB Table",
    serverlessCompute: "Lambda Function",
    containerService: "ECS Service",
    kubernetesService: "EKS Cluster",
    networkingVpc: "Virtual Private Cloud (VPC)",
    loadBalancer: "Elastic Load Balancer (ALB/NLB)",
    monitoringService: "Amazon CloudWatch",
    loggingService: "CloudWatch Logs",
    billingService: "AWS Cost Explorer / CUR",
    pricingService: "AWS Price List Service API",
    secretsService: "AWS Secrets Manager",
    primaryRegionKey: "Region",
  },
};
```

---

## 7. Capability Matrix & Feature Availability

Not all cloud providers or connections expose the same feature set. The application must govern UI navigation via an explicit **Provider Capability Matrix** rather than hardcoding features:

| Feature / Domain | Microsoft Azure | Google Cloud (GCP) | Amazon Web Services (AWS) | Capability Condition in Unified App |
| :--- | :---: | :---: | :---: | :--- |
| **Identity & Caller Verification** | STS / SP / CLI | Service Account / ADC | STS / Profile / Role | **Available on all providers** |
| **Compute Discovery** | VMs & Disks | Compute Instances | EC2 & EBS Volumes | **Available on all providers** |
| **Object Storage Discovery** | Storage Accounts | Storage Buckets | S3 Buckets | **Available on all providers** |
| **Serverless Discovery** | Function Apps | Cloud Functions | Lambda Functions | **Available on all providers** |
| **Relational Database Discovery** | Azure SQL / Postgres | Cloud SQL Instances | RDS Instances | **Available on all providers** |
| **Containers & Kubernetes** | AKS / Container Apps | GKE / Cloud Run | ECS / EKS Clusters | **Available on all providers** |
| **VPC & Networking** | VNets / Subnets / NSGs | VPCs / Subnets / Firewalls | VPCs / Route Tables / IGW | **Available on all providers** |
| **Public List Pricing Catalog** | Live Retail Prices API | Cloud Billing Catalog | Price List API | **Available on all providers** (Deterministic USD) |
| **Telemetry & Metrics** | Azure Monitor Metrics | Cloud Monitoring API | CloudWatch Metrics | **Available on all providers** |
| **Logs & Audit Trails** | Log Analytics / Activity | Cloud Logging API | CloudWatch Logs | **Available on all providers** |
| **Cost Allocation & Waste Engine** | Waste & Debt Rules | Waste & Debt Rules | FinOps Findings Detector | **Available on all providers** |
| **Chargeable Sync Approval Modal** | Not Applicable | Not Applicable | **Active** (HMAC-SHA256 Token) | **Capability Gated:** Shown only on AWS when chargeable sync is triggered |
| **Databricks Multi-Module Operations** | **Active** (11 Modules) | Standby / Unattached | Standby / Unattached | **Capability Gated:** Shown only if Databricks workspace is associated with active connection |
| **Microsoft Fabric Lakehouse** | **Active** (Capacity Sync) | Standby / Unattached | Standby / Unattached | **Capability Gated:** Shown only if Fabric capacity is associated with active connection |
| **Token Economics (LLM Ingestion)** | Azure OpenAI | GCP Vertex AI | Amazon Bedrock (Standby) | **Capability Gated:** Displayed when AI resources are present in scope |

---

## 8. Scope Isolation, State Clearing & Cloud Switching Protocol

When a user switches between connections (e.g., from Azure to AWS or from AWS to GCP), the application must execute a strict **Scope Isolation Lifecycle**:

```mermaid
sequenceDiagram
    participant User
    participant AppShell as Shell (page.tsx)
    participant State as ActiveCloudContext
    participant Cache as Query/Session Cache
    participant Backend as FastAPI Backend

    User->>AppShell: Selects Connection (e.g. AWS '435305479688')
    AppShell->>State: Cancel all in-flight HTTP requests (AbortController)
    AppShell->>State: Clear previous provider transient state (resources, overview, analysis)
    AppShell->>Cache: Invalidate cache partitions not matching new connectionId
    AppShell->>State: Update activeCloudScope with new provider, account_id, region
    AppShell->>State: Update provider terminology tokens (CLOUD_TERMINOLOGY['aws'])
    AppShell->>State: Recalculate available capabilities
    AppShell->>Backend: GET /inventory/aws/accounts or /api/v1/connections/{id}
    Backend-->>AppShell: Return isolated tenant & scope metadata
    AppShell->>Backend: POST /monitoring/overview (with new scope_id & provider)
    Backend-->>AppShell: Return canonical monitoring payload
    AppShell->>User: Render Unified Dashboard with zero cross-tenant contamination
```

### 8.1 Active Cloud Context Schema (`ActiveCloudContext`)
```typescript
export interface ActiveCloudContext {
  authenticatedUser: string;
  tenantId: string;
  provider: "azure" | "gcp" | "aws";
  connectionId: string;
  connectionName: string;
  scopeType: "azure_subscription" | "gcp_project" | "aws_account";
  scopeId: string;
  scopeDisplayName: string;
  selectedRegions: string[];
  associatedWorkspaces: {
    databricksWorkspaceId?: string;
    databricksWorkspaceUrl?: string;
    fabricWorkspaceId?: string;
  };
  capabilities: string[];
  terminology: CloudTerminology;
  abortController: AbortController;
}
```

### 8.2 Strict Backend Cache Key Isolation
All backend in-memory and Redis/database query caches must strictly namespace by owner and connection:
$$\text{CacheKey} = \text{finops}:\{owner\_key\}:\{provider\}:\{connection\_id\}:\{scope\_id\}:\{resource\_or_view\}:\{hash\}$$

---

## 9. Database and Analytics Workspace Capability Handling

### 9.1 Three Distinct Database Tiers
The application must clearly disambiguate:
1. **Cloud-Native Managed Databases:** Discovered resources provisioned in the customer's cloud (e.g., AWS RDS PostgreSQL, Azure Flexible Server, Google Cloud SQL). Rendered under the **Databases** category in inventory.
2. **Analytics & Big Data Workspaces:** Customer analytics platforms (Databricks, Fabric, Snowflake, BigQuery). Attached as modular extensions.
3. **Internal Application Database:** The FinOps platform's internal PostgreSQL database storing encrypted credentials and historical runs. Never exposed or confused with customer resources.

### 9.2 Scoped Workspace Binding Rules
- **Azure Scope:** If `integration_config` includes `databricks_workspace_url` or `fabric_workspace_id`, the Databricks and Fabric tabs are enabled.
- **AWS Scope:** Unless an AWS Databricks workspace is explicitly attached in the AWS connection configuration, Databricks tabs in the sidebar render:
  > *"No analytics workspaces attached to AWS account 435305479688. Configure workspace integration in Connection Settings."*
- **GCP Scope:** Similarly displays:
  > *"No analytics workspaces attached to GCP project. Configure workspace integration in Connection Settings."*
- **Null State Invariant:** When discovery confirms zero databases exist in a region, the UI must display:
  > *"0 databases found in this cloud scope."*  
  When database discovery failed or was skipped due to lack of IAM permissions, the UI must display:
  > *"null (Discovery unverified: missing rds:DescribeDBInstances or Cloud SQL Viewer permissions)."*

---

## 10. KPI Cards & Real Data Policy Audit

### 10.1 Clickable KPI Drill-Down Mapping
Every KPI card on the executive dashboard must be interactive and route directly to the corresponding drill-down:

| KPI Card | Display Value | Target View / Drawer | Drill-Down Payload / Filter |
| :--- | :--- | :--- | :--- |
| **Estimated Monthly Spend** | `$XX.XX /mo` (or `null`) | `FinancialKpiDrawer ('spend')` | Full itemized bill of materials, unit rate provenance, and category distribution |
| **Discovered Resources** | Count items (or `null`) | View: `inventory` | Pre-filters inventory table to active connection's scope and regions |
| **Monthly Optimization Opportunity** | `$XX.XX` (or `null`) | `FinancialKpiDrawer ('savings')` | Itemized waste findings with remediation steps and confidence ratings |
| **Projected Annual Savings** | `$XX.XX` (or `null`) | `FinancialKpiDrawer ('annual_savings')` | Annualized recurring cost reductions with zero double-counting |
| **Discovered Databases** | Count items (or `null`) | View: `inventory` (category: `database`) | Filters inventory table specifically to database engines and tiers |
| **Attached Workspaces** | Count items (or `null`) | View: `databricks` or `configuration` | Shows associated Databricks / Fabric workspace health and sync status |

### 10.2 Mandatory Real Data Display Rules
1. **Real Verified Values:** Numbers originating directly from live cloud APIs or deterministic catalog rate matching.
2. **Missing / Unverified Values:** Display literal string `"null"`. Never fallback to `$0.00` (which falsely implies free infrastructure) or `$1,240.00` (fabricated demo constant).
3. **Verified Zero:** Display `0` or `$0.00` only when the provider explicitly returned an empty array or 0 usage.
4. **Pricing Provenance Disclosure:** Every spend metric must state its pricing origin (e.g. *"AWS Price List Service API rates"* or *"Azure Retail Prices API rates"*).

---

## 11. UI/UX Refinement & Visual Accessibility

### 11.1 Typography and Readability Tokens
The existing Tailwind palette (`navy-900`, `navy-700`, `brand-600`, `slate-100`) is preserved. The following sizing adjustments improve readability across all screens:

- **Page Titles:** `text-xl sm:text-2xl font-bold text-navy-900 tracking-tight font-heading`
- **Section Headers:** `text-sm sm:text-base font-bold text-navy-900`
- **KPI Value Numbers:** `text-2xl sm:text-3xl font-bold font-mono text-navy-900 tabular-nums`
- **Sidebar Navigation Labels:** `text-xs font-semibold tracking-normal` (increased from 11px to 12px)
- **Table Data Text:** `text-xs font-medium text-navy-800 font-mono` for IDs and pricing
- **Status Badges:** `text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full`

### 11.2 Clutter Reduction & Noise Elimination
- Remove repetitive subtitles that duplicate the page title (e.g., removing *"Review your active cloud scope and view infrastructure"* when the heading already says *"Infrastructure Inventory"*).
- Remove static decorative pill badges that convey no state.
- Ensure all interactive cards have visible hover affordances (`cursor-pointer hover:border-brand-400 hover:shadow-subtle transition group`).

---

## 12. Authentication Architecture: Phase 1 CLI vs. Phase 2 Interactive

### 12.1 Phase 1 CLI Authentication (Active & Preserved)
For UI consolidation, **only verified local CLI authentication flows** are utilized:
- **Azure:** Local Azure CLI (`az login` / `AzureCliCredential`).
- **AWS:** Local AWS CLI Profile (`finops-dev` with corporate Zscaler CA trust via `aws-combined-ca.pem` and dynamic temporary STS credentials).
- **GCP:** Local Google Cloud SDK (`gcloud auth application-default login` / ADC).

### 12.2 Subsequent Phase: Interactive Web & Multi-Tenant Credential Architecture
In the subsequent milestone, interactive authentication flows will be layered cleanly without altering the unified UI contracts:

```mermaid
flowchart LR
    subgraph Programmatic["Programmatic / Enterprise Auth"]
        SP["Azure: Service Principal (Client Secret/Cert)"]
        IAM["AWS: IAM Role & STS AssumeRole"]
        SA["GCP: Service Account Key JSON / WIF"]
    end

    subgraph Interactive["Interactive Browser OAuth"]
        Entra["Azure: Microsoft Entra OAuth2 / PKCE"]
        Cognito["AWS: IAM Identity Center / Cognito OAuth"]
        Google["GCP: Google Identity OAuth2"]
    end

    subgraph BackendVault["Secure Backend Storage (AES-256-GCM)"]
        KeyRing["KeyRing / CredentialCipher"]
        PG["PostgreSQL cloud_connections Table"]
    end

    Programmatic --> KeyRing --> PG
    Interactive --> KeyRing --> PG
```

---

## 13. Comprehensive Architectural Loopholes & Severity Matrix

The following matrix distinguishes between **Confirmed Code Findings** (verified in existing code) and **Proposed Architecture Risks** (structural risks identified for multi-cloud consolidation):

| # | Type | Domain | Loophole / Discrepancy | Severity | Affected Files | Resolution Plan |
| :--- | :---: | :--- | :--- | :---: | :--- | :--- |
| **L1** | Confirmed Code | **Frontend Routing** | Selecting an AWS connection routes to `activeView = "aws"`, bypassing `DashboardView` and `SectionCentralizedMonitoring`. | **HIGH** | `frontend/src/app/page.tsx` | Route all connections to `configuration` or `monitoring`, consuming AWS through shared components. |
| **L2** | Confirmed Code | **Backend Monitoring** | `monitoring_service.py` evaluates only `if provider == Azure ... elif provider == GCP`. An AWS request causes unhandled execution. | **CRITICAL** | `backend/src/cloud_recommender/services/monitoring/monitoring_service.py` | Add `elif request.provider == CloudProvider.AWS` branch calling `AwsConnectivityService` and `AwsCloudWatchService`. |
| **L3** | Confirmed Code | **Backend Inventory** | `/inventory/providers/status` returns only Azure and GCP. No `/inventory/aws/*` endpoints exist under `/inventory`. | **HIGH** | `backend/src/cloud_recommender/api/routes/inventory.py` | Implement AWS adapter returning `CanonicalScopeAnalysis` and add AWS to `/providers/status`. |
| **L4** | Confirmed Code | **Financial Builder** | `buildCanonicalFinancialSummary` in `lib/financials.ts` hardcodes pricing source as Azure or GCP; returns null for AWS. | **HIGH** | `frontend/src/lib/financials.ts` | Extend builder to accept AWS cost summary & pricing engine outputs. |
| **L5** | Confirmed Code | **Scope Navigation** | `SectionCloudScopeInventory.tsx` and `SectionCentralizedMonitoring.tsx` call `listAzureSubscriptions()` or `listGcpProjects()` only. | **HIGH** | `SectionCloudScopeInventory.tsx`, `SectionCentralizedMonitoring.tsx` | Use unified `discoverScopes(provider)` API function. |
| **L6** | Confirmed Code | **Sidebar Terminology** | Sidebar hardcodes "Subscriptions" regardless of active cloud provider. | **MEDIUM** | `frontend/src/components/Sidebar.tsx` | Consume `CLOUD_TERMINOLOGY[provider].primaryScope` dynamically. |
| **L7** | Confirmed Code | **Multi-Cloud Compare** | `SectionMultiCloudCompare.tsx` only compares Azure vs GCP; AWS is excluded. | **MEDIUM** | `frontend/src/components/SectionMultiCloudCompare.tsx`, `multi_cloud_comparator.py` | Add AWS column and EC2/S3/RDS topology generation. |
| **L8** | Confirmed Code | **Databricks Scoping** | `Sidebar.tsx` and `page.tsx` globally display Databricks operations nav, potentially exposing cross-connection workspace data across unrelated AWS or GCP scopes. | **HIGH** | `Sidebar.tsx`, `page.tsx` | Dynamically gate Databricks navigation based on `activeConnection` workspace association capabilities. |
| **L9** | Confirmed Code | **Identity Mapping** | AWS region `eu-north-1` was previously mapped into `tenant_or_org_id` instead of remaining `null` when AWS Org ID is unverified. | **HIGH** | `backend/src/cloud_recommender/schemas/connections.py`, `canonical_models.py` | Separate application tenant, user, cloud org, cloud account, and region; unknown org IDs remain null. |
| **L10** | Proposed Risk | **Billing Guardrail Bypass** | Shared inventory/monitoring endpoints might accidentally invoke chargeable AWS APIs (e.g. Cost Explorer, CloudWatch GetMetricData) without verified approval tokens. | **CRITICAL** | `backend/src/cloud_recommender/services/monitoring/` | Ensure shared endpoints consume only free/cached telemetry unless explicit HMAC approval token is supplied. |
| **L11** | Proposed Risk | **Late Scope Isolation** | Postponing `ActiveCloudContext` to late milestones risks cross-tenant and cross-scope state leakage in browser and backend caches. | **HIGH** | `frontend/src/app/page.tsx`, `backend/src/cloud_recommender/` | Schedule authoritative context contract and cache isolation keys immediately in U2/U3. |
| **L12** | Proposed Risk | **Resource URN Collision** | Simple resource names (e.g. `worker-1`, `app-db`) collide across different accounts, projects, or regions if URN format is naive. | **HIGH** | `backend/src/cloud_recommender/schemas/canonical_models.py` | Implement collision-resistant deterministic URN incorporating provider, scope_id, region, category, and native ID. |
| **L13** | Confirmed Code | **Capability Conflation** | Selecting a provider inferred service access (e.g. assuming Cost Explorer is available whenever AWS is connected, ignoring IAM permission state). | **HIGH** | `backend/src/cloud_recommender/schemas/` | Define independent capability states (supported, configured, API enabled, permission available, live verified). |
| **L14** | Confirmed Code | **Financial Discrepancy** | U1 audit JSON example had category breakdowns summing to $142.50 while reported total monthly spend was $226.70. | **MEDIUM** | `UNIFIED_MULTICLOUD_ARCHITECTURE_AND_UI_UX_AUDIT.md` | Reconcile totals: $168.40 compute + $14.20 storage + $44.10 networking = $226.70 (or include unallocated spend). |
| **L15** | Proposed Risk | **Unverified Runtime Claims** | Historical test reports or mock responses risk being conflated with live authenticated API synchronization. | **HIGH** | Documentation & Reports | Explicitly distinguish between code-complete, offline automated tests, and live runtime verification in status maps. |
| **L16** | Proposed Risk | **Typography Inconsistency** | Existing UI micro-copy (11-12px) degrades dashboard legibility during multi-cloud comparison. | **MEDIUM** | Frontend Tailwind components | Establish standard typography targets: body 14-16px, sidebar 14px, tables 13-14px, titles 24-28px, KPIs 28-36px. |
| **L17** | Confirmed Code | **Git Baseline Outdated** | U1 report listed `main 06b0aab [behind 9]`, whereas `main`, `origin/main`, and `feature/unified-multicloud-platform` are identical at `3460fda`. | **LOW** | `UNIFIED_MULTICLOUD_ARCHITECTURE_AND_UI_UX_AUDIT.md` | Update baseline records and reference recovery tag `multicloud-pre-unification-baseline`. |
| **L18** | Proposed Risk | **Premature AWS Deprecation** | Retiring `AwsResourceDiscoveryView.tsx` before full feature parity in shared views risks breaking verified AWS discovery workflows. | **HIGH** | Implementation Sequencing | Retain `AwsResourceDiscoveryView.tsx` until Phase U6 when 100% parity across all shared views is certified. |
| **L19** | Proposed Risk | **Missing Auth Phasing** | Conflating local CLI authentication with enterprise interactive OAuth flows risks destabilizing current working connections. | **MEDIUM** | Implementation Roadmap | Layer authentication explicitly: U6 (CLI acceptance), U7 (vaulted credentials), U8 (interactive OAuth PKCE). |
| **L20** | Confirmed Code | **Incomplete Contract Coverage** | Initial canonical drafts lacked database inventories, workspace associations, and approval plan models. | **HIGH** | `backend/src/cloud_recommender/schemas/canonical_models.py` | Define all 24 canonical contracts covering full FinOps and infrastructure lifecycle. |
| **L21** | Confirmed Code | **Lossy URN Delimiter Normalization** | Naive replacement of `:` and `/` with hyphens caused irreversible loss of original ARM ID / ARN structure and potential URN collisions. | **HIGH** | `canonical_models.py`, `canonical.ts` | Implemented RFC 3986 percent-encoding (`quote(safe="-_.~")` / `encodeURIComponent`) ensuring 100% lossless, reversible encoding. |
| **L22** | Confirmed Code | **AWS Identity Conflation (Region as Tenant)** | `connection_manager.py` stored `credential_tenant_id = default_region` for AWS connections, polluting tenant identity with region strings. | **HIGH** | `connection_manager.py`, `canonical_models.py` | Sanitized AWS tenant identity; `credential_tenant_id` is set to None unless native AWS Org ID (`o-*`) is supplied. |
| **L23** | Confirmed Code | **Hardcoded Workspace Fallback in Frontend** | `handleUpdateCloudScope` in `page.tsx` had fallback `"642006393507276"`, keeping Databricks attached when switching to pure AWS/GCP connections. | **HIGH** | `frontend/src/app/page.tsx` | Purged hardcoded workspace fallbacks; switching providers purges unassociated workspace contexts. |
| **L24** | Proposed Risk | **Out-of-Order / Stale Response Contamination** | Rapid connection switching could allow delayed in-flight responses from prior connections to overwrite the current context. | **HIGH** | `frontend/src/context/ActiveCloudContext.tsx` | Implemented monotonically increasing `contextGeneration` counter and `isGenerationCurrent` guards to reject stale responses. |
| **L25** | Proposed Risk | **Unaborted In-Flight HTTP Requests on Switch** | Switching connections without aborting prior network requests wastes bandwidth and risks cross-connection race conditions. | **MEDIUM** | `frontend/src/context/ActiveCloudContext.tsx` | Integrated `AbortController` cancellation into connection switching lifecycle. |
| **L26** | Proposed Risk | **Pre-Cache-Hit Authorization Bypass** | Standard cache lookup by key alone could leak private tenant telemetry across callers sharing identical queries. | **CRITICAL** | `backend/src/cloud_recommender/core/cache_isolation.py` | Implemented `IsolatedCacheStore` validating caller tenant, owner_key, and scope before returning cached private entries. |
| **L27** | Proposed Risk | **IDOR Enumeration via Error Disclosure** | Returning 403 or descriptive error on unauthorized connection lookup allows attackers to probe/enumerate valid connection UUIDs. | **HIGH** | `backend/src/cloud_recommender/api/scope_authorization.py` | Enforced non-disclosing 404 Not Found on all connection lookups outside caller's tenant/owner boundary. |
| **L28** | Confirmed Code | **Incomplete Capability Verification State Enum** | Capability model lacked granular states for permissions, configurations, and verification freshness. | **MEDIUM** | `canonical_models.py`, `canonical.ts` | Added `CapabilityVerificationState` enum (10 states: SUPPORTED, UNSUPPORTED, CONFIGURED, NOT_CONFIGURED, PERMISSION_GRANTED, PERMISSION_DENIED, UNKNOWN, NOT_VERIFIED, VERIFIED, STALE). |
| **L29** | Confirmed Code | **Unverified Realized Savings Conflation** | Returning 0.00 for unverified realized savings falsely implies verified zero waste rather than unverified status. | **HIGH** | `canonical_models.py`, `canonical.ts` | Strict financial guardrail: `platform_executed_savings` is strictly 0.00 (zero execution), while unverified savings serialize as literal `null`. |
| **L30** | Confirmed Code | **Non-USD Currency Aggregation Mismatch** | Native multi-cloud billing can return non-USD currencies (e.g. EUR, GBP), corrupting global financial totals. | **MEDIUM** | `canonical_models.py` | Preserved native currency records with `currency_status = "UNSUPPORTED_FOR_AGGREGATION"` when non-USD is detected. |
| **L54** | Confirmed Code | **Databricks Workspace Provider Gating Conflation** | Databricks workspace visibility was hardcoded/gated exclusively to Azure or auto-selected the first registered workspace (`connections[0]`), polluting non-Azure contexts (AWS/GCP) and failing to determine visibility by explicit connection association, user authorization, and verified provider capability. | **HIGH** | `frontend/src/lib/useDatabricksConnection.ts`, `frontend/src/components/Sidebar.tsx`, `frontend/src/app/page.tsx` | Removed workspace auto-selection; gated Databricks and Fabric workspace visibility strictly to explicit connection associations, authorized users, and verified provider capabilities across Azure, AWS, and GCP. |
| **L55** | Confirmed Code | **GCP Connection Persistence vs Discovery Mismatch** | Discrepancy between PostgreSQL connection store (which contained only 1 owned AWS connection) and application display of GCP connections. Origin traced to runtime CLI discovery (`ConnectionService.list_connections()`) dynamically querying `gcloud` ADC session vs PostgreSQL owned connections (`ConnectionRepository`). | **HIGH** | `backend/src/cloud_recommender/services/connections/connection_service.py`, `connections.py` | Documented and verified dual-source connection model: owned persistent credentials in PostgreSQL vs organization-discovered accounts dynamically resolved from local CLI sessions. |
| **L56** | Confirmed Code | **Azure CLI Token Precedence & Expired Credential Block** | Invalid Service Principal credentials in `.env` (`AZURE_CLIENT_SECRET`) threw `AADSTS7000215` and blocked fallback to local Azure CLI authentication sessions, preventing live Azure subscription discovery when users were logged in via `az login`. | **CRITICAL** | `backend/src/cloud_recommender/services/inventory/azure_inventory.py` | Updated `AzureInventoryService.get_access_token` to accept `preferred_method: str | None = None` and prioritize `azure_cli_session` token resolution before attempting Service Principal authentication. |
| **L57** | Confirmed Code | **Independent Component Provider State & Blind Azure Subscription Queries** | Frontend views (`SectionCentralizedMonitoring.tsx`, `ConfigurationView.tsx`, `SectionCloudScopeInventory.tsx`) maintained independent `useState<CloudProvider>("azure")` and unconditionally dispatched Azure subscription calls (`listAzureSubscriptions()`) on mount even when AWS or GCP was active, causing HTTP 401s and rendering mismatched Azure subscription selectors. | **HIGH** | `ConfigurationView.tsx`, `SectionCentralizedMonitoring.tsx`, `SectionCloudScopeInventory.tsx` | Bound all components directly to authoritative `ActiveCloudContext`; eliminated local Azure provider defaults; guarded `listAzureSubscriptions()` to execute only when Azure is active. |
| **L58** | Confirmed Code | **Landing View Zero-Fabrication Violation (Static Mockup Data)** | `LandingView.tsx` rendered hardcoded mock subscriptions (`sub-prod-01`, `sub-dev-02`, East US, 8 resources, 100% telemetry, 99.95% HA) instead of consuming actual authorized multi-cloud connections or rendering clean `null` states per the Zero-Fabrication policy. | **MEDIUM** | `frontend/src/components/LandingView.tsx`, `frontend/src/app/page.tsx` | Replaced static Azure mockups with dynamic multi-cloud account cards querying `listConnections()`; sanitized KPI metrics to `NO_DATA_LABEL` and clean empty states until live telemetry is discovered. |
| **L59** | Confirmed Code | **Centralized Monitoring Cross-Cloud Query Routing Defect** | In `SectionCentralizedMonitoring.tsx`, non-Azure providers unconditionally fell through to GCP (`listGcpProjects()` and `analyzeGcpProject()`), passing AWS account IDs to GCP endpoints and displaying Google Cloud badges with hardcoded Azure hierarchy text (`Subscription -> Resource Group -> Resource`). | **HIGH** | `frontend/src/components/SectionCentralizedMonitoring.tsx` | Implemented multi-cloud scope loading branching (`azure`, `gcp`, `aws`), provider-specific waste analysis routing, dynamic provider badges with official branding colors, and terminology-driven hierarchy labels. |
| **L60** | Confirmed Code | **Scope Authorization Dynamic Organization Connection Resolution** | `get_authorized_scope_context` strictly queried PostgreSQL `manager._repo.get`, causing IDOR 404s when callers passed valid organization connection IDs discovered dynamically from local CLI/ADC environments (`az` and `gcloud`). | **HIGH** | `backend/src/cloud_recommender/api/scope_authorization.py` | Added dynamic organization connection resolution fallback to `ConnectionService.list_connections()`, ensuring discovered CLI/ADC accounts are securely authorized without tenant leakage. |

---

## 14. Revised Prioritized Implementation Sequence & Milestone Roadmap (U1 to U9)

```mermaid
gantt
    title Revised Multi-Cloud Implementation Roadmap (U1 to U9)
    dateFormat  YYYY-MM-DD
    section Core Unification
    Phase U1: Architecture Audit & Master Spec          :done, u1, 2026-11-27, 1d
    Phase U2: Canonical Contracts & Terminology Registry:active, u2, 2026-11-27, 1d
    Phase U3: Context, Authorization & Scope Isolation  :u3, 2026-11-28, 2d
    Phase U4: Backend Inventory, Monitoring & FinOps    :u4, 2026-11-30, 3d
    Phase U5: Frontend Shared Consolidation & Typography:u5, 2026-12-03, 3d
    Phase U6: Cross-Provider Acceptance & Safe Cutover  :u6, 2026-12-06, 2d
    section Enterprise Extensions
    Phase U7: Credential-Based Cloud Authentication     :u7, 2026-12-08, 2d
    Phase U8: Interactive Auth, Callbacks & Token Life  :u8, 2026-12-10, 2d
    Phase U9: Final Regression, Security & Readiness    :u9, 2026-12-12, 2d
```

### Detailed Milestone Specifications:

#### Phase U1 — Architecture Audit & Master Blueprint (Completed)
- Document baseline, end-to-end page inventory, provider integration architectures, and 20 architectural loopholes (L1–L20).

#### Phase U2 — Canonical Contracts & Centralized Terminology Registry (Completed)
- Author `frontend/src/lib/terminology.ts` covering 25 cloud concept domains across Azure, AWS, and GCP with singular/plural support and non-equivalent hierarchy descriptors.
- Author `backend/src/cloud_recommender/schemas/canonical_models.py` defining all 24 versioned contracts with Decimal-safe arithmetic and deterministic URNs.
- Author `frontend/src/types/canonical.ts` matching backend models and providing backward compatibility adapters.
- Validate via automated test suites (`test_phase_u2_canonical_models.py`, `phase-u2-terminology.test.ts`).

#### Phase U3 — Active Cloud Context, Authorization, Cache & Scope Isolation
- Implement authoritative server-side `ActiveCloudContext` and multi-dimensional cache isolation keys.
- Prevent cross-tenant and cross-scope data leakage in backend services and browser memory.
- Enforce strict server-side resolution of caller ownership and tenant boundaries.

#### Phase U4 — Backend Inventory, Monitoring & Financial Provider Adapters
- Implement `AwsInventoryService` adhering to `BaseInventoryService` and mount AWS under `/inventory`.
- Update `monitoring_service.py` to add `elif request.provider == CloudProvider.AWS` consuming `AwsConnectivityService` and `AwsCloudWatchService`.
- Extend financial summary builder for AWS Cost Explorer and Pricing Catalog fallback.

#### Phase U5 — Existing Frontend Consolidation, Provider Terminology & Typography Refinement
- Consolidate `DashboardView`, `SectionCloudScopeInventory`, `SectionCentralizedMonitoring`, and `SectionCostWaste` to render Azure, AWS, and GCP seamlessly.
- Apply centralized `CLOUD_TERMINOLOGY` dynamically across sidebar, scope selector, tables, and headers.
- Dynamically gate Databricks and Fabric tabs in `Sidebar.tsx` based on connection capabilities.
- Implement responsive typography standards:
  - Body text: 14–16px (`text-sm` to `text-base`)
  - Sidebar labels: 14px (`text-sm font-medium`)
  - Table text: 13–14px (`text-xs` to `text-sm`)
  - Page titles: 24–28px (`text-2xl font-bold`)
  - KPI values: 28–36px (`text-3xl font-bold tracking-tight`)
- Preserve existing dark branding, theme, and component structure (zero dashboard rebuild).

#### Phase U6 — CLI-Based End-to-End Acceptance & Safe AWS View Retirement
- Execute full 15-point End-to-End Acceptance Test sequence across Azure, AWS, and GCP.
- Retire standalone `AwsResourceDiscoveryView.tsx` only after 100% feature parity in shared views is verified and certified.

#### Phase U7 — Credential-Based Cloud Authentication
- Implement secure credential storage and vaulting (Service Principals, IAM AssumeRole credentials, GCP Service Account JSON keys).
- Apply AES-256-GCM encryption with least-privilege role boundaries.

#### Phase U8 — Interactive Authentication, Redirects, Callbacks & Token Lifecycle
- Layer browser-based OAuth2 / PKCE authentication flows (Entra ID, AWS IAM Identity Center, Google Identity).
- Implement OAuth state validation, callback endpoints, and automated token renewal.

#### Phase U9 — Final Regression, Security, Persistence & Production Readiness
- Complete automated end-to-end regression suites across all 3 clouds, Databricks, and Fabric.
- Execute security audit, credential scrubbing verification, and database persistence validation.

---

## 15. Cross-Provider Regression & Verification Plan

Before declaring consolidation complete, the following test matrix must execute with 100% pass rate:

```bash
# 1. Full AWS Regression Suite (Must maintain 69/69 passing tests)
pytest backend/tests/test_aws*.py -v

# 2. GCP Automated Suite (Must maintain 31/31 passing tests)
pytest backend/tests/test_gcp*.py -v

# 3. Databricks Automated Suite (Must maintain 173/173 passing tests)
pytest backend/tests/test_databricks*.py -v

# 4. Azure & Common Core Engine Suites
pytest backend/tests/test_sp_only_auth.py backend/tests/test_inventory*.py -v

# 5. Type Checking & Code Quality
mypy backend/src/cloud_recommender
ruff check backend/
ruff format --check backend/

# 6. Frontend Build & Typecheck
npm --prefix frontend run lint
npm --prefix frontend run typecheck
npm --prefix frontend run build
```

---

## 16. Execution Boundary & Checkpoint

This completes the **Phase U1 Architecture Consolidation and Platform-Agnostic Audit**.  
Per the project operational guardrails:
- Zero unauthorized cloud changes or mutations have been dispatched.
- Zero existing components have been deleted.
- All live verification evidence and repo paths have been audited.
- The implementation plan is staged and awaiting review before beginning Milestone U2.

