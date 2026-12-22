/**
 * Centralized Multi-Cloud Terminology Registry.
 *
 * Provides strongly-typed, platform-accurate vocabulary and hierarchy descriptions
 * for Microsoft Azure, Amazon Web Services (AWS), and Google Cloud Platform (GCP).
 *
 * Eliminates ad-hoc provider-specific ternaries across frontend components.
 */

import { CloudProvider } from "../types";

export interface TerminologyLabel {
  /** Singular display name, e.g. "Subscription", "Account", "Project". */
  singular: string;
  /** Plural display name, e.g. "Subscriptions", "Accounts", "Projects". */
  plural: string;
  /** Short abbreviation or acronym if applicable, e.g. "Sub", "Acct", "Proj". */
  short?: string;
  /** Technical description or native identifier description. */
  description?: string;
}

export interface HierarchyLevelDescriptor {
  level: number;
  key: string;
  label: TerminologyLabel;
  isOptional: boolean;
  nativeConcept: string;
  example: string;
}

export interface CloudProviderTerminology {
  provider: CloudProvider;
  displayName: string;
  shortName: string;
  officialColor: string;
  badgeClass: string;

  // 1. Identity & Scope
  organization: TerminologyLabel;
  folderOrManagementGroup: TerminologyLabel;
  primaryScope: TerminologyLabel;
  resourceGroup: TerminologyLabel;
  region: TerminologyLabel;
  availabilityZone: TerminologyLabel;
  resourceIdentifier: TerminologyLabel;

  // 2. Compute & Containers
  computeInstance: TerminologyLabel;
  serverlessFunction: TerminologyLabel;
  containerService: TerminologyLabel;
  kubernetesCluster: TerminologyLabel;

  // 3. Storage & Databases
  blockStorage: TerminologyLabel;
  objectStorage: TerminologyLabel;
  relationalDatabase: TerminologyLabel;
  noSqlDatabase: TerminologyLabel;

  // 4. Networking & Edge
  virtualNetwork: TerminologyLabel;
  subnet: TerminologyLabel;
  loadBalancer: TerminologyLabel;
  routeTable: TerminologyLabel;

  // 5. Observability & Operations
  monitoringService: TerminologyLabel;
  loggingService: TerminologyLabel;
  metricDescriptor: TerminologyLabel;
  alertRule: TerminologyLabel;

  // 6. FinOps & Commercial
  billingAccount: TerminologyLabel;
  costManagementService: TerminologyLabel;
  rateCardOrPricingApi: TerminologyLabel;
  commitmentDiscount: TerminologyLabel; // Reserved Instances / CUD / Savings Plans

  // 7. Governance, Security & Workspaces
  iamRoleOrPrincipal: TerminologyLabel;
  secretVault: TerminologyLabel;
  analyticsWorkspace: TerminologyLabel;
  aiTokenService: TerminologyLabel;

  // Structural hierarchy for navigation and resource tree
  hierarchyLevels: HierarchyLevelDescriptor[];
}

