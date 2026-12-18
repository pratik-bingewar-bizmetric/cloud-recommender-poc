"use client";

import React, { useState } from "react";
import {
  CheckCircle2,
  KeyRound,
  RefreshCw,
  ShieldCheck,
  X,
  AlertTriangle,
} from "lucide-react";
import {
  createConnection,
  generateAwsExternalId,
  saveDatabricksConnection,
  testAwsConnection,
  testDatabricksConnectionPayload,
  validateConnection,
} from "@/lib/api";

export type OnboardingProvider =
  | "NATIVE_AZURE"
  | "NATIVE_AWS"
  | "AZURE_DATABRICKS"
  | "AWS_DATABRICKS";

interface CustomerOnboardingWizardProps {
  open: boolean;
  onClose: () => void;
  onSuccess: (message: string) => void;
}

const STEPS = [
  "Select Provider",
  "Authentication Method",
  "Configure Credentials",
  "Test Connection",
  "Select Scopes",
  "Configure Refresh",
  "Review & Save",
  "Initial Synchronization",
] as const;

export function CustomerOnboardingWizard({
  open,
  onClose,
  onSuccess,
}: CustomerOnboardingWizardProps) {
  const [step, setStep] = useState<number>(1);
  const [provider, setProvider] = useState<OnboardingProvider>("NATIVE_AZURE");
  const [authMethod, setAuthMethod] = useState<string>("service_principal");
  const [displayName, setDisplayName] = useState<string>("");

  // Azure fields
  const [azTenantId, setAzTenantId] = useState<string>("");
  const [azClientId, setAzClientId] = useState<string>("");
  const [azClientSecret, setAzClientSecret] = useState<string>("");
  const [azSubscriptionId, setAzSubscriptionId] = useState<string>("");

  // AWS fields
  const [awsAccountId, setAwsAccountId] = useState<string>("");
  const [awsRoleArn, setAwsRoleArn] = useState<string>("");
  const [awsExternalId, setAwsExternalId] = useState<string>("");
  const [awsPlatformArn, setAwsPlatformArn] = useState<string | null>(null);
  const [awsAccessKeyId, setAwsAccessKeyId] = useState<string>("");
  const [awsSecretAccessKey, setAwsSecretAccessKey] = useState<string>("");
  const [awsRegion, setAwsRegion] = useState<string>("eu-north-1");

  // Databricks fields
  const [dbxUrl, setDbxUrl] = useState<string>("");
  const [dbxWorkspaceId, setDbxWorkspaceId] = useState<string>("");
  const [dbxPat, setDbxPat] = useState<string>("");
  const [dbxWarehouseId, setDbxWarehouseId] = useState<string>("");

  // Scope & refresh
  const [selectedScopes, setSelectedScopes] = useState<string>("All authorized scopes");
  const [refreshInventoryMin, setRefreshInventoryMin] = useState<number>(60);
  const [refreshTokensMin, setRefreshTokensMin] = useState<number>(5);

  const [testing, setTesting] = useState<boolean>(false);
  const [testResult, setTestResult] = useState<{ ok: boolean; summary: string } | null>(null);
  const [saving, setSaving] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  if (!open) return null;

  const authOptionsForProvider = (): { id: string; label: string; recommended?: boolean }[] => {
    if (provider === "NATIVE_AZURE") {
      return [
        { id: "service_principal", label: "Azure Service Principal (Client Secret)", recommended: true },
        { id: "service_principal_certificate", label: "Azure Service Principal (Certificate)" },
        { id: "managed_identity", label: "Managed Identity (Azure-hosted)" },
        { id: "azure_cli", label: "Azure CLI (Development only)" },
      ];
    }
    if (provider === "NATIVE_AWS") {
      return [
        { id: "cross_account_role", label: "Cross-Account IAM Role + External ID", recommended: true },
        { id: "access_keys", label: "IAM Access Key + Secret Access Key" },
        { id: "workload_identity", label: "Workload Identity (ECS / EKS / EC2)" },
        { id: "aws_profile", label: "AWS CLI Profile (Development only)" },
      ];
    }
    return [
      { id: "pat", label: "Databricks Personal Access Token (PAT)", recommended: true },
      { id: "oauth_m2m", label: "Databricks OAuth Machine-to-Machine (Service Principal)" },
    ];
  };

  const handleGenerateExternalId = async () => {
    setErrorMsg(null);
    try {
      const data = await generateAwsExternalId();
      setAwsExternalId(data.external_id);
      setAwsPlatformArn(data.platform_principal_arn);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to generate External ID.");
    }
  };

  const handleCopyText = async (val: string) => {
    if (typeof navigator !== "undefined" && navigator.clipboard) {
      await navigator.clipboard.writeText(val);
    }
  };

  const trustPolicyJson = JSON.stringify(
    {
      Version: "2012-10-17",
      Statement: [
        {
          Effect: "Allow",
          Principal: { AWS: awsPlatformArn || "<AWS_PLATFORM_PRINCIPAL_ARN>" },
          Action: "sts:AssumeRole",
          Condition: { StringEquals: { "sts:ExternalId": awsExternalId || "<EXTERNAL_ID>" } },
        },
      ],
    },
    null,
    2
  );

  const handleDownloadReadOnlyPolicy = () => {
    const policy = JSON.stringify(
      {
        Version: "2012-10-17",
        Statement: [
          {
            Effect: "Allow",
            Action: [
              "sts:GetCallerIdentity",
              "ec2:DescribeRegions",
              "ec2:DescribeInstances",
              "s3:ListAllMyBuckets",
              "s3:GetBucketLocation",
              "ce:GetCostAndUsage",
              "pricing:GetProducts",
              "cloudwatch:ListMetrics",
              "bedrock:ListFoundationModels",
              "sagemaker:ListEndpoints",
            ],
            Resource: "*",
          },
        ],
      },
      null,
      2
    );
    const blob = new Blob([policy], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "bizmetric-finops-aws-readonly-policy.json";
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleRunTest = async () => {
    setTesting(true);
    setErrorMsg(null);
    setTestResult(null);
    try {
      if (provider === "NATIVE_AZURE") {
        const res = await validateConnection({
          provider: "azure",
          scope_id: azSubscriptionId || "default",
        });
        setTestResult({
          ok: res.status === "connected" || res.status === "ready_to_connect",
          summary: `Azure validated (${res.status}) for subscription ${res.scope_id}.`,
        });
      } else if (provider === "NATIVE_AWS") {
        const res = await testAwsConnection({
          account_id: awsAccountId || "",
          default_region: awsRegion,
          auth_method: (authMethod === "cross_account_role"
            ? "iam_role"
            : authMethod === "aws_profile"
            ? "profile"
            : authMethod) as "access_keys" | "iam_role" | "profile",
          role_arn: awsRoleArn || undefined,
          external_id: awsExternalId || undefined,
          access_key_id: awsAccessKeyId || undefined,
          secret_access_key: awsSecretAccessKey || undefined,
        });
        setTestResult({
          ok: res.success,
          summary: `AWS STS verified: account ${res.account_id || awsAccountId} (${res.overall_status}).`,
        });
      } else {
        const res = await testDatabricksConnectionPayload({
          connection_id: displayName.toLowerCase().replace(/[^a-z0-9]+/g, "-") || "dbx-conn",
          workspace_name: displayName || "Databricks Workspace",
          workspace_url: dbxUrl,
          workspace_id: dbxWorkspaceId,
          cloud: provider === "AWS_DATABRICKS" ? "aws" : "azure",
          auth_method: (authMethod === "oauth_m2m" ? "databricks-cli" : "pat") as "pat" | "databricks-cli",
          pat_token: dbxPat || undefined,
          warehouse_id: dbxWarehouseId || undefined,
        });
        setTestResult({
          ok: res.status === "connected",
          summary: `Databricks ${res.status}: workspace ${res.workspace_id}.`,
        });
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Connectivity validation failed.";
      setErrorMsg(msg);
      setTestResult({ ok: false, summary: msg });
    } finally {
      setTesting(false);
    }
  };

  const handleSaveAndSync = async () => {
    setSaving(true);
    setErrorMsg(null);
    try {
      if (provider === "NATIVE_AZURE") {
        await createConnection({
          provider: "azure",
          name: displayName || "Azure Subscription",
          scope_id: azSubscriptionId,
          auth_method: (authMethod === "azure_cli" ? "azure_cli" : "service_principal") as
            | "service_principal"
            | "azure_cli",
          azure_tenant_id: azTenantId,
          azure_client_id: azClientId,
          azure_client_secret: azClientSecret,
        });
      } else if (provider === "NATIVE_AWS") {
        await createConnection({
          provider: "aws",
          name: displayName || "AWS Account",
          scope_id: awsAccountId,
          aws_account_id: awsAccountId,
          aws_region: awsRegion,
          aws_auth_method: (authMethod === "cross_account_role"
            ? "assume_role"
            : authMethod === "aws_profile"
            ? "profile"
            : authMethod) as "access_keys" | "workload_identity" | "profile" | "assume_role",
          aws_role_arn: awsRoleArn || undefined,
          aws_external_id: awsExternalId || undefined,
          aws_access_key_id: awsAccessKeyId || undefined,
          aws_secret_access_key: awsSecretAccessKey || undefined,
        });
      } else {
        await saveDatabricksConnection({
          connection_id: displayName.toLowerCase().replace(/[^a-z0-9]+/g, "-") || "dbx-conn",
          workspace_name: displayName || "Databricks Workspace",
          workspace_url: dbxUrl,
          workspace_id: dbxWorkspaceId,
          cloud: provider === "AWS_DATABRICKS" ? "aws" : "azure",
          auth_method: (authMethod === "oauth_m2m" ? "databricks-cli" : "pat") as "pat" | "databricks-cli",
          pat_token: dbxPat || undefined,
          warehouse_id: dbxWarehouseId || undefined,
        });
      }
      // Clear sensitive inputs immediately after submission
      setAzClientSecret("");
      setAwsSecretAccessKey("");
      setDbxPat("");
      setStep(8);
      onSuccess(`Onboarded ${displayName || provider} securely.`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save connection.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl border border-slate-200 shadow-2xl w-full max-w-3xl max-h-[90vh] overflow-y-auto">
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-200">
          <div>
            <h2 className="text-base font-bold text-slate-900 flex items-center gap-2">
              <ShieldCheck className="w-5 h-5 text-brand-600" />
              Enterprise Customer Onboarding Wizard
            </h2>
            <p className="text-xs text-slate-500">
              Step {step} of {STEPS.length}: {STEPS[step - 1]}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close onboarding wizard"
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-6 space-y-5 text-xs">
          {errorMsg && (
            <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-rose-800 flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 shrink-0" />
              <span>{errorMsg}</span>
            </div>
          )}

          {step === 1 && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {(
                [
                  { id: "NATIVE_AZURE", label: "Microsoft Azure", sub: "ARM, Cost Management, Monitor, OpenAI", defaultAuth: "service_principal" },
                  { id: "NATIVE_AWS", label: "Amazon Web Services", sub: "STS AssumeRole, EC2, S3, Cost Explorer, Bedrock", defaultAuth: "cross_account_role" },
                  { id: "AZURE_DATABRICKS", label: "Azure Databricks", sub: "Workspace REST, System Billing, Serving Tokens", defaultAuth: "pat" },
                  { id: "AWS_DATABRICKS", label: "AWS Databricks", sub: "Workspace REST, System Billing, Lakeflow Jobs", defaultAuth: "pat" },
                ] as const
              ).map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => {
                    setProvider(item.id);
                    setAuthMethod(item.defaultAuth);
                  }}
                  className={`p-4 rounded-xl border text-left transition ${
                    provider === item.id
                      ? "border-brand-600 bg-brand-50/40 ring-2 ring-brand-600/20"
                      : "border-slate-200 hover:border-slate-300"
                  }`}
                >
                  <div className="font-bold text-slate-900 text-sm">{item.label}</div>
                  <div className="text-slate-500 mt-1">{item.sub}</div>
                </button>
              ))}
            </div>
          )}

          {step === 2 && (
            <div className="space-y-2.5">
              {authOptionsForProvider().map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => setAuthMethod(opt.id)}
                  className={`w-full p-3.5 rounded-xl border text-left flex items-center justify-between ${
                    authMethod === opt.id
                      ? "border-brand-600 bg-brand-50/40"
                      : "border-slate-200 hover:border-slate-300"
                  }`}
                >
                  <span className="font-semibold text-slate-900">{opt.label}</span>
                  {opt.recommended && (
                    <span className="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 font-semibold text-[11px]">
                      Recommended
                    </span>
                  )}
                </button>
              ))}
            </div>
          )}

          {step === 3 && (
            <div className="space-y-3">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Connection Display Name</label>
                <input
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="e.g., Production Cloud Account"
                  className="w-full px-3 py-2 rounded-lg border border-slate-300"
                />
              </div>

              {provider === "NATIVE_AZURE" && (
                <>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <label className="block font-semibold text-slate-700 mb-1">Directory (Tenant) ID</label>
                      <input value={azTenantId} onChange={(e) => setAzTenantId(e.target.value)} placeholder="00000000-0000-0000-0000-000000000000" className="w-full px-3 py-2 rounded-lg border border-slate-300" />
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700 mb-1">Application (Client) ID</label>
                      <input value={azClientId} onChange={(e) => setAzClientId(e.target.value)} placeholder="00000000-0000-0000-0000-000000000000" className="w-full px-3 py-2 rounded-lg border border-slate-300" />
                    </div>
                  </div>
                  <div>
                    <label className="block font-semibold text-slate-700 mb-1">Subscription ID (Optional for discovery)</label>
                    <input value={azSubscriptionId} onChange={(e) => setAzSubscriptionId(e.target.value)} placeholder="00000000-0000-0000-0000-000000000000" className="w-full px-3 py-2 rounded-lg border border-slate-300" />
                  </div>
                  {authMethod !== "azure_cli" && authMethod !== "managed_identity" && (
                    <div>
                      <label className="block font-semibold text-slate-700 mb-1">Client Secret / Certificate PEM</label>
                      <input type="password" value={azClientSecret} onChange={(e) => setAzClientSecret(e.target.value)} placeholder="Encrypted via credential vault; never echoed back" className="w-full px-3 py-2 rounded-lg border border-slate-300" />
                    </div>
                  )}
                </>
              )}

              {provider === "NATIVE_AWS" && (
                <>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <label className="block font-semibold text-slate-700 mb-1">AWS Account ID</label>
                      <input value={awsAccountId} onChange={(e) => setAwsAccountId(e.target.value)} placeholder="123456789012" className="w-full px-3 py-2 rounded-lg border border-slate-300" />
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700 mb-1">Default Region</label>
                      <input value={awsRegion} onChange={(e) => setAwsRegion(e.target.value)} placeholder="eu-north-1" className="w-full px-3 py-2 rounded-lg border border-slate-300" />
                    </div>
                  </div>
                  {authMethod === "cross_account_role" ? (
                    <div className="space-y-2 p-3 rounded-lg bg-slate-50 border border-slate-200">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-semibold text-slate-800">Cross-Account Read-Only IAM Role</span>
                        <div className="flex items-center gap-1.5">
                          <button type="button" onClick={handleGenerateExternalId} className="px-2.5 py-1 rounded bg-brand-600 text-white font-semibold">
                            Load External ID
                          </button>
                          <button type="button" onClick={() => handleCopyText(awsExternalId)} disabled={!awsExternalId} className="px-2 py-1 rounded border border-slate-300 bg-white text-slate-700 font-semibold disabled:opacity-50">
                            Copy External ID
                          </button>
                          <button type="button" onClick={() => handleCopyText(trustPolicyJson)} className="px-2 py-1 rounded border border-slate-300 bg-white text-slate-700 font-semibold">
                            Copy Trust Policy
                          </button>
                          <button type="button" onClick={handleDownloadReadOnlyPolicy} className="px-2 py-1 rounded border border-slate-300 bg-white text-slate-700 font-semibold">
                            Download Read-Only Policy
                          </button>
                        </div>
                      </div>
                      <div className="text-[11px] text-slate-600">
                        Platform Identity Status: <strong>{awsPlatformArn ? "Configured" : "Pending AWS_PLATFORM_PRINCIPAL_ARN"}</strong>
                        {awsPlatformArn ? <> &bull; Principal: <code>{awsPlatformArn}</code></> : null}
                      </div>
                      <input value={awsExternalId} onChange={(e) => setAwsExternalId(e.target.value)} placeholder="Authoritative Tenant External ID" className="w-full px-3 py-2 rounded-lg border border-slate-300 bg-white" />
                      <input value={awsRoleArn} onChange={(e) => setAwsRoleArn(e.target.value)} placeholder="arn:aws:iam::123456789012:role/FinOpsReadOnlyRole" className="w-full px-3 py-2 rounded-lg border border-slate-300 bg-white" />
                    </div>
                  ) : (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                      <div>
                        <label className="block font-semibold text-slate-700 mb-1">IAM Access Key ID</label>
                        <input value={awsAccessKeyId} onChange={(e) => setAwsAccessKeyId(e.target.value)} placeholder="AKIA..." className="w-full px-3 py-2 rounded-lg border border-slate-300" />
                      </div>
                      <div>
                        <label className="block font-semibold text-slate-700 mb-1">Secret Access Key</label>
                        <input type="password" value={awsSecretAccessKey} onChange={(e) => setAwsSecretAccessKey(e.target.value)} placeholder="Stored encrypted at rest" className="w-full px-3 py-2 rounded-lg border border-slate-300" />
                      </div>
                    </div>
                  )}
                </>
              )}

              {(provider === "AZURE_DATABRICKS" || provider === "AWS_DATABRICKS") && (
                <>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <label className="block font-semibold text-slate-700 mb-1">Workspace URL</label>
                      <input value={dbxUrl} onChange={(e) => setDbxUrl(e.target.value)} placeholder="https://adb-000000000000000.0.azuredatabricks.net" className="w-full px-3 py-2 rounded-lg border border-slate-300" />
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700 mb-1">Workspace ID</label>
                      <input value={dbxWorkspaceId} onChange={(e) => setDbxWorkspaceId(e.target.value)} placeholder="1234567890123456" className="w-full px-3 py-2 rounded-lg border border-slate-300" />
                    </div>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <label className="block font-semibold text-slate-700 mb-1">PAT / OAuth Secret</label>
                      <input type="password" value={dbxPat} onChange={(e) => setDbxPat(e.target.value)} placeholder="dapi..." className="w-full px-3 py-2 rounded-lg border border-slate-300" />
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700 mb-1">SQL Warehouse ID (Optional)</label>
                      <input value={dbxWarehouseId} onChange={(e) => setDbxWarehouseId(e.target.value)} placeholder="Optional serverless/SQL warehouse ID" className="w-full px-3 py-2 rounded-lg border border-slate-300" />
                    </div>
                  </div>
                </>
              )}
            </div>
          )}

          {step === 4 && (
            <div className="space-y-3">
              <p className="text-slate-600">
                Validate authentication, account identity, and least-privilege read-only discovery before saving.
              </p>
              <button
                type="button"
                onClick={handleRunTest}
                disabled={testing}
                className="px-4 py-2 rounded-lg bg-brand-600 text-white font-semibold flex items-center gap-2 disabled:opacity-60"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${testing ? "animate-spin" : ""}`} />
                {testing ? "Testing Connection..." : "Run Connectivity & Permission Probe"}
              </button>
              {testResult && (
                <div className={`p-3 rounded-lg border ${testResult.ok ? "bg-emerald-50 border-emerald-200 text-emerald-800" : "bg-amber-50 border-amber-200 text-amber-800"}`}>
                  {testResult.summary}
                </div>
              )}
            </div>
          )}

          {step === 5 && (
            <div className="space-y-3">
              <label className="block font-semibold text-slate-700">Authorized Scope Selection</label>
              <select
                value={selectedScopes}
                onChange={(e) => setSelectedScopes(e.target.value)}
                className="w-full px-3 py-2 rounded-lg border border-slate-300"
              >
                <option value="All authorized scopes">All authorized subscriptions / regions / workspaces</option>
                <option value="Single primary scope">Single primary subscription / workspace</option>
                <option value="Custom filtered scopes">Custom filtered scopes</option>
              </select>
            </div>
          )}

          {step === 6 && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Inventory Refresh (minutes)</label>
                <input type="number" min={5} value={refreshInventoryMin} onChange={(e) => setRefreshInventoryMin(Number(e.target.value))} className="w-full px-3 py-2 rounded-lg border border-slate-300" />
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Token Telemetry Refresh (minutes)</label>
                <input type="number" min={5} value={refreshTokensMin} onChange={(e) => setRefreshTokensMin(Number(e.target.value))} className="w-full px-3 py-2 rounded-lg border border-slate-300" />
              </div>
            </div>
          )}

          {step === 7 && (
            <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-2">
              <div className="font-bold text-slate-900 flex items-center gap-1.5">
                <KeyRound className="w-4 h-4 text-brand-600" />
                Review Configuration (Secrets Redacted)
              </div>
              <div>Provider: <strong>{provider}</strong></div>
              <div>Authentication Method: <strong>{authMethod}</strong></div>
              <div>Scope Policy: <strong>{selectedScopes}</strong></div>
              <div>Refresh Targets: Inventory every <strong>{refreshInventoryMin}m</strong>, Token telemetry every <strong>{refreshTokensMin}m</strong></div>
              <div className="text-slate-500 text-[11px]">Paid SQL execution remains gated by explicit human approval.</div>
            </div>
          )}

          {step === 8 && (
            <div className="p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-900 flex items-center gap-3">
              <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0" />
              <div>
                <div className="font-bold">Connection Saved & Initial Synchronization Queued</div>
                <div className="text-[11px] mt-0.5">Background workers will execute discovery and incremental sync autonomously without CLI or browser sessions.</div>
              </div>
            </div>
          )}
        </div>

        <div className="flex items-center justify-between px-6 py-4 border-t border-slate-200 bg-slate-50 rounded-b-2xl">
          <button
            type="button"
            onClick={() => (step > 1 ? setStep(step - 1) : onClose())}
            className="px-3.5 py-1.5 rounded-lg border border-slate-300 text-slate-700 text-xs font-semibold"
          >
            {step > 1 && step < 8 ? "Back" : "Close"}
          </button>
          <div className="flex items-center gap-2">
            {step < 7 && (
              <button
                type="button"
                onClick={() => setStep(step + 1)}
                className="px-4 py-1.5 rounded-lg bg-brand-600 text-white text-xs font-semibold"
              >
                Next
              </button>
            )}
            {step === 7 && (
              <button
                type="button"
                onClick={handleSaveAndSync}
                disabled={saving}
                className="px-4 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-semibold disabled:opacity-60"
              >
                {saving ? "Saving Encrypted Connection..." : "Save & Queue Initial Sync"}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
