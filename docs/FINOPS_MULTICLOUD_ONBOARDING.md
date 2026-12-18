# Enterprise Multicloud Onboarding & Least-Privilege Permission Guide

## 1. Supported Independent Providers

| Category | Production Auth Methods | Dev-Only Method (Disabled in Staging/Prod) |
| :--- | :--- | :--- |
| **Microsoft Azure** (`NATIVE_AZURE`) | Service Principal (Client Secret / Certificate), Managed Identity, Workload Identity | `azure_cli` |
| **Amazon Web Services** (`NATIVE_AWS`) | Cross-Account IAM Role + External ID (STS `AssumeRole`), Workload Identity, IAM Access Keys | `aws_profile` |
| **Azure Databricks** (`AZURE_DATABRICKS`) | Workspace PAT, OAuth M2M | — |
| **AWS Databricks** (`AWS_DATABRICKS`) | Workspace PAT, OAuth M2M | — |

---

## 2. Microsoft Azure Service Principal Onboarding
1. Register an application in **Microsoft Entra ID -> App registrations**.
2. Create a **Client Secret** (or upload a public X.509 certificate) and record its expiration date.
3. Assign **read-only RBAC roles** on the target Subscription(s) or Management Group:
   - `Reader` (ARM inventory & resource groups)
   - `Monitoring Reader` (Azure Monitor metrics)
   - `Cost Management Reader` (Cost Management & Usage details)
   - Optional AI telemetry: `Cognitive Services User` (read-only metadata)
4. In **Connection Manager -> Guided Onboarding Wizard**, select **Microsoft Azure -> Service Principal**, enter Directory Tenant ID, Application Client ID, Client Secret, test connectivity, choose scopes, and save.

---

## 3. AWS Cross-Account Read-Only IAM Role Onboarding
1. In **Connection Manager -> Guided Onboarding Wizard**, select **Amazon Web Services -> Cross-Account IAM Role + External ID** and click **Generate External ID**.
2. Create a **Read-Only IAM Role** in the customer AWS account with trust policy referencing the platform principal ARN and `sts:ExternalId` condition:
```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": { "AWS": "<PLATFORM_PRINCIPAL_ARN>" },
    "Action": "sts:AssumeRole",
    "Condition": { "StringEquals": { "sts:ExternalId": "<PLATFORM_GENERATED_EXTERNAL_ID>" } }
  }]
}
```
3. Attach read-only permissions (`arn:aws:iam::aws:policy/ReadOnlyAccess` or scoped `sts:GetCallerIdentity`, `ec2:Describe*`, `s3:ListAllMyBuckets`, `s3:GetBucketLocation`, `ce:GetCostAndUsage`, `pricing:GetProducts`, `cloudwatch:ListMetrics`, `bedrock:ListFoundationModels`, `sagemaker:ListEndpoints`).
4. Enter the Role ARN, test STS `AssumeRole`, select regions, and save. Temporary STS credentials renew automatically before expiration.

---

## 4. Credential Rotation, Disable & Archive Runbook
- **Rotate**: Use `POST /api/v1/connections/{id}/rotate` (or UI Rotate action). New credentials are validated *before* replacing ciphertext; failed rotations preserve existing credentials, `connection_id`, checkpoints, and historical billing data.
- **Disable / Enable**: `POST /api/v1/connections/{id}/disable` pauses background workers immediately without deleting data.
- **Archive**: `POST /api/v1/connections/{id}/archive` marks the connection archived while preserving audit and FinOps lineage.