export const CLOUD_TERMINOLOGY: Record<CloudProvider, CloudProviderTerminology> = {
  azure: {
    provider: "azure",
    displayName: "Microsoft Azure",
    shortName: "Azure",
    officialColor: "#0078D4",
    badgeClass: "bg-blue-500/10 text-blue-400 border-blue-500/30",

    organization: {
      singular: "Tenant",
      plural: "Tenants",
      short: "Tenant",
      description: "Microsoft Entra ID (Azure AD) Directory / Tenant ID (UUID)",
    },
    folderOrManagementGroup: {
      singular: "Management Group",
      plural: "Management Groups",
      short: "MG",
      description: "Containers for managing access, policies, and compliance across multiple subscriptions",
    },
    primaryScope: {
      singular: "Subscription",
      plural: "Subscriptions",
      short: "Sub",
      description: "Agreement with Microsoft providing authenticated resource allocation (UUID)",
    },
    resourceGroup: {
      singular: "Resource Group",
      plural: "Resource Groups",
      short: "RG",
      description: "Logical container holding related Azure resources for lifecycle and RBAC management",
    },
    region: {
      singular: "Region",
      plural: "Regions",
      description: "Geographic area containing one or more datacenters (e.g. eastus, westeurope)",
    },
    availabilityZone: {
      singular: "Availability Zone",
      plural: "Availability Zones",
      short: "AZ",
      description: "Physically separate datacenter locations within an Azure region (1, 2, 3)",
    },
    resourceIdentifier: {
      singular: "Resource ID",
      plural: "Resource IDs",
      short: "ARM ID",
      description: "Azure Resource Manager URI (/subscriptions/.../resourceGroups/.../providers/...)",
    },

    computeInstance: {
      singular: "Virtual Machine",
      plural: "Virtual Machines",
      short: "VM",
      description: "Azure Virtual Machines (IaaS Compute)",
    },
    serverlessFunction: {
      singular: "Function App",
      plural: "Function Apps",
      short: "Function",
      description: "Azure Functions serverless compute",
    },
    containerService: {
      singular: "Container App",
      plural: "Container Apps",
      short: "ACA",
      description: "Azure Container Apps serverless container hosting",
    },
    kubernetesCluster: {
      singular: "AKS Cluster",
      plural: "AKS Clusters",
      short: "AKS",
      description: "Azure Kubernetes Service managed cluster",
    },

    blockStorage: {
      singular: "Managed Disk",
      plural: "Managed Disks",
      short: "Disk",
      description: "Azure Premium/Standard SSD Managed Disks",
    },
    objectStorage: {
      singular: "Blob Container",
      plural: "Blob Containers",
      short: "Blob",
      description: "Azure Blob Storage in a Storage Account",
    },
    relationalDatabase: {
      singular: "SQL Database / Flexible Server",
      plural: "SQL Databases",
      short: "SQL",
      description: "Azure SQL Database, PostgreSQL Flexible Server, MySQL Flexible Server",
    },
    noSqlDatabase: {
      singular: "Cosmos DB Account",
      plural: "Cosmos DB Accounts",
      short: "Cosmos",
      description: "Azure Cosmos DB multi-model database service",
    },

    virtualNetwork: {
      singular: "Virtual Network",
      plural: "Virtual Networks",
      short: "VNet",
      description: "Azure Virtual Network",
    },
    subnet: {
      singular: "Subnet",
      plural: "Subnets",
      description: "IP address block segment within a VNet",
    },
    loadBalancer: {
      singular: "Load Balancer / Application Gateway",
      plural: "Load Balancers",
      short: "LB/AppGW",
      description: "Azure Load Balancer (L4) or Application Gateway (L7)",
    },
    routeTable: {
      singular: "Route Table",
      plural: "Route Tables",
      short: "UDR",
      description: "User Defined Routes for VNet traffic steering",
    },

    monitoringService: {
      singular: "Azure Monitor",
      plural: "Azure Monitor Metrics",
      short: "Monitor",
      description: "Platform metrics and diagnostic settings",
    },
    loggingService: {
      singular: "Log Analytics Workspace",
      plural: "Log Analytics Workspaces",
      short: "LA Workspace",
      description: "Kusto query engine log repository",
    },
    metricDescriptor: {
      singular: "Metric Definition",
      plural: "Metric Definitions",
      description: "Azure Monitor metric timeseries definition",
    },
    alertRule: {
      singular: "Metric Alert",
      plural: "Metric Alerts",
      description: "Azure Monitor Alert Rule",
    },

    billingAccount: {
      singular: "Billing Account / Enrollment",
      plural: "Billing Accounts",
      short: "Billing",
      description: "Enterprise Agreement (EA) or Microsoft Customer Agreement (MCA)",
    },
    costManagementService: {
      singular: "Azure Cost Management",
      plural: "Azure Cost Analyses",
      short: "Cost Mgmt",
      description: "Azure Cost Management and Billing API",
    },
    rateCardOrPricingApi: {
      singular: "Azure Retail Prices API",
      plural: "Retail Prices APIs",
      short: "Retail Prices",
      description: "Public unauthenticated Retail Prices rate card",
    },
    commitmentDiscount: {
      singular: "Reservation / Savings Plan",
      plural: "Reservations & Savings Plans",
      short: "RI / SP",
      description: "Azure Reserved VM Instances or Azure Savings Plans for Compute",
    },

    iamRoleOrPrincipal: {
      singular: "Role Assignment / Service Principal",
      plural: "Role Assignments",
      short: "RBAC",
      description: "Entra ID Service Principal or Managed Identity RBAC assignment",
    },
    secretVault: {
      singular: "Key Vault",
      plural: "Key Vaults",
      short: "AKV",
      description: "Azure Key Vault for keys, secrets, and certificates",
    },
    analyticsWorkspace: {
      singular: "Fabric Capacity / Synapse Workspace",
      plural: "Fabric Capacities",
      short: "Fabric",
      description: "Microsoft Fabric F-SKU Capacity or Azure Synapse Analytics Workspace",
    },
    aiTokenService: {
      singular: "Azure OpenAI Service",
      plural: "Azure OpenAI Deployments",
      short: "AOAI",
      description: "Azure OpenAI token consumption and model deployments",
    },

    hierarchyLevels: [
      {
        level: 1,
        key: "tenant",
        label: { singular: "Tenant", plural: "Tenants" },
        isOptional: false,
        nativeConcept: "Microsoft Entra Directory",
        example: "72f988bf-86f1-41af-91ab-2d7cd011db47",
      },
      {
        level: 2,
        key: "management_group",
        label: { singular: "Management Group", plural: "Management Groups" },
        isOptional: true,
        nativeConcept: "Management Group",
        example: "mg-core-production",
      },
      {
        level: 3,
        key: "subscription",
        label: { singular: "Subscription", plural: "Subscriptions" },
        isOptional: false,
        nativeConcept: "Azure Subscription",
        example: "sub-12345678-90ab-cdef-1234-567890abcdef",
      },
      {
        level: 4,
        key: "resource_group",
        label: { singular: "Resource Group", plural: "Resource Groups" },
        isOptional: false,
        nativeConcept: "Resource Group",
        example: "rg-finops-prod-westeurope",
      },
    ],
  },

  aws: {
    provider: "aws",
    displayName: "Amazon Web Services",
    shortName: "AWS",
    officialColor: "#FF9900",
    badgeClass: "bg-amber-500/10 text-amber-400 border-amber-500/30",

    organization: {
      singular: "AWS Organization",
      plural: "AWS Organizations",
      short: "Org",
      description: "AWS Organizations root container with master management account (o-xxxxxxxxxx)",
    },
    folderOrManagementGroup: {
      singular: "Organizational Unit",
      plural: "Organizational Units",
      short: "OU",
      description: "Group of accounts within an organization to apply service control policies (ou-xxxx-xxxxxxxx)",
    },
    primaryScope: {
      singular: "Account",
      plural: "Accounts",
      short: "Acct",
      description: "12-digit AWS Account ID container for all identities and resources (e.g. 435305479688)",
    },
    resourceGroup: {
      singular: "Tag Group / Region",
      plural: "Tag Groups / Regions",
      short: "Tags",
      description: "AWS has no mandatory resource group concept; resources reside in regions and are grouped by tags",
    },
    region: {
      singular: "Region",
      plural: "Regions",
      description: "Geographic area containing isolated Availability Zones (e.g. eu-north-1, us-east-1)",
    },
    availabilityZone: {
      singular: "Availability Zone",
      plural: "Availability Zones",
      short: "AZ",
      description: "Isolated datacenters within a region with redundant power and networking (e.g. eu-north-1a)",
    },
    resourceIdentifier: {
      singular: "Amazon Resource Name",
      plural: "Amazon Resource Names",
      short: "ARN",
      description: "Global unique identifier (arn:aws:service:region:account-id:resource-type/resource-id)",
    },

    computeInstance: {
      singular: "EC2 Instance",
      plural: "EC2 Instances",
      short: "EC2",
      description: "Amazon Elastic Compute Cloud virtual server",
    },
    serverlessFunction: {
      singular: "Lambda Function",
      plural: "Lambda Functions",
      short: "Lambda",
      description: "AWS Lambda serverless compute function",
    },
    containerService: {
      singular: "ECS Service / Fargate Task",
      plural: "ECS Services",
      short: "ECS",
      description: "Amazon Elastic Container Service or AWS Fargate serverless container",
    },
    kubernetesCluster: {
      singular: "EKS Cluster",
      plural: "EKS Clusters",
      short: "EKS",
      description: "Amazon Elastic Kubernetes Service managed cluster",
    },

    blockStorage: {
      singular: "EBS Volume",
      plural: "EBS Volumes",
      short: "EBS",
      description: "Amazon Elastic Block Store persistent block storage",
    },
    objectStorage: {
      singular: "S3 Bucket",
      plural: "S3 Buckets",
      short: "S3",
      description: "Amazon Simple Storage Service object storage bucket",
    },
    relationalDatabase: {
      singular: "RDS DB Instance / Aurora Cluster",
      plural: "RDS DB Instances",
      short: "RDS",
      description: "Amazon Relational Database Service or Aurora cluster",
    },
    noSqlDatabase: {
      singular: "DynamoDB Table",
      plural: "DynamoDB Tables",
      short: "DynamoDB",
      description: "Amazon DynamoDB key-value and document database",
    },

    virtualNetwork: {
      singular: "Virtual Private Cloud",
      plural: "Virtual Private Clouds",
      short: "VPC",
      description: "Logically isolated virtual network in an AWS region (vpc-xxxxxxxxx)",
    },
    subnet: {
      singular: "Subnet",
      plural: "Subnets",
      description: "Range of IP addresses in a VPC tied to a specific Availability Zone (subnet-xxxxxxxxx)",
    },
    loadBalancer: {
      singular: "Elastic Load Balancer",
      plural: "Elastic Load Balancers",
      short: "ALB/NLB",
      description: "Application Load Balancer (L7) or Network Load Balancer (L4)",
    },
    routeTable: {
      singular: "Route Table",
      plural: "Route Tables",
      short: "RTB",
      description: "Set of rules determining where network traffic from your subnet or gateway is directed",
    },

    monitoringService: {
      singular: "Amazon CloudWatch",
      plural: "CloudWatch Metrics",
      short: "CloudWatch",
      description: "Monitoring and observability service for AWS resources and applications",
    },
    loggingService: {
      singular: "CloudWatch Log Group",
      plural: "CloudWatch Log Groups",
      short: "Log Groups",
      description: "Group of log streams sharing retention and access control settings",
    },
    metricDescriptor: {
      singular: "Metric Descriptor",
      plural: "Metric Descriptors",
      description: "CloudWatch metric namespace, metric name, and dimension filters",
    },
    alertRule: {
      singular: "CloudWatch Alarm",
      plural: "CloudWatch Alarms",
      short: "Alarm",
      description: "Monitors a single CloudWatch metric or math expression and performs actions",
    },

    billingAccount: {
      singular: "Payer Account / Management Account",
      plural: "Payer Accounts",
      short: "Payer Acct",
      description: "Root AWS account in an Organization responsible for consolidated billing",
    },
    costManagementService: {
      singular: "AWS Cost Explorer / CUR",
      plural: "Cost Reports",
      short: "Cost Explorer",
      description: "AWS Cost Explorer API and Cost and Usage Report (CUR)",
    },
    rateCardOrPricingApi: {
      singular: "AWS Price List API",
      plural: "Price List APIs",
      short: "Price List",
      description: "AWS Price List Service API (us-east-1 endpoint) rate card",
    },
    commitmentDiscount: {
      singular: "Savings Plan / Reserved Instance",
      plural: "Savings Plans & RIs",
      short: "SP / RI",
      description: "AWS Compute/EC2 Savings Plans or EC2/RDS Reserved Instances",
    },

    iamRoleOrPrincipal: {
      singular: "IAM Role / IAM User",
      plural: "IAM Roles & Users",
      short: "IAM",
      description: "AWS Identity and Access Management entity with policy permissions",
    },
    secretVault: {
      singular: "Secrets Manager / Parameter Store",
      plural: "Secrets",
      short: "Secrets",
      description: "AWS Secrets Manager or SSM Parameter Store SecureString",
    },
    analyticsWorkspace: {
      singular: "EMR Cluster / Redshift Cluster",
      plural: "Analytics Clusters",
      short: "Analytics",
      description: "Amazon EMR, Amazon Redshift, or Databricks on AWS workspace",
    },
    aiTokenService: {
      singular: "Amazon Bedrock",
      plural: "Bedrock Foundations",
      short: "Bedrock",
      description: "Amazon Bedrock foundation model invocations and token pricing",
    },

    hierarchyLevels: [
      {
        level: 1,
        key: "organization",
        label: { singular: "AWS Organization", plural: "AWS Organizations" },
        isOptional: true,
        nativeConcept: "AWS Organizations Container",
        example: "o-a1b2c3d4e5",
      },
      {
        level: 2,
        key: "organizational_unit",
        label: { singular: "Organizational Unit", plural: "Organizational Units" },
        isOptional: true,
        nativeConcept: "Organizational Unit",
        example: "ou-a1b2-c3d4e5f6",
      },
      {
        level: 3,
        key: "account",
        label: { singular: "Account", plural: "Accounts" },
        isOptional: false,
        nativeConcept: "12-digit AWS Account",
        example: "435305479688",
      },
      {
        level: 4,
        key: "region",
        label: { singular: "Region", plural: "Regions" },
        isOptional: false,
        nativeConcept: "AWS Geographical Region",
        example: "eu-north-1",
      },
    ],
  },

  gcp: {
    provider: "gcp",
    displayName: "Google Cloud Platform",
    shortName: "Google Cloud",
    officialColor: "#4285F4",
    badgeClass: "bg-emerald-500/10 text-emerald-400 border-emerald-500/30",

    organization: {
      singular: "Organization",
      plural: "Organizations",
      short: "Org",
      description: "Google Cloud Organization node linked to Google Workspace or Cloud Identity (organizations/123456789)",
    },
    folderOrManagementGroup: {
      singular: "Folder",
      plural: "Folders",
      description: "Hierarchical containers between Organization and Projects for policy inheritance (folders/123456)",
    },
    primaryScope: {
      singular: "Project",
      plural: "Projects",
      short: "Proj",
      description: "Base organizing entity for creating, enabling billing, and managing all GCP resources (project-id)",
    },
    resourceGroup: {
      singular: "Label Group / Region",
      plural: "Label Groups / Regions",
      short: "Labels",
      description: "GCP has no resource group concept; resources reside in regions/zones and are filtered by labels",
    },
    region: {
      singular: "Region",
      plural: "Regions",
      description: "Specific geographical location to run resources (e.g. us-central1, europe-west1)",
    },
    availabilityZone: {
      singular: "Zone",
      plural: "Zones",
      short: "Zone",
      description: "Deployment area for Google Cloud resources within a region (e.g. europe-west1-b)",
    },
    resourceIdentifier: {
      singular: "Resource Name",
      plural: "Resource Names",
      short: "GCP URI",
      description: "Canonical full resource URI (//compute.googleapis.com/projects/.../zones/.../instances/...)",
    },

    computeInstance: {
      singular: "Compute Engine VM",
      plural: "Compute Engine VMs",
      short: "GCE",
      description: "Google Compute Engine virtual machine instance",
    },
    serverlessFunction: {
      singular: "Cloud Function",
      plural: "Cloud Functions",
      short: "Functions",
      description: "Google Cloud Functions serverless execution environment",
    },
    containerService: {
      singular: "Cloud Run Service",
      plural: "Cloud Run Services",
      short: "Cloud Run",
      description: "Fully managed compute platform that enables running stateless containers",
    },
    kubernetesCluster: {
      singular: "GKE Cluster",
      plural: "GKE Clusters",
      short: "GKE",
      description: "Google Kubernetes Engine managed cluster",
    },

    blockStorage: {
      singular: "Persistent Disk",
      plural: "Persistent Disks",
      short: "PD",
      description: "Compute Engine Persistent Disk (pd-standard, pd-ssd, pd-balanced)",
    },
    objectStorage: {
      singular: "Cloud Storage Bucket",
      plural: "Cloud Storage Buckets",
      short: "GCS",
      description: "Google Cloud Storage bucket (gs://bucket-name)",
    },
    relationalDatabase: {
      singular: "Cloud SQL Instance / AlloyDB",
      plural: "Cloud SQL Instances",
      short: "Cloud SQL",
      description: "Fully managed relational database service for PostgreSQL, MySQL, and SQL Server",
    },
    noSqlDatabase: {
      singular: "Firestore Database / Bigtable",
      plural: "Firestore Databases",
      short: "Firestore",
      description: "Cloud Firestore scalable NoSQL document database or Cloud Bigtable",
    },

    virtualNetwork: {
      singular: "VPC Network",
      plural: "VPC Networks",
      short: "VPC",
      description: "Global Virtual Private Cloud network spanning all GCP regions",
    },
    subnet: {
      singular: "Subnet",
      plural: "Subnets",
      description: "Regional IP address block within a VPC network",
    },
    loadBalancer: {
      singular: "Cloud Load Balancer",
      plural: "Cloud Load Balancers",
      short: "Cloud LB",
      description: "Google Cloud global external HTTP(S) LB or regional internal/external LB",
    },
    routeTable: {
      singular: "VPC Route",
      plural: "VPC Routes",
      short: "Route",
      description: "Directs packets from a VM instance to destinations inside or outside the VPC",
    },

    monitoringService: {
      singular: "Cloud Monitoring",
      plural: "Cloud Monitoring Metrics",
      short: "Monitoring",
      description: "Google Cloud Monitoring (formerly Stackdriver)",
    },
    loggingService: {
      singular: "Cloud Logging Bucket",
      plural: "Cloud Logging Buckets",
      short: "Logging",
      description: "Google Cloud Logging log buckets and log sinks",
    },
    metricDescriptor: {
      singular: "Metric Descriptor",
      plural: "Metric Descriptors",
      description: "Google Cloud Monitoring metric type identifier (e.g. compute.googleapis.com/instance/cpu/utilization)",
    },
    alertRule: {
      singular: "Alerting Policy",
      plural: "Alerting Policies",
      short: "Alert",
      description: "Cloud Monitoring Alerting Policy evaluating condition triggers",
    },

    billingAccount: {
      singular: "Cloud Billing Account",
      plural: "Cloud Billing Accounts",
      short: "Billing Acct",
      description: "Defines who pays for a given set of Google Cloud resources (012345-567890-ABCDEF)",
    },
    costManagementService: {
      singular: "Cloud Billing Catalog / BigQuery Export",
      plural: "Billing Reports",
      short: "Cloud Billing",
      description: "Google Cloud Billing Account and BigQuery standard/detailed cost exports",
    },
    rateCardOrPricingApi: {
      singular: "Cloud Billing Catalog API",
      plural: "Billing Catalog APIs",
      short: "Billing Catalog",
      description: "Cloud Billing Catalog API services/skus list",
    },
    commitmentDiscount: {
      singular: "Committed Use Discount",
      plural: "Committed Use Discounts",
      short: "CUD",
      description: "Resource-based or spend-based Committed Use Discounts (1-year or 3-year)",
    },

    iamRoleOrPrincipal: {
      singular: "Service Account / IAM Principal",
      plural: "Service Accounts",
      short: "IAM",
      description: "Google Cloud Service Account with IAM role bindings",
    },
    secretVault: {
      singular: "Secret Manager",
      plural: "Secrets",
      short: "Secrets",
      description: "Google Cloud Secret Manager secret and secret version",
    },
    analyticsWorkspace: {
      singular: "BigQuery Dataset / Dataproc Cluster",
      plural: "BigQuery Datasets",
      short: "BigQuery",
      description: "Google BigQuery analytical dataset or Dataproc managed Hadoop/Spark",
    },
    aiTokenService: {
      singular: "Vertex AI",
      plural: "Vertex AI Models",
      short: "Vertex AI",
      description: "Google Cloud Vertex AI Gemini API and foundation model token consumption",
    },

    hierarchyLevels: [
      {
        level: 1,
        key: "organization",
        label: { singular: "Organization", plural: "Organizations" },
        isOptional: true,
        nativeConcept: "Google Cloud Organization Node",
        example: "organizations/123456789012",
      },
      {
        level: 2,
        key: "folder",
        label: { singular: "Folder", plural: "Folders" },
        isOptional: true,
        nativeConcept: "Google Cloud Folder",
        example: "folders/987654321098",
      },
      {
        level: 3,
        key: "project",
        label: { singular: "Project", plural: "Projects" },
        isOptional: false,
        nativeConcept: "Google Cloud Project",
        example: "bizmetric-finops-prod-01",
      },
    ],
  },
};

/**
 * Retrieve the full strongly-typed terminology bundle for a given cloud provider.
 */
export function getCloudTerminology(provider: CloudProvider): CloudProviderTerminology {
  const term = CLOUD_TERMINOLOGY[provider];
  if (!term) {
    // Default safe fallback if an unknown provider is passed
    return CLOUD_TERMINOLOGY.azure;
  }
  return term;
}

/**
 * Returns the primary scope label (Subscription / Account / Project) for the given provider.
 */
export function getScopeLabel(provider: CloudProvider, plural: boolean = false): string {
  const term = getCloudTerminology(provider);
  return plural ? term.primaryScope.plural : term.primaryScope.singular;
}

/**
 * Returns the primary container / group label (Resource Group / Tag Group / Label Group).
 */
export function getGroupLabel(provider: CloudProvider, plural: boolean = false): string {
  const term = getCloudTerminology(provider);
  return plural ? term.resourceGroup.plural : term.resourceGroup.singular;
}

/**
 * Returns the provider's native hierarchy levels in top-down order.
 */
export function getHierarchyLevels(provider: CloudProvider): HierarchyLevelDescriptor[] {
  return getCloudTerminology(provider).hierarchyLevels;
}

/**
 * Formats a provider-specific native resource identifier safely for concise UI display.
 */
export function formatResourceIdentifier(provider: CloudProvider, rawId: string): string {
  if (!rawId) return "null";

  switch (provider) {
    case "azure": {
      // Return resource name or last segment of ARM ID
      const parts = rawId.split("/");
      return parts[parts.length - 1] || rawId;
    }
    case "aws": {
      // ARN format: arn:aws:service:region:account:type/name or type:name
      if (rawId.startsWith("arn:aws:")) {
        const afterColon = rawId.substring(rawId.lastIndexOf(":") + 1);
        if (afterColon.includes("/")) {
          return afterColon.substring(afterColon.lastIndexOf("/") + 1);
        }
        return afterColon;
      }
      return rawId;
    }
    case "gcp": {
      // GCP URI format: //compute.googleapis.com/.../instances/name
      const parts = rawId.split("/");
      return parts[parts.length - 1] || rawId;
    }
    default:
      return rawId;
  }
}

